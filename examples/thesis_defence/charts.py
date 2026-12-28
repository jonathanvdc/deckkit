"""Measurements transcribed from the defence. Estimates are marked on the slides."""

from __future__ import annotations

from enum import auto

from deckkit.animation import StepEnum
from deckkit.annotations import Anchor, Annotated, Label
from deckkit.canvas import Stroke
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
from deckkit.geometry import RelativePoint
from deckkit.themes import (
    ChartAxisTitleTextStyle,
    ChartDataLabelTextStyle,
    ChartTickTextStyle,
    Color,
)
from deckkit.units import pt

from .style import BLUE, GRAY, INK, RED, TEAL, text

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
VIOLET = Color("#7353AF")


class Throughput(StepEnum):
    """Each value counts the series visible at this step."""

    AXES = 0
    BASELINE = 1
    SHARED = 2


def throughput(step: Throughput, *, data=GOPS, maximum=800):
    return grouped_chart(
        data,
        (("Baseline", GRAY), ("SkeleShare", TEAL)),
        step.value,
        Axis(title="Throughput (GOPS)"),
        LinearScaleSpec(domain=(0, maximum)),
        padding=0.6 if len(data) == 2 else 0.32,
    )


class RelativeTime(StepEnum):
    """The first click reveals all three comparison engines together."""

    AXES = 0
    ENGINES = 3
    SEQUENTIAL = 4
    PARALLEL = 5


def relative_time(step: RelativeTime | None = None):
    series = (
        ("egglog", GRAY),
        ("slotted", GOLD),
        ("hegg", VIOLET),
        ("Foresight, sequential", BLUE),
        ("Foresight, parallel", RED),
    )
    return grouped_chart(
        RELATIVE_TIME,
        series,
        len(series) if step is None else step.value,
        Axis(
            title="Saturation time relative to egg",
            formatter=lambda t: f"{t:g}×",
            tick_count=7,
        ),
        LogScaleSpec(domain=(1, 64), base=2),
        baseline=1,
        padding=0.15,
    )


def grouped_chart(data, series, visible, axis, scale, *, padding, baseline=0):
    names, colors = zip(*series)
    rows = [
        (kernel, name, amount)
        for kernel, values in data.items()
        for name, amount in zip(names, values)
    ]
    return Chart(
        BarMark(
            rows,
            x=value("Kernel", lambda r: r[0]),
            y=value("Measurement", lambda r: r[2]),
            color=value("Implementation", lambda r: r[1]),
            position="grouped",
            group_domain=names,
            baseline=baseline,
            label=(lambda r: f"{r[2]:g}") if baseline else None,
            key=lambda r: r[0],
            visible=lambda r: r[1] in names[:visible],
        ),
        label_policy="automatic",
        x_axis=Axis(grid=False),
        y_axis=axis,
        x_scale=BandScaleSpec(padding_inner=padding, padding_outer=padding / 2),
        y_scale=scale,
        color_scale=OrdinalScaleSpec(colors, domain=names),
        legend=Legend(position="top", title=""),
    ).frame(width=pt(850), height=pt(382))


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
    rows = [
        (kernel, name, amount)
        for kernel, values in results.items()
        for name, amount in zip(series, values)
    ]
    return (
        Chart(
            RuleMark(y=1, stroke=Stroke(INK, pt(1)), key="parity"),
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
            x_scale=BandScaleSpec(padding_inner=0.15, padding_outer=0.14),
            x_axis=Axis(grid=False, label_rotation=-42, label_policy="all"),
            y_scale=LogScaleSpec(domain=(lower, upper)),
            y_axis=Axis(
                ticks=tuple(10 ** (i / 10) for i in range(-2, 3)),
                title="Speedup",
                formatter=lambda t: f"{t:.2f}×" if t != 1 else "1×",
            ),
        )
        .font(for_role=ChartDataLabelTextStyle, size=pt(13))
        .frame(width=pt(860), height=pt(363))
    )


class Runtime(StepEnum):
    AXES = auto()
    KERNELS = auto()
    GEOMEAN = auto()


def runtime(step: Runtime):
    def color(row):
        name, ratio = row
        return INK if name == "geomean" else TEAL if ratio > 1 else RED

    return Chart(
        BarMark(
            RUNTIME,
            x=value("Kernel", lambda r: r[0]),
            y=value("Speedup", lambda r: r[1]),
            baseline=1,
            fill=color,
            label=DataLabel(text=lambda r: f"{r[1]:.2f}", color="series"),
            key=lambda r: r[0],
            visible=lambda r: (
                step >= (Runtime.GEOMEAN if r[0] == "geomean" else Runtime.KERNELS)
            ),
        ),
        RuleMark(y=1, stroke=Stroke(INK, pt(2)), key="parity"),
        label_policy="automatic",
        x_axis=Axis(grid=False, label_rotation=-42, label_policy="all"),
        x_scale=BandScaleSpec(padding_inner=0.36, padding_outer=0.22),
        y_axis=Axis(
            title="Speedup",
            ticks=(0.01, 0.1, 1, 10, 100),
            formatter=lambda t: f"{t:g}×",
        ),
        y_scale=LogScaleSpec(domain=(0.01, 100)),
    ).frame(width=pt(850), height=pt(382))


class Saturation(StepEnum):
    FIRST = auto()
    KERNELS = auto()
    GEOMEAN = auto()


def saturation(step: Saturation | None = None):
    # Start with one kernel, reveal the rest, then add the geometric mean.
    def visible(row):
        if step is None:
            return True
        if row[0] == "geomean":
            return step >= Saturation.GEOMEAN
        return step >= Saturation.KERNELS or row == SATURATION[0]

    return Chart(
        BarMark(
            SATURATION,
            visible=visible,
            x=value("Kernel", lambda r: r[0]),
            y=value("Speedup", lambda r: r[1]),
            baseline=1,
            fill=lambda r: RED if r[0] == "geomean" else BLUE,
            label=DataLabel(suffix="×"),
            key=lambda r: r[0],
        ),
        label_policy="automatic",
        x_axis=Axis(grid=False, label_rotation=-42, label_policy="all"),
        x_scale=BandScaleSpec(padding_inner=0.38, padding_outer=0.19),
        y_scale=LogScaleSpec(domain=(1, 100)),
        y_axis=Axis(
            title="Saturation speedup",
            ticks=(1, 10, 100),
            formatter=lambda t: f"{t:g}×",
        ),
    ).frame(width=pt(850), height=pt(382))


# Read from the plotted markers in Figures 8 and 10, rounded for display.
SCALING = (
    ("Total saturation", INK, (1, 1.34, 1.57, 1.53, 1.55, 1.69, 1.63, 1.63)),
    ("E-node insertions", GOLD, (1, 1.2, 1.48, 1.42, 1.37, 1.55, 1.41, 1.41)),
    ("E-class unions", TEAL, (1, 1.03, 1.03, 1.05, 0.95, 1.06, 0.99, 0.98)),
    ("E-node metadata", RED, (1, 1.73, 2.19, 2.38, 2.98, 2.90, 3.81, 3.70)),
    ("Metadata unions", VIOLET, (1, 1.63, 1.81, 1.56, 1.66, 1.66, 1.71, 1.78)),
    ("E-matching", BLUE, (1, 1.56, 2.25, 2.30, 2.88, 3.00, 2.95, 3.05)),
    (
        "Command generation",
        Color("#BA437F"),
        (1, 1.46, 2.04, 2.47, 2.35, 3.04, 2.86, 2.73),
    ),
)
INCREMENTAL = (
    ("Isolated", BLUE, (85, 185, 220, 260, 300, 315, 390, 365, 640, 725)),
    ("Incremental", RED, (10, 20, 30, 45, 50, 65, 70, 85, 105, 115)),
)


class Scaling(StepEnum):
    TOTAL = auto()
    COMPONENTS = auto()


def scaling(step: Scaling | None = None, *, direct_labels=False):
    return trends(
        SCALING,
        "Threads",
        "Speedup",
        stride=1,
        scale=LogScaleSpec(domain=(0.9, 4.2), base=2),
        axis=Axis(
            title="Speedup (log scale)", ticks=(1, 2, 4), formatter=lambda t: f"{t:g}×"
        ),
        show_all=step is None or step >= Scaling.COMPONENTS,
        direct_labels=direct_labels,
    )


def incremental_time():
    return trends(
        INCREMENTAL,
        "Expressions",
        "Saturation time (ms)",
        stride=100,
        scale=LinearScaleSpec(domain=(0, 800)),
        axis=Axis(title="Saturation time (ms)"),
        direct_labels=True,
    )


def trends(
    series,
    x_title,
    y_title,
    *,
    stride,
    scale,
    axis,
    show_all=True,
    direct_labels=False,
):
    names, colors, _ = zip(*series)
    rows = [
        (name, i * stride, amount)
        for name, _, values in series
        for i, amount in enumerate(values, 1)
    ]
    x = value(x_title, lambda r: r[1])
    y = value(y_title, lambda r: r[2])
    group = value("Series", lambda r: r[0])

    def visible(r):
        return show_all or r[0] == names[0]

    return (
        Chart(
            LineMark(
                rows,
                x=x,
                y=y,
                color=group,
                stroke=lambda r: Stroke(width=pt(3.5 if r[0] == names[0] else 2)),
                visible=visible,
                point_radius=pt(4),
                key=lambda r: r[1],
                label=direct_labels,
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
            color_scale=OrdinalScaleSpec(colors, domain=names),
            legend=None if direct_labels else Legend(position="bottom", title=""),
        )
        .frame(width=pt(850), height=pt(382))
        .grouped(f"{y_title} by {x_title}")
    )


def compute_history():
    # Approximate year and training compute in petaflop/s-days of labelled systems only.
    systems = (
        ("Perceptron", 1959, 1e-14),
        ("NETtalk", 1987, 1e-9),
        ("ALVINN", 1988, 6e-10),
        ("TD-Gammon v2.1", 1994, 2.3e-7),
        ("RNN for speech", 1994, 3e-9),
        ("LeNet-5", 1998, 6.3e-8),
        ("Deep belief nets", 2006, 2.5e-5),
        ("BiLSTM for speech", 2005, 2.8e-7),
        ("AlexNet", 2012, 0.0063),
        ("DQN", 2014, 3e-5),
        ("VGG", 2014, 0.12),
        ("ResNets", 2015, 0.21),
        ("TI7 Dota 1v1", 2017, 8),
        ("Neural translation", 2017, 32),
        ("AlphaGo Zero", 2017, 2000),
    )
    # Separate the two labels that would otherwise sit beside the same point.
    offsets = {"RNN for speech": (10, 7), "LeNet-5": (10, 0)}
    plot = (
        Chart(
            RegionMark(PlotRegion(x=(2012, 2021)), fill=RED, fill_opacity=0.055),
            *(
                LineMark(
                    [
                        (start, initial),
                        (end, initial * 2 ** ((end - start) * 12 / months)),
                    ],
                    x=value("Year", lambda r: r[0]),
                    y=value("Compute", lambda r: r[1]),
                    stroke=Stroke(color, pt(1.5), dash=(pt(5), pt(5))),
                    point_radius=pt(0),
                    series=key,
                )
                for key, start, end, initial, months, color in (
                    ("Earlier trend", 1959, 2012, 2e-13, 24, BLUE),
                    ("Recent trend", 2012, 2018, 1e-3, 3.4, RED),
                )
            ),
            PointMark(
                systems,
                x=value("Year", lambda r: r[1]),
                y=value("Compute", lambda r: r[2]),
                label=lambda r: None if r[0] in offsets else r[0],
                key=lambda r: r[0],
                radius=pt(5),
                fill=lambda r: RED if r[1] >= 2012 else BLUE,
            ),
            label_policy="automatic",
            x_axis=Axis(tick_count=7),
            y_axis=Axis(
                title="Training compute (petaflop/s-days)",
                formatter=lambda t: f"{t:.0e}" if t != 1 else "1",
                ticks=tuple(10**i for i in range(-14, 5, 2)),
            ),
            x_scale=LinearScaleSpec(domain=(1955, 2021)),
            y_scale=LogScaleSpec(domain=(1e-15, 1e5)),
            legend=None,
        )
        .frame(width=pt(850), height=pt(380))
        .key("systems")
    )
    return Annotated(
        plot,
        *(
            Label(
                Anchor.descendant(
                    "systems",
                    SeriesKeys("Compute").datum(name),
                    offset_x=pt(dx),
                    offset_y=pt(dy),
                ),
                text(name, 15, BLUE, True),
                alignment=RelativePoint.top_left,
            )
            for name, (dx, dy) in offsets.items()
        ),
    )


# Schematic charts use relative heights along a logarithmic axis. The
# original slides do not give numerical values for the individual samples.
def trend_stroke(color):
    return Stroke(color, pt(5), line_join="round", line_cap="round")


def trend(name, points, color, *, visible=True, segment=None):
    return LineMark(
        points,
        x=value("Time", lambda p: p[0]),
        y=value("Relative height", lambda p: p[1]),
        point_radius=pt(0),
        series=name,
        key=lambda p: p[0],
        stroke=trend_stroke(color),
        visible=lambda p: visible,
        segment=segment,
    )


def schematic(*marks, years, title):
    axis = Stroke(GRAY, pt(2))
    return (
        Chart(
            *marks,
            plot_insets=ChartInsets(pt(12), pt(46), pt(10), pt(52)),
            x_scale=LinearScaleSpec(domain=years),
            y_scale=LinearScaleSpec(domain=(0, 1)),
            x_axis=Axis(title=title, ticks=(), tick_mark=None, grid=False, line=axis),
            y_axis=Axis(ticks=(), line=axis),
        )
        .font(for_role=ChartTickTextStyle, size=pt(17))
        .font(for_role=ChartAxisTitleTextStyle, size=pt(17), weight="bold")
    )
