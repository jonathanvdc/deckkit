"""Paint the layout overlay as a separate group above the slide artwork."""

from __future__ import annotations

from typing import TYPE_CHECKING
from xml.etree.ElementTree import Element, SubElement

from ..geometry import Bounds, PathGeometry, Point, Transform

if TYPE_CHECKING:
    from ..inspection.overlay import OverlayGroup, OverlayMark


_ARROWS = {"movement", "anchor-movement", "attachment-movement"}


def _caption(group: Element, at: Point, text: str, color: str) -> None:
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


def _transform(t: Transform) -> str:
    return f"translate({t.x.points:g} {t.y.points:g}) rotate({t.angle:g})"


def _mark(group: Element, mark: OverlayMark) -> None:
    shape = mark.shape
    if mark.anchor is not None:
        group = SubElement(group, "g", {"data-anchor": mark.anchor})
    t = mark.transform
    if t.angle or t.x.points or t.y.points:
        group = SubElement(
            group,
            "g",
            transform=_transform(t),
        )
    attrs = {"data-layer": mark.layer, "stroke": mark.color}
    dash = {
        "anchor": "2 2",
        "fitting-bounds": "5 3",
        "visible": "4 2",
        "required": "5 3",
    }.get(mark.layer)
    if mark.layer.startswith(("before", "concealed", "removed")):
        dash = "5 3"
    if mark.layer in _ARROWS:
        attrs["marker-end"] = "url(#deckkit-displacement)"
    if mark.layer in _ARROWS or mark.layer.endswith("-path"):
        attrs["stroke-width"] = "1.5"
    if dash:
        attrs["stroke-dasharray"] = dash
    if isinstance(shape, Bounds):
        if mark.layer == "excess":
            attrs.update({"stroke": "none", "fill": mark.color, "fill-opacity": "0.2"})
        SubElement(
            group,
            "rect",
            attrs,
            x=f"{shape.x.points:g}",
            y=f"{shape.y.points:g}",
            width=f"{shape.width.points:g}",
            height=f"{shape.height.points:g}",
        )
        at = shape.center
    elif isinstance(shape, PathGeometry):
        if mark.layer == "overlap":
            attrs.update({"fill": mark.color, "fill-opacity": "0.3"})
        SubElement(
            group,
            "polyline",
            attrs,
            points=" ".join(f"{p.x.points:g},{p.y.points:g}" for p in shape.points),
        )
        at = shape.points[0]
    else:
        at = shape
    if mark.anchor is not None or mark.layer == "indicator":
        SubElement(
            group,
            "circle",
            cx=f"{at.x.points:g}",
            cy=f"{at.y.points:g}",
            r="5" if mark.layer == "indicator" else "2",
            fill=mark.color,
        )
    if mark.caption is not None:
        _caption(group, at, mark.caption, mark.color)


def render_overlay(groups: tuple[OverlayGroup, ...]) -> Element:
    layer = Element(
        "g", {"data-deckkit-overlay": "layout", "fill": "none", "stroke-width": "0.8"}
    )
    if any(m.layer in _ARROWS for item in groups for m in item.marks):
        marker = SubElement(
            layer,
            "marker",
            id="deckkit-displacement",
            markerWidth="6",
            markerHeight="6",
            refX="6",
            refY="3",
            orient="auto",
        )
        SubElement(marker, "path", d="M 0 0 L 6 3 L 0 6 z", fill="#7131ae")
    for item in groups:
        t = item.transform
        group = SubElement(
            layer,
            "g",
            {
                "data-identity": str(item.identity),
                "transform": _transform(t),
            },
        )
        if item.hidden:
            group.set("opacity", "0.5")
            group.set("stroke-dasharray", "2 3")
        if item.diagnostic:
            group.set("data-diagnostic", item.diagnostic.code)
            group.set("stroke-width", "1.6")
            SubElement(group, "title").text = item.diagnostic.message
        for mark in item.marks:
            _mark(group, mark)
    return layer
