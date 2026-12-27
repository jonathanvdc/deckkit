"""Backend-independent annotations for an inspected scene."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..geometry import Bounds, PathGeometry, Point, Transform
from ..identity import ViewIdentity
from ..layout import FIRST_BASELINE, LAST_BASELINE
from ..units import pt
from ._explanation import descriptions
from .changes import ChangeKind
from .checks import BoundaryDetails, OverflowDetails, PlacementConflict, SceneRule
from .diagnostics import Diagnostic
from .graph_checks import AttachmentFailure
from .queries import LayoutRoot
from .snapshot import LayoutNode
from .spatial import SpatialConflict

if TYPE_CHECKING:
    from .comparison import BuildComparison, PlacementComparison
    from .report import SceneInspection


_IDENTITY = Transform()


@dataclass(frozen=True)
class OverlayMark:
    """A rectangle, polyline, marker or caption in its group's coordinates."""

    layer: str
    shape: Bounds | PathGeometry | Point
    color: str
    caption: str | None = None
    anchor: str | None = None
    transform: Transform = _IDENTITY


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
    constraints: bool = False
    checks: tuple[SceneRule, ...] = ()

    def __post_init__(self) -> None:
        if self.max_depth is not None and (
            type(self.max_depth) is not int or self.max_depth < 0
        ):
            raise ValueError("max_depth must be a non-negative integer or None")

    def build(
        self, scene: SceneInspection, *, root: LayoutRoot | None = None
    ) -> tuple[OverlayGroup, ...]:
        start = scene.layout.root if root is None else scene.layout.subtree(root)

        groups = []
        included: dict[ViewIdentity, LayoutNode] = {}

        def visit(node: LayoutNode, depth: int) -> None:
            if node.hidden and not self.hidden:
                return
            included[node.identity] = node
            marks = tuple(self._marks(node))
            if marks:
                groups.append(
                    OverlayGroup(node.identity, node.transform, marks, node.hidden)
                )
            if self.max_depth is None or depth < self.max_depth:
                for child in node.children:
                    visit(child, depth + 1)

        visit(start, 0)
        if self.constraints:
            if scene.trace is None:
                raise ValueError("Constraint overlays require inspect(trace=True)")
            groups.extend(self._constraints(included))
        if self.diagnostics:
            for finding in (*scene.diagnostics, *scene.check(*self.checks)):
                identity = finding.location.identity
                if (
                    isinstance(finding.details, SpatialConflict)
                    and finding.details.other not in included
                ):
                    continue
                if identity is not None and identity in included:
                    warning = _warning(identity, finding)
                    if warning is not None:
                        groups.append(warning)
        return tuple(groups)

    def _constraints(
        self, included: dict[ViewIdentity, LayoutNode]
    ) -> Iterator[OverlayGroup]:
        """Label final placements with limits measured during the search."""
        labels: dict[ViewIdentity, dict[str, None]] = {}
        edges: dict[ViewIdentity, list[OverlayMark]] = {}
        color = "#9333ea"
        for node in included.values():
            for description in descriptions(node, local=True):
                c = description.failure
                target = included.get(c.owner, node) if description.trial else node
                labels.setdefault(target.identity, {})[description.caption] = None
                # A local violation, including a sizing reference, carries
                # its projection into the reserving node’s coordinates.
                box = c.required_bounds
                if description.trial is not None or box is None:
                    continue
                for edge, _, _ in description.edges:
                    if edge in ("left", "right"):
                        x = box.x if edge == "left" else box.x + box.width
                        points = (Point(x, box.y), Point(x, box.y + box.height))
                    else:
                        y = box.y if edge == "top" else box.y + box.height
                        points = (Point(box.x, y), Point(box.x + box.width, y))
                    edges.setdefault(target.identity, []).append(
                        OverlayMark(
                            "constraint-edge",
                            c.transform.path(PathGeometry(points)),
                            color,
                        )
                    )

        for identity, captions in labels.items():
            target = included[identity]
            box = target.geometry.bounds
            marks = [OverlayMark("constraint", box, color)]
            marks.extend(edges.get(identity, ()))
            for i, caption in enumerate(captions):
                y = box.y + pt(12 * i)
                if target.bounds.y >= pt(12 * len(captions)):
                    y -= pt(12 * len(captions))
                marks.append(
                    OverlayMark(
                        "constraint-label", Point(box.x, y), color, caption=caption
                    )
                )
            yield OverlayGroup(identity, target.transform, tuple(marks), target.hidden)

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
            area = exports.attachment
            if area is not None and area.visible is not None:
                yield OverlayMark(
                    "visible", area.visible, "#059669", transform=area.transform
                )
            attachment = node.anchor()
            if (
                node.key is not None
                and attachment
                and (attachment.visible or self.hidden)
            ):
                yield OverlayMark(
                    "attachment",
                    area.enclosure if area else node.geometry.bounds,
                    "#047857",
                    transform=area.transform if area else _IDENTITY,
                )
            for name, resolved in node.anchors.items():
                local = exports.anchors[name]
                if local.shape is not None and (resolved.visible or self.hidden):
                    yield OverlayMark(
                        "anchor",
                        local.shape,
                        "#047857" if resolved.visible else "#64748b",
                        caption=name,
                        anchor=name,
                        transform=local.transform,
                    )
        if self.paths and exports.path is not None:
            yield OverlayMark("path", exports.path, "#7c3aed")
        if self.keys and node.key is not None:
            yield OverlayMark("key", Point(pt(0), pt(0)), "#1e40af", caption=node.key)


def _warning(identity: ViewIdentity, finding: Diagnostic) -> OverlayGroup | None:
    red = "#dc2626"
    details = finding.details
    if isinstance(details, AttachmentFailure) and details.actual:
        marks = [OverlayMark("indicator", details.actual, red)]
        if details.assigned and details.assigned != details.actual:
            marks.append(
                OverlayMark(
                    "conflict-path",
                    PathGeometry((details.actual, details.assigned)),
                    red,
                )
            )
        return OverlayGroup(identity, _IDENTITY, tuple(marks), diagnostic=finding)
    if isinstance(details, PlacementConflict):
        return OverlayGroup(
            identity,
            _IDENTITY,
            (OverlayMark("excess", details.bounds, red),),
            diagnostic=finding,
        )
    if isinstance(details, SpatialConflict):
        gap = details.proximity
        points = gap.intersection
        if len(points) > 2:
            mark = OverlayMark("overlap", PathGeometry((*points, points[0])), red)
        elif len(points) == 2 and points[0] != points[1]:
            mark = OverlayMark("conflict-path", PathGeometry(points), red)
        elif gap.distance.points:
            mark = OverlayMark(
                "clearance-path",
                PathGeometry((gap.first, gap.second)),
                red,
                caption=f"{gap.distance.points:g} pt",
            )
        else:
            mark = OverlayMark("indicator", gap.first, red)
        return OverlayGroup(identity, _IDENTITY, (mark,), diagnostic=finding)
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
        # A reference may reserve just one axis. Preserve the two outlines,
        # but shade only the parts outside the contributing local limits.
        axes = details.violation.contributing_axes
        limits = Bounds(
            available.x if axes.width else required.x,
            available.y if axes.height else required.y,
            available.width if axes.width else required.width,
            available.height if axes.height else required.height,
        )
        overlap = limits.intersection(required)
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


@dataclass(frozen=True)
class ComparisonOverlay:
    """Show selected changes over the destination. Kinds filter matched pairs."""

    bounds: bool = True
    movement: bool = True
    paths: bool = True
    hidden: bool = False
    inherited: bool = True
    insertions: bool = True
    removals: bool = True
    visibility: bool = True
    anchors: bool = False
    attachments: bool = False
    captions: bool = False
    kinds: frozenset[ChangeKind] | None = None

    def build(
        self, diff: BuildComparison, *, root: LayoutRoot | None = None
    ) -> tuple[OverlayGroup, ...]:
        if root is not None:
            diff = diff.within(root)
        groups = []
        if self.kinds is None:
            for nodes, layer, enabled in (
                (diff.removed, "removed", self.removals),
                (diff.inserted, "inserted", self.insertions),
            ):
                if enabled:
                    for node in nodes:
                        if node.hidden and not self.hidden:
                            continue
                        marks = tuple(self._endpoint(node, layer))
                        if marks:
                            groups.append(
                                OverlayGroup(
                                    node.identity, Transform(), marks, node.hidden
                                )
                            )
        kinds = self.kinds
        pairs = (
            diff.matched
            if kinds is None
            else diff.find_all(where=lambda p: not kinds.isdisjoint(p.kinds))
        )
        for pair in pairs:
            hidden = pair.before.hidden and pair.after.hidden
            if hidden and not self.hidden:
                continue
            marks = tuple(self._changes(pair))
            if marks:
                groups.append(OverlayGroup(pair.identity, Transform(), marks, hidden))
        return tuple(groups)

    def _endpoint(
        self, node: LayoutNode, layer: str, *, bounds: bool = True, path: bool = True
    ) -> Iterator[OverlayMark]:
        color = "#db4b15" if layer in ("before", "removed", "concealed") else "#008479"
        if self.paths and path and node.path is not None:
            yield OverlayMark(layer + "-path", node.path, color)
        elif self.bounds and bounds:
            yield OverlayMark(layer, node.bounds, color)

    def _arrow(
        self, start: Point, end: Point, layer: str, anchor: str | None = None
    ) -> OverlayMark:
        caption = None
        if self.captions:
            dx, dy = end.x - start.x, end.y - start.y
            caption = f"({dx.points:+g}, {dy.points:+g}) pt"
            if anchor is not None:
                caption = f"{anchor} {caption}"
        return OverlayMark(
            layer, PathGeometry((start, end)), "#7131ae", caption=caption, anchor=anchor
        )

    def _anchors(self, pair: PlacementComparison) -> Iterator[OverlayMark]:
        for name in pair.changed_anchors:
            attachment = (
                name in ("start", "end")
                and (pair.before.exports.targets or pair.after.exports.targets)
                is not None
            )
            if not (self.attachments if attachment else self.anchors):
                continue
            change = pair.anchor(name)
            if attachment and not change.geometry_changed:
                continue
            a, b = change.before, change.after
            if not self.hidden:
                a = a if a and a.visible else None
                b = b if b and b.visible else None
            if (
                a
                and b
                and change.geometry_changed
                and a.bounds.center != b.bounds.center
            ):
                yield self._arrow(
                    a.bounds.center,
                    b.bounds.center,
                    "attachment-movement" if attachment else "anchor-movement",
                    name,
                )
                if not change.path_changed:
                    continue
            for endpoint, layer, color in (
                (a, "before-anchor", "#db4b15"),
                (b, "after-anchor", "#008479"),
            ):
                if endpoint is not None:
                    yield OverlayMark(
                        layer,
                        endpoint.path or endpoint.bounds,
                        color,
                        caption=name if self.captions else None,
                        anchor=name,
                    )

    def _changes(self, pair: PlacementComparison) -> Iterator[OverlayMark]:
        a, b = pair.before, pair.after
        if self.anchors or self.attachments:
            yield from self._anchors(pair)
        if pair.visibility_changed and self.visibility:
            yield from (
                self._endpoint(b, "revealed")
                if a.hidden
                else self._endpoint(a, "concealed")
            )
            return
        bounds = self.bounds and pair.bounds_changed()
        path = self.paths and pair.route_changed
        if bounds or path:
            yield from self._endpoint(a, "before", bounds=bounds, path=path)
            yield from self._endpoint(b, "after", bounds=bounds, path=path)
        if (
            self.movement
            and pair.moved
            and (self.inherited or pair.moved_locally or pair.reparented)
        ):
            yield self._arrow(a.position(), b.position(), "movement")
