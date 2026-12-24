"""A component gallery for the optional DeckKit example deck."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TypedDict

from deckkit.animation import (
    Animation,
    FallbackPolicy,
    SlideTimeline,
    Transition,
    TransitionEffect,
)
from deckkit.annotations import Anchor, Annotated, Label
from deckkit.canvas import (
    CanvasElement,
    CanvasScene,
    CanvasSize,
    CanvasText,
    Ellipse,
    Line,
    Stroke,
)
from deckkit.charts import (
    Axis,
    BandScaleSpec,
    BarMark,
    Chart,
    ChartInsets,
    LinearScaleSpec,
    OrdinalScaleSpec,
    PointMark,
    value,
)
from deckkit.drawables import Bounds
from deckkit.geometry import Point, RelativePoint
from deckkit.themes import (
    AccentColor,
    BaseFont,
    BodyTextStyle,
    CaptionTextStyle,
    ChartAxisColor,
    ChartDataLabelTextStyle,
    ChartGridColor,
    ChartSecondaryColor,
    CodeFont,
    Color,
    MutedColor,
    OnAccentColor,
    PrimaryColor,
    SurfaceColor,
    Typography,
)
from deckkit.units import fr, pt
from deckkit.views import (
    Canvas,
    Code,
    CompositeView,
    Context,
    Grid,
    GridRow,
    HStack,
    Rectangle,
    State,
    Text,
    View,
    VStack,
    ZStack,
    unbounded,
)
from deckkit.views.semantic import (
    Card,
    CodeBlock,
    Metric,
    MetricGroup,
    Pipeline,
    PipelineStage,
)
from deckkit.views.slides import TitleAndContentSlide


class MetricsSlide(TitleAndContentSlide):
    @property
    def title(self) -> Text:
        return Text("Compiler performance")

    def content(self, context: Context) -> View:
        return Card(
            VStack(
                Text("Illustrative benchmarks").foreground_style(MutedColor),
                MetricGroup(
                    Metric(Text("2.7×"), Text("Throughput")),
                    Metric(Text("−38%"), Text("Compile time")),
                    Metric(Text("−22%"), Text("Memory")),
                    Metric(Text("−14%"), Text("Binary size")),
                    columns=2,
                    highlight=0,
                ),
                spacing=pt(24),
            )
        ).style(padding=pt(24))


class _PassTiming(TypedDict):
    name: str
    milliseconds: int


_PASS_TIMES: tuple[_PassTiming, ...] = (
    {"name": "Parse", "milliseconds": 38},
    {"name": "Lower", "milliseconds": 72},
    {"name": "Optimize", "milliseconds": 118},
    {"name": "Emit", "milliseconds": 54},
)


_WITHOUT_LOWER = tuple(row for row in _PASS_TIMES if row["name"] != "Lower")
_BASELINE_MS = sum(row["milliseconds"] for row in _PASS_TIMES)
_SAVED_MS = _BASELINE_MS - sum(row["milliseconds"] for row in _WITHOUT_LOWER)


def _bold(context: Context, size: int) -> Typography:
    return Typography(replace(context.environment[BaseFont], weight="bold"), pt(size))


class ComparisonSlide(TitleAndContentSlide):
    @property
    def title(self) -> Text:
        return Text(f"Skipping Lower saves {_SAVED_MS} ms")

    def content(self, context: Context) -> View:
        def segment(row: _PassTiming) -> View:
            highlight = row["name"] == "Lower"
            return (
                VStack(
                    Text(row["name"]).font(_bold(context, 21)),
                    Text(f"{row['milliseconds']} ms").font(CaptionTextStyle),
                    alignment="center",
                    spacing=pt(4),
                )
                .foreground_style(OnAccentColor if highlight else PrimaryColor)
                .frame(max_width=unbounded, height=pt(86))
                .background(Rectangle(fill=AccentColor if highlight else SurfaceColor))
            )

        def strip(label: str, rows: tuple[_PassTiming, ...]) -> View:
            total = sum(row["milliseconds"] for row in rows)
            columns = [fr(row["milliseconds"]) for row in rows]
            # Reserve the saved time so both strips use the same scale.
            if total < _BASELINE_MS:
                columns.append(fr(_BASELINE_MS - total))
            return VStack(
                HStack(
                    Text(label).font(_bold(context, 23)).foreground_style(MutedColor),
                    Text(f"{total} ms")
                    .font(_bold(context, 33))
                    .foreground_style(
                        AccentColor if total < _BASELINE_MS else PrimaryColor
                    ),
                    alignment="first_baseline",
                    spacing=pt(16),
                ),
                Grid(
                    GridRow(*(segment(row) for row in rows)),
                    columns=columns,
                    horizontal_spacing=pt(2),
                ),
                spacing=pt(11),
            )

        return VStack(
            strip("Before", _PASS_TIMES),
            strip("After", _WITHOUT_LOWER),
            spacing=pt(31),
        )


class CodeSlide(TitleAndContentSlide):
    @property
    def title(self) -> Text:
        return Text("The theme styles the code")

    def content(self, context: Context) -> View:
        return VStack(
            CodeBlock(
                Code.highlight(
                    "def optimize(module):\n"
                    '    passes = ["lower", "simplify"]\n'
                    "    return run(module, passes)",
                    language="python",
                )
            ).frame(max_width=unbounded),
            Text("DeckKit styles the token scopes that Pygments supplies.")
            .font(CaptionTextStyle)
            .foreground_style(MutedColor),
            spacing=pt(28),
        )


class PipelineSlide(TitleAndContentSlide):
    stages = (
        (
            "Source",
            "Start with a constant expression",
            "return 2 + 3",
            "Both numbers are known before the program runs.",
        ),
        (
            "Parsed tree",
            "Identify the addition",
            "Return(Add(2, 3))",
            "The parser groups both numbers under one addition.",
        ),
        (
            "Optimized IR",
            "Fold the constants",
            "return 5",
            "The compiler replaces the addition with its result.",
        ),
    )

    @property
    def title(self) -> Text:
        return Text("Following a compiler pipeline")

    def timeline(self) -> SlideTimeline:
        return SlideTimeline.steps(len(self.stages))

    def content(self, context: Context) -> View:
        step = context.state.get("step", 0)
        env = context.environment

        def stage(label: str, active: bool) -> PipelineStage:
            return (
                PipelineStage(
                    Text(label).font(_bold(context, 24)).frame(max_width=unbounded)
                )
                .style(
                    padding=pt(19),
                    background=env[AccentColor if active else SurfaceColor],
                    foreground=env[OnAccentColor if active else MutedColor],
                )
                .key(label)
                .flex()
            )

        _, action, example, explanation = self.stages[step]
        return VStack(
            Pipeline(
                *(stage(item[0], i == step) for i, item in enumerate(self.stages))
            ).style(spacing=pt(44)),
            VStack(
                Text(action).font(_bold(context, 28)),
                Text(example)
                .font(Typography(env[CodeFont], pt(32)))
                .foreground_style(AccentColor),
                Text(explanation)
                .font(Typography(env[BaseFont], pt(21)))
                .foreground_style(MutedColor),
                spacing=pt(17),
            )
            .key(f"detail-{step}")
            .transition(Transition.fade()),
            spacing=pt(54),
        )


@dataclass(frozen=True)
class _ThroughputChart(CompositeView):
    """A responsive throughput comparison used by the results build."""

    def body(self, context: Context) -> View:
        measurements = (("After", 270), ("Before", 100))
        chart = Chart(
            BarMark(
                measurements,
                x=value("Modules per minute", lambda row: row[1]),
                y=value("Pipeline", lambda row: row[0]),
                orientation="horizontal",
                fill=lambda row: (
                    AccentColor if row[0] == "After" else ChartSecondaryColor
                ),
                key=lambda row: row[0],
                label=lambda row: str(row[1]),
            ),
            y_scale=BandScaleSpec(padding_inner=0.42),
        )
        return ZStack(
            Rectangle(fill=SurfaceColor),
            VStack(
                Text("Compilation throughput").font(BodyTextStyle),
                Text("Illustrative modules per minute")
                .font(CaptionTextStyle)
                .foreground_style(MutedColor),
                chart.frame(height=pt(152), max_width=unbounded),
                alignment="center",
                spacing=pt(8),
            ).padding(pt(20)),
        ).frame(height=pt(272))


# Retain the original example import for readers of earlier guides.
ChartPlaceholder = _ThroughputChart


@dataclass(frozen=True)
class ResultsSlide(TitleAndContentSlide):
    """Reserve the metrics' space by default, or demonstrate chart reflow."""

    reflow: bool = False

    @property
    def title(self) -> Text:
        return Text("Revealing a result")

    def timeline(self) -> SlideTimeline:
        return SlideTimeline.steps(2)

    def content(self, context: Context) -> View:
        chart = _ThroughputChart().key("results").flex()
        metrics = (
            MetricGroup(
                Metric(Text("2.7×"), Text("Throughput")),
                Metric(Text("+170"), Text("Modules per minute")),
                columns=1,
                highlight=0,
            )
            .key("throughput")
            .transition(Transition.fade())
        )
        opening = context.state.get("step", 0) == 0
        if self.reflow:
            chart = chart.animation(
                Animation.smooth(fallback=FallbackPolicy.DISCRETE)
            ).animation_boundary()
            result = None if opening else metrics
        else:
            result = metrics.hidden(when=opening)
        return HStack(chart, result, alignment="center", spacing=pt(40))


_THROUGHPUT = (42, 68, 91, 74)


def _throughput_plot(
    size: CanvasSize, samples: tuple[int, ...], peak: int
) -> CanvasScene:
    """Keep all run positions fixed as new measurements arrive."""
    baseline = size.height - pt(58)
    plot_height = baseline - pt(52)
    slot = size.width / len(_THROUGHPUT)
    elements: list[CanvasElement] = [
        Line(
            Point(pt(0), baseline),
            Point(size.width, baseline),
            Stroke(ChartAxisColor, pt(1.2)),
            key="axis",
        )
    ]
    points = []
    for i in range(len(_THROUGHPUT)):
        x = slot * (i + 0.5)
        elements.append(
            CanvasText(
                f"Run {i + 1}",
                Point(x, baseline + pt(10)),
                typography=BodyTextStyle,
                color=MutedColor,
                horizontal_alignment="center",
                key=f"run:{i}",
            )
        )
        if i >= len(samples):
            elements.append(
                CanvasText(
                    "Pending",
                    Point(x, baseline - pt(24)),
                    typography=CaptionTextStyle,
                    color=MutedColor,
                    horizontal_alignment="center",
                    vertical_alignment="bottom",
                    key=f"pending:{i}",
                )
            )
            continue

        point = Point(x, baseline - plot_height * (samples[i] / 100))
        elements.append(
            Line(
                point,
                Point(x, baseline),
                Stroke(
                    AccentColor if i == peak else ChartGridColor,
                    pt(1.8),
                    dash=(pt(5), pt(5)),
                ),
                key=f"guide:{i}",
            )
        )
        if points:
            elements.append(
                Line(points[-1], point, Stroke(PrimaryColor, pt(3)), key=f"segment:{i}")
            )
        points.append(point)

    for i, point in enumerate(points):
        if i == peak:
            elements.append(
                Ellipse(
                    Bounds(point.x - pt(18), point.y - pt(18), pt(36), pt(36)),
                    fill=SurfaceColor,
                    key=f"halo:{i}",
                )
            )
        else:
            elements.append(
                CanvasText(
                    f"{samples[i]}%",
                    Point(point.x, point.y - pt(15)),
                    typography=ChartDataLabelTextStyle,
                    color=PrimaryColor,
                    horizontal_alignment="center",
                    vertical_alignment="bottom",
                    key=f"value:{i}",
                )
            )
        radius = pt(10 if i == peak else 7)
        elements.append(
            Ellipse(
                Bounds(point.x - radius, point.y - radius, radius * 2, radius * 2),
                fill=AccentColor if i == peak else PrimaryColor,
                stroke=Stroke(OnAccentColor, pt(2)),
                key=f"point:{i}",
            )
        )
    return CanvasScene(*elements)


class CanvasSlide(TitleAndContentSlide):
    @property
    def title(self) -> Text:
        return Text("Track the peak as runs arrive")

    def timeline(self) -> SlideTimeline:
        return SlideTimeline.advance_through(
            State(shown=2), State(shown=len(_THROUGHPUT))
        )

    def content(self, context: Context) -> View:
        samples = _THROUGHPUT[: context.state.get("shown", 2)]
        peak = samples.index(max(samples))

        return VStack(
            Text("Throughput as a share of capacity").foreground_style(MutedColor),
            Annotated(
                Canvas(lambda _, size: _throughput_plot(size, samples, peak))
                .key("throughput-plot")
                .frame(max_width=unbounded, height=pt(300)),
                Label(
                    Anchor.descendant(
                        "throughput-plot",
                        f"point:{peak}",
                        RelativePoint.top,
                        offset_y=pt(-13),
                    ),
                    Text(f"Peak {samples[peak]}%")
                    .key(f"peak:{peak}")
                    .font(_bold(context, 25))
                    .foreground_style(AccentColor),
                    alignment=RelativePoint.bottom,
                ),
                # Clear the old peak before its ordinary value fades in.
            ).transition(Transition(TransitionEffect.FADE, TransitionEffect.APPEAR)),
            spacing=pt(12),
        )


class _CompilerRun(TypedDict):
    configuration: str
    modules: int
    seconds: float


_COMPILER_RUNS: tuple[_CompilerRun, ...] = (
    {"configuration": "Debug", "modules": 18, "seconds": 8.4},
    {"configuration": "Debug", "modules": 31, "seconds": 12.1},
    {"configuration": "Debug", "modules": 45, "seconds": 16.8},
    {"configuration": "Release", "modules": 22, "seconds": 6.2},
    {"configuration": "Release", "modules": 39, "seconds": 9.7},
    {"configuration": "Release", "modules": 54, "seconds": 12.9},
)


class ScatterChartSlide(TitleAndContentSlide):
    @property
    def title(self) -> Text:
        return Text("More modules, longer builds")

    def content(self, context: Context) -> View:
        configurations = ("Debug", "Release")
        rightmost = {
            name: max(
                run["modules"] for run in _COMPILER_RUNS if run["configuration"] == name
            )
            for name in configurations
        }

        def label(run: _CompilerRun) -> str | None:
            name = run["configuration"]
            return name if run["modules"] == rightmost[name] else None

        return Chart(
            PointMark(
                _COMPILER_RUNS,
                x=value("Modules", lambda run: run["modules"]),
                y=value("Compile time", lambda run: run["seconds"]),
                color=value("Configuration", lambda run: run["configuration"]),
                radius=pt(9),
                label=label,
                key=lambda run: f"{run['configuration']}:{run['modules']}",
                series="compiler-runs",
            ),
            color_scale=OrdinalScaleSpec(
                (Color("#626D84"), AccentColor), domain=configurations
            ),
            legend=None,
            x_axis=Axis(title="Modules", grid=False),
            y_axis=Axis(title="Seconds", tick_count=4),
            y_scale=LinearScaleSpec(domain=(5, 20)),
            plot_insets=ChartInsets(top=pt(6), right=pt(7), bottom=pt(4), left=pt(4)),
        ).frame(max_width=unbounded, height=pt(355))


_SLOWEST = max(_PASS_TIMES, key=lambda row: row["milliseconds"])


class BarChartSlide(TitleAndContentSlide):
    @property
    def title(self) -> Text:
        return Text(
            f"{_SLOWEST['name']} uses {_SLOWEST['milliseconds'] / _BASELINE_MS:.0%} of compile time"
        )

    def content(self, context: Context) -> View:
        return Chart(
            BarMark(
                _PASS_TIMES,
                x=value("Pass", lambda item: item["name"]),
                y=value("Duration", lambda item: item["milliseconds"]),
                fill=lambda item: (
                    AccentColor if item == _SLOWEST else ChartSecondaryColor
                ),
                key=lambda item: item["name"],
                series="pass-duration",
                label=lambda item: f"{item['milliseconds']} ms",
            ),
        ).frame(max_width=unbounded, height=pt(330))
