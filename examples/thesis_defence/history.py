"""The performance sketch on slide 3 and the supporting charts on slides 30 and 31."""

from __future__ import annotations

from dataclasses import dataclass
from enum import auto
from math import log10

from deckkit.animation import StepEnum
from deckkit.annotations import (
    Anchor,
    Annotated,
    BesidePath,
    Bracket,
    Connector,
    InlinePath,
    Label,
    PathAnchor,
)
from deckkit.canvas import Stroke
from deckkit.charts import (
    Axis,
    Chart,
    ChartInsets,
    LinearScaleSpec,
    LineMark,
    LineSegment,
    LogScaleSpec,
    PlotPoint,
    PlotRegion,
    PointMark,
    RegionMark,
    SeriesKeys,
    value,
)
from deckkit.geometry import RelativePoint
from deckkit.structure import CurrentOutline, SlideLink
from deckkit.themes import (
    ChartAxisTitleTextStyle,
    ChartTickTextStyle,
    Color,
)
from deckkit.units import pt
from deckkit.views import Ellipse, Inline, InlineField, Text

from .style import BLUE, GRAY, INK, PAPER, RED, column, inline_link, label, row, text


# Schematic charts use relative heights along a logarithmic axis. The
# original slides do not give numerical values for the individual samples.
def _trend(name, points, color, *, visible=True, segment=None):
    return LineMark(
        points,
        x=value("Time", lambda p: p[0]),
        y=value("Relative height", lambda p: p[1]),
        point_radius=pt(0),
        series=name,
        key=lambda p: str(p[0]),
        stroke=Stroke(color, pt(5), line_join="round", line_cap="round"),
        visible=lambda p: visible,
        segment=segment,
    )


def _schematic(*marks, years):
    return (
        Chart(
            *marks,
            anchors={"axes": PlotRegion()},
            plot_insets=ChartInsets(pt(12), pt(20), pt(10), pt(20)),
            x_scale=LinearScaleSpec(domain=years),
            y_scale=LinearScaleSpec(domain=(0, 1)),
            x_axis=Axis(title="Time", ticks=(), tick_mark=None, grid=False, line=None),
            y_axis=None,
        )
        .font(for_role=ChartTickTextStyle, size=pt(17))
        .font(for_role=ChartAxisTitleTextStyle, size=pt(17), weight="bold")
    )


class Workloads(StepEnum):
    EARLY = auto()
    CPU = auto()
    TRAINING = auto()


def _history_topic(key: str, topic: str) -> Inline:
    """Show the backup chart's slide number only when it is in this deck."""
    jump = SlideLink(key, optional=True)

    def reference(context):
        outline = context.environment[CurrentOutline]
        target = jump.resolve(outline) if outline else None
        return f"{topic} (slide {target.number})" if target else topic

    return inline_link(InlineField(reference), key)


def history_caption(step: Workloads):
    cpu = _history_topic("cpu-history", "CPU performance")
    training = _history_topic("training", "AI training compute")
    topics = (cpu, "   /   ", training) if step >= Workloads.TRAINING else (cpu,)
    return Text.compose("Log scales     ·     ", *topics).tag("history-caption")


def workloads(step: Workloads):
    # The axis positions are sampled from the source drawing. Only 2004 and
    # 2012 are labelled. The two curves have independent log scales.
    start = (1998, 0.05)
    bend = (2004, 0.45)
    training = (2012, 0.29)
    cpu = SeriesKeys("CPU")
    ai = SeriesKeys("Training")
    plot = _schematic(
        _trend(
            cpu.name,
            [
                start,
                bend,
                (2006, 0.49),
                (2007, 0.545),
                (2008, 0.60),
                (2009, 0.635),
                (2010, 0.654),
                (2012, 0.677),
                (2017, 0.70),
            ],
            BLUE,
            segment=lambda a, b: LineSegment(
                starts_run=a == bend, visible=b[0] <= bend[0] or step >= Workloads.CPU
            ),
        ),
        _trend(
            ai.name,
            [start, training, (2012.25, 0.40), (2017, 0.985)],
            RED,
            visible=step >= Workloads.TRAINING,
        ),
        years=(1997.5, 2018),
    ).key("history")

    def inflection(series, year, color):
        return Label(
            Anchor.descendant("history", series.vertex(year)),
            Ellipse(fill=color, stroke=Stroke(PAPER, pt(3))).frame(
                width=pt(15), height=pt(15)
            ),
        )

    return Annotated(
        plot,
        *(
            Connector(
                Anchor.descendant("history", "axes", origin),
                Anchor.descendant("history", "axes", end),
                stroke=Stroke(GRAY, pt(2)),
                gap=pt(0),
            )
            for origin, end in (
                (RelativePoint.bottom_left, RelativePoint.top_left),
                (RelativePoint.bottom_right, RelativePoint.top_right),
                (RelativePoint.bottom_left, RelativePoint.bottom_right),
            )
        ),
        inflection(cpu, bend[0], BLUE),
        inflection(ai, training[0], RED),
        Label(
            Anchor.descendant("history", cpu.vertex(bend[0]), offset_y=pt(-15)),
            text(str(bend[0]), 22, BLUE, True),
            alignment=RelativePoint.bottom,
        ),
        Label(
            PathAnchor.descendant("history", cpu.run(start[0]), at=0.39),
            text("CPU performance", 22, BLUE, True),
            placement=BesidePath("above", gap=pt(80)),
        ),
        Label(
            Anchor.descendant("history", ai.vertex(training[0]), offset_y=pt(16)),
            text(str(training[0]), 22, RED, True),
            alignment=RelativePoint.top,
        ),
        Label(
            Anchor.descendant(
                "history", ai.vertex(training[0]), offset_x=pt(21), offset_y=pt(-4)
            ),
            text("AI training compute", 22, RED, True),
            alignment=RelativePoint.left,
        ),
    )


# Normalized SPECint with and without SIMD (B. A. Sylla). Sample visible
# marker centers across the scatter, thinning dense clusters for projection.
# Years are fractional, ratios are relative to the 2000 median.
# fmt: off
SPECINT = (
    (1993.6, 0.11), (1993.7, 0.048), (1994.3, 0.077), (1995.1, 0.093),
    (1995.2, 0.24), (1995.3, 0.039), (1995.4, 0.067), (1995.8, 0.11),
    (1995.8, 0.17), (1996.1, 0.072), (1996.4, 0.16), (1996.4, 0.24),
    (1996.7, 0.1), (1996.8, 0.2), (1997.0, 0.14), (1997.3, 0.44),
    (1997.3, 0.26), (1997.4, 0.12), (1997.5, 0.16), (1997.7, 0.35),
    (1998.0, 0.27), (1998.1, 0.14), (1998.1, 0.19), (1998.4, 0.34),
    (1998.8, 0.44), (1998.8, 0.21), (1999.3, 0.69), (1999.3, 0.51),
    (1999.4, 0.29), (1999.4, 0.39), (1999.8, 0.46), (2000.0, 0.9),
    (2000.2, 1.2), (2000.3, 0.31), (2000.4, 0.73), (2000.5, 0.53),
    (2000.9, 1.1), (2001.1, 0.42), (2001.3, 1.5), (2001.5, 0.8),
    (2001.5, 1.1), (2002.1, 1.3), (2002.1, 1.8), (2002.2, 0.76),
    (2002.6, 0.52), (2002.7, 2.1), (2002.7, 1.5), (2002.7, 1.1),
    (2002.8, 3), (2003.1, 1.8), (2003.4, 3.2), (2003.4, 2.3),
    (2003.7, 1.3), (2004.0, 3.6), (2004.0, 2.5), (2004.0, 1.9),
    (2004.8, 4.1), (2005.0, 3), (2005.0, 1.6), (2005.6, 3.6),
    (2005.8, 2.8), (2005.9, 4.6), (2006.0, 2), (2006.3, 3.6),
    (2006.4, 1.7), (2006.5, 5.2), (2006.7, 7.8), (2006.8, 2.9),
    (2006.9, 3.9), (2007.1, 5.2), (2007.4, 6.7), (2007.4, 2.2),
    (2007.5, 3.2), (2007.7, 9), (2007.7, 4.5), (2008.0, 6.1),
    (2008.1, 12), (2008.5, 7.8), (2008.5, 5.7), (2008.5, 4.1),
    (2008.7, 13), (2009.1, 5.5), (2009.1, 7.9), (2009.2, 11),
    (2009.4, 17), (2009.6, 13), (2009.8, 5.1), (2009.9, 9.5),
    (2010.0, 7.2), (2010.2, 18), (2010.2, 13), (2010.5, 8.4),
    (2010.6, 6), (2010.7, 20), (2010.9, 11), (2011.1, 25),
    (2011.1, 14), (2011.3, 6), (2011.3, 8.3), (2011.4, 19),
    (2011.9, 12), (2011.9, 8.2), (2012.2, 16), (2012.3, 23),
    (2012.5, 12), (2013.0, 24), (2013.0, 18), (2013.5, 12),
    (2013.6, 25), (2013.6, 17), (2013.6, 9), (2014.0, 30),
    (2014.3, 19), (2014.4, 12), (2014.5, 25), (2014.5, 7.8),
    (2014.8, 17), (2015.1, 37), (2015.3, 28), (2015.3, 13),
    (2015.3, 19), (2015.8, 27), (2015.9, 20), (2016.0, 12),
    (2016.4, 32), (2016.4, 20), (2016.4, 15), (2017.1, 36),
    (2017.2, 28), (2017.5, 22), (2017.5, 15), (2017.5, 11),
    (2017.7, 8.1), (2017.8, 40), (2018.3, 28), (2018.4, 16),
    (2018.7, 40), (2018.9, 16), (2019.0, 25), (2019.3, 20),
    (2019.3, 8.7), (2019.4, 40), (2019.7, 25), (2019.9, 18),
    (2020.0, 36), (2020.2, 49), (2020.6, 19), (2020.6, 26),
    (2020.9, 34), (2021.2, 44), (2021.5, 28), (2021.5, 19),
    (2021.7, 56), (2021.9, 41), (2022.0, 27), (2022.3, 48),
    (2022.5, 64), (2022.7, 39), (2022.9, 51), (2023.0, 74),
    (2023.2, 22), (2023.3, 41), (2023.3, 31), (2023.4, 59),
    (2023.8, 47), (2023.8, 24), (2023.9, 66), (2024.1, 34),
    (2024.5, 49), (2024.8, 73), (2024.9, 42), (2025.0, 27),
    (2025.0, 55),
)
# fmt: on

# Vertices sampled from the speaker's trend line over the scatter.
CPU_TREND = (
    (1993.9, 0.05),
    (2004, 3.03),
    (2007.1, 4.9),
    (2008.1, 6.6),
    (2009.6, 10.2),
    (2011.5, 16),
    (2013.7, 22.6),
    (2016.5, 28.4),
    (2020, 33.6),
    (2023.2, 37.8),
    (2025.4, 41.2),
)


@dataclass(frozen=True)
class TrainingRun:
    """A sample in petaflop/s-days with an optional label beside its marker."""

    year: float
    compute: float
    system: str | None = None
    offset: tuple[float, float] = (11, 0)

    @property
    def color(self) -> Color:
        return RED if self.year >= 2012 else GRAY


# Keep the ten unnamed runs. Choose label sides explicitly so that all
# named systems survive even in the dense speech and vision clusters.
TRAINING = (
    TrainingRun(1959.5, 1e-14, "Perceptron", (10, 1)),
    TrainingRun(1987, 1e-9, "NETtalk", (-11, -13)),
    TrainingRun(1989.6, 1e-9, "ALVINN", (0, 10)),
    TrainingRun(1993.5, 2.3e-7, "TD-Gammon v2.1", (-11, -4)),
    TrainingRun(1994.5, 3e-9, "RNN for speech", (10, 11)),
    TrainingRun(1998.5, 6.3e-8, "LeNet-5", (8, 5)),
    TrainingRun(2005.5, 3e-7, "BiLSTM for speech", (28, 17)),
    TrainingRun(
        2006.5, 2.5e-5, "Deep belief nets and layer-wise pretraining", (-11, -2)
    ),
    TrainingRun(2009.7, 3.6e-6),
    TrainingRun(2010.4, 1.6e-6),
    TrainingRun(2012.3, 3.2e-5),
    TrainingRun(2012.5, 0.006, "AlexNet", (-11, 1)),
    TrainingRun(2012.6, 0.0022),
    TrainingRun(2013.9, 0.0063),
    TrainingRun(2014, 2.8e-5, "DQN", (11, 1)),
    TrainingRun(2014.7, 0.1, "VGG", (-12, -5)),
    TrainingRun(2014.8, 0.019),
    TrainingRun(2016, 0.12, "ResNets", (10, 5)),
    TrainingRun(2016, 0.25),
    TrainingRun(2016.8, 82, "Neural machine translation", (-18, 0)),
    TrainingRun(2016.8, 5.5),
    TrainingRun(2016.9, 33),
    TrainingRun(2017.7, 7.2, "TI7 Dota 1v1", (10, 0)),
    TrainingRun(2017.9, 2000, "AlphaGo Zero", (12, -1)),
    TrainingRun(2018, 440),
)


class CpuHistory(StepEnum):
    SINGLE = auto()
    MULTICORE = auto()


def _era(region, title, growth, *, visible=True):
    def top_corner(corner, inset):
        return Anchor.descendant(
            "history", region, corner, offset_x=pt(inset), offset_y=pt(-11)
        )

    name = f"{region}-bracket"
    return (
        Connector(
            top_corner(RelativePoint.top_left, 6),
            top_corner(RelativePoint.top_right, -6),
            route=Bracket("top", depth=pt(16)),
            stroke=BLUE,
            end_marker="none",
            visible=visible,
            key=name,
        ),
        Label(
            PathAnchor(name, segment=1),
            column(
                label(title, BLUE), text(growth, 19, INK, True), gap=0, align="center"
            ),
            placement=InlinePath(padding=pt(9)),
        ),
    )


def _milestone(name, title, *, below=False, visible=True):
    # The guide indicates the year of an event, not a particular CPU score.
    direction = 1 if below else -1

    def at_year(gap):
        return Anchor.descendant("history", name, offset_y=pt(gap * direction))

    return (
        Connector(
            at_year(24),
            at_year(0),
            stroke=Stroke(GRAY, pt(1.4)),
            visible=visible,
            end_marker="none",
        ),
        Label(
            at_year(29),
            text(title, 17, INK, True),
            alignment=RelativePoint.top if below else RelativePoint.bottom,
            visible=visible,
        ),
    )


def cpu_history(step: CpuHistory):
    multicore = step >= CpuHistory.MULTICORE
    # The first click removes a mask just after the 2004 bend. Expose the
    # sample, trend and callouts together, keeping the historical data fixed.
    bend = CPU_TREND[1][0]
    cpu = SeriesKeys("CPU")
    plot = Chart(
        RegionMark(
            PlotRegion(x=(1993, bend)), fill=BLUE, fill_opacity=0.055, key="single"
        ),
        PointMark(
            SPECINT,
            x=value("Year", lambda p: p[0]),
            y=value("SPECint", lambda p: p[1]),
            fill=Color("#90AFD9"),
            radius=pt(3.2),
            visible=lambda p: p[0] <= bend or multicore,
        ),
        _trend(
            cpu.name,
            CPU_TREND,
            BLUE,
            segment=lambda a, b: LineSegment(
                starts_run=a[0] == bend, visible=b[0] <= bend or multicore
            ),
        ),
        plot_insets=ChartInsets(top=pt(54)),
        x_scale=LinearScaleSpec(domain=(1993, 2025.6)),
        y_scale=LogScaleSpec(domain=(1 / 32, 128), base=2),
        x_axis=Axis(ticks=(1993, 1997, 2001, 2004, 2010, 2015, 2020, 2025), grid=False),
        y_axis=Axis(
            title="SPECint (2000 median = 1)",
            ticks=(1 / 16, 1 / 4, 1, 4, 16, 64),
            formatter=lambda t: f"1/{1 / t:g}" if t < 1 else f"{t:g}",
        ),
        legend=None,
        anchors={
            "multi": PlotRegion(x=(bend, 2025.6)),
            "mmx": PlotPoint(1997, 0.68),
            "power": PlotPoint(2001, 2.5),
            "x86": PlotPoint(2005, 0.86),
        },
    ).key("history")
    return Annotated(
        plot,
        *_era("single", "Single-core era", "Exponential growth"),
        *_era("multi", "Multicore era", "Near-linear growth", visible=multicore),
        *_milestone("mmx", "Pentium MMX\nadds SIMD"),
        *_milestone("power", "POWER4"),
        *_milestone("x86", "First x86\nmulticore CPUs", below=True, visible=multicore),
    )


def _power_of_ten(value):
    if value == 1:
        return "1"
    exponent = str(round(log10(value)))
    return "10" + exponent.translate(str.maketrans("-0123456789", "⁻⁰¹²³⁴⁵⁶⁷⁸⁹"))


def compute_history():
    systems = SeriesKeys("Compute")
    plot = (
        Chart(
            RegionMark(PlotRegion(x=(2012, 2022)), fill=RED, fill_opacity=0.055),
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
                    ("Earlier trend", 1959, 2012, 8e-14, 24, GRAY),
                    ("Recent trend", 2012, 2019, 2e-4, 3.4, RED),
                )
            ),
            PointMark(
                TRAINING,
                x=value("Year", lambda r: r.year),
                y=value("Compute", lambda r: r.compute),
                key=lambda r: r.system or str(r.year),
                radius=lambda r: pt(4.5 if r.system else 3),
                fill=lambda r: r.color,
            ),
            plot_insets=ChartInsets(right=pt(119)),
            x_axis=Axis(ticks=tuple(range(1960, 2021, 10)), grid=False),
            y_axis=Axis(
                title="Training compute (petaflop/s-days)",
                formatter=_power_of_ten,
                ticks=tuple(10**i for i in range(-14, 5, 2)),
            ),
            anchors={"doubling": PlotPoint(1959, 100), "era": PlotPoint(2012, 1e-11)},
            x_scale=LinearScaleSpec(domain=(1955, 2022)),
            y_scale=LogScaleSpec(domain=(1e-15, 1e5)),
            legend=None,
        )
        .frame(width=pt(860), height=pt(396))
        .key("systems")
    )

    def marker_name(run: TrainingRun):
        name = run.system
        assert name is not None
        dx, dy = run.offset
        return Label(
            Anchor.descendant(
                "systems",
                systems.datum(name),
                offset_x=pt(dx),
                offset_y=pt(dy),
            ),
            text(name, 16, run.color, True),
            alignment=RelativePoint.top
            if dx == 0
            else RelativePoint.left
            if dx > 0
            else RelativePoint.right,
            key=name,
        )

    return Annotated(
        plot,
        Label(
            Anchor.descendant("systems", "doubling"),
            column(
                label("Doubling time", GRAY),
                row(
                    text("2 years", 28, GRAY, True),
                    text("→", 24, GRAY),
                    text("3.4 months", 28, RED, True),
                ),
                gap=2,
            ),
            alignment=RelativePoint.left,
        ),
        Label(
            Anchor.descendant("systems", "era", offset_x=pt(-12)),
            text("First era", 16, GRAY, True),
            alignment=RelativePoint.right,
        ),
        Label(
            Anchor.descendant("systems", "era", offset_x=pt(12)),
            text("Modern era", 16, RED, True),
            alignment=RelativePoint.left,
        ),
        *(marker_name(run) for run in TRAINING if run.system),
        Connector(
            Anchor.descendant("systems", systems.datum("BiLSTM for speech")),
            Anchor("BiLSTM for speech", RelativePoint.left),
            gap=pt(5),
            stroke=Stroke(GRAY, pt(1)),
            end_marker="none",
        ),
    )
