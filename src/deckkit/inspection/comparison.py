"""Compare two final build placements without compiling or playing the transition."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from functools import cached_property
from itertools import chain
from os import PathLike
from pathlib import Path
from typing import TYPE_CHECKING

from typing_extensions import Unpack

from .._matching import Match
from ..geometry import Bounds, PathGeometry, Point, RelativePoint, Transform
from ..identity import ViewIdentity
from ..layout import AnchorGeometry
from ..units import POINT_TOLERANCE, Length, pt, require_length
from ._explanation import describe_comparison
from ._filters import _NodeFilters
from .changes import ChangeKind
from .overlay import ComparisonOverlay
from .queries import (
    LayoutRoot,
    LayoutSelector,
    PlacementQuery,
    root_selector,
    selector_for,
)
from .snapshot import BoundsKind, LayoutNode, Space

if TYPE_CHECKING:
    from .report import SceneInspection

DEFAULT_TOLERANCE = POINT_TOLERANCE
_DEFAULT_OVERLAY = ComparisonOverlay()


def validate_tolerance(value: Length) -> None:
    require_length(value)
    if value < pt(0):
        raise ValueError("Comparison tolerance must be non-negative")


def differs(a: Length, b: Length, tolerance: Length) -> bool:
    return abs(a.points - b.points) > tolerance.points


def position_changed(a: Bounds, b: Bounds, tolerance: Length) -> bool:
    return differs(a.x, b.x, tolerance) or differs(a.y, b.y, tolerance)


def size_changed(a: Bounds, b: Bounds, tolerance: Length) -> bool:
    return differs(a.width, b.width, tolerance) or differs(
        a.height, b.height, tolerance
    )


def bounds_changed(a: Bounds | None, b: Bounds | None, tolerance: Length) -> bool:
    if a is None or b is None:
        return a is not b
    return position_changed(a, b, tolerance) or size_changed(a, b, tolerance)


def path_changed(
    a: PathGeometry | None, b: PathGeometry | None, tolerance: Length
) -> bool:
    if a is None or b is None:
        return a is not b
    return len(a.points) != len(b.points) or any(
        differs(p.x, q.x, tolerance) or differs(p.y, q.y, tolerance)
        for p, q in zip(a.points, b.points)
    )


def anchor_changed(
    a: AnchorGeometry | None, b: AnchorGeometry | None, tolerance: Length
) -> bool:
    return AnchorComparison(a, b, tolerance).changed


@dataclass(frozen=True)
class AnchorComparison:
    before: AnchorGeometry | None
    after: AnchorGeometry | None
    tolerance: Length

    @property
    def inserted(self) -> bool:
        return self.before is None and self.after is not None

    @property
    def removed(self) -> bool:
        return self.before is not None and self.after is None

    @property
    def visibility_changed(self) -> bool:
        return (
            self.before is not None
            and self.after is not None
            and self.before.visible != self.after.visible
        )

    @property
    def path_changed(self) -> bool:
        return path_changed(
            self.before.path if self.before else None,
            self.after.path if self.after else None,
            self.tolerance,
        )

    @property
    def geometry_changed(self) -> bool:
        return (
            bounds_changed(
                self.before.bounds if self.before else None,
                self.after.bounds if self.after else None,
                self.tolerance,
            )
            or self.path_changed
        )

    @property
    def changed(self) -> bool:
        return self.geometry_changed or self.visibility_changed


@dataclass(frozen=True)
class PlacementComparison(Match[ViewIdentity, LayoutNode]):
    """One matched occurrence. A move is measured from its top-left corner."""

    tolerance: Length
    _after_parent_transform: Transform | None

    @cached_property
    def kinds(self) -> frozenset[ChangeKind]:
        return frozenset(
            k
            for k, changed in (
                (ChangeKind.POSITION, self.moved),
                (ChangeKind.SIZE, self.resized),
                (ChangeKind.ROTATION, self.rotated),
                (ChangeKind.PARENT, self.reparented),
                (ChangeKind.VISIBILITY, self.visibility_changed),
                (ChangeKind.BOUNDS, self.bounds_changed()),
                (ChangeKind.VISIBLE_BOUNDS, self.visible_bounds_changed),
                (ChangeKind.FITTING_BOUNDS, self.fitting_bounds_changed),
                (ChangeKind.ROUTE, self.route_changed),
                (ChangeKind.ATTACHMENT, self.attachments_changed),
                (ChangeKind.TARGET, self.targets_changed),
                (ChangeKind.ANCHOR, self.changed_anchors),
                (ChangeKind.VARIANT, self.variant_changed),
                (ChangeKind.ALTERNATIVES, self.alternatives_changed),
                (ChangeKind.FONT_SIZE, self.font_size_changed),
                (ChangeKind.FITTED_FONT_SIZE, self.fitted_font_size_changed),
                (ChangeKind.LOCAL_POSITION, self.moved_locally),
                (ChangeKind.INHERITED_POSITION, self.inherited_movement),
            )
            if changed
        )

    def displacement(
        self, anchor: RelativePoint = RelativePoint.top_left, *, space: Space = "slide"
    ) -> Point:
        if space == "parent" and self.reparented:
            raise ValueError("Cannot compare coordinates across different parents")
        a, b = (
            self.before.position(anchor, space=space),
            self.after.position(anchor, space=space),
        )
        return Point(b.x - a.x, b.y - a.y)

    @property
    def moved(self) -> bool:
        return position_changed(self.before.bounds, self.after.bounds, self.tolerance)

    @cached_property
    def inherited_displacement(self) -> Point | None:
        """Move the original allocation through the new parent transform first."""
        if self.reparented:
            return None
        parent = self._after_parent_transform
        if parent is None:
            return Point(pt(0), pt(0))
        projected = self.before.local_transform.then(parent).bounds(
            self.before.geometry.bounds
        )
        original = self.before.bounds
        return Point(projected.x - original.x, projected.y - original.y)

    @cached_property
    def local_displacement(self) -> Point | None:
        """Residual motion in slide coordinates after accounting for the parent."""
        inherited = self.inherited_displacement
        if inherited is None:
            return None
        total = self.displacement()
        return Point(total.x - inherited.x, total.y - inherited.y)

    def _moved(self, delta: Point | None) -> bool:
        return delta is not None and (
            abs(delta.x.points) > self.tolerance.points
            or abs(delta.y.points) > self.tolerance.points
        )

    @property
    def moved_locally(self) -> bool:
        return self._moved(self.local_displacement)

    @property
    def inherited_movement(self) -> bool:
        return self._moved(self.inherited_displacement)

    @property
    def resized(self) -> bool:
        return size_changed(
            self.before.geometry.bounds, self.after.geometry.bounds, self.tolerance
        )

    @property
    def rotated(self) -> bool:
        return (
            abs(
                (self.after.transform.angle - self.before.transform.angle + 180) % 360
                - 180
            )
            > 1e-9
        )

    @property
    def route_changed(self) -> bool:
        return path_changed(self.before.path, self.after.path, self.tolerance)

    def anchor(self, name: str | None = None) -> AnchorComparison:
        return AnchorComparison(
            self.before.anchor(name), self.after.anchor(name), self.tolerance
        )

    @cached_property
    def changed_anchors(self) -> tuple[str, ...]:
        names = self.before.exports.anchors.keys() | self.after.exports.anchors.keys()
        return tuple(name for name in sorted(names) if self.anchor(name).changed)

    @property
    def start_attachment_changed(self) -> bool:
        return self._attachment_changed("start")

    @property
    def end_attachment_changed(self) -> bool:
        return self._attachment_changed("end")

    def _attachment_changed(self, name: str) -> bool:
        return (
            self.before.exports.targets is not None
            or self.after.exports.targets is not None
        ) and self.anchor(name).geometry_changed

    @property
    def attachments_changed(self) -> bool:
        return self.start_attachment_changed or self.end_attachment_changed

    @property
    def targets_changed(self) -> bool:
        return self.before.exports.targets != self.after.exports.targets

    @property
    def selection_changed(self) -> bool:
        return self.variant_changed or self.alternatives_changed

    @property
    def variant_changed(self) -> bool:
        return self.before.decisions.variant != self.after.decisions.variant

    @property
    def alternatives_changed(self) -> bool:
        return self.before.decisions.alternatives != self.after.decisions.alternatives

    @property
    def font_size_changed(self) -> bool:
        """Compare corresponding emitted text components of this owner."""
        if not self.before.fonts or not self.after.fonts:
            return False
        old = {f.identity: f.size for f in self.before.fonts}
        return any(
            f.identity in old and differs(old[f.identity], f.size, self.tolerance)
            for f in self.after.fonts
        )

    @property
    def fitted_font_size_changed(self) -> bool:
        a, b = self.before.decisions.font_size, self.after.decisions.font_size
        if a is None or b is None:
            return a is not b
        return differs(a, b, self.tolerance)

    @property
    def visibility_changed(self) -> bool:
        return self.before.hidden != self.after.hidden

    def bounds_changed(
        self, *, kind: BoundsKind = "allocation", space: Space = "slide"
    ) -> bool:
        if space == "parent" and self.reparented:
            raise ValueError("Cannot compare coordinates across different parents")
        return bounds_changed(
            self.before.bounds_in(space, kind=kind),
            self.after.bounds_in(space, kind=kind),
            self.tolerance,
        )

    @property
    def visible_bounds_changed(self) -> bool:
        return bounds_changed(
            self.before.visible_bounds, self.after.visible_bounds, self.tolerance
        )

    @property
    def fitting_bounds_changed(self) -> bool:
        return bounds_changed(
            self.before.fitting_bounds, self.after.fitting_bounds, self.tolerance
        )


@dataclass(frozen=True)
class BuildComparison(PlacementQuery[PlacementComparison]):
    """A directional comparison with one pair per shared typed identity."""

    before: SceneInspection
    after: SceneInspection
    tolerance: Length
    inserted: tuple[LayoutNode, ...]
    removed: tuple[LayoutNode, ...]
    matched: tuple[PlacementComparison, ...]

    @classmethod
    def between(
        cls,
        before: SceneInspection,
        after: SceneInspection,
        tolerance: Length = DEFAULT_TOLERANCE,
    ) -> BuildComparison:
        validate_tolerance(tolerance)
        matches = before.layout._index.match(after.layout._index)
        return cls(
            before,
            after,
            tolerance,
            matches.inserted,
            matches.removed,
            tuple(
                PlacementComparison(
                    m.identity,
                    m.before,
                    m.after,
                    m.before_parent,
                    m.after_parent,
                    tolerance,
                    after.layout.lookup(m.after_parent).transform
                    if m.after_parent is not None
                    else None,
                )
                for m in matches.matched
            ),
        )

    @staticmethod
    def _node(item: PlacementComparison) -> LayoutNode:
        return item.after

    def walk(self) -> Iterator[PlacementComparison]:
        return iter(self.matched)

    def within(self, root: LayoutRoot) -> BuildComparison:
        """Select the union of the two subtrees, including reparented items."""
        old, new = self.before.layout, self.after.layout
        if isinstance(root, LayoutNode):
            if old.get(root.identity) is not root:
                new.require_member(root)
            root = root.identity
        # Resolve against the current selection. A chain of within() calls
        # can disambiguate keys repeated in sibling component scopes.
        selector = root_selector(root)
        included: set[ViewIdentity] = set()
        for side in (
            chain((p.before for p in self.matched), self.removed),
            chain((p.after for p in self.matched), self.inserted),
        ):
            nodes = tuple(n for n in side if selector.matches(n))
            if nodes:
                node = LayoutNode._one(nodes, root)
                included.update(n.identity for n in node.walk())
        if not included:
            raise LookupError(f"No placement for {root!r}")
        return replace(
            self,
            inserted=tuple(n for n in self.inserted if n.identity in included),
            removed=tuple(n for n in self.removed if n.identity in included),
            matched=tuple(p for p in self.matched if p.identity in included),
        )

    def find_all(
        self,
        selector: LayoutSelector | None = None,
        *,
        changed: ChangeKind | None = None,
        within: LayoutRoot | None = None,
        where: Callable[[PlacementComparison], bool] | None = None,
        **filters: Unpack[_NodeFilters],
    ) -> tuple[PlacementComparison, ...]:
        """Filter matches by destination properties, kind and a pair predicate."""
        source = self if within is None else self.within(within)
        select = selector_for(selector, filters)
        return tuple(
            p
            for p in source._matching(select)
            if (changed is None or changed in p.kinds) and (where is None or where(p))
        )

    def find(
        self,
        selector: LayoutSelector | None = None,
        *,
        changed: ChangeKind | None = None,
        within: LayoutRoot | None = None,
        where: Callable[[PlacementComparison], bool] | None = None,
        **filters: Unpack[_NodeFilters],
    ) -> PlacementComparison:
        return self._one(
            self.find_all(
                selector, changed=changed, within=within, where=where, **filters
            ),
            selector or filters,
        )

    def render_svg(
        self,
        *,
        root: LayoutRoot | None = None,
        overlay: ComparisonOverlay = _DEFAULT_OVERLAY,
        embed_fonts: bool = False,
    ) -> str:
        """Overlay changed placements and routes on the destination build."""
        return self.after._render_svg(overlay.build(self, root=root), embed_fonts)

    def write_svg(
        self,
        path: str | PathLike[str],
        *,
        root: LayoutRoot | None = None,
        overlay: ComparisonOverlay = _DEFAULT_OVERLAY,
        embed_fonts: bool = False,
    ) -> Path:
        dest = Path(path)
        dest.write_text(
            self.render_svg(root=root, overlay=overlay, embed_fonts=embed_fonts),
            encoding="utf-8",
        )
        return dest

    @cached_property
    def _index(self) -> dict[ViewIdentity, PlacementComparison]:
        return {p.identity: p for p in self.matched}

    def lookup(self, identity: ViewIdentity) -> PlacementComparison:
        try:
            return self._index[identity]
        except KeyError:
            raise LookupError(f"No matched placement for {identity}") from None

    def summary(self) -> str:
        """Describe the current selection, including additions and removals."""
        return describe_comparison(self)

    @property
    def change_counts(self) -> dict[ChangeKind, int]:
        """Count matched placements for every kind, including zero counts."""
        counts = Counter(kind for pair in self.matched for kind in pair.kinds)
        return {kind: counts[kind] for kind in ChangeKind}

    @property
    def moved(self) -> tuple[PlacementComparison, ...]:
        return tuple(pair for pair in self.matched if pair.moved)

    @property
    def resized(self) -> tuple[PlacementComparison, ...]:
        return tuple(pair for pair in self.matched if pair.resized)

    @property
    def changed(self) -> tuple[PlacementComparison, ...]:
        return tuple(p for p in self.matched if p.kinds)
