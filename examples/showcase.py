"""DeckKit's presentation about writing a presentation."""

from __future__ import annotations

from deckkit import Deck
from deckkit.animation import SlideTimeline, Transition
from deckkit.annotations import Anchor, Annotated, Label
from deckkit.canvas import Stroke
from deckkit.charts import (
    Axis,
    BandScaleSpec,
    BarMark,
    Chart,
    ChartInsets,
    LinearScaleSpec,
    value,
)
from deckkit.fonts import Font
from deckkit.geometry import RelativePoint
from deckkit.paint import GradientStop, LinearGradient
from deckkit.themes import (
    AccentColor,
    BaseFont,
    ChartDataLabelTextStyle,
    ChartTickTextStyle,
    ClarityTheme,
    CodeFont,
    CodeTextStyle,
    Color,
    DesignToken,
    MutedColor,
    PrimaryColor,
    SurfaceColor,
    Typography,
)
from deckkit.units import pt
from deckkit.views import (
    Code,
    CodeLine,
    CodeSpan,
    Context,
    Rectangle,
    Slide,
    SlideNumber,
    Text,
    View,
    VStack,
    ZStack,
)
from deckkit.views.semantic import Metric

from .themes import EDITORIAL_PAPER, EditorialTheme

_WIDTH, _HEIGHT = 960, 540
_PAPER = Color("#F7F6EF")
_WHITE = Color("#FFFEF9")
_DARK = Color("#102C27")
_COVER_GROUND = LinearGradient(
    (GradientStop(Color("#0B231E"), 0), GradientStop(Color("#1C4036"), 1)),
    angle=18,
)
_DARK_PANEL = Color("#1A3932")
_DARK_RULE = Color("#43645A")
_LIGHT = Color("#F3F4E9")
_LIGHT_MUTED = Color("#B9CEC2")
_MINT = Color("#ABDFBF")
_RULE = Color("#C7D3C9")

_DISPLAY_FACE = DesignToken(
    "showcase.display-face",
    lambda values: Font(values[BaseFont].family, "bold"),
    value_type=Font,
)
_TITLE_TYPE = DesignToken(
    "showcase.title",
    lambda values: Typography(values[_DISPLAY_FACE], pt(44), line_height=pt(49)),
    value_type=Typography,
)

_PASSES = (("Parse", 38), ("Lower", 72), ("Optimize", 118), ("Emit", 54))
_BASELINE_MS = sum(elapsed for _, elapsed in _PASSES)
_IMPROVED_MS = sum(elapsed for name, elapsed in _PASSES if name != "Lower")
_REDUCTION = (_BASELINE_MS - _IMPROVED_MS) / _BASELINE_MS
_METRIC = f"−{_REDUCTION:.0%}"
_LABEL = "Compile time"
_TOTALS = f"{_BASELINE_MS} ms to {_IMPROVED_MS} ms"

_CODE_INK = Color("#DCEBE2")
_BAR_NEUTRAL = DesignToken(
    "showcase.bar-neutral",
    lambda values: values[SurfaceColor].mix(values[PrimaryColor], 0.18),
    value_type=Color,
)


def _at(view: View, x: int, y: int) -> View:
    return view.position(x=pt(x), y=pt(y), anchor=RelativePoint.top_left)


def _box(
    width: int,
    height: int,
    color: Color | LinearGradient,
    *,
    border: Color | None = None,
) -> View:
    return Rectangle(
        fill=color,
        stroke=Stroke(border, pt(1)) if border is not None else None,
    ).frame(width=pt(width), height=pt(height))


def _stage(*views: View, background: Color | LinearGradient = _PAPER) -> View:
    return ZStack(
        _box(_WIDTH, _HEIGHT, background),
        *views,
        alignment=RelativePoint.top_left,
    ).frame(width=pt(_WIDTH), height=pt(_HEIGHT))


def _heading(title: str, subtitle: str) -> View:
    return _at(
        VStack(
            Text(title).font(_TITLE_TYPE),
            Text(subtitle).foreground_style(MutedColor),
            spacing=pt(8),
        ).frame(width=pt(852), alignment=RelativePoint.top_left),
        54,
        42,
    )


def _folio(*, dark: bool = False) -> View:
    return (
        SlideNumber()
        .font(_FOLIO_TYPE)
        .foreground_style(_LIGHT_MUTED if dark else MutedColor)
        .position(x=pt(906), y=pt(502), anchor=RelativePoint.top_right)
    )


_FOLIO_TYPE = DesignToken(
    "showcase.folio",
    lambda values: Typography(values[CodeFont], pt(13)),
    value_type=Typography,
)


def timing_chart() -> Chart:
    """The same baseline series powers every benchmark preview."""
    return Chart(
        BarMark(
            _PASSES,
            x=value("Compiler pass", lambda row: row[0]),
            y=value("Milliseconds", lambda row: row[1]),
            fill=lambda row: AccentColor if row[0] == "Lower" else _BAR_NEUTRAL,
            key=lambda row: row[0],
            label=lambda row: f"{row[1]} ms",
        ),
        x_scale=BandScaleSpec(padding_inner=0.37, padding_outer=0.08),
        y_scale=LinearScaleSpec(domain=(0, 153)),
        x_axis=Axis(grid=False),
        y_axis=None,
        plot_insets=ChartInsets(top=pt(5), right=pt(2), bottom=pt(0), left=pt(2)),
    )


_BENCHMARK_CHART_TYPE = DesignToken(
    "showcase.benchmark-chart-label",
    lambda values: Typography(values[BaseFont], pt(14)),
    value_type=Typography,
)


def benchmark(width: int, label: str, chart_height: int, chart_key: str | None) -> View:
    """Compose a metric and its timing chart under the inherited theme."""
    chart = timing_chart().with_tokens(
        {
            ChartTickTextStyle: ChartTickTextStyle.alias(_BENCHMARK_CHART_TYPE),
            ChartDataLabelTextStyle: ChartDataLabelTextStyle.alias(
                _BENCHMARK_CHART_TYPE
            ),
        }
    )
    if chart_key is not None:
        chart = chart.key(chart_key)
    return VStack(
        Metric(Text(_METRIC), Text(label)).frame(
            width=pt(width), alignment=RelativePoint.top_left
        ),
        chart.frame(width=pt(width), height=pt(chart_height)),
        spacing=pt(24),
    )


def _benchmark_sheet(
    width: int,
    *,
    label: str = _LABEL,
    paper: Color = _WHITE,
    border: Color = _RULE,
    chart_height: int = 135,
    chart_key: str | None = None,
) -> View:
    return (
        benchmark(width - 44, label, chart_height, chart_key)
        .padding(pt(22))
        .background(Rectangle(fill=paper, stroke=Stroke(border, pt(1))))
    )


class Cover(Slide):
    def body(self, context: Context) -> View:
        display = context.environment[_DISPLAY_FACE]
        return _stage(
            _at(
                Text("DeckKit")
                .font(Typography(display, pt(88), line_height=pt(90)))
                .foreground_style(_LIGHT),
                54,
                137,
            ),
            _at(
                Text("Presentations\nfrom Python")
                .font(
                    Typography(
                        context.environment[BaseFont], pt(35), line_height=pt(42)
                    )
                )
                .foreground_style(_LIGHT),
                59,
                250,
            ),
            _at(_box(410, 301, _DARK_PANEL, border=_DARK_RULE), 514, 111),
            _at(_box(410, 301, _DARK_PANEL, border=_DARK_RULE), 500, 124),
            _at(_benchmark_sheet(410, border=_WHITE), 486, 137),
            _at(
                Text("Illustrative benchmark")
                .font(_FOLIO_TYPE)
                .foreground_style(_LIGHT_MUTED),
                486,
                446,
            ),
            background=_COVER_GROUND,
        )


class Composition(Slide):
    def body(self, context: Context) -> View:
        code = (
            Code(
                CodeLine("VStack("),
                CodeLine("    Metric("),
                CodeLine(
                    "        Text(",
                    CodeSpan(f'"{_METRIC}"', foreground_style=_MINT),
                    "),",
                ),
                CodeLine(
                    "        Text(",
                    CodeSpan(f'"{_LABEL}"', foreground_style=_MINT),
                    "),",
                ),
                CodeLine("    ),"),
                CodeLine("    timing_chart(),"),
                CodeLine("    spacing=pt(24),"),
                CodeLine(")"),
            )
            .foreground_style(_CODE_INK)
            .with_token(
                CodeTextStyle,
                CodeTextStyle.set(
                    Typography(
                        context.environment[CodeFont], pt(18), line_height=pt(29)
                    )
                ),
            )
        )
        return _stage(
            _heading(
                "A slide is a composition",
                "A metric and a chart make up the benchmark slide.",
            ),
            _at(Text("Python").font(_FOLIO_TYPE).foreground_style(MutedColor), 54, 151),
            _at(
                Text("Rendered slide").font(_FOLIO_TYPE).foreground_style(MutedColor),
                542,
                151,
            ),
            _at(_box(454, 296, _DARK), 54, 178),
            _at(code, 78, 208),
            _at(_benchmark_sheet(364, chart_height=125), 542, 178),
            _folio(),
        )


class Layout(Slide):
    def body(self, context: Context) -> View:
        return Annotated(
            _stage(
                _heading(
                    "Layout follows the content",
                    "As the label wraps, the stack moves the chart down.",
                ),
                _at(
                    Text("Short label").font(_FOLIO_TYPE).foreground_style(MutedColor),
                    54,
                    150,
                ),
                _at(
                    Text("Wrapped label")
                    .font(_FOLIO_TYPE)
                    .foreground_style(MutedColor),
                    500,
                    150,
                ),
                _at(
                    _benchmark_sheet(406, chart_height=112, chart_key="short-chart"),
                    54,
                    178,
                ),
                _at(
                    _benchmark_sheet(
                        406,
                        label="Compile time across all modules in the sample",
                        chart_height=112,
                        chart_key="wrapped-chart",
                    ),
                    500,
                    178,
                ),
                _folio(),
            ),
            Label(
                Anchor("short-chart", RelativePoint.top_right, offset_x=pt(7)),
                Rectangle(fill=AccentColor).frame(width=pt(21), height=pt(1.5)),
                alignment=RelativePoint.left,
            ),
            Label(
                Anchor("wrapped-chart", RelativePoint.top_left, offset_x=pt(-7)),
                Rectangle(fill=AccentColor).frame(width=pt(21), height=pt(1.5)),
                alignment=RelativePoint.right,
            ),
        )


class Build(Slide):
    def timeline(self) -> SlideTimeline:
        return SlideTimeline.steps(2)

    def body(self, context: Context) -> View:
        revealed = context.state["step"] == 1
        display = context.environment[_DISPLAY_FACE]
        body_font = context.environment[BaseFont]
        # The hidden chart still claims its layout space. One click fades in
        # the chart without shifting any of the existing slide elements.
        breakdown = (
            timing_chart()
            .key("timing-breakdown")
            .hidden(when=not revealed)
            .transition(Transition.fade(duration=0.35))
            .frame(width=pt(498), height=pt(218))
        )
        metric = Metric(Text(_METRIC), Text("Total compile time")).style(
            value_font=Typography(display, pt(92), line_height=pt(100)),
            label_font=Typography(body_font, pt(22)),
            spacing=pt(9),
        )
        return _stage(
            _heading(
                "One slide, two states", "Reveal the timing breakdown on advance."
            ),
            _at(metric, 54, 223),
            _at(Text(_TOTALS).foreground_style(MutedColor), 56, 392),
            _at(_box(1, 270, _RULE), 366, 184),
            _at(
                Text("Baseline time by pass").font(Typography(display, pt(23))),
                408,
                184,
            ),
            _at(breakdown, 408, 235),
            _folio(),
        )


class Themes(Slide):
    def body(self, context: Context) -> View:
        return _stage(
            _heading(
                "Same views, different themes",
                "Typography, color, and spacing come from the theme.",
            ),
            _at(
                Text("Clarity").font(_FOLIO_TYPE).foreground_style(MutedColor), 54, 150
            ),
            _at(
                Text("Editorial").font(_FOLIO_TYPE).foreground_style(MutedColor),
                500,
                150,
            ),
            _at(_benchmark_sheet(406, chart_height=115), 54, 178),
            _at(
                _benchmark_sheet(
                    406,
                    paper=EDITORIAL_PAPER,
                    border=Color("#CDB8A5"),
                    chart_height=115,
                ).with_tokens(EditorialTheme().token_overrides()),
                500,
                178,
            ),
            _folio(),
        )


def _selection(font: Font) -> View:
    """A small editable result with the selection handles drawn as shapes."""
    return ZStack(
        _box(166, 96, _DARK_PANEL, border=_DARK_RULE),
        _at(_box(100, 50, _DARK_PANEL, border=_MINT), 33, 23),
        _at(
            Text(_METRIC).font(Typography(font, pt(32))).foreground_style(_LIGHT),
            43,
            28,
        ),
        *(
            _at(_box(6, 6, _MINT), x, y)
            for x, y in ((30, 20), (130, 20), (30, 70), (130, 70))
        ),
        alignment=RelativePoint.top_left,
    ).frame(width=pt(166), height=pt(96))


def _vector_preview() -> View:
    """Draw a simplified vector endpoint using the real timing values."""
    return ZStack(
        _box(166, 96, _DARK_PANEL, border=_DARK_RULE),
        _at(_box(128, 1, _LIGHT_MUTED), 19, 72),
        *(
            _at(
                _box(
                    20, round(elapsed / 2.5), _MINT if name == "Lower" else _DARK_RULE
                ),
                25 + i * 32,
                72 - round(elapsed / 2.5),
            )
            for i, (name, elapsed) in enumerate(_PASSES)
        ),
        alignment=RelativePoint.top_left,
    ).frame(width=pt(166), height=pt(96))


class Export(Slide):
    def body(self, context: Context) -> View:
        body_font = context.environment[BaseFont]
        mono = context.environment[CodeFont]
        display = context.environment[_DISPLAY_FACE]
        heading = Typography(display, pt(32))
        copy = Typography(body_font, pt(21), line_height=pt(27))
        return _stage(
            _at(
                Text("Export your deck").font(_TITLE_TYPE).foreground_style(_LIGHT),
                54,
                51,
            ),
            _at(_selection(display), 54, 144),
            _at(_vector_preview(), 500, 144),
            _at(Text("PowerPoint").font(heading).foreground_style(_LIGHT), 54, 260),
            _at(
                Text("Editable text and shapes,\nwith native build timing.")
                .font(copy)
                .foreground_style(_LIGHT_MUTED),
                54,
                312,
            ),
            _at(Text("SVG").font(heading).foreground_style(_LIGHT), 500, 260),
            _at(
                Text("A vector preview of\nany slide state.")
                .font(copy)
                .foreground_style(_LIGHT_MUTED),
                500,
                312,
            ),
            _at(_box(852, 1, _DARK_RULE), 54, 402),
            _at(
                Text("Run this deck from the checkout")
                .font(_FOLIO_TYPE)
                .foreground_style(_LIGHT_MUTED),
                54,
                424,
            ),
            _at(
                Text("python -m examples.render")
                .font(Typography(mono, pt(23)))
                .foreground_style(_MINT),
                54,
                454,
            ),
            _folio(dark=True),
            background=_DARK,
        )


def showcase_deck() -> Deck:
    return Deck(
        [Cover(), Composition(), Layout(), Build(), Themes(), Export()],
        theme=ClarityTheme(),
        width=pt(_WIDTH),
        height=pt(_HEIGHT),
    )
