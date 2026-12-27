from __future__ import annotations

from collections.abc import Callable, Hashable, Iterable, Sequence
from dataclasses import dataclass
from typing import Generic, Literal, TypeVar, Union

from .._keys import key_name
from ..canvas import CanvasContext, CanvasElement, CanvasText, Stroke
from ..drawables import Bounds
from ..geometry import Point
from ..theme import AccentColor, ChartDataLabelTextStyle, ColorStyle
from ..units import Length, pt
from .content import ChartOverflow, DomainContribution, Value
from .context import ChartContext
from .keys import (
    SeriesKeys,
    label_key,
    leader_key,
    missing_key,
    validate_observation_keys,
)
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
    owner: Bounds | CanvasElement,
    label: str,
    color: ColorStyle,
    key: str | None,
    visible: bool = True,
) -> LabelRequest:
    bounds = owner.anchor_bounds if isinstance(owner, CanvasElement) else owner
    text = CanvasText(
        label,
        Point(bounds.x + bounds.width + _POINT_LABEL_GAP, bounds.y + bounds.height / 2),
        typography=ChartDataLabelTextStyle,
        color=color,
        vertical_alignment="center",
        key=label_key(key) if key else None,
    )
    return LabelRequest(text, owner, "point", visible)


Ordinate = TypeVar("Ordinate")


@dataclass(frozen=True)
class Observation(Generic[Datum, Ordinate]):
    row: Datum
    x: PositionValue
    y: Ordinate
    color: Hashable | None
    group: Hashable | None
    visible: bool
    key: str | None

    def datum_key(self, series: str, grouped: bool) -> str | None:
        if self.key is None:
            return None
        return series_keys(series, self.group, grouped).datum(self.key)


def datum_parts(
    key: str | None, *, label: bool, leader: bool = False, missing: bool = False
) -> Iterable[str]:
    if key is None:
        return
    yield key
    if label:
        yield label_key(key)
        if leader:
            yield leader_key(label_key(key))
    if missing:
        yield missing_key(key)


def observe(
    data: Iterable[Datum],
    x: Value[Datum, PositionValue],
    y: Value[Datum, Ordinate],
    color: Value[Datum, Hashable] | None,
    visible: Callable[[Datum], bool] | None,
    group: Value[Datum, Hashable] | None = None,
    *,
    key: Callable[[Datum], str | int] | None = None,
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
                key_name(key(row), "mark") if key is not None else None,
            )
        )
    if key is not None:
        validate_observation_keys((item.group, item.key) for item in result)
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


def series_keys(series: str, category: Hashable | None, grouped: bool) -> SeriesKeys:
    return SeriesKeys(series, category) if grouped else SeriesKeys(series)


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


def check_channels(**channels: object) -> None:
    for name, channel in channels.items():
        if not isinstance(channel, Value):
            raise TypeError(
                f"The {name} channel must be a Value. Use value('Label', accessor)"
            )


def check_positions(
    x: Value[Datum, object],
    y: Value[Datum, object],
    color: Value[Datum, Hashable] | None,
    group: Value[Datum, Hashable] | None = None,
    domain: Sequence[Hashable] | None = None,
) -> None:
    check_channels(x=x, y=y)
    if group is not None:
        check_channels(group=group)
    if color is not None:
        check_channels(color=color)
    if group is None and color is None and domain is not None:
        raise ValueError("A group domain requires a group or color channel")
