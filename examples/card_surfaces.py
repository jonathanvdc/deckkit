"""A reusable surface view that paints bands inside a rounded outline."""

from __future__ import annotations

from dataclasses import dataclass

from deckkit.canvas import (
    ArcTo,
    CanvasContext,
    CanvasPathCommand,
    CanvasScene,
    CanvasSize,
    ClosePath,
    LineTo,
    MoveTo,
    Path,
    Stroke,
)
from deckkit.drawables import Bounds
from deckkit.effects import ShadowStyle
from deckkit.geometry import Point
from deckkit.themes import ColorStyle
from deckkit.units import Length, pt
from deckkit.views import Canvas, CompositeView, Context, Edge, Rectangle, View


@dataclass(frozen=True)
class EdgeBand:
    edge: Edge
    color: ColorStyle
    width: Length

    def view(self, corner_radius: Length) -> View:
        def render(_: CanvasContext, size: CanvasSize) -> CanvasScene:
            zero = pt(0)
            w, h = size.width, size.height
            if min(w, h) == zero or self.width <= zero:
                return CanvasScene()
            dx, dy = min(self.width, w), min(self.width, h)
            strip = {
                Edge.leading: Bounds(zero, zero, dx, h),
                Edge.trailing: Bounds(w - dx, zero, dx, h),
                Edge.top: Bounds(zero, zero, w, dy),
                Edge.bottom: Bounds(zero, h - dy, w, dy),
            }[self.edge]
            radius = min(corner_radius, w / 2, h / 2)
            # Clip a filled path to the strip while retaining the outer curves.
            commands: tuple[CanvasPathCommand, ...]
            if radius == zero:
                commands = (
                    MoveTo(Point(zero, zero)),
                    LineTo(Point(w, zero)),
                    LineTo(Point(w, h)),
                    LineTo(Point(zero, h)),
                    ClosePath(),
                )
            else:
                r = radius
                commands = (
                    MoveTo(Point(r, zero)),
                    LineTo(Point(w - r, zero)),
                    ArcTo(Point(w - r, r), r, r, 270, 90),
                    LineTo(Point(w, h - r)),
                    ArcTo(Point(w - r, h - r), r, r, 0, 90),
                    LineTo(Point(r, h)),
                    ArcTo(Point(r, h - r), r, r, 90, 90),
                    LineTo(Point(zero, r)),
                    ArcTo(Point(r, r), r, r, 180, 90),
                    ClosePath(),
                )
            return CanvasScene(Path(commands, fill=self.color, stroke=None), clip=strip)

        return Canvas(render)


@dataclass(frozen=True)
class BandedSurface(CompositeView):
    """Draw the bands in order between the surface and its outline."""

    fill: ColorStyle
    corner_radius: Length
    bands: tuple[EdgeBand, ...]
    stroke: Stroke | None = None
    shadow_style: ShadowStyle | None = None

    def body(self, context: Context) -> View:
        surface: View = Rectangle(fill=self.fill, corner_radius=self.corner_radius)
        if self.shadow_style is not None:
            surface = surface.shadow(self.shadow_style)
        for band in self.bands:
            surface = surface.overlay(band.view(self.corner_radius))
        if self.stroke is not None:
            surface = surface.overlay(
                Rectangle(
                    fill_opacity=0.0,
                    corner_radius=self.corner_radius,
                    stroke=self.stroke,
                )
            )
        return surface
