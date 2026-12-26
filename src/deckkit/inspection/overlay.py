"""Backend-independent annotations for an inspected scene."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING, Union

from ..geometry import Bounds, PathGeometry, Point, Transform
from ..identity import ViewIdentity
from ..layout import FIRST_BASELINE, LAST_BASELINE
from ..units import pt
from .checks import BoundaryDetails, OverflowDetails
from .diagnostics import Diagnostic
from .snapshot import LayoutNode

if TYPE_CHECKING:
    from .report import SceneInspection

OverlayRoot = Union[LayoutNode, ViewIdentity, str, int]


@dataclass(frozen=True)
class OverlayMark:
    """A rectangle, polyline, marker or caption in its group's coordinates."""

    layer: str
    shape: Bounds | PathGeometry | Point
    color: str
    caption: str | None = None
    anchor: str | None = None


@dataclass(frozen=True)
class OverlayGroup:
    identity: ViewIdentity
    transform: Transform
    marks: tuple[OverlayMark, ...]
    hidden: bool = False
    diagnostic: Diagnostic | None = None


@dataclass(frozen=True)
class LayoutOverlay:
    """Choose layers and limit traversal relative to a subtree root."""

    bounds: bool = True
    fitting_bounds: bool = False
    baselines: bool = False
    anchors: bool = False
    paths: bool = False
    keys: bool = False
    diagnostics: bool = True
    hidden: bool = False
    max_depth: int | None = None

    def __post_init__(self) -> None:
        if self.max_depth is not None and (
            type(self.max_depth) is not int or self.max_depth < 0
        ):
            raise ValueError("max_depth must be a non-negative integer or None")

    def build(
        self, scene: SceneInspection, *, root: OverlayRoot | None = None
    ) -> tuple[OverlayGroup, ...]:
        if root is None:
            start = scene.layout.root
        elif isinstance(root, LayoutNode):
            scene.layout.require_member(root)
            start = root
        elif isinstance(root, ViewIdentity):
            start = scene.layout.lookup(root)
        else:
            start = scene.layout.find(key=root)

        groups = []
        included: set[ViewIdentity] = set()

        def visit(node: LayoutNode, depth: int) -> None:
            if node.hidden and not self.hidden:
                return
            included.add(node.identity)
            marks = tuple(self._marks(node))
            if marks:
                groups.append(
                    OverlayGroup(node.identity, node.transform, marks, node.hidden)
                )
            if self.max_depth is None or depth < self.max_depth:
                for child in node.children:
                    visit(child, depth + 1)

        visit(start, 0)
        if self.diagnostics:
            for finding in scene.diagnostics:
                identity = finding.location.identity
                if identity is not None and identity in included:
                    warning = _warning(identity, finding)
                    if warning is not None:
                        groups.append(warning)
        return tuple(groups)

    def _marks(self, node: LayoutNode) -> Iterator[OverlayMark]:
        if self.bounds:
            yield OverlayMark(
                "bounds", node.geometry.bounds, "#2563eb" if node.visible else "#64748b"
            )
        if self.fitting_bounds:
            yield OverlayMark("fitting-bounds", node.geometry.fitting_bounds, "#d97706")
        exports = node.exports
        if self.baselines:
            for y in dict.fromkeys(
                y
                for guide, y in exports.vertical_guides.items()
                if guide in (FIRST_BASELINE, LAST_BASELINE)
            ):
                yield OverlayMark(
                    "baseline",
                    PathGeometry(
                        (Point(pt(0), y), Point(node.geometry.bounds.width, y))
                    ),
                    "#b5179e",
                )
        if self.anchors and node.anchors_available:
            if exports.node is not None and exports.node.visible is not None:
                yield OverlayMark("visible", exports.node.visible, "#059669")
            attachment = node.anchor()
            if (
                node.key is not None
                and attachment
                and (attachment.visible or self.hidden)
            ):
                box = exports.node.enclosure if exports.node else node.geometry.bounds
                yield OverlayMark("attachment", box, "#047857")
            for name, resolved in node.anchors.items():
                if resolved.visible or self.hidden:
                    yield OverlayMark(
                        "anchor",
                        exports.anchors[name],
                        "#047857" if resolved.visible else "#64748b",
                        anchor=name,
                    )
        if self.paths and exports.path is not None:
            yield OverlayMark("path", exports.path, "#7c3aed")
        if self.keys and node.key is not None:
            yield OverlayMark("key", Point(pt(0), pt(0)), "#1e40af", caption=node.key)


def _warning(identity: ViewIdentity, finding: Diagnostic) -> OverlayGroup | None:
    red = "#dc2626"
    details = finding.details
    if isinstance(details, OverflowDetails):
        available, required = details.violation.available, details.violation.required
        transform = details.transform
    elif isinstance(details, BoundaryDetails):
        available, required = details.canvas, details.bounds
        transform = Transform()
    else:
        return None
    marks = [
        OverlayMark("available", available, red),
        OverlayMark("required", required, red),
    ]
    if isinstance(details, BoundaryDetails):
        x = min(max(required.center.x, available.x), available.x + available.width)
        y = min(max(required.center.y, available.y), available.y + available.height)
        marks.append(OverlayMark("indicator", Point(x, y), red))
    else:
        # Represent the area outside the constraint as disjoint rectangles.
        overlap = available.intersection(required)
        if overlap is None:
            marks.append(OverlayMark("excess", required, red))
        else:
            x, y = required.x, required.y
            right, bottom = x + required.width, y + required.height
            a, b = overlap.x, overlap.y
            c, d = a + overlap.width, b + overlap.height
            for box in (
                Bounds(x, y, required.width, b - y),
                Bounds(x, d, required.width, bottom - d),
                Bounds(x, b, a - x, overlap.height),
                Bounds(c, b, right - c, overlap.height),
            ):
                if box.width.points > 0 and box.height.points > 0:
                    marks.append(OverlayMark("excess", box, red))
    return OverlayGroup(identity, transform, tuple(marks), diagnostic=finding)
