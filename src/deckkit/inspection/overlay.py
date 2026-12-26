"""SVG annotations for a single inspected scene."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Union
from xml.etree.ElementTree import Element, SubElement

from ..geometry import Bounds, PathGeometry, Point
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
class LayoutDebug:
    """Select overlay layers and limit traversal relative to the requested root."""

    bounds: bool = True
    fitting_bounds: bool = False
    baselines: bool = False
    anchors: bool = False
    paths: bool = False
    keys: bool = False
    overflow: bool = True
    hidden: bool = False
    max_depth: int | None = None

    def __post_init__(self) -> None:
        if self.max_depth is not None and (
            type(self.max_depth) is not int or self.max_depth < 0
        ):
            raise ValueError("max_depth must be a non-negative integer or None")


def _box(
    group: Element, bounds: Bounds, layer: str, color: str, *, dash: str = ""
) -> Element:
    rect = SubElement(
        group,
        "rect",
        {
            "data-layer": layer,
            "x": f"{bounds.x.points:g}",
            "y": f"{bounds.y.points:g}",
            "width": f"{bounds.width.points:g}",
            "height": f"{bounds.height.points:g}",
            "stroke": color,
        },
    )
    if dash:
        rect.set("stroke-dasharray", dash)
    return rect


def _line(group: Element, points: tuple[Point, ...], layer: str, color: str) -> None:
    SubElement(
        group,
        "polyline",
        {
            "points": " ".join(f"{p.x.points:g},{p.y.points:g}" for p in points),
            "data-layer": layer,
            "stroke": color,
        },
    )


def _label(group: Element, at: Point, text: str, color: str) -> None:
    SubElement(
        group,
        "text",
        {
            "x": f"{at.x.points + 2:g}",
            "y": f"{at.y.points + 10:g}",
            "fill": color,
            "font-size": "10",
            "font-family": "monospace",
            "stroke": "white",
            "stroke-width": "2.5",
            "paint-order": "stroke",
        },
    ).text = text


def _placement(group: Element, node: LayoutNode, debug: LayoutDebug) -> None:
    t = node.transform
    group.set(
        "transform", f"translate({t.x.points:g} {t.y.points:g}) rotate({t.angle:g})"
    )
    if node.hidden:
        group.set("opacity", "0.5")
        group.set("stroke-dasharray", "2 3")
    if debug.bounds:
        _box(
            group,
            node.geometry.bounds,
            "bounds",
            "#2563eb" if node.visible else "#64748b",
        )
    if debug.fitting_bounds:
        _box(
            group, node.geometry.fitting_bounds, "fitting-bounds", "#d97706", dash="5 3"
        )
    exports = node.exports
    if debug.baselines:
        for y in dict.fromkeys(
            y
            for guide, y in exports.vertical_guides.items()
            if guide in (FIRST_BASELINE, LAST_BASELINE)
        ):
            _line(
                group,
                (Point(pt(0), y), Point(node.geometry.bounds.width, y)),
                "baseline",
                "#b5179e",
            )
    if debug.anchors:
        if exports.node is not None and exports.node.visible is not None:
            _box(group, exports.node.visible, "visible", "#059669", dash="4 2")
        if (
            node.key is not None
            and (attachment := node.anchor())
            and (attachment.visible or debug.hidden)
        ):
            enclosure = exports.node.enclosure if exports.node else node.geometry.bounds
            _box(group, enclosure, "attachment", "#047857")
        for name, resolved in node.anchors.items():
            anchor = exports.anchors[name]
            hidden = not resolved.visible
            if hidden and not debug.hidden:
                continue
            color = "#64748b" if hidden else "#047857"
            a = SubElement(group, "g", {"data-anchor": name})
            if isinstance(anchor, PathGeometry):
                _line(a, anchor.points, "anchor", color)
                at = anchor.points[0]
            else:
                _box(a, anchor, "anchor", color, dash="2 2")
                at = anchor.center
            SubElement(
                a,
                "circle",
                cx=f"{at.x.points:g}",
                cy=f"{at.y.points:g}",
                r="2",
                fill=color,
            )
            _label(a, at, name, color)
    if debug.paths and exports.path is not None:
        _line(group, exports.path.points, "path", "#7c3aed")
    if debug.keys and node.key is not None:
        _label(group, Point(pt(0), pt(0)), node.key, "#1e40af")


def _warning(group: Element, finding: Diagnostic) -> None:
    red = "#dc2626"
    g = SubElement(group, "g", {"data-diagnostic": finding.code, "stroke-width": "1.6"})
    SubElement(g, "title").text = finding.message
    details = finding.details
    if isinstance(details, OverflowDetails):
        available, required = details.violation.available, details.violation.required
        t = details.transform
        g.set(
            "transform", f"translate({t.x.points:g} {t.y.points:g}) rotate({t.angle:g})"
        )
    elif isinstance(details, BoundaryDetails):
        available, required = details.canvas, details.bounds
    else:
        return
    _box(g, available, "available", red)
    _box(g, required, "required", red, dash="5 3")
    if isinstance(details, BoundaryDetails):
        # Leave an indicator inside the viewport even for fully off-slide artwork.
        x = min(max(required.center.x, available.x), available.x + available.width)
        y = min(max(required.center.y, available.y), available.y + available.height)
        SubElement(g, "circle", cx=f"{x.points:g}", cy=f"{y.points:g}", r="5", fill=red)
    else:
        # Even-odd fill shades only the portion outside the constraint.
        def contour(b: Bounds) -> str:
            return f"M{b.x.points:g} {b.y.points:g}h{b.width.points:g}v{b.height.points:g}h{-b.width.points:g}Z"

        path = contour(required)
        overlap = available.intersection(required)
        if overlap:
            path += contour(overlap)
        SubElement(
            g,
            "path",
            {"d": path, "fill": red, "fill-opacity": "0.2", "fill-rule": "evenodd"},
        )


def overlay(
    scene: SceneInspection, root: OverlayRoot | None, debug: LayoutDebug
) -> Element:
    if root is None:
        start = scene.layout.root
    elif isinstance(root, LayoutNode):
        scene.layout.require_member(root)
        start = root
    elif isinstance(root, ViewIdentity):
        start = scene.layout.lookup(root)
    else:
        start = scene.layout.find(key=root)

    layer = Element(
        "g", {"data-deckkit-overlay": "layout", "fill": "none", "stroke-width": "0.8"}
    )
    included: set[ViewIdentity] = set()

    def visit(node: LayoutNode, depth: int) -> None:
        if node.hidden and not debug.hidden:
            return
        included.add(node.identity)
        group = Element("g", {"data-identity": str(node.identity)})
        _placement(group, node, debug)
        if len(group):
            layer.append(group)
        if debug.max_depth is None or depth < debug.max_depth:
            for child in node.children:
                visit(child, depth + 1)

    visit(start, 0)
    if debug.overflow:
        for finding in scene.diagnostics:
            if finding.location.identity in included:
                _warning(layer, finding)
    return layer
