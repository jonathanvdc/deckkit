from __future__ import annotations

from collections.abc import Hashable, Mapping
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Literal, Union, cast

from ..canvas import (
    CanvasContext,
    CanvasElement,
    CanvasItem,
    CanvasScene,
    CanvasSize,
    Line,
    Path,
)
from ..context import Context
from ..drawables import Bounds
from ..layout import LocalAnchor
from ..theme import AccentColor, Color, ColorStyle, MutedColor, PrimaryColor
from ..units import Length, pt, require_length
from ..views.canvas import Canvas
from ..views.composite_view import CompositeView
from ..views.view import View
from ._retained import ChartScene, chart_data
from .anchors import PlotAnchor
from .axes import DEFAULT_AXIS, Axis, AxisLayout, MeasuredAxis
from .content import ChartContent, DomainContribution, chart_content
from .context import ChartContext, ResolvedPositionScale
from .labels import place_labels
from .legends import DEFAULT_LEGEND, Legend, layout_legend, resolve_legend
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
    _anchors: tuple[tuple[str, PlotAnchor], ...]
    x_scale: PositionScaleSpec | None
    y_scale: PositionScaleSpec | None
    color_scale: ColorScaleSpec | None
    plot_insets: ChartInsets
    x_axis: Axis | None
    y_axis: Axis | None
    legend: Legend | None
    label_policy: Literal["all", "automatic"]
    pptx: Literal["shapes", "native"]

    def __init__(
        self,
        *content: ChartContent,
        anchors: Mapping[str, PlotAnchor] | None = None,
        x_scale: PositionScaleSpec | None = None,
        y_scale: PositionScaleSpec | None = None,
        color_scale: ColorScaleSpec | None = None,
        plot_insets: ChartInsets | None = None,
        x_axis: Axis | None = DEFAULT_AXIS,
        y_axis: Axis | None = DEFAULT_AXIS,
        legend: Legend | None = DEFAULT_LEGEND,
        label_policy: Literal["all", "automatic"] = "all",
        pptx: Literal["shapes", "native"] = "shapes",
    ) -> None:
        if pptx not in ("shapes", "native"):
            raise ValueError("Chart.pptx must be 'shapes' or 'native'")
        object.__setattr__(self, "pptx", pptx)
        if not content:
            raise ValueError("Chart requires at least one ChartContent value")
        if label_policy not in ("all", "automatic"):
            raise ValueError("Chart label policy must be all or automatic")
        resolved_insets = ChartInsets() if plot_insets is None else plot_insets
        if not isinstance(resolved_insets, ChartInsets):
            raise TypeError("Chart.plot_insets must be ChartInsets")
        named = dict(anchors or {})
        for name, anchor in named.items():
            if not isinstance(name, str) or not name:
                raise ValueError("Chart anchor names must be nonempty strings")
            if not callable(anchor):
                raise TypeError(f"Chart anchor {name!r} must be callable")
        object.__setattr__(self, "_anchors", tuple(named.items()))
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

    @property
    def anchors(self) -> Mapping[str, PlotAnchor]:
        return MappingProxyType(dict(self._anchors))

    def body(self, context: Context) -> View:
        return Canvas(self._render, ideal_size=CanvasSize(pt(320), pt(180)))

    def _render(self, canvas: CanvasContext, size: CanvasSize) -> CanvasScene:
        # Reserve at least one point for each data dimension. The chart
        # reports a physical requirement even when its decorations fit exactly.
        size.require(
            width=self.plot_insets.left + self.plot_insets.right + pt(1),
            height=self.plot_insets.top + self.plot_insets.bottom + pt(1),
            reason="Chart insets leave no room for the plot",
        )
        area = _plot_bounds(size, self.plot_insets)
        content = self.content.prepare()
        contributions = tuple(content.domain_contributions())
        resolved_color = _resolve_color_scale(contributions, self.color_scale)
        key = resolve_legend(resolved_color, self.legend, contributions)
        legend = layout_legend(canvas, size, area, key)
        provisional_plot = legend.area
        provisional_x = _resolve_scale(
            "x", contributions, self.x_scale, provisional_plot
        )
        provisional_y = _resolve_scale(
            "y", contributions, self.y_scale, provisional_plot
        )
        horizontal = MeasuredAxis.measure(
            canvas, provisional_x, self.x_axis, "x", legend.x_limits
        )
        vertical = MeasuredAxis.measure(
            canvas, provisional_y, self.y_axis, "y", legend.y_limits
        )
        axes = AxisLayout.fit(
            size, provisional_plot, legend.axis_frame, horizontal, vertical
        )
        plot_bounds = axes.plot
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
        plan = content.plan(provisional)
        inset = plan.fit(plot_bounds)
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
        layout = plan.layout(chart_context)
        # Clip paths at domain boundaries. Symbols centered on a boundary
        # may extend into the space specifically reserved for their radii.
        data = chart_context.data_bounds
        marks = tuple(
            CanvasItem(e, data if isinstance(e, (Line, Path)) else plot_bounds)
            for e in layout.elements
        )
        labels = tuple(
            place_labels(
                canvas,
                plot_bounds,
                data,
                layout.labels,
                [*layout.elements, *layout.obstacles],
                automatic=self.label_policy == "automatic",
            )
        )
        clipped = (*marks, *(CanvasItem(e, plot_bounds) for e in labels))
        drawing = axes.draw(chart_context.x_scale, chart_context.y_scale)
        elements: tuple[CanvasElement | CanvasItem, ...] = (
            *(CanvasItem(e, data, obstacle=False) for e in layout.background),
            *drawing.elements,
            *clipped,
            *legend.elements,
        )
        guides = dict(layout.anchors)
        for name, resolve in self._anchors:
            if name in guides:
                raise ValueError(f"Duplicate chart anchor {name!r}")
            guides[name] = resolve(chart_context)
        anchors = {
            name: LocalAnchor(value, obstacle=False) for name, value in guides.items()
        }
        if self.pptx == "native":
            data_model = chart_data(
                plan, chart_context, self.x_axis, self.y_axis, key, drawing, labels
            )
            return ChartScene(data_model, *elements, anchors=anchors)
        return CanvasScene(*elements, anchors=anchors)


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
