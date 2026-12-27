"""Resolve a layout shape using the same paint and geometry as Canvas."""

from __future__ import annotations

from dataclasses import replace

from ..canvas import Stroke
from ..canvas.elements import Ellipse as CanvasEllipse
from ..canvas.elements import Line as CanvasLine
from ..canvas.path import Path as CanvasPath
from ..context import Context, Environment
from ..expanded_views import ExpandedDrawing, ExpandedMetadata
from ..layout.policies.primitives import DrawingLayout
from ..theme import Color, ColorStyle
from ..units import pt


def resolve_stroke(paint: Stroke, environment: Environment) -> Stroke:
    style = paint.style
    return (
        paint if isinstance(style, Color) else replace(paint, style=environment[style])
    )


def expand_drawing(
    element: CanvasEllipse | CanvasLine | CanvasPath,
    context: Context,
    metadata: ExpandedMetadata,
) -> ExpandedDrawing:
    environment = context.environment

    def color(style: ColorStyle) -> Color:
        return style if isinstance(style, Color) else environment[style]

    if isinstance(element, CanvasLine):
        element = replace(element, stroke=resolve_stroke(element.stroke, environment))
    else:
        element = replace(
            element,
            fill=color(element.fill) if element.fill is not None else None,
            stroke=resolve_stroke(element.stroke, environment)
            if element.stroke is not None
            else None,
        )

    if isinstance(element, CanvasEllipse):
        return ExpandedDrawing(metadata, DrawingLayout(environment), element, None)

    bounds = element.anchor_bounds
    thickness = element.stroke.width if element.stroke is not None else pt(0)
    size = (max(bounds.width, thickness), max(bounds.height, thickness))
    return ExpandedDrawing(metadata, DrawingLayout(environment, size), element, bounds)
