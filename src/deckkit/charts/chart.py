from __future__ import annotations

from collections.abc import Hashable
from dataclasses import dataclass, field, replace
from typing import Literal, Union, cast

from ..canvas import CanvasContext, CanvasElement, CanvasScene, CanvasSize, Line, Path
from ..canvas._geometry import translate_bounds
from ..canvas.clipping import clip_drawable
from ..context import Context
from ..drawables import Bounds, Drawable, DrawableMetadata
from ..geometry import Point
from ..theme import AccentColor, Color, ColorStyle, MutedColor, PrimaryColor
from ..units import Length, pt, require_length
from ..views.canvas import Canvas
from ..views.composite_view import CompositeView
from ..views.view import View
from .axes import DEFAULT_AXIS, Axis, lower_axes, required_axis_space
from .content import ChartContent, DomainContribution, chart_content
from .context import ChartContext, ResolvedPositionScale
from .labels import place_labels
from .legends import DEFAULT_LEGEND, Legend, layout_legend
from .scales import (
    BandScaleSpec,
    LinearScaleSpec,
    LogScaleSpec,
    OrdinalScale,
    OrdinalScaleSpec,
)

PositionScaleSpec = Union[LinearScaleSpec, LogScaleSpec, BandScaleSpec[Hashable]]
ColorScaleSpec = OrdinalScaleSpec[Hashable, ColorStyle]


@dataclass(frozen=True)
class ChartInsets:
    top: Length = pt(12)
    right: Length = pt(12)
    bottom: Length = pt(12)
    left: Length = pt(12)

    def __post_init__(self) -> None:
        for value in (self.top, self.right, self.bottom, self.left):
            require_length(value)
            if value < pt(0):
                raise ValueError("Chart insets must be non-negative")


@dataclass(frozen=True, init=False)
class Chart(CompositeView):
    """Draw marks on shared scales and optionally avoid data label collisions.

    With label_policy="automatic", the chart moves point and bar labels and
    omits those that cannot fit. The default "all" keeps their fixed anchors.
    """

    content: ChartContent
    x_scale: PositionScaleSpec | None
    y_scale: PositionScaleSpec | None
    color_scale: ColorScaleSpec | None
    plot_insets: ChartInsets
    x_axis: Axis | None
    y_axis: Axis | None
    legend: Legend | None
    label_policy: Literal["all", "automatic"]

    def __init__(
        self,
        *content: ChartContent,
        x_scale: PositionScaleSpec | None = None,
        y_scale: PositionScaleSpec | None = None,
        color_scale: ColorScaleSpec | None = None,
        plot_insets: ChartInsets | None = None,
        x_axis: Axis | None = DEFAULT_AXIS,
        y_axis: Axis | None = DEFAULT_AXIS,
        legend: Legend | None = DEFAULT_LEGEND,
        label_policy: Literal["all", "automatic"] = "all",
    ) -> None:
        if not content:
            raise ValueError("Chart requires at least one ChartContent value")
        if label_policy not in ("all", "automatic"):
            raise ValueError("Chart label policy must be all or automatic")
        resolved_insets = ChartInsets() if plot_insets is None else plot_insets
        if not isinstance(resolved_insets, ChartInsets):
            raise TypeError("Chart.plot_insets must be ChartInsets")
        marks = chart_content(content)
        object.__setattr__(self, "content", marks)
        object.__setattr__(self, "x_scale", x_scale)
        object.__setattr__(self, "y_scale", y_scale)
        object.__setattr__(self, "color_scale", color_scale)
        object.__setattr__(self, "plot_insets", resolved_insets)
        object.__setattr__(self, "x_axis", x_axis)
        object.__setattr__(self, "y_axis", y_axis)
        object.__setattr__(self, "legend", legend)
        object.__setattr__(self, "label_policy", label_policy)

    def body(self, context: Context) -> View:
        return Canvas(self._render)

    def _render(self, canvas: CanvasContext, size: CanvasSize) -> CanvasScene:
        content = self.content.prepare()
        contributions = tuple(content.domain_contributions())
        resolved_color = _resolve_color_scale(contributions, self.color_scale)
        provisional_plot, legend_elements = layout_legend(
            canvas,
            _plot_bounds(size, self.plot_insets),
            resolved_color,
            self.legend,
            contributions,
        )
        provisional_x = _resolve_scale(
            "x", contributions, self.x_scale, provisional_plot
        )
        provisional_y = _resolve_scale(
            "y", contributions, self.y_scale, provisional_plot
        )
        bottom, left = required_axis_space(
            canvas, provisional_x, provisional_y, self.x_axis, self.y_axis
        )
        plot_bounds = Bounds(
            provisional_plot.x + left,
            provisional_plot.y,
            max(pt(0), provisional_plot.width - left),
            max(pt(0), provisional_plot.height - bottom),
        )
        if min(plot_bounds.width, plot_bounds.height) <= pt(0):
            return CanvasScene(*legend_elements)
        provisional = ChartContext(
            canvas,
            plot_bounds,
            replace(
                provisional_x, output=(plot_bounds.x, plot_bounds.x + plot_bounds.width)
            ),
            replace(
                provisional_y,
                output=(plot_bounds.y + plot_bounds.height, plot_bounds.y),
            ),
            resolved_color,
        )
        inset = content.measure(provisional).fit(plot_bounds)
        x_range = (
            plot_bounds.x + inset.left,
            plot_bounds.x + plot_bounds.width - inset.right,
        )
        y_range = (
            plot_bounds.y + plot_bounds.height - inset.bottom,
            plot_bounds.y + inset.top,
        )
        chart_context = replace(
            provisional,
            x_scale=replace(provisional_x, output=x_range),
            y_scale=replace(provisional_y, output=y_range),
        )
        layout = content.layout(chart_context)
        # Clip paths at domain boundaries. Symbols centered on a boundary
        # may extend into the space specifically reserved for their radii.
        data = chart_context.data_bounds
        marks = tuple(
            _ClippedChartElement(
                e, data if isinstance(e, (Line, Path)) else plot_bounds
            )
            for e in layout.elements
        )
        labels = place_labels(
            canvas,
            plot_bounds,
            data,
            layout.labels,
            [*layout.elements, *layout.obstacles],
            automatic=self.label_policy == "automatic",
        )
        clipped = (*marks, *(_ClippedChartElement(e, plot_bounds) for e in labels))
        axes = lower_axes(
            canvas,
            plot_bounds,
            chart_context.x_scale,
            chart_context.y_scale,
            self.x_axis,
            self.y_axis,
        )
        return CanvasScene(*axes, *clipped, *legend_elements)


@dataclass(frozen=True)
class _ClippedChartElement(CanvasElement):
    element: CanvasElement
    clip: Bounds
    key: str | None = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "key", self.element.key)

    @property
    def anchor_bounds(self) -> Bounds:
        return self.element.anchor_bounds

    def make_drawable(
        self,
        identity: str,
        origin: Point,
        context: CanvasContext,
        metadata: DrawableMetadata,
    ) -> Drawable:
        drawable = self.element.make_drawable(identity, origin, context, metadata)
        return clip_drawable(drawable, translate_bounds(self.clip, origin))


def _plot_bounds(size: CanvasSize, insets: ChartInsets) -> Bounds:
    return Bounds(
        insets.left,
        insets.top,
        max(pt(0), size.width - insets.left - insets.right),
        max(pt(0), size.height - insets.top - insets.bottom),
    )


def _resolve_scale(
    channel: str,
    contributions: tuple[DomainContribution, ...],
    specification: PositionScaleSpec | None,
    plot: Bounds,
) -> ResolvedPositionScale:
    selected = tuple(item for item in contributions if item.channel == channel)
    kinds = {item.kind for item in selected if item.kind is not None}
    if len(kinds) > 1:
        raise ValueError(
            f"Chart {channel}-axis mixes quantitative and categorical data"
        )
    data = tuple(v for item in selected if item.role == "data" for v in item.values)
    references = tuple(
        v for item in selected if item.role == "reference" for v in item.values
    )
    values = data + references
    inferred = (
        "quantitative"
        if all(isinstance(v, (int, float)) for v in data or references)
        else "categorical"
    )
    kind = next(iter(kinds), inferred)
    if specification is not None:
        expected = (
            "quantitative"
            if isinstance(specification, (LinearScaleSpec, LogScaleSpec))
            else "categorical"
        )
        if kinds and kind != expected:
            raise TypeError(f"Chart {channel}-scale does not match its data")
        scale_spec = specification
    elif kind == "categorical":
        scale_spec = BandScaleSpec[Hashable]()
    else:
        scale_spec = LinearScaleSpec(
            include_zero=any(item.include_zero for item in selected)
        )
    start, end = (
        (plot.x, plot.x + plot.width)
        if channel == "x"
        else (plot.y + plot.height, plot.y)
    )
    if isinstance(scale_spec, (LinearScaleSpec, LogScaleSpec)):
        if any(not isinstance(v, (int, float)) for v in values):
            raise TypeError(f"Quantitative chart {channel} values must be numeric")
        numeric = tuple(float(cast(float, value)) for value in values)
        return scale_spec.resolve(numeric, (start, end))
    return scale_spec.resolve(values, (start, end))


def _resolve_color_scale(
    contributions: tuple[DomainContribution, ...],
    specification: ColorScaleSpec | None,
) -> OrdinalScale[Hashable, ColorStyle] | None:
    selected = tuple(item for item in contributions if item.channel == "color")
    if not selected:
        return None
    values = tuple(value for item in selected for value in item.values)
    scale_spec = specification or OrdinalScaleSpec(
        (
            AccentColor,
            PrimaryColor,
            MutedColor,
            Color("#D97706"),
            Color("#7C3AED"),
        )
    )
    scale = scale_spec.resolve(values)
    if scale_spec.domain is not None:
        for category in values:
            if category not in scale:
                raise ValueError(f"Chart color domain is missing category {category!r}")
    return scale
