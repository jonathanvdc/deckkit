from __future__ import annotations

from collections.abc import Callable, Hashable, Iterable, Sequence
from dataclasses import dataclass
from typing import Generic, Literal, TypeVar, Union

from ..canvas import CanvasContext, CanvasText, Stroke
from ..drawables import Bounds
from ..geometry import Point
from ..theme import AccentColor, ChartDataLabelTextStyle, ColorStyle
from ..units import Length, pt
from .content import ChartOverflow, DomainContribution, Value
from .context import ChartContext
from .labels import LabelRequest

Datum = TypeVar("Datum")
PositionValue = Union[float, Hashable]
StyleValue = Union[ColorStyle, Callable[[Datum], ColorStyle]]
RadiusValue = Union[Length, Callable[[Datum], Length]]
StrokeValue = Union[Stroke, Callable[[Datum], Stroke]]
_DEFAULT_LINE_STROKE = Stroke(AccentColor, pt(1.5), line_cap="round", line_join="round")
_BAR_LABEL_GAP = pt(4)
_POINT_LABEL_GAP = pt(10)


def _label_bounds(canvas: CanvasContext, text: str) -> Bounds:
    return CanvasText(
        text, Point(pt(0), pt(0)), typography=ChartDataLabelTextStyle
    ).measured_anchor_bounds(canvas)


def _point_label_overflow(
    context: ChartContext, labels: Iterable[tuple[Length, str | None]]
) -> ChartOverflow:
    left = right = vertical = pt(0)
    for radius, label in labels:
        left = max(left, radius)
        right = max(right, radius)
        vertical = max(vertical, radius)
        if label is not None:
            bounds = _label_bounds(context.canvas, label)
            if (
                bounds.width > context.plot_bounds.width
                or bounds.height > context.plot_bounds.height
            ):
                continue
            right = max(right, radius + _POINT_LABEL_GAP + bounds.width)
            vertical = max(vertical, bounds.height / 2)
    return ChartOverflow(vertical, right, vertical, left)


def _point_label(
    bounds: Bounds,
    label: str,
    color: ColorStyle,
    key: str | None,
    visible: bool = True,
) -> LabelRequest:
    text = CanvasText(
        label,
        Point(bounds.x + bounds.width + _POINT_LABEL_GAP, bounds.y + bounds.height / 2),
        typography=ChartDataLabelTextStyle,
        color=color,
        vertical_alignment="center",
        key=f"label:{key}" if key else None,
    )
    return LabelRequest(text, bounds, "point", visible)


Ordinate = TypeVar("Ordinate")


@dataclass(frozen=True)
class Observation(Generic[Datum, Ordinate]):
    row: Datum
    x: PositionValue
    y: Ordinate
    color: Hashable | None
    group: Hashable | None
    visible: bool


def observe(
    data: Iterable[Datum],
    x: Value[Datum, PositionValue],
    y: Value[Datum, Ordinate],
    color: Value[Datum, Hashable] | None,
    visible: Callable[[Datum], bool] | None,
    group: Value[Datum, Hashable] | None = None,
) -> tuple[Observation[Datum, Ordinate], ...]:
    """Evaluate each channel once per observation, including hidden rows."""
    result = []
    for row in data:
        category = color(row) if color is not None else None
        result.append(
            Observation(
                row,
                x(row),
                y(row),
                category,
                category if group is None or group is color else group(row),
                visible is None or visible(row),
            )
        )
    return tuple(result)


def with_color(
    position: tuple[DomainContribution, ...],
    data: Iterable[Observation[Datum, Ordinate]],
    color: Value[Datum, Hashable] | None,
    symbol: Literal["square", "line", "point"] = "square",
) -> tuple[DomainContribution, ...]:
    if color is None:
        return position
    return (
        *position,
        DomainContribution.categorical(
            "color", (item.color for item in data), label=color.label, symbol=symbol
        ),
    )


def _with_color(
    position: tuple[DomainContribution, ...],
    data: Iterable[Datum],
    color: Value[Datum, Hashable] | None,
    symbol: Literal["square", "line", "point"] = "square",
) -> tuple[DomainContribution, ...]:
    if color is None:
        return position
    return (
        *position,
        DomainContribution.categorical(
            "color", (color(datum) for datum in data), label=color.label, symbol=symbol
        ),
    )


def _series_key(series: str, category: Hashable | None, grouped: bool) -> str:
    prefix = f"series:{series}"
    return f"{prefix}/group:{category!r}" if grouped else prefix


@dataclass(frozen=True)
class SeriesGroups(Generic[Datum]):
    """Resolve a mark's own groups once, before applying visibility filters."""

    domain: tuple[Hashable, ...]
    categories: tuple[Hashable | None, ...]
    groups: tuple[tuple[Hashable | None, tuple[Datum, ...]], ...]
    grouped: bool

    @classmethod
    def resolve(
        cls,
        rows: tuple[Datum, ...],
        channel: Value[Datum, Hashable] | None,
        domain: Sequence[Hashable] | None,
    ) -> SeriesGroups[Datum]:
        if channel is None:
            if domain is not None:
                raise ValueError("A group domain requires a group or color channel")
            return cls((), (None,) * len(rows), ((None, rows),) if rows else (), False)
        if not isinstance(channel, Value):
            raise TypeError("The group channel must be a Value")
        categories = tuple(channel(row) for row in rows)
        buckets: dict[Hashable, list[Datum]] = {}
        for category, row in zip(categories, rows):
            buckets.setdefault(category, []).append(row)
        order = tuple(buckets) if domain is None else tuple(domain)
        if len(set(order)) != len(order) or not set(buckets).issubset(order):
            raise ValueError("Group domain must contain every group exactly once")
        return cls(
            order,
            categories,
            tuple((k, tuple(buckets[k])) for k in order if k in buckets),
            True,
        )


def group_domain(
    data: Iterable[Observation[Datum, Ordinate]],
    declared: tuple[Hashable, ...] | None,
) -> tuple[Hashable, ...]:
    observed = dict.fromkeys(item.group for item in data)
    if declared is None:
        return tuple(observed)
    if len(set(declared)) != len(declared) or not observed.keys() <= set(declared):
        raise ValueError("Group domain must contain every group exactly once")
    return declared


def check_groups(
    group: Value[Datum, Hashable] | None,
    color: Value[Datum, Hashable] | None,
    domain: Sequence[Hashable] | None,
) -> None:
    if group is not None and not isinstance(group, Value):
        raise TypeError("The group channel must be a Value")
    if color is not None and not isinstance(color, Value):
        raise TypeError("The color channel must be a Value")
    if group is None and color is None and domain is not None:
        raise ValueError("A group domain requires a group or color channel")
