"""Static API contract checks, run by mypy rather than pytest."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import auto
from typing import Callable, Optional, Union

from typing_extensions import assert_type

from deckkit import CompiledDeck, CompiledSlide, CompiledView, Compiler, Deck
from deckkit.animation import (
    Animation,
    SlideTimeline,
    StepEnum,
    TimelineStep,
)
from deckkit.annotations import (
    Anchor,
    Annotated,
    Beside,
    BesidePath,
    Connector,
    InlinePath,
    Label,
    Orthogonal,
    PathAnchor,
    Polyline,
)
from deckkit.canvas import CanvasElement, CanvasItem, Stroke
from deckkit.charts import (
    Axis,
    BandScale,
    BandScaleSpec,
    BarMark,
    Chart,
    DataLabel,
    IntervalMark,
    Legend,
    LineMark,
    LineSegment,
    LogScale,
    LogScaleSpec,
    MarkLayout,
    OrdinalScale,
    OrdinalScaleSpec,
    PlotAnchor,
    PlotFraction,
    PlotPoint,
    PointMark,
    RuleMark,
    SeriesKeys,
    Value,
    value,
)
from deckkit.drawables import Drawable
from deckkit.fonts import Font
from deckkit.geometry import Bounds, Point, RelativePoint
from deckkit.graphs import (
    Align,
    Automatic,
    Distributed,
    Edge,
    EdgeEndpoint,
    ExplicitLayout,
    Graph,
    GraphLayout,
    GraphLayoutContext,
    GraphLayoutResult,
    LayeredLayout,
    LayerGap,
    LayerOrder,
    LayoutEdge,
    NodeGeometry,
    NodeGroup,
    Port,
    SameLayer,
    TreeLayout,
)
from deckkit.identity import ViewIdentity
from deckkit.inspection import (
    AlternativeFitDecision,
    AnchorComparison,
    BuildComparison,
    ChangeKind,
    ComparisonOverlay,
    ConstraintFailure,
    DeckInspection,
    Diagnostics,
    FitAssessment,
    FitDecision,
    FontFitDecision,
    LayoutNode,
    LayoutOverlay,
    LayoutSelector,
    LayoutSnapshot,
    MeasurementRequest,
    MeasurementResult,
    MeasurementStats,
    MeasurementTrace,
    PlacementComparison,
    SceneInspection,
    SizeDerivation,
    SizeExpression,
    SlideInspection,
    StabilityCheck,
    for_each,
    minimum_font_size,
    stable,
    stable_anchor,
    stable_bounds,
    stable_fitted_font_size,
    stable_font_size,
    stable_position,
)
from deckkit.layout import (
    AnchorGeometry,
    DeclaresDependencies,
    DeclaresPreferences,
    DeclaresRelationships,
    Layout,
    LayoutChild,
    LayoutChildInfo,
    LayoutContext,
    LayoutDependencies,
    LayoutDimension,
    LayoutExports,
    LayoutOccurrence,
    LayoutPlan,
    LayoutRect,
    LayoutRejection,
    LayoutResult,
    LayoutSize,
    LayoutTraits,
    LayoutValueKey,
    LayoutValues,
    LocalAnchor,
    Measurement,
    ProposedSize,
    ResolvedPlacement,
    SharedWidth,
    dependencies_of,
    preferences_of,
    relationships_of,
)
from deckkit.layout.policies import (
    BinarySearch,
    FitSelection,
    FlexWeight,
    select_first_fitting,
    select_largest_fitting,
)
from deckkit.themes import (
    AccentColor,
    BaseFont,
    Color,
    DesignToken,
    SpanStyle,
    Theme,
    TitleTextStyle,
    TokenOverrides,
    Typography,
)
from deckkit.units import FractionalWidth, Length, cm, fr, inch, pt
from deckkit.views import (
    Code,
    CodeChangeSide,
    CodeComparison,
    CodeDocument,
    CodeEditUnit,
    CodeEvolution,
    CodeFormat,
    CodeHighlighter,
    CodeLine,
    CodeSelection,
    CodeSpan,
    CompositeView,
    Context,
    EdgeInsets,
    FontSizeGroup,
    FontSizeRange,
    FontSizeSet,
    Grid,
    GridCell,
    GridRow,
    HStack,
    LayoutView,
    LineBand,
    Outline,
    PygmentsHighlighter,
    Rectangle,
    Selection,
    Slide,
    State,
    Text,
    TextLine,
    TextRange,
    TextSelection,
    TextSpan,
    Underline,
    Variants,
    View,
    ViewThatFits,
)
from deckkit.views.semantic import (
    BulletGraph,
    Card,
    CellStyle,
    CodeBlock,
    EstimateInterval,
    ItemList,
    ListItem,
    Metric,
    MetricGroup,
    Pill,
    Pipeline,
    PipelineStage,
    Sparkline,
    Table,
    TableColumn,
)
from deckkit.views.slides import SectionSlide, SlideWithMargins, TitledSlide


class CustomLayout(DeclaresDependencies, DeclaresRelationships, DeclaresPreferences):
    def preferences(self, children: Sequence[LayoutOccurrence]) -> LayoutValues:
        values = children[0].traits.preferences
        assert_type(values.get(FlexWeight), Optional[float])
        return values.with_value(FlexWeight, 2)

    def relationships(
        self, children: Sequence[LayoutOccurrence]
    ) -> Sequence[SharedWidth]:
        return ()

    def dependencies(self, children: Sequence[LayoutChildInfo]) -> LayoutDependencies:
        child = children[0]
        assert_type(child.traits, LayoutTraits)
        assert_type(child.occurrence.traits, LayoutTraits)
        assert_type(child.occurrence, LayoutOccurrence)
        assert_type(child.dependencies, LayoutDependencies)
        return LayoutDependencies.combining(children)

    def measure(
        self,
        constraints: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        child = children[0]
        assert_type(child.probe(constraints), Union[Measurement, LayoutRejection])
        measured = child.measure(constraints)
        assert_type(measured, Measurement)
        assert_type(measured.result, LayoutResult)
        assert_type(measured.child.occurrence, LayoutOccurrence)
        assert_type(measured.child.traits, LayoutTraits)
        assert_type(measured.place().resolve(), ResolvedPlacement)
        count = LayoutValueKey("count", int)
        assert_type(measured.values.with_value(count, 3), LayoutValues)
        assert_type(measured.values.require(count), int)
        assert_type(measured.values.get(count), Optional[int])
        anchors = LayoutExports(
            anchors={
                "tag": LocalAnchor(measured.result.bounds),
                "missing": LocalAnchor(None),
            }
        )
        assert_type(anchors.anchors["tag"], LocalAnchor)
        assert_type(measured.size, LayoutSize)
        assert_type(measured.geometry.allocation, LayoutRect)
        assert_type(measured.geometry.fitting, LayoutRect)
        assert_type(constraints.length("height"), Optional[Length])
        assert_type(measured.allocation.width, LayoutDimension)
        assert_type(constraints.dimension("width"), Optional[LayoutDimension])
        assert_type(constraints.remaining(width=measured.size.width), ProposedSize)
        assert_type(
            select_first_fitting(children, constraints), FitSelection[ViewIdentity]
        )
        assert_type(
            select_largest_fitting([1, 2], child, constraints, strategy=BinarySearch()),
            FitSelection[int],
        )
        return LayoutPlan.box(measured.width, measured.height, (measured.place(),))


@dataclass(frozen=True, init=False)
class CustomLayoutView(LayoutView):
    policy: Layout

    def __init__(self, policy: Layout, *children: View | None) -> None:
        object.__setattr__(self, "policy", policy)
        super().__init__(*children)

    def resolve_layout(self, lookup: Callable[[str], ViewIdentity]) -> Layout:
        return self.policy


CustomEnvironmentValue = DesignToken[int]("custom.environment-value", lambda values: 0)


class CustomView(CompositeView):
    forwarded_layout_preferences = (FlexWeight,)

    def body(self, context: Context) -> View:
        assert_type(context.environment.theme, Theme)
        return Text("Typed composition")


class CustomSlide(Slide):
    def timeline(self) -> SlideTimeline:
        return SlideTimeline.steps(2)

    def body(self, context: Context) -> View:
        return Text("Slide")


def data_steps(state: State, values: Sequence[str]) -> None:
    steps = StepEnum.from_values("Versions", values)
    assert_type(steps, type[StepEnum])
    step = steps.current(state)
    assert_type(step, StepEnum)
    assert_type(step >= steps(values[0]), bool)
    assert_type(step.latest({steps(values[0]): 1}), int)


class QuizSlide(Slide):
    class Quiz(StepEnum):
        QUESTION = auto()
        ANSWER = auto()

    def timeline(self) -> SlideTimeline:
        return self.Quiz.timeline(overrides={self.Quiz.ANSWER: TimelineStep(State())})

    def body(self, context: Context) -> View:
        step = self.Quiz.current(context.state)
        assert_type(self.timeline().advance_count, int)
        assert_type(step, QuizSlide.Quiz)
        assert_type(step.index, int)
        assert_type(step >= self.Quiz.ANSWER, bool)
        assert_type(step.latest({self.Quiz.QUESTION: 1}), int)
        status = Variants(
            {self.Quiz.QUESTION: "Question", self.Quiz.ANSWER: "Answer"},
            selection=step,
        )
        assert_type(status, Variants[QuizSlide.Quiz])
        assert_type(status.selection, QuizSlide.Quiz)
        return status


class Summary(TitledSlide):
    title = "Summary"

    def content(self, context: Context) -> str:
        return "Ready"


class Heading(TitledSlide):
    @property
    def title(self) -> View:
        return Text("Results")


def check_api(compiler: Compiler) -> None:
    assert_type(compiler.environment[CustomEnvironmentValue], int)
    custom_spacing = DesignToken[Length]("custom.spacing", lambda values: pt(4))
    assert_type(compiler.environment[custom_spacing], Length)
    assert_type(compiler.environment[BaseFont], Font)
    text = (
        Text("Hello").font(TitleTextStyle).padding().frame(width=pt(100)).key("title")
    )
    assert_type(text, View)
    assert_type(Text("    code", flow="verbatim"), Text)
    assert_type(
        ViewThatFits(Code("x"), "short", axes="width", measurement="ideal"),
        ViewThatFits,
    )
    assert_type(
        FontSizeGroup(Code("x").fit_font(), sizes=(pt(10), pt(14))), FontSizeGroup
    )
    assert_type(Code("x").fit_font(FontSizeRange(pt(10), pt(14))), View)
    assert_type(FontSizeSet((pt(12), pt(10)))[0], Length)
    assert_type(Code("x").fit_font(minimum=pt(10), maximum=pt(14)), View)
    assert_type(Text("a").reserve_size("abc", Text("b"), axes="height"), View)
    assert_type(Variants({"a": Text("one"), "b": "two"}, selection="a"), Variants[str])
    assert_type(Variants({1: Code("x")}, selection=1, reserve="width"), Variants[int])
    assert_type(Variants({1: "A"}, selection=1, reserve=None).selection, int)
    assert_type(
        Text(
            TextLine(
                TextSpan("def", style=SpanStyle(foreground=AccentColor)),
                TextSpan(" greet(name):"),
            ),
            flow="verbatim",
        ),
        Text,
    )
    assert_type(
        Text("Custom").with_token(
            CustomEnvironmentValue, CustomEnvironmentValue.set(1)
        ),
        Text,
    )
    assert_type(
        Text("Themed").with_token(custom_spacing, custom_spacing.set(pt(8))), Text
    )
    overrides: TokenOverrides = {
        AccentColor: Color("#123456"),
        CustomEnvironmentValue: 3,
    }
    assert_type(Text("Default").with_defaults(overrides), Text)
    assert_type(
        Text("Default").defaults(font=TitleTextStyle, foreground=AccentColor), Text
    )
    assert_type(Text("Custom").with_token(CustomEnvironmentValue, 42), Text)
    assert_type(
        compiler.environment.with_token(CustomEnvironmentValue, 2)[
            CustomEnvironmentValue
        ],
        int,
    )
    assert_type(Text("Part").font(size=pt(32), weight="bold", italic=True), Text)
    assert_type(Text("Role").font(TitleTextStyle, family="Inter", weight=600), Text)
    Text("Size").font(size=32)  # type: ignore[arg-type]
    Text("Invalid").with_token(CustomEnvironmentValue, "wrong")  # type: ignore[misc]
    Text("Invalid").with_token(
        CustomEnvironmentValue,
        CustomEnvironmentValue.set("wrong"),  # type: ignore[arg-type]
    )
    assert_type(
        Metric("2.7×", "Throughput").animation(Animation.smooth()),
        Metric,
    )
    metrics = MetricGroup(Metric("2.7×", "Throughput"), columns=1, highlight=0)
    assert_type(metrics.columns, Optional[int])
    assert_type(metrics.style(spacing=pt(12)), MetricGroup)
    assert_type(compiler.environment[MetricGroup.style_token], MetricGroup.Style)
    assert_type(Pill(HStack(Text("New"), Text("label"))), Pill)
    assert_type(Card(HStack(Text("Heading"), Text("content"))), Card)
    card = Card("Content")
    assert_type(card.content, View)
    assert_type(Metric("42", text).value, View)
    assert_type(HStack("Heading", None, Pill("Ready")), HStack)
    Metric(42, "Count")  # type: ignore[arg-type]
    MetricGroup("Count")  # type: ignore[arg-type]
    style = compiler.environment[Card.style_token]
    assert_type(style, Card.Style)
    assert_type(style.background, Color)
    assert_type(card.style(style), Card)
    assert_type(card.style(padding=pt(8)), Card)

    def surface(appearance: Card.SurfaceStyle) -> Rectangle:
        return Rectangle(fill=appearance.background)

    def invalid_surface(appearance: Card.SurfaceStyle) -> str:
        return "invalid"

    assert_type(
        card.style(
            padding=EdgeInsets(leading=pt(8)),
            surface=surface,
        ),
        Card,
    )
    card.style(padding=8)  # type: ignore[call-overload]
    card.style(surface=invalid_surface)  # type: ignore[arg-type]
    card.style(surafce=None)  # type: ignore[call-overload]

    items = ItemList(
        "Draft", Text("Edit"), ListItem("Publish").key("publish"), ordered=True
    )

    def marker(ordinal: int | None) -> Text:
        return Text(str(ordinal) if ordinal is not None else "*")

    def row(content: View) -> Card:
        return Card(content)

    def invalid_marker(ordinal: int) -> Text:
        return Text(str(ordinal))

    assert_type(items.items, tuple[ListItem, ...])
    assert_type(items.style(compiler.environment[ItemList.style_token]), ItemList)
    assert_type(items.style(marker=marker, row=row), ItemList)
    assert_type(items.style(row=None), ItemList)
    items.style(marker=invalid_marker)  # type: ignore[arg-type]
    items.style(row=Text("invalid"))  # type: ignore[call-overload]
    items.style(marker_gap=8)  # type: ignore[call-overload]

    @dataclass(frozen=True)
    class Timing:
        label: str
        ms: int

    def numeric_cell(value: int) -> Text:
        return Text(str(value))

    def numeric_style(value: int, inherited: CellStyle) -> CellStyle:
        return inherited

    assert_type(fr(2), FractionalWidth)
    assert_type(
        Grid("Heading", GridRow("A", GridCell("B")), columns=(pt(80), fr(1))), Grid
    )
    number_column: TableColumn[Timing, int] = TableColumn(
        "Time",
        lambda row: row.ms,
        cell=numeric_cell,
        style_cell=numeric_style,
        width=fr(1),
    )
    timings = Table(
        [Timing("Parse", 38)],
        columns=(TableColumn("Pass", lambda row: row.label), number_column),
    )
    # Inline construction must infer both the row and each column's value.
    Table(
        [Timing("Parse", 38)],
        columns=(
            TableColumn("Time", lambda row: row.ms, cell=numeric_cell),
            TableColumn("Pass", lambda row: row.label, cell=numeric_cell),  # type: ignore[misc]
            TableColumn("Pass", lambda row: row.label, style_cell=numeric_style),  # type: ignore[misc]
            TableColumn("Pass", lambda row: row.label, format=hex),  # type: ignore[misc]
            TableColumn("Time", lambda row: row.ms, format=lambda n: n.upper()),  # type: ignore[attr-defined]
        ),
    )
    assert_type(timings, Table[Timing])
    assert_type(timings.style(alternate_row=None), Table[Timing])
    duration: Value[Timing, int] = value("Duration", lambda row: row.ms)
    generic_label: DataLabel[object] = DataLabel(text=str)
    assert_type(
        PointMark([Timing("Parse", 38)], x=duration, y=duration, label=generic_label),
        PointMark[Timing],
    )
    pass_name: Value[Timing, str] = value("Pass", lambda row: row.label)
    bars = BarMark(
        [Timing("Parse", 38)],
        x=pass_name,
        y=duration,
        group=pass_name,
        group_domain=("Parse",),
        position="grouped",
        baseline=1,
        visible=lambda row: row.ms > 0,
        label=DataLabel(text=lambda row: str(row.ms), color="series"),
    )
    maybe_time: Value[Timing, float | None] = value(
        "Time", lambda row: row.ms if row.ms else None
    )
    assert_type(
        BarMark(
            [Timing("Parse", 38)],
            x=pass_name,
            y=maybe_time,
            missing_label="×",
            clipped_label=lambda row: str(row.ms),
        ),
        BarMark[Timing],
    )
    assert_type(bars, BarMark[Timing])
    assert_type(
        Chart(bars, legend=Legend(position="top", title=""), label_policy="automatic"),
        Chart,
    )

    def encode_int(n: int) -> float:
        return n * 2.0

    assert_type(
        BarMark([10, 30], x=value("category", str), y=value("amount", encode_int)),
        BarMark[int],
    )
    categories = BandScaleSpec(domain=("Parse",))
    palette = OrdinalScaleSpec((Color("#123456"),), domain=("Parse",))
    assert_type(Chart(bars, x_scale=categories, color_scale=palette), Chart)
    assert_type(categories.resolve(["Parse"], (pt(0), pt(10))), BandScale[str])
    assert_type(palette.resolve(["Parse"]), OrdinalScale[str, Color])
    log_scale = LogScaleSpec(base=2)
    assert_type(log_scale.resolve([1, 64], (pt(0), pt(100))), LogScale)
    assert_type(Chart(bars, RuleMark(y=2), y_scale=log_scale), Chart)
    series = SeriesKeys("CPU", group="test")
    assert_type(series.run(), str)
    assert_type(series.vertex("start"), str)
    assert_type(series.datum(1, part="label"), str)
    elements: list[CanvasElement] = []
    chart_items: list[CanvasItem] = []
    assert_type(MarkLayout(elements, obstacles=chart_items), MarkLayout)
    event: PlotAnchor = PlotPoint("Parse", PlotFraction(0.5))
    assert_type(
        Chart(
            bars,
            x_axis=Axis(line=Stroke(), tick_mark=None, label_policy="none"),
            anchors={
                "event": event,
                "data": lambda ctx: ctx.data_bounds,
                "later": lambda ctx: LocalAnchor(
                    ctx.data_bounds, visible=False, obstacle=False
                ),
            },
        ),
        Chart,
    )
    assert_type(
        PointMark(
            [Timing("Parse", 38)],
            x=pass_name,
            y=duration,
            label=lambda row: row.label if row.ms > 30 else None,
        ),
        PointMark[Timing],
    )
    assert_type(
        LineMark(
            [Timing("Parse", 38)],
            x=pass_name,
            y=duration,
            color=pass_name,
            label=lambda row: row.label if row.ms > 0 else None,
            stroke=lambda row: Stroke(width=pt(2 if row.label == "Parse" else 1)),
            visible=lambda row: row.ms > 0,
        ),
        LineMark[Timing],
    )
    assert_type(
        LineMark(
            [Timing("Emit", 15)],
            x=pass_name,
            y=duration,
            label=True,
            segment=lambda a, b: LineSegment(visible=duration(a) <= duration(b)),
        ),
        LineMark[Timing],
    )
    assert_type(Sparkline([1, None, 2]).style(height=pt(20)), Sparkline)
    assert_type(
        IntervalMark(
            [Timing("Parse", 38)],
            category=pass_name,
            estimate=duration,
            lower=duration,
            upper=duration,
        ),
        IntervalMark[Timing],
    )
    assert_type(
        BulletGraph(78, target=85, domain=(0, 100)).style(height=pt(20)), BulletGraph
    )
    assert_type(
        EstimateInterval(24, lower=18, upper=31).style(height=pt(20)), EstimateInterval
    )

    assert_type(Text("Concrete").font(compiler.environment[TitleTextStyle]), Text)
    assert_type(compiler.environment[TitleTextStyle], Typography)
    assert_type(
        card.transform_style(lambda style: assert_type(style, Card.Style)), Card
    )
    pill_style = compiler.environment[Pill.style_token]
    card.style(pill_style)  # type: ignore[call-overload]
    assert_type(
        Code(
            CodeLine(
                CodeSpan("def", token="keyword.declaration"),
                " greet():",
            ),
            language="python",
        ),
        Code,
    )
    from deckkit.themes import CodeFont, CodeTextStyle

    assert_type(Code("a").font(size=pt(20)), Code)
    assert_type(Code("a").font(for_role=CodeTextStyle, size=pt(20)), Code)

    assert_type(SpanStyle(face=CodeFont, foreground=AccentColor), SpanStyle)
    assert_type(Text("literal").font(face=CodeFont, weight="bold"), Text)
    doc = CodeDocument.from_text("return x", language="python")
    selection: TextSelection = TextSelection.range(0, 1)
    queries: tuple[Selection, ...] = (selection, "x", CodeSelection.line("row"))
    for query in queries:
        assert_type(Code(doc).highlight(query), Code)
    assert_type(
        Code(doc).highlight(CodeSelection.token("keyword")).anchor("value", "x"), Code
    )
    assert_type(
        Text("cost")
        .style("cost", SpanStyle(weight="bold"))
        .decorate("cost", Underline(AccentColor)),
        Text,
    )
    assert_type(
        Code(doc).decorate(TextSelection.lines(1), LineBand()).decorate("x", Outline()),
        Code,
    )
    side: CodeChangeSide = "after"
    unit: CodeEditUnit = "token"
    formatting = CodeFormat(doc).soft_breaks("x").style("x", SpanStyle(weight="bold"))
    assert_type(formatting, CodeFormat)
    assert_type(Code(formatting), Code)
    Code(formatting, language="python")  # type: ignore[call-overload]
    Code(formatting, CodeLine("y"))  # type: ignore[call-overload]
    assert_type(
        CodeEvolution({"first": doc}).formatted(lambda _, fmt: fmt.soft_breaks("x")),
        CodeEvolution[str],
    )
    delta = CodeEvolution({"first": doc}).compare("first")
    assert_type(delta, CodeComparison)
    assert_type(delta.lines("edited", side=side), tuple[TextSelection, ...])
    assert_type(delta.ranges("edited", unit=unit), tuple[TextRange, ...])
    assert_type(CodeEvolution({"first": doc}).at("first", focus="x"), Code)
    assert_type(
        CodeEvolution({"first": doc}).at("first", reserve="both").anchor("term", "x"),
        Code,
    )
    assert_type(CodeBlock(Code("print('hello')")), CodeBlock)
    highlighter: CodeHighlighter = PygmentsHighlighter()
    assert_type(
        Code.from_source("def greet(): pass", language="python"),
        Code,
    )
    assert_type(
        Code.from_source("custom", language="custom", highlighter=highlighter),
        Code,
    )
    assert_type(
        Pipeline(PipelineStage(Text("Parse")), PipelineStage(Text("Optimize"))),
        Pipeline,
    )
    assert_type(
        Pipeline(PipelineStage(Text("Parse"))).padding(pt(4)),
        View,
    )
    assert_type(CustomView().padding(), View)
    assert_type(
        Annotated(
            Rectangle().key("box"),
            Connector(
                Anchor("box", RelativePoint.left),
                Anchor("box", RelativePoint.right),
                route=Orthogonal(clearance=pt(8)),
                key="loop",
                visible=False,
                layer="background",
            ),
            Connector(
                "box", Anchor("box"), route=Polyline(Point(pt(8), pt(20))), gap=pt(1)
            ),
            Label(
                PathAnchor("loop", segment="longest"),
                "Repeat",
                placement=BesidePath(side="auto"),
            ),
            Label(
                PathAnchor("loop", at=pt(-12)),
                "End",
                placement=InlinePath(),
                rotation="tangent",
            ),
            Label(
                PathAnchor("loop"),
                "Again",
                key=0,
                visible=True,
                placement=BesidePath(
                    side="auto",
                    allow_sliding=True,
                ),
            ),
            Connector("box", PathAnchor("loop", segment=0)),
            Connector(
                0,
                Anchor("box"),
                route=Polyline(Anchor(0), PathAnchor("loop")),
                stroke=AccentColor,
                start_marker="arrow",
            ),
        ),
        Annotated,
    )
    policy: Layout = CustomLayout()
    assert_type(dependencies_of(policy, ()), LayoutDependencies)
    assert_type(preferences_of(policy, ()), LayoutValues)
    assert_type(Text("x").layout_preference(FlexWeight, 2), Text)
    Text("x").layout_preference(FlexWeight, "2")  # type: ignore[misc]
    assert_type(relationships_of(policy, ()), Sequence[SharedWidth])
    result = compiler.compile_view(CustomLayoutView(policy, text, None))
    assert_type(result, CompiledView)
    assert_type(result.drawable, Drawable)
    assert_type(
        compiler.compile_slide(CustomSlide()),
        CompiledSlide,
    )
    deck = Deck([CustomSlide()], theme=compiler.environment.theme)
    assert_type(deck.compile(), CompiledDeck)
    assert_type(result.layout, Optional[LayoutSnapshot])
    report = deck.compile(inspect=True).inspect()
    assert_type(report, DeckInspection)
    scene = deck.inspect().slide(1).state(0)
    assert_type(scene.layout.find(key=0, hidden=False), LayoutNode)
    assert_type(scene.diagnostics.warnings, Diagnostics)
    traced = deck.inspect(trace=True).slide(1).state()
    assert_type(traced.trace, Optional[MeasurementTrace])
    if traced.trace is not None:
        attempt = traced.trace.find(key="listing", cache_hit=False)
        assert_type(attempt, MeasurementRequest)
        assert_type(traced.trace.stats, MeasurementStats)
        assert_type(traced.trace.descendant_stats(attempt), MeasurementStats)
        assert_type(attempt.result, MeasurementResult)
        assert_type(attempt.assess(attempt.proposal), FitAssessment)
        assert_type(traced.trace.parent(attempt), Optional[MeasurementRequest])
        assert_type(traced.trace.descendants(attempt), tuple[MeasurementRequest, ...])
        assert_type(
            traced.trace.requests_for(attempt.identity), tuple[MeasurementRequest, ...]
        )
        assert_type(traced.trace.children(attempt), tuple[MeasurementRequest, ...])
    node = traced.layout.find(key="listing")
    assert_type(node.measurement, Optional[MeasurementRequest])
    assert_type(traced.layout.explain(node), str)
    assert_type(node.fit, Optional[FitDecision[object]])
    assert_type(node.sizing, Optional[SizeDerivation])
    if node.proposal:
        assert_type(node.proposal.source("width"), Optional[SizeExpression])
    for cause in node.constraints:
        assert_type(cause.available_source, Optional[SizeExpression])
    if isinstance(node.fit, FontFitDecision):
        assert_type(node.fit.selected_size, Length)
    if isinstance(node.fit, AlternativeFitDecision):
        assert_type(node.fit.selected_alternative, ViewIdentity)
    assert_type(node.constraints, tuple[ConstraintFailure, ...])
    assert_type(node.explain(), str)
    assert_type(traced.render_svg(overlay=LayoutOverlay(constraints=True)), str)
    assert_type(compiler.compile_view(text, inspect=True).inspect(), SceneInspection)
    assert_type(
        compiler.compile_slide(CustomSlide(), inspect=True).inspect(), SlideInspection
    )
    owner = scene.layout.find(where=lambda n: n.visible)
    assert_type(owner.bounds_in(), Bounds)
    assert_type(owner.bounds_in("parent", kind="fitting"), Bounds)
    assert_type(owner.bounds_in(kind="visible"), Optional[Bounds])
    assert_type(owner.anchor("term"), Optional[AnchorGeometry])
    assert_type(scene.drawing.find_all(within=owner), tuple[Drawable, ...])
    from deckkit.fonts import ResolvedFont
    from deckkit.inspection import DiagnosticLocation, FontSample, require_font

    samples = scene.layout.font_samples(view_type=Code)
    assert_type(samples, tuple[FontSample, ...])
    assert_type(samples[0].resolved, ResolvedFont)
    assert_type(samples[0].resolved.fixed_pitch, Optional[bool])
    assert_type(scene.at(samples[0]), DiagnosticLocation)
    assert_type(
        report.check(require_font(view_type=Code, fixed_pitch=True)), Diagnostics
    )
    assert_type(report.check(minimum_font_size(pt(14))).filter(step=0), Diagnostics)
    assert_type(scene.render_svg(root=0, overlay=LayoutOverlay(keys=True)), str)
    slide_report = report.slide(1)
    comparison = slide_report.compare(0, 0)
    assert_type(comparison, BuildComparison)
    assert_type(comparison.summary(), str)
    assert_type(comparison.change_counts, dict[ChangeKind, int])
    assert_type(comparison.lookup(owner.identity), PlacementComparison)
    selector = LayoutSelector(key="item")
    assert_type(comparison.render_svg(root=selector), str)
    assert_type(scene.render_svg(root=selector), str)
    assert_type(scene.drawing.find_all(within=selector), tuple[Drawable, ...])
    pair = comparison.within(selector).find(selector)
    assert_type(pair.anchor("port"), AnchorComparison)
    assert_type(pair.displacement(RelativePoint.center, space="parent"), Point)
    assert_type(
        comparison.find_all(changed=ChangeKind.VARIANT, where=lambda p: p.moved),
        tuple[PlacementComparison, ...],
    )
    assert_type(
        stable(selector, measure=lambda n: n.bounds.width), StabilityCheck[Length]
    )
    assert_type(
        slide_report.check(
            for_each(
                selector,
                stable_bounds(when="visible", from_step=1),
                stable_fitted_font_size(through_step=2),
            )
        ),
        Diagnostics,
    )
    assert_type(
        stable(selector, measure=lambda n: n.visible_bounds, tolerance=pt(1)),
        StabilityCheck[Optional[Bounds]],
    )
    stable(selector, measure=lambda n: n.key, tolerance=pt(1))  # type: ignore[type-var]
    stable_bounds(key="item", when="painted")  # type: ignore[arg-type]
    assert_type(
        comparison.render_svg(root=owner, overlay=ComparisonOverlay(paths=True)), str
    )
    assert_type(
        slide_report.check(
            stable_position(key="item", scope=owner.scope),
            stable_anchor("port", key=1),
            stable_font_size(key=0),
        ),
        Diagnostics,
    )
    scene.check(stable_position(key=1))  # type: ignore[arg-type]
    deck.write_pptx("typed.pptx")
    assert_type(Deck([TitledSlide("Title", "Body")]).theme, Theme)
    assert_type(Slide("Ready"), Slide)
    assert_type(SlideWithMargins(text, notes="Details"), SlideWithMargins)
    assert_type(TitledSlide("Title", text), TitledSlide)
    assert_type(
        SectionSlide("Results", subtitle=text).style(show_number=False), SectionSlide
    )
    assert_type(Deck([Summary(), Heading(content=text)]), Deck)
    Slide(12)  # type: ignore[arg-type]
    TitledSlide("Title", 12)  # type: ignore[arg-type]
    Deck(["Invalid"])  # type: ignore[list-item]


def check_lengths() -> None:
    assert_type(inch(1) + cm(2.54), Length)
    assert_type(pt(12) * 2, Length)
    assert_type(pt(12) / 2, Length)
    assert_type(inch(1) / pt(12), float)
    assert_type(ProposedSize(inch(1), cm(2.54)).width, Optional[LayoutDimension])
    # These expected failures guard against accidentally widening the API.
    Text("Bare floats are invalid").padding(16)  # type: ignore[arg-type]
    pt(12) + 3  # type: ignore[operator]
    pt(12) * pt(2)  # type: ignore[operator]
    Text("No fractional frames").frame(width=fr(1))  # type: ignore[arg-type]


def check_graph(layout: GraphLayout, context: GraphLayoutContext) -> None:
    assert_type(NodeGroup({0: "op", 1: Text("arg")}, padding=pt(4)), NodeGroup)
    assert_type(Edge(Port(0, "op", attachment=Distributed("bottom")), Port(1)), Edge)
    assert_type(context.nodes["node"], NodeGeometry)
    assert_type(Label(EdgeEndpoint(0, "end"), "value"), Label)
    assert_type(context.topology, tuple[LayoutEdge, ...])
    assert_type(Edge("b", "a", constrain=False), Edge)
    assert_type(layout.layout(context), GraphLayoutResult)
    point = Point(pt(1), pt(2))
    result = GraphLayoutResult({0: point}, {"path": [point]})
    from deckkit.constraints import Pin, PreferenceViolation
    from deckkit.graphs import KeepPositions, LayerConstraint, RelativeLayout

    assert_type(KeepPositions(result, 0, axis="x"), KeepPositions)
    assert_type(RelativeLayout([KeepPositions(layout, "x", "y")]), RelativeLayout)

    mixed: list[LayerConstraint] = [
        Pin("a", x=pt(5)),
        SameLayer("b", "c"),
        Align("a", "b", strength="medium"),
    ]
    layered = assert_type(LayeredLayout(constraints=iter(mixed)), LayeredLayout)
    assert_type(layered.constraints, tuple[LayerConstraint, ...])
    assert_type(layered.constraints[0], LayerConstraint)
    tree = TreeLayout(constraints=iter([LayerOrder("left", "right")]))
    assert_type(tree.constraints, tuple[LayerOrder, ...])

    relative = RelativeLayout(Pin(k, x=pt(10)) for k in ("a", "b"))
    assert_type(relative.layout(context).unmet, tuple[PreferenceViolation, ...])
    assert_type(result.centers["0"], Point)
    assert_type(result.waypoints["path"], tuple[Point, ...])
    assert_type(
        GraphLayoutResult({"node": point}, {1: iter([point])}), GraphLayoutResult
    )
    assert_type(Edge("a", "b", route=Automatic(clearance=pt(8))), Edge)
    assert_type(LayoutEdge("edge", "start", "end").automatic, bool)
    assert_type(
        LayeredLayout(
            constraints=[
                SameLayer("a", 0),
                LayerGap(0, "b", 2),
                LayerOrder(0, "a"),
                Align(0, "b"),
                Align(Port("a", "op", side="bottom"), Port(0, side="top")),
            ]
        ),
        LayeredLayout,
    )
    nodes = {"a": Text("a"), "b": Text("b")}
    assert_type(Graph(nodes, [Edge("a", Anchor("b"), gap=pt(2))], layout=layout), Graph)
    assert_type(
        Graph({0: "a", 1: "b"}, [Edge(0, 1, key="arrow")], layout=layout), Graph
    )
    assert_type(
        Graph(
            nodes,
            layout=ExplicitLayout({"a": Point(pt(1), pt(2)), "b": Point(pt(3), pt(4))}),
        ),
        Graph,
    )
    assert_type(
        Graph(
            {**nodes, "c": Text("c")},
            [Edge("a", "b"), Edge("a", "c")],
            layout=TreeLayout(direction="right", constraints=[LayerOrder("b", "c")]),
        ),
        Graph,
    )
    assert_type(
        Graph(nodes, [Edge("a", "b")], layout=LayeredLayout(node_spacing=pt(12))), Graph
    )


def check_spatial_rules(deck: Deck) -> None:
    from deckkit.inspection import (
        LayoutSelector,
        SpatialPair,
        check_placements,
        minimum_clearance,
        no_crossings,
        no_overlap,
        spatial_pairs,
    )

    scene = deck.inspect().slide(1).state()
    labels = LayoutSelector(view_type=Text)
    scene.check(
        check_placements,
        no_overlap(labels),
        no_crossings("edge", labels),
        minimum_clearance(labels, None, pt(1)),
    )
    assert_type(next(spatial_pairs(scene.layout, labels, maximum=pt(2))), SpatialPair)


assert_type(
    Label(
        Anchor("a"),
        "note",
        placement=Beside(
            "above", alternatives=("right",), gap=pt(8), allow_sliding=True
        ),
        leader=Stroke(),
        priority=2,
        contributes_to_fit=True,
    ),
    Label,
)


def position_layout_example() -> View:
    from deckkit.constraints import (
        AlignY,
        DistributeX,
        Pin,
        PositionConstraint,
        PositionProblem,
        PositionSolution,
        Relation,
        Term,
        solve_positions,
    )
    from deckkit.views import ConstraintLayout

    rules: list[PositionConstraint] = [
        Pin(0, x=pt(10)),
        AlignY(0, 1),
        DistributeX(0, 1, gap=pt(10)),
        Relation("x", (Term(1),), ">=", pt(20), "weak"),
    ]
    box = Bounds(pt(0), pt(0), pt(10), pt(10))
    assert_type(solve_positions({0: box, 1: box}, rules), PositionSolution)
    problem = PositionProblem({0: box, 1: box}, iter(rules))
    assert_type(problem.try_solve([Pin(0, y=pt(5))]), Optional[PositionSolution])
    assert_type(problem.solve().penalty, float)
    assert_type(problem.minimum_offsets("x")["0", "1"], Length)
    assert_type(problem.relations_for("x", required=True), tuple[Relation, ...])
    return ConstraintLayout({0: "source", 1: Text("target")}, rules, guides=["point"])


assert_type(Code("draw(scene, frame)").soft_breaks("frame", align_after="("), Code)
assert_type(
    Code("x + y").soft_breaks(TextSelection.literal("+"), indent=2, grouped=True), Code
)


def attach_notes(
    deck: Deck, by_name: dict[str, str], by_number: dict[int, str]
) -> None:
    assert_type(deck.with_notes(by_name), Deck)
    assert_type(deck.with_notes(by_number), Deck)
    assert_type(deck.with_notes({"slide": None, 2: "body"}), Deck)


def presentation_metadata(deck: Deck, context: Context) -> None:
    from deckkit.structure import (
        CurrentOutline,
        CurrentSlide,
        DeckOutline,
        SectionInfo,
        SlideLocation,
    )

    assert_type(context.environment[CurrentSlide], SlideLocation)
    assert_type(context.environment[CurrentOutline], Optional[DeckOutline])
    assert_type(deck.outline.section("intro"), SectionInfo)
    assert_type(deck.section("intro"), Deck)
    assert_type(deck.slide("opening"), Slide)
    assert_type(
        CompiledDeck(reversed(deck.compile().slides)).slide("opening"), CompiledSlide
    )


assert_type(Text("Appendix").link_to(section="extra", optional=True), Text)
assert_type(Text("Home").link_to("home", tooltip="Show agenda"), Text)


assert_type(Text("Body").named("Caption"), Text)
assert_type(Text("Body").grouped("Panel"), Text)


def grouped_routes() -> None:
    from deckkit.annotations import Connector, GroupedRoute, RoutingContext
    from deckkit.geometry import PathGeometry

    class Routes(GroupedRoute):
        def route_group(
            self, requests: tuple[RoutingContext, ...]
        ) -> tuple[PathGeometry, ...]:
            return tuple(r.via() for r in requests)

    assert_type(Connector("a", "b", route=Routes("bus")), Connector)


def joint_routing() -> None:
    from deckkit.annotations import Bracket, Channel, OuterChannel

    assert_type(Connector("a", "b", route=Channel("inputs", "vertical")), Connector)
    assert_type(Connector("a", "b", route=Bracket("left")), Connector)
    assert_type(Edge("b", "a", route=OuterChannel("returns", "right")), Edge)


def measured_label_route() -> None:
    from deckkit.annotations import LabelAwareRoute, RoutingContext
    from deckkit.geometry import OrientedBounds

    def labels(request: RoutingContext) -> tuple[OrientedBounds, ...]:
        return request.label_obstacles

    router: LabelAwareRoute = Automatic(avoid_labels=True)
    assert_type(router.avoid_labels, bool)


def custom_annotation() -> None:
    from deckkit.annotations import Annotation
    from deckkit.layout import AnchorGeometry, Placement
    from deckkit.layout.policies.annotations import (
        AnnotationContext,
        ResolvedAnnotation,
    )

    class Corner(Annotation):
        @property
        def view(self) -> Text:
            return Text("Note")

        def resolve(self, lookup: Callable[[str], ViewIdentity]) -> ResolvedAnnotation:
            target = lookup("corner")

            class Plan(ResolvedAnnotation):
                dependencies = (target,)
                inherit_visibility = True

                def place(
                    self, child: LayoutChild, context: AnnotationContext
                ) -> Placement:
                    assert_type(context.bounds[target], AnchorGeometry)
                    box = assert_type(context.container, Bounds)
                    return child.measure(ProposedSize()).place(box.x, box.y)

            return Plan()

    assert_type(Annotated(Text("A").key("corner"), Corner()), Annotated)


def measured_edge_labels(edge: LayoutEdge) -> None:
    from deckkit.graphs import LabelSpace

    assert_type(Edge("start", "end", label_clearance=pt(10)), Edge)
    assert_type(edge.label_space, Optional[LabelSpace])
