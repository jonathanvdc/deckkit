"""Compose individually addressable views into one graph node."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Literal, TypeVar

from .._keys import K as _Key
from ..geometry import Bounds, Point
from ..identity import ViewIdentity
from ..layout import (
    AttachmentBounds,
    Layout,
    LayoutChild,
    LayoutChildInfo,
    LayoutContext,
    LayoutDependencies,
    LayoutExports,
    LayoutOccurrence,
    LayoutPlan,
    LocalAnchor,
    ProposedSize,
    SharedWidth,
    dependencies_of,
    relationships_of,
)
from ..layout.policies import StackLayout
from ..units import Length, pt, require_length
from ..views import LayoutView, View
from ..views.view import _as_view
from ._keys import _keyed

_Child = TypeVar("_Child")
_Enclosure = Literal["reserved", "visible"]

_DEFAULT_LAYOUT = StackLayout(spacing=pt(6), cross_alignment=0.5)


def _visible_bounds(boxes: Iterable[Bounds], padding: Length) -> Bounds | None:
    corners = tuple(
        point
        for box in boxes
        for point in (
            Point(box.x - padding, box.y - padding),
            Point(box.x + box.width + padding, box.y + box.height + padding),
        )
    )
    return Bounds.enclosing(corners) if corners else None


@dataclass(frozen=True)
class _GroupLayout:
    names: tuple[str, ...]
    layout: Layout
    padding: Length
    participating: tuple[str, ...]
    enclosure: _Enclosure

    def _members(self, children: Sequence[_Child]) -> Sequence[_Child]:
        """Select the identical delegate inputs during registration, resolution and measurement."""
        return children[: len(self.participating)]

    def relationships(
        self, children: Sequence[LayoutOccurrence]
    ) -> Sequence[SharedWidth]:
        members = self._members(children)
        return relationships_of(self.layout, members) if members else ()

    def dependencies(self, children: Sequence[LayoutChildInfo]) -> LayoutDependencies:
        members = self._members(children)
        content = (
            dependencies_of(self.layout, members)
            if members
            else LayoutDependencies.union()
        )
        if len(children) == len(members):
            return content
        return LayoutDependencies.union(content, children[-1].dependencies)

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        pad = self.padding

        members = self._members(children)
        names = {
            child.view_identity: name
            for name, child in zip(self.participating, members)
        }
        content = (
            self.layout.measure(
                proposal.inset(2 * pad, 2 * pad),
                members,
                context,
            )
            if members
            else LayoutPlan.box(pt(0), pt(0))
        )
        plan = content.embedded(padding=pad)
        placements = plan.placements
        # A policy can paint members in a different order from their declaration.
        if len(placements) != len(members) or {
            p.child.view_identity for p in placements
        } != {c.view_identity for c in members}:
            raise ValueError("NodeGroup layout must place each member exactly once")
        bounds = {names[p.child.view_identity]: p.bounds for p in placements}
        hidden = frozenset(
            names[p.child.view_identity] for p in placements if p.is_hidden
        )
        visible = _visible_bounds(
            (b for k, b in bounds.items() if k not in hidden), pad
        )
        reserved = plan.geometry.bounds
        fit = self.enclosure == "visible"
        box = visible if fit and visible else reserved
        anchors = {
            name: LocalAnchor(
                bounds.get(name),
                visible=name not in hidden,
                obstacle=not fit or name not in hidden,
            )
            for name in self.names
        }
        plan = replace(
            plan,
            exports=LayoutExports(
                anchors=anchors, attachment=AttachmentBounds(box, visible)
            ),
        )
        if len(children) == len(members) or (fit and visible is None):
            return plan
        background = children[-1]
        frame = background.measure(ProposedSize(box.width, box.height))
        border = frame.place(box.x, box.y, propagates_guides=False)
        return replace(plan, placements=(border, *placements))


@dataclass(frozen=True, init=False)
class NodeGroup(LayoutView):
    """A single graph node with a local layout and named member bounds."""

    _scope_children = True
    _scope_child_contents = True
    members: Mapping[str, View]
    policy: _GroupLayout

    def __init__(
        self,
        members: Mapping[_Key, str | View],
        *,
        layout: Layout = _DEFAULT_LAYOUT,
        padding: Length = pt(0),
        background: View | None = None,
        reserve_hidden: bool = True,
        enclosure: _Enclosure = "reserved",
    ) -> None:
        views = {k: _as_view(v, "NodeGroup member") for k, v in _keyed(members).items()}
        if not views:
            raise ValueError("NodeGroup requires at least one member")
        if not callable(getattr(layout, "measure", None)):
            raise TypeError("NodeGroup requires a layout with a measure method")
        require_length(padding)
        if padding < pt(0):
            raise ValueError("NodeGroup padding must be nonnegative")
        if background is not None and not isinstance(background, View):
            raise TypeError("NodeGroup background must be a view")
        if not isinstance(reserve_hidden, bool):
            raise TypeError("NodeGroup reserve_hidden must be a bool")
        if enclosure not in ("reserved", "visible"):
            raise ValueError("NodeGroup enclosure must be 'reserved' or 'visible'")
        # Omit unreserved subtrees before expansion so they cannot contribute
        # to shared sizing elsewhere. Keep their names and structural slots.
        participating = {
            k: v.key(k)
            for k, v in views.items()
            if reserve_hidden or not v._layout_hidden
        }
        super().__init__(*(participating.get(k) for k in views), background)
        object.__setattr__(self, "members", MappingProxyType(views))
        object.__setattr__(
            self,
            "policy",
            _GroupLayout(
                tuple(views), layout, padding, tuple(participating), enclosure
            ),
        )

    def _reserving(self, hidden: frozenset[str]) -> NodeGroup:
        """Keep participating slots in order, including newly hidden members."""
        members = {k: v.hidden(when=k in hidden) for k, v in self.members.items()}
        result = self._copy()
        object.__setattr__(result, "members", MappingProxyType(members))
        object.__setattr__(
            result,
            "children",
            (
                *(
                    child.hidden() if k in hidden and child is not None else child
                    for k, child in zip(self.members, self.children)
                ),
                self.children[-1],
            ),
        )
        return result

    def resolve_layout(self, lookup: Callable[[str], ViewIdentity]) -> Layout:
        return self.policy
