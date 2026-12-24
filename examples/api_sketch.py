"""A component gallery for the optional DeckKit example deck."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TypedDict

from deckkit.animation import Animation, FallbackPolicy, SlideTimeline, Transition
from deckkit.annotations import Anchor, Annotated, Label
from deckkit.canvas import (
    CanvasContext,
    CanvasElement,
    CanvasScene,
    CanvasSize,
    Ellipse,
    Line,
    LineTo,
    MoveTo,
    Path,
    Rect,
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


def _canvas_demo(context: CanvasContext, size: CanvasSize) -> CanvasScene:
    """Draw a responsive miniature chart using Canvas-local coordinates."""
    left, top, right, bottom = pt(36), pt(20), pt(20), pt(30)
    plot_width = size.width - left - right
    plot_height = size.height - top - bottom
    baseline = top + plot_height
    values = (0.42, 0.68, 0.91, 0.74)
    slot = plot_width / len(values)
    bar_width = slot * 0.55

    elements: list[CanvasElement] = [
        Rect(Bounds(pt(0), pt(0), size.width, size.height), fill=SurfaceColor),
    ]
    for index in range(1, 5):
        y = top + plot_height * (index / 5)
        elements.append(
            Line(
                Point(left, y),
                Point(left + plot_width, y),
                Stroke(ChartGridColor, pt(1)),
            )
        )
    elements.extend(
        (
            Line(
                Point(left, top),
                Point(left, baseline),
                Stroke(PrimaryColor, pt(2)),
            ),
            Line(
                Point(left, baseline),
                Point(left + plot_width, baseline),
                Stroke(PrimaryColor, pt(2)),
            ),
        )
    )

    points = []
    for index, amount in enumerate(values):
        x = left + slot * index + (slot - bar_width) / 2
        height = plot_height * amount
        y = baseline - height
        center = Point(x + bar_width / 2, y)
        points.append(center)
        elements.append(
            Rect(
                Bounds(x, y, bar_width, height),
                fill=AccentColor if index == 2 else MutedColor,
                key=f"bar:{index}",
            )
        )

    elements.append(
        Path(
            (MoveTo(points[0]), *(LineTo(point) for point in points[1:])),
            stroke=Stroke(PrimaryColor, pt(3)),
            key="trend",
        )
    )
    elements.extend(
        Ellipse(
            Bounds(point.x - pt(4), point.y - pt(4), pt(8), pt(8)),
            fill=PrimaryColor,
            stroke=Stroke(SurfaceColor, pt(2)),
            key=f"point:{index}",
        )
        for index, point in enumerate(points)
    )
    return CanvasScene(*elements)


class CanvasSlide(TitleAndContentSlide):
    @property
    def title(self) -> Text:
        return Text("A label follows the drawing")

    def content(self, context: Context) -> View:
        return VStack(
            Annotated(
                Canvas(_canvas_demo)
                .key("throughput-plot")
                .frame(max_width=unbounded, height=pt(270)),
                Label(
                    Anchor.descendant(
                        "throughput-plot",
                        "bar:2",
                        RelativePoint.top,
                        offset_y=pt(-8),
                    ),
                    Text("Peak throughput")
                    .font(CaptionTextStyle)
                    .foreground_style(AccentColor),
                    alignment=RelativePoint.bottom,
                ),
            ),
            Text("The label tracks the third bar when the canvas changes size.")
            .font(CaptionTextStyle)
            .foreground_style(MutedColor),
            spacing=pt(18),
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
