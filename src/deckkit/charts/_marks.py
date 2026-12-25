from __future__ import annotations

from collections.abc import Callable, Hashable
from typing import Literal, TypeVar, Union, cast

from ..canvas import (
    CanvasContext,
    CanvasText,
    Stroke,
)
from ..drawables import Bounds
from ..geometry import Point
from ..theme import AccentColor, ChartDataLabelTextStyle, ColorStyle
from ..units import Length, pt
from .content import DomainContribution, DomainKind

Datum = TypeVar("Datum")
PositionValue = Union[float, Hashable]
StyleValue = Union[ColorStyle, Callable[[Datum], ColorStyle]]
RadiusValue = Union[Length, Callable[[Datum], Length]]
_DEFAULT_LINE_STROKE = Stroke(AccentColor, pt(1.5), line_cap="round", line_join="round")
_BAR_LABEL_GAP = pt(4)
_POINT_LABEL_GAP = pt(10)


def _label_bounds(canvas: CanvasContext, text: str) -> Bounds:
    return CanvasText(
        text, Point(pt(0), pt(0)), typography=ChartDataLabelTextStyle
    ).measured_anchor_bounds(canvas)


def _contribution(
    channel: Literal["x", "y"],
    values: tuple[PositionValue, ...],
    kind: DomainKind | None,
) -> DomainContribution:
    resolved_kind = kind or (
        "quantitative"
        if all(isinstance(item, (int, float)) for item in values)
        else "categorical"
    )
    if resolved_kind == "quantitative":
        if not all(isinstance(item, (int, float)) for item in values):
            raise TypeError(f"Quantitative chart {channel} values must be numeric")
        return DomainContribution.quantitative(
            channel, (float(cast(float, item)) for item in values)
        )
    return DomainContribution.categorical(channel, values)


def _datum_key(series: str, key: str | int) -> str:
    return f"series:{series}/datum:{key}"
