from __future__ import annotations

from collections.abc import Callable, Hashable
from dataclasses import dataclass, field
from typing import Literal

from .._characters import emergency_breaks
from ..canvas import (
    CanvasContext,
    CanvasElement,
    CanvasSize,
    CanvasText,
    Ellipse,
    Line,
    Rect,
    Stroke,
)
from ..drawables import Bounds
from ..geometry import Point
from ..theme import ChartLegendTextStyle, ColorStyle
from ..units import Length, exceeds, pt
from .content import DomainContribution
from .scales import OrdinalScale

Symbol = Literal["square", "point", "line"]


@dataclass(frozen=True)
class LegendEntry:
    label: str
    color: ColorStyle
    symbol: Symbol = "square"

    def __post_init__(self) -> None:
        if self.symbol not in ("square", "point", "line"):
            raise ValueError("Unknown legend symbol")


@dataclass(frozen=True)
class Legend:
    """Place the color key beside the plot or in centered rows above or below it."""

    title: str | None = None
    position: Literal["right", "top", "bottom"] = "right"
    entries: tuple[LegendEntry, ...] | None = None

    def __post_init__(self) -> None:
        if self.position not in ("right", "top", "bottom"):
            raise ValueError("Legend position must be right, top or bottom")


DEFAULT_LEGEND = Legend()
_SWATCH = pt(10)
_LABEL_GAP = pt(8)
_ITEM_GAP = pt(20)
_ROW_GAP = pt(6)
_PLOT_GAP = pt(16)


@dataclass(frozen=True)
class _Entry:
    lines: tuple[str, ...]
    color: ColorStyle | None
    width: Length
    height: Length
    line_height: Length
    symbol: Symbol

    @property
    def sample_width(self) -> Length:
        return pt(18) if self.symbol == "line" else _SWATCH


def _wrap(text: str, fits: Callable[[str], bool]) -> tuple[str, ...]:
    """Prefer words, breaking an oversized word only between graphemes."""
    boundaries = [0]
    spaces = []
    for end, space in emergency_breaks(text):
        boundaries.append(end)
        spaces.append(space)
    result: list[str] = []
    first = 0
    last = len(boundaries) - 1

    def skip_spaces(index: int) -> int:
        while index < last and spaces[index]:
            index += 1
        return index

    while first < last:
        # Bracket this line locally. Measuring the full remaining suffix on
        # every line is quadratic for a long legend in a narrow frame.
        lo = first
        hi = min(first + 8, last)
        while fits(text[boundaries[first] : boundaries[hi]]):
            lo = hi
            if hi == last:
                return (*result, text[boundaries[first] :])
            hi = min(last, first + 2 * (hi - first))
        if spaces[first]:
            # Retain authored padding while the entire label fits. Drop it
            # before allowing that padding to force a break within a word.
            first = skip_spaces(first)
            continue
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if fits(text[boundaries[first] : boundaries[mid]]):
                lo = mid
            else:
                hi = mid
        # If nothing fits, keep an indivisible word or grapheme intact.
        # Its true extent lets the caller explain a failed constraint.
        split = next(
            (i for i in range(lo, first, -1) if spaces[i]),
            max(lo, first + 1),
        )
        trim = split
        while trim > first and spaces[trim - 1]:
            trim -= 1
        result.append(text[boundaries[first] : boundaries[trim]])
        first = skip_spaces(split)
    return tuple(result) or ("",)


def _entry(
    canvas: CanvasContext,
    text: str,
    color: ColorStyle | None,
    fits: Callable[[Length], bool],
    symbol: Symbol = "square",
) -> _Entry:
    def size(s: str) -> Bounds:
        return CanvasText(
            s, Point(pt(0), pt(0)), typography=ChartLegendTextStyle
        ).measured_anchor_bounds(canvas)

    sample = (
        pt(0)
        if color is None
        else (pt(18) if symbol == "line" else _SWATCH) + _LABEL_GAP
    )
    lines = _wrap(text, lambda line: fits(size(line).width + sample))
    metrics = [size(line) for line in lines]
    height = max(b.height for b in metrics)
    width = max(b.width for b in metrics) + sample
    return _Entry(lines, color, width, max(pt(12), height * len(lines)), height, symbol)


@dataclass
class _Row:
    entries: list[_Entry] = field(default_factory=list)
    width: Length = pt(0)
    height: Length = pt(0)

    def append(self, entry: _Entry) -> None:
        if self.entries:
            self.width += _ITEM_GAP
        self.entries.append(entry)
        self.width += entry.width
        self.height = max(self.height, entry.height)


@dataclass(frozen=True)
class LegendLayout:
    """Space left for plotting and for tick labels that extend into the insets."""

    area: Bounds
    elements: tuple[CanvasElement, ...]
    x_limits: tuple[Length, Length]
    y_limits: tuple[Length, Length]

    @property
    def axis_frame(self) -> Bounds:
        """Space available to axis decorations including any spare insets."""
        left, right = self.x_limits
        top, bottom = self.y_limits
        return Bounds(left, top, right - left, bottom - top)


def resolve_legend(
    scale: OrdinalScale[Hashable, ColorStyle] | None,
    legend: Legend | None,
    contributions: tuple[DomainContribution, ...],
) -> Legend | None:
    if legend is None:
        return None
    samples = legend.entries
    title = legend.title
    if samples is None and scale is not None:
        colors = [c for c in contributions if c.channel == "color"]
        if title is None:
            title = next((c.label for c in colors if c.label), None)
        symbols = {v: c.symbol for c in reversed(colors) for v in c.values}
        samples = tuple(
            LegendEntry(str(v), scale(v), symbols.get(v, colors[0].symbol))
            for v in scale.domain
        )
    return Legend(title, legend.position, samples) if samples else None


def layout_legend(
    canvas: CanvasContext,
    size: CanvasSize,
    area: Bounds,
    legend: Legend | None,
) -> LegendLayout:
    """Lay out the resolved key inside the chart insets."""
    x_limits, y_limits = (pt(0), size.width), (pt(0), size.height)
    if legend is None:
        return LegendLayout(area, (), x_limits, y_limits)
    samples, title = legend.entries, legend.title
    assert samples
    horizontal = legend.position != "right"

    def chart_width(entry: Length) -> Length:
        # Compare in the same coordinate space as the final fit check.
        required = entry if horizontal else max(entry / 0.75, entry + _PLOT_GAP)
        return size.width - area.width + required

    def fits(entry: Length) -> bool:
        return not exceeds(chart_width(entry), size.width)

    entries = [_entry(canvas, title, None, fits)] if title else []
    entries.extend(_entry(canvas, s.label, s.color, fits, s.symbol) for s in samples)
    widest = max(e.width for e in entries)
    size.require(
        width=chart_width(widest),
        reason="Legend entry cannot fit the chart width",
    )

    # Pack whole swatch-label pairs. Use the same measured rows for reserving
    # space and drawing so wrapped legends cannot run into the axis title.
    rows: list[_Row] = []
    for entry in entries:
        if (
            not rows
            or not horizontal
            or not fits(rows[-1].width + _ITEM_GAP + entry.width)
        ):
            rows.append(_Row())
        rows[-1].append(entry)

    y = area.y
    total = sum((row.height for row in rows), pt(0))
    gap = (
        _ROW_GAP
        if horizontal
        else min(_ROW_GAP, max(pt(0), area.height - total) / max(1, len(rows) - 1))
    )
    height = total + gap * (len(rows) - 1)
    size.require(
        height=size.height
        - area.height
        + height
        + (_PLOT_GAP if horizontal else pt(0)),
        reason="Legend is too tall for the chart frame",
    )
    if horizontal:
        remaining = max(pt(0), area.height - height - _PLOT_GAP)
        if legend.position == "top":
            plot = Bounds(area.x, area.y + height + _PLOT_GAP, area.width, remaining)
            y_limits = plot.y, size.height
        else:
            plot = Bounds(area.x, area.y, area.width, remaining)
            y_limits = pt(0), plot.y + plot.height
            y += area.height - height
    else:
        remaining = max(pt(0), area.width - widest - _PLOT_GAP)
        plot = Bounds(area.x, area.y, remaining, area.height)
        x_limits = pt(0), plot.x + plot.width

    result: list[CanvasElement] = []
    # Mark counts can change between builds. Keep legend identities tied to
    # color domain order instead of the number of preceding canvas elements.
    index = 0
    for row in rows:
        x = area.x + (
            (area.width - row.width) / 2 if horizontal else plot.width + _PLOT_GAP
        )
        center = y + row.height / 2
        for item in row.entries:
            label_x = x
            key = "legend:title"
            if item.color is not None:
                key = f"legend:entry:{index}"
                index += 1
                sample_key = f"{key}:swatch"
                if item.symbol == "line":
                    result.append(
                        Line(
                            Point(x, center),
                            Point(x + item.sample_width, center),
                            Stroke(item.color, pt(2)),
                            key=sample_key,
                        )
                    )
                else:
                    shape = Ellipse if item.symbol == "point" else Rect
                    result.append(
                        shape(
                            Bounds(x, center - _SWATCH / 2, _SWATCH, _SWATCH),
                            fill=item.color,
                            key=sample_key,
                        )
                    )
                label_x += item.sample_width + _LABEL_GAP
            for i, line in enumerate(item.lines):
                line_y = center + item.line_height * (i - (len(item.lines) - 1) / 2)
                result.append(
                    CanvasText(
                        line,
                        Point(label_x, line_y),
                        typography=ChartLegendTextStyle,
                        vertical_alignment="center",
                        key=key if not i else f"{key}:line:{i}",
                    )
                )
            x += item.width + _ITEM_GAP
        y += row.height + gap
    return LegendLayout(plot, tuple(result), x_limits, y_limits)
