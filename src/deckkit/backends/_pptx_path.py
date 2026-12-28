"""Write DrawingML paths in shape-local EMUs."""

from __future__ import annotations

from typing import Any

from fontTools.pens.basePen import BasePen

from ..drawables.math import DrawableMath
from ..math._font import math_font
from ._pptx_drawing import emu, xml_element


def path_command(path: Any, tag: str, *points: tuple[int, int]) -> None:
    command = xml_element("a:" + tag)
    for x, y in points:
        command.append(xml_element("a:pt", x=x, y=y))
    path.append(command)


class _GlyphPen(BasePen):  # type: ignore[misc]
    """Let fontTools resolve implicit quadratic points before rounding to EMU."""

    def __init__(self, path: Any, x: float, y: float, scale: float):
        super().__init__(None)
        self.path = path
        self.x = x
        self.y = y
        self.scale = scale

    def _point(self, p: tuple[float, float]) -> tuple[int, int]:
        return round((self.x + self.scale * p[0]) * 12700), round(
            (self.y - self.scale * p[1]) * 12700
        )

    def _moveTo(self, p: tuple[float, float]) -> None:
        path_command(self.path, "moveTo", self._point(p))

    def _lineTo(self, p: tuple[float, float]) -> None:
        path_command(self.path, "lnTo", self._point(p))

    def _qCurveToOne(self, p: tuple[float, float], q: tuple[float, float]) -> None:
        path_command(self.path, "quadBezTo", self._point(p), self._point(q))

    def _curveToOne(
        self, p: tuple[float, float], q: tuple[float, float], r: tuple[float, float]
    ) -> None:
        path_command(
            self.path, "cubicBezTo", self._point(p), self._point(q), self._point(r)
        )

    def _closePath(self) -> None:
        path_command(self.path, "close")


def outline_path(node: DrawableMath) -> Any:
    """Geometry for readers that cannot interpret native math."""
    geom = xml_element("a:custGeom")
    for tag in ("avLst", "gdLst", "ahLst", "cxnLst"):
        geom.append(xml_element("a:" + tag))
    geom.append(xml_element("a:rect", l="l", t="t", r="r", b="b"))
    paths = xml_element("a:pathLst")
    geom.append(paths)
    units = {
        "w": max(1, emu(node.bounds.width)),
        "h": max(1, emu(node.bounds.height)),
        "stroke": 0,
    }
    face = math_font(node.geometry.font)
    for _, placed in node.geometry.root.walk():
        for glyph in placed.box.glyphs:
            path = xml_element("a:path", **units)
            pen = _GlyphPen(path, placed.x + glyph.x, placed.y + glyph.y, glyph.scale)
            face.draw_glyph_with_pen(glyph.index, pen)
            if len(path):
                paths.append(path)
        for rule in placed.box.rules:
            path = xml_element("a:path", **units)
            x, y = placed.x + rule.x, placed.y + rule.y
            l, t, r, b = (
                round(v * 12700) for v in (x, y, x + rule.width, y + rule.height)
            )
            path_command(path, "moveTo", (l, t))
            for p in ((r, t), (r, b), (l, b)):
                path_command(path, "lnTo", p)
            path_command(path, "close")
            paths.append(path)
    return geom
