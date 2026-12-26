"""Compare two final build placements without compiling or playing the transition."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import cached_property
from os import PathLike
from pathlib import Path
from typing import TYPE_CHECKING

from .._matching import Match
from ..geometry import Bounds, PathGeometry, Point, RelativePoint
from ..identity import ViewIdentity
from ..layout import AnchorGeometry
from ..units import Length, pt, require_length
from .overlay import ComparisonOverlay, OverlayRoot
from .snapshot import BoundsKind, LayoutNode, Space

if TYPE_CHECKING:
    from .report import SceneInspection

DEFAULT_TOLERANCE = pt(1e-6)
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
class PlacementChange(Match[ViewIdentity, LayoutNode]):
    """One matched occurrence. A move is measured from its top-left corner."""

    tolerance: Length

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
        parent = self.after.local_transform.inverse().then(self.after.transform)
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
class BuildComparison:
    """A directional comparison with one pair per shared typed identity."""

    before: SceneInspection
    after: SceneInspection
    tolerance: Length = DEFAULT_TOLERANCE
    inserted: tuple[LayoutNode, ...] = field(init=False)
    removed: tuple[LayoutNode, ...] = field(init=False)
    matched: tuple[PlacementChange, ...] = field(init=False)

    def __post_init__(self) -> None:
        validate_tolerance(self.tolerance)
        old, new = self.before.layout._index, self.after.layout._index
        matches = old.match(new)
        object.__setattr__(self, "inserted", matches.inserted)
        object.__setattr__(self, "removed", matches.removed)
        object.__setattr__(
            self,
            "matched",
            tuple(
                PlacementChange(
                    m.identity,
                    m.before,
                    m.after,
                    m.before_parent,
                    m.after_parent,
                    self.tolerance,
                )
                for m in matches.matched
            ),
        )

    def render_svg(
        self,
        *,
        root: OverlayRoot | None = None,
        overlay: ComparisonOverlay = _DEFAULT_OVERLAY,
        embed_fonts: bool = False,
    ) -> str:
        """Overlay changed placements and routes on the destination build."""
        return self.after._render_svg(overlay.build(self, root=root), embed_fonts)

    def write_svg(
        self,
        path: str | PathLike[str],
        *,
        root: OverlayRoot | None = None,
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
    def _index(self) -> dict[ViewIdentity, PlacementChange]:
        return {p.identity: p for p in self.matched}

    def lookup(self, identity: ViewIdentity) -> PlacementChange:
        try:
            return self._index[identity]
        except KeyError:
            raise LookupError(f"No matched placement for {identity}") from None

    @property
    def moved(self) -> tuple[PlacementChange, ...]:
        return tuple(pair for pair in self.matched if pair.moved)

    @property
    def resized(self) -> tuple[PlacementChange, ...]:
        return tuple(pair for pair in self.matched if pair.resized)

    @property
    def reparented(self) -> tuple[PlacementChange, ...]:
        return tuple(pair for pair in self.matched if pair.reparented)

    @property
    def rotated(self) -> tuple[PlacementChange, ...]:
        return tuple(pair for pair in self.matched if pair.rotated)

    @property
    def routes_changed(self) -> tuple[PlacementChange, ...]:
        return tuple(pair for pair in self.matched if pair.route_changed)

    @property
    def attachments_changed(self) -> tuple[PlacementChange, ...]:
        return tuple(pair for pair in self.matched if pair.attachments_changed)

    @property
    def anchors_changed(self) -> tuple[PlacementChange, ...]:
        return tuple(pair for pair in self.matched if pair.changed_anchors)

    @property
    def selection_changed(self) -> tuple[PlacementChange, ...]:
        return tuple(pair for pair in self.matched if pair.selection_changed)

    @property
    def fitted_font_size_changed(self) -> tuple[PlacementChange, ...]:
        return tuple(pair for pair in self.matched if pair.fitted_font_size_changed)

    @property
    def visibility_changed(self) -> tuple[PlacementChange, ...]:
        return tuple(pair for pair in self.matched if pair.visibility_changed)

    @property
    def bounds_changed(self) -> tuple[PlacementChange, ...]:
        return tuple(pair for pair in self.matched if pair.bounds_changed())

    @property
    def visible_bounds_changed(self) -> tuple[PlacementChange, ...]:
        return tuple(pair for pair in self.matched if pair.visible_bounds_changed)

    @property
    def fitting_bounds_changed(self) -> tuple[PlacementChange, ...]:
        return tuple(pair for pair in self.matched if pair.fitting_bounds_changed)
