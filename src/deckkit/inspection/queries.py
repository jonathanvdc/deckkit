"""Subtree queries for placed views and for emitted drawing elements."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from functools import cached_property
from typing import TYPE_CHECKING, Generic, TypedDict, TypeVar, Union, overload

from typing_extensions import Unpack

from .._tags import tag_name
from ..drawables import Drawable, DrawableMath, DrawableText
from ..drawables.geometry import drawing_elements
from ..identity import KeyScope, ViewIdentity
from ..layout import ChildRole
from ..theme import _validate_text_role
from ._filters import _LayoutFilters, _NodeFilters

if TYPE_CHECKING:
    from .graphs import GraphInspection
    from .math import MathInspection
    from .snapshot import FontSample, LayoutNode, LayoutSnapshot

_T = TypeVar("_T")
_Match = TypeVar("_Match")


class Query(ABC, Generic[_T]):
    @abstractmethod
    def walk(self) -> Iterator[_T]:
        """Visit the current tree, including its root."""

    def _select(
        self, predicate: Callable[[_T], bool], where: Callable[[_T], bool] | None = None
    ) -> tuple[_T, ...]:
        return tuple(
            item
            for item in self.walk()
            if predicate(item) and (where is None or where(item))
        )

    @staticmethod
    def _one(matches: tuple[_Match, ...], criteria: object) -> _Match:
        if len(matches) != 1:
            raise LookupError(
                f"Expected one match for {criteria!r}, found {len(matches)}. "
                "Use find_all() or narrow the search to a subtree."
            )
        return matches[0]


@dataclass(frozen=True)
class LayoutSelector:
    """Select placements by their authored and resolved properties."""

    key: str | int | None = None
    scope: KeyScope | None = None
    view_type: type[object] | None = None
    layout_type: type[object] | None = None
    hidden: bool | None = None
    overflow: bool | None = None
    local_overflow: bool | None = None
    role: ChildRole | None = None
    where: Callable[[LayoutNode], bool] | None = None
    identity: ViewIdentity | None = None
    tag: str | None = None

    def __post_init__(self) -> None:
        if self.tag is not None:
            object.__setattr__(self, "tag", tag_name(self.tag))

    def matches(self, node: LayoutNode) -> bool:
        return (
            (self.identity is None or self.identity == node.identity)
            and (self.key is None or node.key == str(self.key))
            and (self.tag is None or self.tag in node.tags)
            and (self.scope is None or node.scope == self.scope)
            and (self.view_type is None or issubclass(node.view_type, self.view_type))
            and (
                self.layout_type is None
                or issubclass(node.layout_type, self.layout_type)
            )
            and (self.hidden is None or node.hidden == self.hidden)
            and (self.overflow is None or bool(node.overflow) == self.overflow)
            and (
                self.local_overflow is None
                or bool(node.local_overflow) == self.local_overflow
            )
            and (self.role is None or node.role is self.role)
            and (self.where is None or self.where(node))
        )


Selection = Union[str, int, LayoutSelector, ViewIdentity]
LayoutRoot = Union["LayoutNode", Selection]


def root_selector(root: Selection) -> LayoutSelector:
    if isinstance(root, LayoutSelector):
        return root
    if isinstance(root, ViewIdentity):
        return LayoutSelector(identity=root)
    return LayoutSelector(key=root)


def selector_for(
    selector: LayoutSelector | None, filters: _NodeFilters
) -> LayoutSelector:
    if selector is None:
        return LayoutSelector(**filters)
    if filters:
        raise TypeError("Use either a LayoutSelector or keyword filters")
    return selector


def optional_selector_for(
    selector: LayoutSelector | None, filters: _NodeFilters
) -> LayoutSelector | None:
    """Preserve an omitted scope when an explicit empty selector matches every node."""
    return selector_for(selector, filters) if selector is not None or filters else None


class PlacementQuery(Query[_T]):
    """Search by a placement, whether returning the placement or its comparison."""

    @staticmethod
    @abstractmethod
    def _node(item: _T) -> LayoutNode: ...

    @cached_property
    def _by_key(self) -> dict[tuple[str, KeyScope | None], list[_T]]:
        # Keep traversal order, including ambiguous unscoped lookups.
        index: dict[tuple[str, KeyScope | None], list[_T]] = {}
        for item in self.walk():
            node = self._node(item)
            if node.key is not None:
                index.setdefault((node.key, None), []).append(item)
                index.setdefault((node.key, node.scope), []).append(item)
        return index

    def _matching(self, selector: LayoutSelector) -> Iterator[_T]:
        candidates = (
            self.walk()
            if selector.key is None
            else iter(self._by_key.get((str(selector.key), selector.scope), ()))
        )
        return (item for item in candidates if selector.matches(self._node(item)))


class LayoutQuery(PlacementQuery["LayoutNode"]):
    @staticmethod
    def _node(item: LayoutNode) -> LayoutNode:
        return item

    def find_all(
        self, selector: LayoutSelector | None = None, **filters: Unpack[_LayoutFilters]
    ) -> tuple[LayoutNode, ...]:
        """Search all descendant scopes, or specify an exact lexical scope."""
        return tuple(self._matching(selector_for(selector, filters)))

    def find(
        self, selector: LayoutSelector | None = None, **filters: Unpack[_LayoutFilters]
    ) -> LayoutNode:
        return self._one(self.find_all(selector, **filters), selector or filters)

    def equations(
        self, selector: Selection | None = None
    ) -> tuple[MathInspection, ...]:
        """Select complete formulas, including inline and animated ones."""
        from .math import inspect_equations

        return tuple(inspect_equations(self, selector))

    def math(self, selector: Selection | None = None) -> MathInspection:
        """Require exactly one matching authored formula."""
        return self._one(self.equations(selector), selector or "formula")

    def graphs(self, selector: Selection | None = None) -> tuple[GraphInspection, ...]:
        """Select graph placements in this subtree, including nested graphs."""
        from .graphs import inspect_graphs

        return tuple(inspect_graphs(self, selector))

    def graph(self, selector: Selection | None = None) -> GraphInspection:
        """Require exactly one matching graph."""
        return self._one(self.graphs(selector), selector or "graph")

    def font_samples(
        self,
        selector: LayoutSelector | None = None,
        *,
        text_role: str | None = None,
        **filters: Unpack[_LayoutFilters],
    ) -> tuple[FontSample, ...]:
        """Collect emitted runs, or measured role fragments including spaces."""
        _validate_text_role(text_role)

        def selected_nodes() -> Iterator[LayoutNode]:
            if selector is None and not filters:
                yield from self.walk()
                return
            seen: set[ViewIdentity] = set()
            for root in self._matching(selector_for(selector, filters)):
                if root.identity not in seen:
                    for node in root.walk():
                        seen.add(node.identity)
                        yield node

        if text_role is None:
            return tuple(s for node in selected_nodes() for s in node.fonts)
        return tuple(
            s
            for node in selected_nodes()
            for s in node.role_fonts
            if s.text_role == text_role
        )

    def lookup(self, identity: ViewIdentity) -> LayoutNode:
        return self._one(self._select(lambda node: node.identity == identity), identity)


_D = TypeVar("_D", bound=Drawable)


class _DrawingFilters(TypedDict, total=False):
    text: str | None
    identity: str | None
    within: LayoutRoot | None
    where: Callable[[Drawable], bool] | None


@dataclass(frozen=True)
class DrawingQuery(Query[Drawable]):
    """Search drawing elements, including generated parts of composite views."""

    root: Drawable
    layout: LayoutSnapshot

    @cached_property
    def _owners(self) -> dict[int, ViewIdentity | None]:
        return {
            id(element.drawable): element.owner
            for element in drawing_elements(self.root)
        }

    def owner(self, item: Drawable) -> LayoutNode | None:
        if id(item) not in self._owners:
            raise LookupError("Drawable does not belong to this scene")
        identity = self._owners[id(item)]
        return self.layout.lookup(identity) if identity else None

    def walk(self) -> Iterator[Drawable]:
        return self.root.walk()

    @overload
    def find_all(
        self, *, drawable_type: type[_D], **filters: Unpack[_DrawingFilters]
    ) -> tuple[_D, ...]: ...

    @overload
    def find_all(
        self, *, drawable_type: None = None, **filters: Unpack[_DrawingFilters]
    ) -> tuple[Drawable, ...]: ...

    def find_all(
        self,
        *,
        text: str | None = None,
        drawable_type: type[Drawable] | None = None,
        identity: str | None = None,
        within: LayoutRoot | None = None,
        where: Callable[[Drawable], bool] | None = None,
    ) -> tuple[Drawable, ...]:
        owners = None
        if within is not None:
            owners = {node.identity for node in self.layout.subtree(within).walk()}
        return self._select(
            lambda d: (
                (drawable_type is None or isinstance(d, drawable_type))
                and (
                    text is None
                    or (isinstance(d, (DrawableText, DrawableMath)) and d.text == text)
                )
                and (identity is None or d.identity == identity)
                and (owners is None or self._owners[id(d)] in owners)
            ),
            where,
        )

    @overload
    def find(
        self, *, drawable_type: type[_D], **filters: Unpack[_DrawingFilters]
    ) -> _D: ...

    @overload
    def find(
        self, *, drawable_type: None = None, **filters: Unpack[_DrawingFilters]
    ) -> Drawable: ...

    def find(
        self,
        *,
        drawable_type: type[Drawable] | None = None,
        **filters: Unpack[_DrawingFilters],
    ) -> Drawable:
        matches = self.find_all(drawable_type=drawable_type, **filters)
        return self._one(matches, {"drawable_type": drawable_type, **filters})
