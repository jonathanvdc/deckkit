"""Measurements transcribed from the defence. Estimates are marked on the slides."""

from __future__ import annotations

from enum import auto
from itertools import groupby

from deckkit.animation import StepEnum
from deckkit.annotations import Anchor, Annotated, Label
from deckkit.canvas import CanvasScene, Line, Stroke
from deckkit.charts import (
    Axis,
    BandScaleSpec,
    BarMark,
    Chart,
    ChartInsets,
    DataLabel,
    Legend,
    LinearScaleSpec,
    LineMark,
    LogScaleSpec,
    OrdinalScaleSpec,
    PlotRegion,
    PointMark,
    RegionMark,
    RuleMark,
    SeriesKeys,
    value,
)
from deckkit.geometry import Point, RelativePoint
from deckkit.themes import (
    ChartAxisTitleTextStyle,
    ChartDataLabelTextStyle,
    ChartLegendTextStyle,
    ChartTickTextStyle,
    Color,
)
from deckkit.units import pt
from deckkit.views import Canvas, Rectangle

from .style import (
    BLUE,
    GRAY,
    INK,
    PAPER,
    RED,
    TEAL,
    block,
    box,
    column,
    reveal,
    row,
    text,
)

# The two slides measure different things. The geometric means are as printed.
RUNTIME = (
    ("2mm", 0.83),
    ("atax", 2.20),
    ("doitgen", 2.27),
    ("gemm", 0.94),
    ("gesummv", 2.48),
    ("jacobi1d", 0.77),
    ("mvt", 3.61),
    ("1mm", 19.72),
    ("axpy", 1.13),
    ("blur1d", 0.12),
    ("gemv", 2.50),
    ("memset", 0.50),
    ("slim-2mm", 9.06),
    ("stencil2d", 0.56),
    ("vsum", 0.67),
    ("geomean", 1.46),
)
SATURATION = (
    ("1mm", 61),
    ("2mm", 29),
    ("atax", 5),
    ("axpy", 35),
    ("blur1d", 6),
    ("doitgen", 74),
    ("gemm", 21),
    ("gemv", 22),
    ("gesummv", 29),
    ("jacobi1d", 13),
    ("memset", 9),
    ("mvt", 6),
    ("slim-2mm", 11),
    ("stencil2d", 12),
    ("vsum", 4),
    ("geomean", 16),
)

# Grouped by workload, in legend order. Throughput is estimated from bar heights.
GOPS = {
    "VGG": (167, 164),
    "TinyYolo": (608, 645),
    "Self-Attention": (582, 648),
    "4-Stage Stencil": (64, 61),
}
SMALL = {"VGG, 1/4 multipliers": (69, 65), "VGG, 1/2 multipliers": (136, 123)}
RELATIVE_TIME = {
    "Horner": (1.4, 17, 43, 2.9, 1.5),
    "20mm": (25, 31, 21, 3.6, 2.8),
    "40mm": (7.9, 29, 25, 3.9, 2.4),
    "80mm": (3.6, 31, 30, 4.1, 1.6),
}
GOLD = Color("#A55A03")
SLATE = Color("#79899C")


class Throughput(StepEnum):
    """Each value counts the series visible at this step."""

    AXES = 0
    BASELINE = 1
    SHARED = 2


def throughput(step: Throughput, *, data=GOPS, maximum=800):
    chart = _grouped_chart(
        data,
        (("Baseline", SLATE), ("SkeleShare", TEAL)),
        step.value,
        Axis(title="Throughput (GOPS)", line=None, tick_mark=None),
        LinearScaleSpec(domain=(0, maximum)),
        padding=0.6 if len(data) == 2 else 0.32,
        legend=Legend(position="top", title=""),
    )
    return (
        chart.frame(width=pt(860), height=pt(396))
        .font(for_role=ChartLegendTextStyle, size=pt(22))
        .font(for_role=ChartTickTextStyle, size=pt(20))
        .font(for_role=ChartAxisTitleTextStyle, size=pt(20))
    )


TIME_CAPTION = "Baseline   egg = 1×    ·    Lower is faster"


class RelativeTime(StepEnum):
    """The first click reveals all three comparison engines together."""

    AXES = 0
    ENGINES = 3
    SEQUENTIAL = 4
    PARALLEL = 5


def relative_time(step: RelativeTime = RelativeTime.PARALLEL):
    series = (
        ("egglog", GRAY),
        ("slotted", SLATE),
        ("hegg", Color("#ACBACB")),
        ("Foresight, sequential", Color("#629ED9")),
        ("Foresight, parallel", BLUE),
    )
    plot = (
        _grouped_chart(
            RELATIVE_TIME,
            series,
            step.value,
            Axis(
                title="Saturation time relative to egg",
                line=None,
                tick_mark=None,
                formatter=lambda t: f"{t:g}×",
                tick_count=7,
            ),
            LogScaleSpec(domain=(1, 64), base=2),
            baseline=1,
            padding=0.15,
            label=lambda r: f"{r[2]:g}",
        )
        .font(for_role=ChartTickTextStyle, size=pt(18))
        .font(for_role=ChartDataLabelTextStyle, size=pt(18))
    )
    # The engine comparison introduces each Foresight mode with its bars.
    # Reserve every entry so neither the key nor the plot moves on a click.
    legend_count = max(step.value, RelativeTime.ENGINES.value)
    legend = row(
        *(
            reveal(
                row(box(12, 12, color), text(name, 18, INK, True), gap=8),
                i < legend_count,
            )
            for i, (name, color) in enumerate(series)
        ),
        gap=20,
    )
    return column(
        legend, plot.frame(width=pt(860), height=pt(352)), gap=10, align="center"
    )


def _measurements(data, names):
    """Each kernel has a slot for every series, including absent measurements."""
    rows = []
    for kernel, amounts in data.items():
        if len(amounts) != len(names):
            raise ValueError(f"Expected {len(names)} measurements for {kernel}")
        rows.extend((kernel, name, amount) for name, amount in zip(names, amounts))
    return rows


def _grouped_chart(
    data, series, visible, axis, scale, *, padding, baseline=0, legend=None, label=None
):
    names, colors = zip(*series)
    rows = _measurements(data, names)
    return Chart(
        BarMark(
            rows,
            x=value("Kernel", lambda r: r[0]),
            y=value("Measurement", lambda r: r[2]),
            color=value("Implementation", lambda r: r[1]),
            position="grouped",
            group_domain=names,
            baseline=baseline,
            label=label,
            key=lambda r: r[0],
            visible=lambda r: r[1] in names[:visible],
        ),
        label_policy="automatic",
        x_axis=Axis(grid=False, tick_mark=None),
        y_axis=axis,
        x_scale=BandScaleSpec(padding_inner=padding, padding_outer=padding / 2),
        y_scale=scale,
        color_scale=OrdinalScaleSpec(colors, domain=names),
        legend=legend,
    )


_KERNEL_AXIS = Axis(
    grid=False,
    label_rotation=-45,
    label_policy="all",
    line=None,
    tick_mark=None,
)


def _geomean_band(*, visible=True):
    return RegionMark(
        PlotRegion(x=("geomean", "geomean")),
        fill=INK,
        fill_opacity=0.09 if visible else 0,
        include_in_domain=False,
    )


def solution_speedups():
    # Figure 9 spans ±0.24 decades around 1×. Unprinted values are estimates
    # from the source image. None denotes a missing measurement.
    lower, upper = 10**-0.24, 10**0.24
    series = {"Classic EqSat": BLUE, "Isaria": RED, "SymPy": GOLD}
    results = {
        "2mm": (2.9, None, 3.2),
        "atax": (1.12, 0.00023, 1.36),
        "doitgen": (1.8, 0.17, 1.11),
        "gemm": (10.4, 0.076, 15.5),
        "gesummv": (0.99, 0.26, 1.01),
        "jacobi1d": (0.99, 0.55, 1.39),
        "mvt": (1.01, 0.052, 1.02),
        "1mm": (1.01, 0.0043, 0.89),
        "axpy": (1.13, 0.83, 1.12),
        "blur1d": (1.01, 6.6, None),
        "gemv": (1.04, 0.27, 1.06),
        "memset": (1.00, 1.00, 1.00),
        # Only the drawn endpoint is known. Keep the conflicting printed
        # annotation separate from the geometry and flag it on the slide.
        "slim-2mm": (1.00, lower, 1.08),
        "stencil2d": (1.05, 3.2, None),
        "vsum": (0.97, 3.6, 0.95),
        "geomean": (1.26, 0.15, 1.35),
    }
    rows = _measurements(results, series)
    return (
        Chart(
            _geomean_band(),
            RuleMark(y=1, stroke=Stroke(GRAY, pt(0.7)), key="parity"),
            BarMark(
                rows,
                x=value("Kernel", lambda r: r[0]),
                y=value("Speedup", lambda r: r[2]),
                color=value("Engine", lambda r: r[1]),
                position="grouped",
                group_domain=tuple(series),
                baseline=1,
                missing_label="×",
                clipped_label=True,
                label=DataLabel(
                    text=lambda r: "3.22*" if r[:2] == ("slim-2mm", "Isaria") else None,
                    color="series",
                ),
                key=lambda r: r[0],
            ),
            label_policy="automatic",
            legend=Legend(position="top", title=""),
            color_scale=OrdinalScaleSpec(tuple(series.values()), domain=tuple(series)),
            plot_insets=ChartInsets(left=pt(2), right=pt(2)),
            x_scale=BandScaleSpec(padding_inner=0.055, padding_outer=0.045),
            x_axis=_KERNEL_AXIS,
            y_scale=LogScaleSpec(domain=(lower, upper)),
            y_axis=Axis(
                ticks=tuple(10 ** (i / 10) for i in range(-2, 3)),
                line=None,
                tick_mark=None,
                formatter=lambda t: f"{t:.2f}×" if t != 1 else "1×",
            ),
        )
        .font(for_role=ChartDataLabelTextStyle, size=pt(14))
        .frame(width=pt(860), height=pt(363))
    )


SATURATION_CAPTION = "Foresight vs. LIAR   ·   BLAS kernels"


class Speedups(StepEnum):
    AXES = auto()
    KERNELS = auto()
    GEOMEAN = auto()


def runtime(step: Speedups):
    return _speedups(RUNTIME, step, show_losses=True)


def saturation(step: Speedups = Speedups.GEOMEAN):
    return _speedups(SATURATION, step, show_losses=False)


def _speedups(data, step, *, show_losses):
    """Reserve the geometric mean from the start and emphasize it on the last click."""

    def visible(row):
        return step >= (Speedups.GEOMEAN if row[0] == "geomean" else Speedups.KERNELS)

    ticks = (0.01, 0.1, 1, 10, 100) if show_losses else (1, 10, 100)

    def fill(row):
        if row[0] == "geomean":
            return INK
        return BLUE if row[1] >= 1 else RED

    def label(row):
        if row[0] == "geomean":
            return None
        return f"{row[1]:.2f}" if show_losses else f"{row[1]:g}"

    series = SeriesKeys("Speedup")
    plot = (
        Chart(
            _geomean_band(visible=step >= Speedups.GEOMEAN),
            RuleMark(
                y=1, stroke=Stroke(INK, pt(2.6 if show_losses else 1)), key="parity"
            ),
            BarMark(
                data,
                x=value("Kernel", lambda r: r[0]),
                y=value("Speedup", lambda r: r[1]),
                series=series.name,
                visible=visible,
                baseline=1,
                fill=fill,
                # Near parity the run time bars are too short for inside labels.
                label=DataLabel(
                    text=label,
                    color="series" if show_losses else PAPER,
                    position="outside" if show_losses else "inside",
                ),
                key=lambda r: r[0],
            ),
            label_policy="automatic",
            plot_insets=ChartInsets(left=pt(2), top=pt(2), bottom=pt(2)),
            x_axis=_KERNEL_AXIS,
            x_scale=BandScaleSpec(padding_inner=0.33, padding_outer=0.28),
            y_scale=LogScaleSpec(domain=(ticks[0], ticks[-1] if show_losses else 128)),
            y_axis=Axis(
                ticks=ticks,
                formatter=lambda t: f"{t:g}×",
                line=None,
                tick_mark=None,
            ),
        )
        .font(for_role=ChartDataLabelTextStyle, size=pt(20))
        .font(for_role=ChartTickTextStyle, size=pt(18))
        .frame(width=pt(860), height=pt(396))
        .key("speedups")
    )
    return Annotated(
        plot,
        Label(
            Anchor.descendant(
                "speedups", series.datum("geomean"), RelativePoint.top, offset_y=pt(-5)
            ),
            block(f"{dict(data)['geomean']:g}×", 84, 44, INK, 27),
            key="geometric-mean",
            alignment=RelativePoint.bottom,
        ),
    )


# Read from the plotted markers in Figures 8 and 10, rounded for display.
_DASH = (pt(8), pt(4))


# Pair related measurements by color. Use dashes for the second of each pair.
SCALING = (
    (
        "Total saturation",
        Stroke(INK, pt(3.6)),
        (1, 1.34, 1.57, 1.53, 1.55, 1.69, 1.63, 1.63),
    ),
    (
        "E-node insertions",
        Stroke(TEAL, pt(2.4)),
        (1, 1.2, 1.48, 1.42, 1.37, 1.55, 1.41, 1.41),
    ),
    (
        "E-class unions",
        Stroke(TEAL, pt(2.4), dash=_DASH),
        (1, 1.03, 1.03, 1.05, 0.95, 1.06, 0.99, 0.98),
    ),
    (
        "E-node metadata",
        Stroke(RED, pt(2.4)),
        (1, 1.73, 2.19, 2.38, 2.98, 2.90, 3.81, 3.70),
    ),
    (
        "Metadata unions",
        Stroke(RED, pt(2.4), dash=_DASH),
        (1, 1.63, 1.81, 1.56, 1.66, 1.66, 1.71, 1.78),
    ),
    (
        "E-matching",
        Stroke(BLUE, pt(2.4)),
        (1, 1.56, 2.25, 2.30, 2.88, 3.00, 2.95, 3.05),
    ),
    (
        "Command generation",
        Stroke(BLUE, pt(2.4), dash=_DASH),
        (1, 1.46, 2.04, 2.47, 2.35, 3.04, 2.86, 2.73),
    ),
)
INCREMENTAL = (
    (
        "Isolated",
        Stroke(BLUE, pt(2.4)),
        (85, 185, 220, 260, 300, 315, 390, 365, 640, 725),
    ),
    ("Incremental", Stroke(RED, pt(3.6)), (10, 20, 30, 45, 50, 65, 70, 85, 105, 115)),
)


class Scaling(StepEnum):
    AXES = auto()
    COMPONENTS = auto()


def scaling(step: Scaling = Scaling.COMPONENTS):
    plot = trends(
        SCALING,
        "Threads",
        "Speedup",
        stride=1,
        scale=LogScaleSpec(domain=(0.9, 4.2), base=2),
        axis=Axis(
            title="Speedup (log scale)", ticks=(1, 2, 4), formatter=lambda t: f"{t:g}×"
        ),
        show=step >= Scaling.COMPONENTS,
    )
    if step is Scaling.COMPONENTS:
        return plot

    def entry(name, stroke):
        sample = CanvasScene(Line(Point(pt(0), pt(4)), Point(pt(36), pt(4)), stroke))
        return row(
            Canvas(lambda context, size: sample).frame(width=pt(36), height=pt(8)),
            text(name, 18, stroke.style, True),
            gap=10,
        )

    # Introduce the components in the same margin as the eventual direct labels.
    groups = [
        column(*(entry(name, stroke) for name, stroke, _ in group), gap=8)
        for _, group in groupby(SCALING, key=lambda component: component[1].style)
    ]
    key = column(*groups, gap=24)
    return plot.overlay(
        key.padding(pt(12))
        .background(Rectangle(fill=PAPER))
        .offset(y=pt(-28))
        .key("component-key"),
        alignment=RelativePoint.right,
    )


def incremental_time():
    return trends(
        INCREMENTAL,
        "Expressions",
        "Saturation time (ms)",
        stride=100,
        scale=LinearScaleSpec(domain=(0, 800)),
        axis=Axis(title="Saturation time (ms)"),
    )


def trends(
    series,
    x_title,
    y_title,
    *,
    stride,
    scale,
    axis,
    show=True,
):
    strokes = {name: stroke for name, stroke, _ in series}
    colors = tuple(stroke.style for stroke in strokes.values())
    rows = [
        (name, i * stride, amount)
        for name, _, values in series
        for i, amount in enumerate(values, 1)
    ]
    x = value(x_title, lambda r: r[1])
    y = value(y_title, lambda r: r[2])
    group = value("Series", lambda r: r[0])

    def visible(_):
        return show

    return (
        Chart(
            LineMark(
                rows,
                x=x,
                y=y,
                color=group,
                stroke=lambda r: strokes[r[0]],
                visible=visible,
                point_radius=pt(4),
                key=lambda r: r[1],
                label=True,
            ),
            PointMark(rows, x=x, y=y, color=group, radius=pt(3.6), visible=visible),
            label_policy="automatic",
            x_axis=Axis(
                title=x_title,
                ticks=tuple(i * stride for i in range(1, len(series[0][2]) + 1)),
                grid=False,
            ),
            y_axis=axis,
            y_scale=scale,
            x_scale=LinearScaleSpec(domain=(stride, len(series[0][2]) * stride)),
            color_scale=OrdinalScaleSpec(colors, domain=tuple(strokes)),
            legend=None,
        )
        .font(for_role=ChartDataLabelTextStyle, size=pt(18))
        .frame(width=pt(850), height=pt(382))
        .grouped(f"{y_title} by {x_title}")
    )
