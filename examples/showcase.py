"""An illustrated walkthrough of DeckKit's Python API."""

from __future__ import annotations

from dataclasses import dataclass, replace
from textwrap import dedent

from deckkit import Deck
from deckkit.animation import (
    AfterPrevious,
    SlideTimeline,
    TimelineStep,
    Transition,
    Typing,
    WithPrevious,
)
from deckkit.annotations import Anchor, Annotated, Connector
from deckkit.canvas import CanvasContext, CanvasScene, CanvasSize, Line, Stroke
from deckkit.charts import (
    BandScaleSpec,
    BarMark,
    Chart,
    ChartInsets,
    LinearScaleSpec,
    value,
)
from deckkit.citations import Citations, Reference
from deckkit.fonts import Font
from deckkit.geometry import Point, RelativePoint
from deckkit.paint import GradientStop, LinearGradient
from deckkit.themes import (
    AccentColor,
    BaseFont,
    CaptionTextStyle,
    ChartDataLabelTextStyle,
    ChartSecondaryColor,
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
from deckkit.units import fr, pt
from deckkit.variables import Counter
from deckkit.views import (
    Canvas,
    Code,
    CodeEvolution,
    CodeLine,
    CodeSpan,
    Context,
    HStack,
    Rectangle,
    Slide,
    SlideNumber,
    State,
    Text,
    View,
    VStack,
    ZStack,
    unbounded,
)
from deckkit.views.semantic import (
    Diff,
    Figure,
    ItemList,
    Metric,
    Pipeline,
    PipelineStage,
    RowStyle,
    Table,
    TableColumn,
    Terminal,
    TerminalCommand,
    TerminalOutput,
)
from deckkit.views.slides import TitleAndContentSlide

from .themes import EDITORIAL_PAPER, EditorialTheme

_WIDTH, _HEIGHT = 960, 540
_PAPER = Color("#F7F6EF")
_WHITE = Color("#FFFEFA")
_TINT = Color("#E7EFE8")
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
_LABEL_TYPE = DesignToken(
    "showcase.label",
    lambda values: Typography(values[_DISPLAY_FACE], pt(17), line_height=pt(22)),
    value_type=Typography,
)

_PASSES = (("Parse", 38), ("Lower", 72), ("Optimize", 118), ("Emit", 54))
_TIMINGS = tuple((name, ms, 0 if name == "Lower" else ms) for name, ms in _PASSES)
_BASELINE_MS = sum(before for _, before, _ in _TIMINGS)
_IMPROVED_MS = sum(after for _, _, after in _TIMINGS)
_REDUCTION = (_BASELINE_MS - _IMPROVED_MS) / _BASELINE_MS
_METRIC = f"−{_REDUCTION:.0%}"
_LABEL = "Compile time"
_TOTALS = f"{_BASELINE_MS} ms to {_IMPROVED_MS} ms"
_RUN_BEFORE = "passes = load()\nsave(passes)"
_RUN_AFTER = "passes = load()\nif passes:\n    save(passes)"
_EVOLUTION = CodeEvolution.from_text(
    ("initial", _RUN_BEFORE),
    ("guarded", _RUN_AFTER),
)

_CODE_INK = Color("#DCEBE2")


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
            spacing=pt(6),
        ).frame(width=pt(852), alignment=RelativePoint.top_left),
        54,
        38,
    )


def _panel_label(text: str, x: int, y: int = 147) -> View:
    return _at(Text(text).font(_LABEL_TYPE).foreground_style(MutedColor), x, y)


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


def pass_name(row: tuple[str, int]) -> str:
    return row[0]


def duration(row: tuple[str, int]) -> int:
    return row[1]


def pass_color(row: tuple[str, int]) -> DesignToken[Color]:
    return AccentColor if row[0] == "Lower" else ChartSecondaryColor


def timing_chart(rows: tuple[tuple[str, int], ...] = _PASSES) -> Chart:
    """The same baseline series powers every benchmark preview."""
    return Chart(
        BarMark(
            rows,
            x=value("Compiler pass", pass_name),
            y=value("Milliseconds", duration),
            fill=pass_color,
            key=pass_name,
            label=lambda row: f"{row[1]} ms",
        ),
        x_scale=BandScaleSpec(
            domain=tuple(name for name, _ in _PASSES),
            padding_inner=0.37,
            padding_outer=0.08,
        ),
        y_scale=LinearScaleSpec(domain=(0, 153)),
        plot_insets=ChartInsets(top=pt(5), right=pt(2), bottom=pt(0), left=pt(2)),
    )


_BENCHMARK_CHART_TYPE = DesignToken(
    "showcase.benchmark-chart-label",
    lambda values: Typography(values[BaseFont], pt(14)),
    value_type=Typography,
)


def _small_timing_chart() -> Chart:
    return timing_chart().with_tokens(
        {
            ChartTickTextStyle: ChartTickTextStyle.alias(_BENCHMARK_CHART_TYPE),
            ChartDataLabelTextStyle: ChartDataLabelTextStyle.alias(
                _BENCHMARK_CHART_TYPE
            ),
        }
    )


def _benchmark_sheet(
    width: int,
    *,
    paper: Color = _WHITE,
    border: Color = _RULE,
    chart_height: int = 135,
) -> View:
    content_width = pt(width - 44)
    return (
        VStack(
            Metric(Text(_METRIC), Text(_LABEL)).frame(
                width=content_width, alignment=RelativePoint.top_left
            ),
            _small_timing_chart().frame(width=content_width, height=pt(chart_height)),
            spacing=pt(24),
        )
        .padding(pt(22))
        .background(
            Rectangle(fill=paper, stroke=Stroke(border, pt(1)), corner_radius=pt(5))
        )
    )


class Quickstart(TitleAndContentSlide):
    """Match the self-contained first slide in the README."""

    @property
    def title(self) -> Text:
        return Text("Compose a metric and text")

    def content(self, context: Context) -> View:
        return (
            HStack(
                Metric(Text(_METRIC), Text(_LABEL)).style(
                    value_font=Typography(context.environment[_DISPLAY_FACE], pt(86))
                ),
                Text(
                    f"{_BASELINE_MS} ms before\n{_IMPROVED_MS} ms after"
                ).foreground_style(MutedColor),
                alignment="center",
                spacing=pt(110),
            )
            .frame(max_width=unbounded, height=pt(280))
            .background(Rectangle(fill=SurfaceColor, corner_radius=pt(8)))
        )


class Cover(Slide):
    def body(self, context: Context) -> View:
        display = context.environment[_DISPLAY_FACE]
        return _stage(
            _at(
                Text("DeckKit")
                .font(Typography(display, pt(100), line_height=pt(106)))
                .foreground_style(_LIGHT),
                54,
                130,
            ),
            _at(
                Text("Presentations from\nreusable Python views")
                .font(
                    Typography(
                        context.environment[BaseFont], pt(31), line_height=pt(38)
                    )
                )
                .foreground_style(_LIGHT_MUTED),
                59,
                255,
            ),
            _at(_box(410, 301, _DARK_PANEL, border=_DARK_RULE), 510, 107),
            _at(_box(410, 301, _DARK_PANEL, border=_DARK_RULE), 498, 119),
            _at(
                VStack(
                    _benchmark_sheet(410, border=_WHITE),
                    Text("Sample timings used in the demos")
                    .font(_FOLIO_TYPE)
                    .foreground_style(_LIGHT_MUTED),
                    spacing=pt(12),
                ),
                486,
                131,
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
                "Compose views into a reusable panel",
                "VStack places the metric above the chart and sets the gap between them",
            ),
            _panel_label("Python views", 54),
            _panel_label("Rendered result", 542),
            _at(_box(454, 312, _DARK), 54, 178),
            _at(code, 78, 208),
            _at(_benchmark_sheet(364, chart_height=125), 542, 178),
            _folio(),
        )


@dataclass(frozen=True)
class _CodeSlide(Slide):
    """Shared typography and panel treatment for the Python walkthroughs."""

    title: str
    subtitle: str
    source: str
    focus: tuple[str, ...]

    def listing(
        self, context: Context, width: int, size: int, leading: int, min_height: int
    ) -> View:
        lines = [
            CodeLine(
                CodeSpan(
                    line,
                    foreground_style=(
                        AccentColor
                        if line.lstrip().startswith(self.focus)
                        else PrimaryColor
                    ),
                )
            )
            for line in dedent(self.source).strip().splitlines()
        ]
        code = Code(lines[0], *lines[1:]).with_token(
            CodeTextStyle,
            CodeTextStyle.set(
                Typography(
                    context.environment[CodeFont], pt(size), line_height=pt(leading)
                )
            ),
        )
        height = max(min_height, 44 + leading * len(lines))
        return (
            ZStack(
                _box(width, height, _WHITE, border=_RULE),
                _box(4, height, _RULE),
                _at(code, 22, 21),
                alignment=RelativePoint.top_left,
            )
            .frame(width=pt(width), height=pt(height))
            .key("listing")
        )


@dataclass(frozen=True)
class Walkthrough(_CodeSlide):
    """Keep the implementation and its supporting notes visible together."""

    notes: tuple[tuple[str, str], ...]

    def annotations(self, context: Context, width: int) -> tuple[View, ...]:
        display = context.environment[_DISPLAY_FACE]
        body_font = context.environment[BaseFont]
        return tuple(
            VStack(
                Text(heading).font(Typography(display, pt(20))),
                Text(description)
                .font(Typography(body_font, pt(18), line_height=pt(24)))
                .foreground_style(MutedColor),
                spacing=pt(6),
            ).frame(width=pt(width), alignment=RelativePoint.top_left)
            for heading, description in self.notes
        )

    def body(self, context: Context) -> View:
        notes = VStack(*self.annotations(context, 254), spacing=pt(26))
        return _stage(
            _heading(self.title, self.subtitle),
            _at(
                self.listing(context, 568, size=16, leading=21, min_height=220), 54, 153
            ),
            _at(_box(30, 2, Color("#00675B")), 652, 160),
            _at(notes, 652, 176),
            _folio(),
        )


@dataclass(frozen=True)
class Excerpt(Walkthrough):
    """Give a few lines the full width and explain two details below."""

    def body(self, context: Context) -> View:
        notes = HStack(*self.annotations(context, 406), spacing=pt(40))
        return _stage(
            _heading(self.title, self.subtitle),
            _at(
                self.listing(context, 852, size=21, leading=29, min_height=200), 54, 149
            ),
            _at(notes, 54, 395),
            _folio(),
        )


@dataclass(frozen=True)
class CodeWithResult(_CodeSlide):
    """Pair a short excerpt with a live view from the corresponding demo."""

    result_label: str
    result: View
    caption: str

    def body(self, context: Context) -> View:
        return _stage(
            _heading(self.title, self.subtitle),
            _panel_label("Python", 54),
            _panel_label(self.result_label, 528),
            _at(
                self.listing(context, 458, size=19, leading=28, min_height=248), 54, 183
            ),
            _at(self.result, 528, 183),
            _at(
                Text(self.caption)
                .font(Typography(context.environment[BaseFont], pt(20)))
                .foreground_style(MutedColor),
                54,
                450,
            ),
            _folio(),
        )


def _result_panel(view: View) -> View:
    return view.frame(width=pt(378), height=pt(248)).background(
        _box(378, 248, _WHITE, border=_RULE)
    )


def show_saving(ms: int) -> str:
    return str(ms) if ms else "—"


_PASS_COLUMN = TableColumn("Compiler pass", lambda row: row[0], width=fr(1.5))
_SAVED_COLUMN = TableColumn(
    "Saved (ms)", lambda row: row[1] - row[2], format=show_saving, width=fr(1)
)


_TRANSCRIPT = (
    TerminalCommand("python benchmark.py"),
    TerminalOutput(f"{_IMPROVED_MS} ms total", role="success"),
    TerminalCommand("cat summary.txt"),
    TerminalOutput(f"{_BASELINE_MS - _IMPROVED_MS} ms saved"),
)


_QUICKSTART_CODE = Walkthrough(
    "Build the quickstart slide",
    "HStack arranges the content inside a title-and-content template",
    r"""
    metric = Metric(Text("−26%"), Text("Compile time"))
    metric = metric.style(value_font=Typography(
        Font("Source Sans 3", "bold"), pt(86)
    ))
    timings = Text("282 ms before\n210 ms after")
    timings = timings.foreground_style(MutedColor)
    row = HStack(metric, timings,
                 alignment="center", spacing=pt(110))
    panel = row.frame(max_width=unbounded, height=pt(280))
    panel = panel.background(Rectangle(
        fill=SurfaceColor, corner_radius=pt(8)
    ))
    slide = TitleAndContentSlide.of(
        "Compose a metric and text", panel
    )
    """,
    ("metric = Metric", "row = HStack", "slide = TitleAndContentSlide"),
    (
        ("Set the hierarchy", "Size the metric independently of the two timing lines."),
        (
            "Use the template",
            "The frame centers the row on its panel. The slide template adds the title and margins.",
        ),
    ),
)

_CHART_CODE = CodeWithResult(
    "Turn rows into bars",
    "Each row pairs a compiler pass with its duration in milliseconds",
    """
    chart = Chart(BarMark(
        rows,
        x=value("Pass", lambda r: r[0]),
        y=value("Time", lambda r: r[1]),
        fill=pass_color,
        label=lambda r: f"{r[1]} ms",
    ))
    """,
    ("fill=", "label="),
    "Baseline time by pass",
    _result_panel(
        timing_chart()
        .with_tokens(
            {
                ChartTickTextStyle: ChartTickTextStyle.transform(
                    lambda values: Typography(values[BaseFont], pt(17))
                ),
                ChartDataLabelTextStyle: ChartDataLabelTextStyle.transform(
                    lambda values: Typography(values[_DISPLAY_FACE], pt(18))
                ),
            }
        )
        .frame(width=pt(366), height=pt(214))
    ),
    "The pass_color function highlights Lower. Each label includes the unit.",
)

_TABLE_CODE = CodeWithResult(
    "Calculate the savings in a column",
    "Each row holds a pass name, its original time and its new time",
    """
    saved = TableColumn(
        "Saved (ms)",
        lambda r: r[1] - r[2],
        format=show_saving, width=fr(1),
    )
    table = Table(rows, pptx="native",
                  columns=(name, saved))
    """,
    ("lambda r:", "format=", "table ="),
    "Savings by pass",
    _result_panel(
        Table(_TIMINGS, columns=(_PASS_COLUMN, _SAVED_COLUMN), pptx="native")
        .style(alternate_row=RowStyle(background=_TINT))
        .frame(width=pt(330))
    ),
    "The formatter shows a dash for zero. PowerPoint keeps the table editable.",
)

_PIPELINE_CODE = Walkthrough(
    "Add a custom path to a pipeline",
    "Pipeline connects the stages and Canvas draws the dashed branch",
    """
    gap = pt(26)
    stages = [PipelineStage(Text(row[0])) for row in rows]
    pipeline = Pipeline(*stages).style(spacing=gap)
    def cached_route(context, size):
        stage = (size.width - 3 * gap) / 4
        start = stage / 2
        end = start + 2 * (stage + gap)
        h = size.height
        d = Stroke(AccentColor, pt(2), dash=(pt(5), pt(4)))
        return CanvasScene(
            Line(Point(start, pt(0)), Point(start, h), d),
            Line(Point(start, h), Point(end, h), d),
            Line(Point(end, h), Point(end, pt(0)), d),
        )
    bypass = Canvas(cached_route)
    """,
    ("pipeline = Pipeline", "return CanvasScene", "bypass = Canvas"),
    (
        (
            "Connect the stages",
            "Pipeline joins each stage to the next. The slide gives all four boxes equal widths.",
        ),
        (
            "Draw in the allocated space",
            "Canvas supplies its measured size. The drawing uses that width to align the path with Parse and Optimize.",
        ),
    ),
)

_LAYOUT_CODE = Walkthrough(
    "Let the stack place the chart",
    "Add a rule at the top of each chart and connect the two edges",
    """
    def card(label, key):
        metric = Metric(Text("−26%"), Text(label))
        rule = Rectangle(fill=AccentColor)
        chart = timing_chart().frame(
            width=pt(350), height=pt(113)
        ).overlay(rule.frame(height=pt(2)),
                  alignment=RelativePoint.top).key(key)
        return VStack(metric.frame(width=pt(350)), chart,
                      spacing=pt(21))
    a = card("Compile time", "short-chart")
    b = card(long_label, "wrapped-chart")
    dash = Stroke(AccentColor, pt(2.3), dash=(pt(5), pt(3)))
    view = Annotated(HStack(a, b), Connector(
        Anchor("short-chart", RelativePoint.top_right),
        Anchor("wrapped-chart", RelativePoint.top_left),
        stroke=dash))
    """,
    (").overlay", "return VStack", "Anchor("),
    (
        (
            "Change the label",
            "The extra line makes the metric taller. The stack keeps the gap above the chart at 21 pt.",
        ),
        (
            "Connect the chart edges",
            "The rules mark the tops of the charts. The dashed arrow follows those edges as the label wraps.",
        ),
    ),
)

_BUILD_CODE = Walkthrough(
    "Give one click a timed sequence",
    "Add each bar against a fixed scale, then reveal the takeaway",
    """
    stagger = WithPrevious(0.17)
    timeline = SlideTimeline(State(shown=0), (
        TimelineStep(State(shown=1)),
        *(TimelineStep(State(shown=n), trigger=stagger)
          for n in (2, 3, 4)),
        TimelineStep(State(shown=5),
                     trigger=AfterPrevious(0.14)),
    ))
    shown = context.state["shown"]
    chart = timing_chart(rows[:shown]).transition(
        Transition.fade(0.34)
    )
    note = Text("72 ms saved by skipping Lower")
    note = note.transition(Transition.fade(0.25))
    takeaway = note if shown == 5 else None
    """,
    ("TimelineStep(", "trigger=", "chart = timing_chart", "takeaway ="),
    (
        (
            "Stagger the bars",
            "The first bar starts on click. Each WithPrevious step adds one more bar 170 ms later, while the earlier bars can still be fading in.",
        ),
        (
            "Keep the chart steady",
            "The chart keeps all four categories in its scale from the start. AfterPrevious waits for the last bar before showing the saving.",
        ),
    ),
)

_EVOLUTION_CODE = Walkthrough(
    "Select a code version on each click",
    "The listing and terminal read the same authored slide states",
    r"""
    versions = CodeEvolution.from_text(
        ("initial", "passes = load()\nsave(passes)"),
        ("guarded", "passes = load()\nif passes:\n"
                    "    save(passes)"),
    )
    timeline = SlideTimeline.advance_through(
        State(version="initial", focus=1, entries=0),
        State(version="guarded", focus=2, entries=2),
        State(version="guarded", focus=3, entries=4),
    )
    state = context.state
    listing = versions.at(state["version"],
                          focus_line=state["focus"])
    panel = Terminal(listing).style(chrome="none")
    """,
    ("State(", "listing = versions.at"),
    (
        (
            "Insert and move lines",
            "The first click adds the guard and moves the matching save call into its indented position.",
        ),
        (
            "Advance the focus",
            "The second click keeps the guarded version and moves the focus from line 2 to line 3.",
        ),
    ),
)

_REPLAY_CODE = CodeWithResult(
    "Type commands and reveal output",
    "Each click adds a command and its output to the transcript",
    """
    console = Terminal(
        *entries,
        visible_entries=state["entries"],
    ).replay(
        typing=Typing(interval=0.065),
        output_delay=0.32,
    )
    """,
    ("visible_entries=", "typing=", "output_delay="),
    "After two clicks",
    Terminal(*_TRANSCRIPT, width=pt(378), height=pt(248)).style(
        padding=pt(19),
        background=_DARK,
        entry_spacing=pt(3),
    ),
    "Replay types one character every 65 ms and waits 320 ms before showing the output.",
)

_DIFF_CODE = Excerpt(
    "Build a diff from two strings",
    "Reuse the initial and guarded versions of the listing",
    """
    diff = Diff.from_text(
        before, after,
        layout="split", width=pt(852),
    )
    diff = diff.style(show_hunk_headers=False)
    """,
    ('layout="split"', "diff = diff.style"),
    (
        (
            "Compare the versions",
            "A split layout lines up the original and updated code in two columns.",
        ),
        (
            "Hide the line ranges",
            "Keep the plus and minus signs to show which lines changed.",
        ),
    ),
)

_THEME_CODE = Excerpt(
    "Restyle one copy of a view",
    "Place two copies of the same benchmark side by side",
    """
    editorial = EditorialTheme().token_overrides()
    comparison = HStack(
        report,
        report.with_tokens(editorial),
        spacing=pt(24),
    )
    """,
    ("editorial =", "report.with_tokens"),
    (
        (
            "Inherit the deck theme",
            "The left copy uses the deck’s Clarity colors and typography.",
        ),
        (
            "Override one subtree",
            "The right copy applies Editorial to both the metric and the chart.",
        ),
    ),
)

_REFERENCES_CODE = Walkthrough(
    "Generate the marker, caption, and footer",
    "Use the same source key and figure occurrence wherever they appear",
    """
    sources = Citations({"benchmark": Reference(
        "Illustrative compiler timings",
        authors=("DeckKit showcase",),
    )})
    cite = sources.cite("benchmark")
    claim = HStack(Text("from 282 ms to 210 ms."), cite,
                   alignment="first_baseline")
    footer = sources.bibliography()
    folio = SlideNumber()
    baseline = Counter().occurrence("baseline")
    chart = Figure(timing_chart(), number=baseline,
                   caption=Text("— Baseline time by pass"))
    link = baseline.label(
        format=lambda n: f"See Figure {n} for details."
    )
    """,
    (
        "cite = sources.cite",
        "footer = sources.bibliography",
        "folio = SlideNumber",
        "baseline = Counter",
        "link = baseline",
    ),
    (
        (
            "Cite on first use",
            "The inline marker points to the formatted source in the footer.",
        ),
        (
            "Refer to a figure",
            "The caption and sentence share a figure occurrence. SlideNumber() supplies the page folio.",
        ),
    ),
)

_EXPORT_CODE = Excerpt(
    "Export the same build in four formats",
    "Save the finished chart or replay the full sequence",
    """
    deck = Deck([Build()], theme=ClarityTheme())
    deck.write_pptx("benchmark.pptx")
    deck.write_svg("benchmark.svg", slide=1, step=5,
                   embed_fonts=True)
    deck.write_png("benchmark.png", slide=1, step=5)
    deck.write_gif("benchmark.gif", slide=1, click_hold=1)
    """,
    ("deck.write_svg", "embed_fonts=", "deck.write_png"),
    (
        (
            "Capture the last step",
            "Step 5 gives SVG and PNG the finished chart, including the takeaway.",
        ),
        (
            "Keep the timing",
            "PowerPoint waits for a click. The GIF pauses for a second before the reveal.",
        ),
    ),
)


class Layout(Slide):
    def body(self, context: Context) -> View:
        def card(label: str, key: str) -> View:
            width = pt(350)
            metric = Metric(Text(_METRIC), Text(label)).style(
                value_font=Typography(
                    context.environment[_DISPLAY_FACE], pt(50), line_height=pt(64)
                ),
                label_font=Typography(
                    context.environment[BaseFont], pt(21), line_height=pt(27)
                ),
            )
            chart = (
                _small_timing_chart()
                .frame(width=width, height=pt(113))
                .overlay(
                    Rectangle(fill=AccentColor).frame(height=pt(2)),
                    alignment=RelativePoint.top,
                )
                .key(key)
            )
            return (
                VStack(
                    metric.frame(width=width, alignment=RelativePoint.top_left),
                    chart,
                    spacing=pt(21),
                )
                .padding(pt(18))
                .background(Rectangle(fill=_WHITE, stroke=Stroke(_RULE, pt(1))))
            )

        long_label = "Compile time across every module in the benchmark"
        return Annotated(
            _stage(
                _heading(
                    "A longer label moves the chart down",
                    "Both stacks use the same width and spacing. The second label takes one extra line.",
                ),
                _panel_label("One line", 54),
                _panel_label("Two lines", 520),
                _at(card(_LABEL, "short-chart"), 54, 180),
                _at(card(long_label, "wrapped-chart"), 520, 180),
                _folio(),
            ),
            Connector(
                Anchor("short-chart", RelativePoint.top_right),
                Anchor("wrapped-chart", RelativePoint.top_left),
                stroke=Stroke(AccentColor, pt(2.3), dash=(pt(5), pt(3))),
            ),
        )


_PIPELINE_GAP = pt(26)


def _cached_route(_context: CanvasContext, size: CanvasSize) -> CanvasScene:
    stage_width = (size.width - 3 * _PIPELINE_GAP) / 4
    start = stage_width / 2
    end = start + 2 * (stage_width + _PIPELINE_GAP)
    stroke = Stroke(AccentColor, pt(2), dash=(pt(5), pt(4)))
    return CanvasScene(
        Line(Point(start, pt(0)), Point(start, size.height), stroke),
        Line(Point(start, size.height), Point(end, size.height), stroke),
        Line(Point(end, size.height), Point(end, pt(0)), stroke),
    )


class TimingsAndPipeline(Slide):
    def body(self, context: Context) -> View:
        accent = context.environment[AccentColor]
        pipeline = Pipeline(
            *(
                PipelineStage(
                    Text(name).frame(width=pt(78), alignment=RelativePoint.center)
                ).style(
                    padding=pt(8),
                    background=_TINT if name == "Lower" else _WHITE,
                    stroke=Stroke(accent if name == "Lower" else _RULE, pt(1)),
                )
                for name, _ in _PASSES
            )
        ).style(spacing=_PIPELINE_GAP)
        return _stage(
            _heading(
                "Pair a bar chart with a pipeline",
                "Map the sample timings to bars and draw a custom branch between stages",
            ),
            _panel_label("Baseline time by pass", 54),
            _at(_box(330, 240, _WHITE, border=_RULE), 54, 181),
            _at(
                _small_timing_chart().frame(width=pt(294), height=pt(184)),
                72,
                207,
            ),
            _panel_label("Compiler pipeline", 430),
            _at(_box(476, 240, _WHITE, border=_RULE), 430, 181),
            _at(pipeline.frame(height=pt(46)), 441, 234),
            _at(Canvas(_cached_route).frame(width=pt(454), height=pt(46)), 441, 280),
            _at(
                Text("Dashed Canvas path from Parse to Optimize")
                .font(CaptionTextStyle)
                .foreground_style(AccentColor),
                451,
                345,
            ),
            _folio(),
        )


class TimingsTable(Slide):
    def body(self, context: Context) -> View:
        bold = context.environment[_DISPLAY_FACE]
        rule = Stroke(AccentColor, pt(1.5))

        def style_row(
            row: tuple[str, int, int], index: int, base: RowStyle
        ) -> RowStyle:
            if row[0] == "Total":
                return replace(base, rule_above=rule, font=Typography(bold, pt(24)))
            if row[1] != row[2]:
                return replace(
                    base,
                    background=_TINT,
                    foreground=AccentColor,
                    font=Typography(bold, pt(23)),
                )
            return base

        table = Table(
            (*_TIMINGS, ("Total", _BASELINE_MS, _IMPROVED_MS)),
            columns=(
                _PASS_COLUMN,
                TableColumn("Before (ms)", lambda row: row[1], width=fr(1)),
                TableColumn("After (ms)", lambda row: row[2], width=fr(1)),
                _SAVED_COLUMN,
            ),
            pptx="native",
            row_style=style_row,
        ).style(
            header=RowStyle(
                font=Typography(bold, pt(19)),
                foreground=MutedColor,
                vertical_padding=pt(10),
                rule_below=rule,
            ),
            body=RowStyle(
                font=Typography(context.environment[BaseFont], pt(23)),
                vertical_padding=pt(10),
            ),
        )
        return _stage(
            _heading(
                "Compare timings in a native table",
                f"Skipping Lower saves {_BASELINE_MS - _IMPROVED_MS} ms. The other three passes take the same time.",
            ),
            _at(table.frame(width=pt(852)), 54, 154),
            _folio(),
        )


class Build(Slide):
    def timeline(self) -> SlideTimeline:
        return SlideTimeline(
            State(shown=0),
            (
                TimelineStep(State(shown=1)),
                *(
                    TimelineStep(State(shown=count), trigger=WithPrevious(0.17))
                    for count in range(2, len(_PASSES) + 1)
                ),
                TimelineStep(State(shown=5), trigger=AfterPrevious(0.14)),
            ),
        )

    def body(self, context: Context) -> View:
        shown = context.state["shown"]
        display = context.environment[_DISPLAY_FACE]
        body_font = context.environment[BaseFont]
        breakdown = (
            timing_chart(_PASSES[:shown])
            .key("timing-breakdown")
            .transition(Transition.fade(duration=0.34))
            .frame(width=pt(500), height=pt(181))
        )
        metric = Metric(
            Text(_METRIC), Text("Total compile time").foreground_style(_LIGHT)
        ).style(
            value_font=Typography(display, pt(92), line_height=pt(100)),
            label_font=Typography(body_font, pt(22)),
            value_color=_MINT,
            spacing=pt(9),
        )
        takeaway = (
            Text(f"{_BASELINE_MS - _IMPROVED_MS} ms saved by skipping Lower")
            .font(_LABEL_TYPE)
            .foreground_style(AccentColor)
            .padding(pt(6))
            .frame(width=pt(500), alignment=RelativePoint.left)
            .background(Rectangle(fill=_TINT, corner_radius=pt(4)))
            .transition(Transition.fade(0.25))
            .key("cache-saving")
        )
        return _stage(
            _heading(
                "Stagger a chart reveal on one click",
                "Advance once to fade in four bars in sequence, followed by the callout",
            ),
            _at(_box(284, 300, _COVER_GROUND), 54, 154),
            _at(metric, 80, 198),
            _at(_box(232, 1, _DARK_RULE), 80, 357),
            _at(Text(_TOTALS).foreground_style(_LIGHT_MUTED), 80, 377),
            _at(_box(548, 300, _WHITE, border=_RULE), 358, 154),
            _at(
                Text("Baseline time by pass").font(Typography(display, pt(23))),
                382,
                174,
            ),
            _at(breakdown, 382, 210),
            *((_at(takeaway, 382, 405),) if shown == 5 else ()),
            _folio(),
        )


class CodeAndTerminal(Slide):
    """Show the code edit and terminal replay on the same presenter advances."""

    def timeline(self) -> SlideTimeline:
        return SlideTimeline.advance_through(
            State(version="initial", focus=1, entries=0),
            State(version="guarded", focus=2, entries=2),
            State(version="guarded", focus=3, entries=4),
        )

    def body(self, context: Context) -> View:
        state = context.state
        mono = Typography(context.environment[CodeFont], pt(22), line_height=pt(32))
        listing = Terminal(
            _EVOLUTION.at(state["version"], focus_line=state["focus"]),
            width=pt(414),
            height=pt(228),
        ).style(
            chrome="none",
            typography=mono,
            padding=pt(19),
            background=_TINT,
            foreground=PrimaryColor,
        )
        console = (
            Terminal(
                *_TRANSCRIPT,
                width=pt(414),
                height=pt(228),
                visible_entries=state["entries"],
            )
            .style(
                typography=mono,
                padding=pt(19),
                background=_DARK,
                entry_spacing=pt(3),
            )
            .replay(typing=Typing(interval=0.065), output_delay=0.32)
        )
        return _stage(
            _heading(
                "Animate code and terminal output together",
                "Advance twice to step through the listing and replay both commands",
            ),
            _panel_label("Code evolution", 54, 157),
            _panel_label("Terminal replay", 492, 157),
            _at(listing, 54, 191),
            _at(console, 492, 191),
            _folio(),
        )


class CodeDiff(Slide):
    def body(self, context: Context) -> View:
        diff = Diff.from_text(
            _RUN_BEFORE,
            _RUN_AFTER,
            layout="split",
            width=pt(852),
        ).style(
            typography=Typography(context.environment[CodeFont], pt(22)),
            padding=pt(20),
            row_padding=pt(5),
            background=_WHITE,
            show_hunk_headers=False,
        )
        changes = ItemList(
            "The minus sign marks the original call.",
            "Plus signs mark the two new lines.",
            ordered=True,
        )
        return _stage(
            _heading(
                "Show both code versions in a split diff",
                "Reuse the source strings from the animated listing",
            ),
            _panel_label("Before", 74),
            _panel_label("After", 514),
            _at(diff, 54, 181),
            _at(changes, 62, 374),
            _folio(),
        )


class Themes(Slide):
    def body(self, context: Context) -> View:
        return _stage(
            _heading(
                "Same views, different themes",
                "Typography, color, and spacing come from the theme",
            ),
            _panel_label("Clarity", 54),
            _panel_label("Editorial", 500),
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


class References(Slide):
    def body(self, context: Context) -> View:
        sources = Citations(
            {
                "benchmark": Reference(
                    "Illustrative compiler timings", authors=("DeckKit showcase",)
                )
            }
        )
        baseline = Counter().occurrence("baseline")
        bold = context.environment[_DISPLAY_FACE]
        body = context.environment[BaseFont]
        claim = VStack(
            Text("Compile time fell").font(Typography(bold, pt(23))),
            Text(f"{_REDUCTION:.0%}")
            .font(Typography(bold, pt(66), line_height=pt(84)))
            .foreground_style(AccentColor),
            HStack(
                Text(f"from {_TOTALS}.").font(Typography(body, pt(21))),
                sources.cite("benchmark").foreground_style(AccentColor),
                alignment="first_baseline",
                spacing=pt(6),
            ),
            baseline.label(format=lambda n: f"See Figure {n} for details.")
            .font(Typography(body, pt(20)))
            .foreground_style(MutedColor),
            spacing=pt(6),
        )
        chart = Figure(
            timing_chart().frame(width=pt(480), height=pt(187)),
            caption=Text("— Baseline time by pass"),
            number=baseline,
        )
        return _stage(
            _heading(
                "Link a claim to its source",
                "DeckKit numbers the citation and the figure as they appear.",
            ),
            _at(_box(852, 275, _WHITE, border=_RULE), 54, 148),
            _at(claim.frame(width=pt(276), alignment=RelativePoint.top_left), 80, 184),
            _at(chart, 396, 177),
            _at(_box(852, 42, _TINT), 54, 447),
            _at(_box(3, 42, Color("#00675B")), 54, 447),
            _at(
                sources.bibliography()
                .font(CaptionTextStyle)
                .foreground_style(AccentColor),
                70,
                455,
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
            _at(_vector_preview(), 352, 144),
            _at(_box(166, 96, _DARK_PANEL, border=_DARK_RULE), 670, 144),
            _at(_box(166, 96, _DARK_PANEL, border=_DARK_RULE), 660, 153),
            _at(_vector_preview(), 650, 162),
            _at(Text("PowerPoint").font(heading).foreground_style(_LIGHT), 54, 260),
            _at(
                Text("Editable text and shapes,\nwith native build timing.")
                .font(copy)
                .foreground_style(_LIGHT_MUTED),
                54,
                312,
            ),
            _at(Text("SVG / PNG").font(heading).foreground_style(_LIGHT), 352, 260),
            _at(
                Text("A still of any\nslide state.")
                .font(copy)
                .foreground_style(_LIGHT_MUTED),
                352,
                312,
            ),
            _at(Text("GIF").font(heading).foreground_style(_LIGHT), 650, 260),
            _at(
                Text("A slide's builds\nplayed in a loop.")
                .font(copy)
                .foreground_style(_LIGHT_MUTED),
                650,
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
        [
            Cover(),
            Quickstart(),
            _QUICKSTART_CODE,
            Composition(),
            Layout(),
            _LAYOUT_CODE,
            Themes(),
            _THEME_CODE,
            TimingsAndPipeline(),
            _CHART_CODE,
            _PIPELINE_CODE,
            TimingsTable(),
            _TABLE_CODE,
            References(),
            _REFERENCES_CODE,
            Build(),
            _BUILD_CODE,
            CodeAndTerminal(),
            _EVOLUTION_CODE,
            _REPLAY_CODE,
            CodeDiff(),
            _DIFF_CODE,
            _EXPORT_CODE,
            Export(),
        ],
        theme=ClarityTheme(),
        width=pt(_WIDTH),
        height=pt(_HEIGHT),
    )
