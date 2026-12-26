from __future__ import annotations

from dataclasses import dataclass

import pytest

from deckkit import Compiler, Deck
from deckkit.backends import pptx, svg
from deckkit.drawables import DrawableConnector, DrawableRectangle, DrawableText
from deckkit.expanded_views import ExpandedText
from deckkit.fonts import (
    FileFontResolver,
    Font,
)
from deckkit.layout import LayoutOverflow
from deckkit.themes import (
    AccentColor,
    ClarityTheme,
    Color,
    PrimaryColor,
    semantic_renderer,
)
from deckkit.units import pt
from deckkit.views import Context, HStack, Rectangle, Slide, Text, View, VStack
from deckkit.views.semantic import (
    BeforeAfter,
    Card,
    Figure,
    Metric,
    MetricGroup,
    Pill,
    Pipeline,
    PipelineStage,
    SemanticView,
)
from deckkit.views.slides import (
    SectionSlide,
    SlideMargin,
    SlideMargins,
    SlideWithMargins,
    TitleAndContent,
    TitledSlide,
)
from examples.themes import EditorialTheme


def texts(compilation):
    return [
        n.text for n in compilation.expanded_tree.walk() if isinstance(n, ExpandedText)
    ]


@dataclass(frozen=True)
class CustomSemantic(SemanticView):
    content: View

    def body(self, context: Context) -> View:
        return VStack(Text("Default"), self.content)


@dataclass(frozen=True)
class CustomSlide(Slide):
    content: View

    def body(self, context: Context) -> View:
        return VStack(Text("Default slide"), self.content)


class CustomTitledSlide(TitledSlide):
    @property
    def title(self) -> str:
        return "Title"

    def content(self, context: Context) -> str:
        return "Content"


class RecipeTheme(ClarityTheme):
    @semantic_renderer(Metric)
    def render_metric(self, component: Metric, context: Context) -> View:
        return HStack(component.label, component.value)

    @semantic_renderer(PipelineStage)
    def render_pipeline_stage(self, component: PipelineStage, context: Context) -> View:
        return VStack(Text("ClarityTheme stage"), component.label)

    @semantic_renderer(CustomSemantic)
    def render_custom_semantic(
        self, component: CustomSemantic, context: Context
    ) -> View:
        return VStack(Text("ClarityTheme custom"), component.content)

    @semantic_renderer(CustomSlide)
    def render_custom_slide(self, component: CustomSlide, context: Context) -> View:
        return VStack(Text("ClarityTheme slide"), component.content)

    @semantic_renderer(SlideMargins)
    def render_slide_margins(self, component: SlideMargins, context: Context) -> View:
        return VStack(Text("ClarityTheme margins"), component.content)

    @semantic_renderer(TitleAndContent)
    def render_title_and_content(
        self, component: TitleAndContent, context: Context
    ) -> View:
        return VStack(
            Text("ClarityTheme title and content"),
            component.title,
            component.content,
        )


@pytest.mark.parametrize("width", [544, 784])
def test_metric_group_shares_width_and_preserves_child_styles(width):
    compiler = Compiler(ClarityTheme(accent="#C026D3"))
    custom = Color("#804000")
    row = MetricGroup(
        Metric(Text("2.7×"), Text("Throughput")),
        Metric(Text("−38%"), Text("Compile time")),
        Metric(Text("−22%"), Text("Memory")).style(value_color=custom),
        highlight=1,
    ).style(spacing=pt(24))
    compiled = compiler.compile_view(row.frame(width=pt(width)))
    labels = {
        n.text: n for n in compiled.drawable.walk() if isinstance(n, DrawableText)
    }
    columns = [labels[key] for key in ("2.7×", "−38%", "−22%")]
    stride = (width + 24) / 3
    assert all(n.bounds.width.points <= stride - 24 for n in columns)
    assert [n.bounds.x.points for n in columns] == pytest.approx(
        [0, stride, 2 * stride]
    )
    assert [n.color for n in columns] == [
        compiler.environment[PrimaryColor].hex,
        compiler.environment[AccentColor].hex,
        custom.hex,
    ]
    assert columns[0].font.bold
    assert columns[0].font_size > labels["Throughput"].font_size
    assert labels["Memory"].bounds.x == columns[2].bounds.x


def test_metric_group_aligns_ragged_rows_after_wrapping():
    compiler = Compiler(ClarityTheme())
    group = MetricGroup(
        Metric(Text("2.7×"), Text("Throughput")),
        Metric(Text("−38%"), Text("Average incremental compile time")),
        Metric(Text("21"), Text("Runs")),
        Metric(Text("3"), Text("Days")),
        Metric(Text("4"), Text("Tests")),
        columns=2,
        highlight=3,
    ).style(spacing=pt(16))
    compiled = compiler.compile_view(group.frame(width=pt(544)))
    values = [n for n in compiled.drawable.walk() if isinstance(n, DrawableText)]
    first, _, second, long_label, third, _, fourth, _, last, _ = values
    assert first.bounds.x == third.bounds.x == last.bounds.x == pt(0)
    assert second.bounds.x == fourth.bounds.x == pt(280)
    assert len(long_label.metrics.lines) > 1
    assert third.bounds.y == fourth.bounds.y
    assert third.bounds.y == long_label.bounds.y + long_label.bounds.height + pt(16)
    assert last.bounds.y > third.bounds.y
    assert fourth.color == compiler.environment[AccentColor].hex
    assert first.color == second.color == compiler.environment[PrimaryColor].hex


def test_metric_group_uses_an_explicit_column_for_narrow_spaces():
    compiler = Compiler(ClarityTheme())
    items = (
        Metric(Text("2.7×"), Text("Throughput")),
        Metric(Text("−38%"), Text("Compile time")),
    )
    with pytest.raises(LayoutOverflow):
        compiler.compile_view(MetricGroup(*items).frame(width=pt(280)))
    group = MetricGroup(*items, columns=1).frame(width=pt(280))
    scene = compiler.compile_view(group).drawable
    first, label, second, _ = [n for n in scene.walk() if isinstance(n, DrawableText)]
    assert first.bounds.x == second.bounds.x
    assert second.bounds.y > label.bounds.y + label.bounds.height
    assert first.color == second.color == compiler.environment[PrimaryColor].hex


def test_metric_group_validates_children_columns_and_highlight():
    item = Metric(Text("1"), Text("First"))
    with pytest.raises(ValueError, match="at least one"):
        MetricGroup()
    with pytest.raises(TypeError, match="Metric instances"):
        MetricGroup(Text("First"))
    for columns in (True, 1.5):
        with pytest.raises(TypeError, match="columns"):
            MetricGroup(item, columns=columns)
    for columns in (0, -1):
        with pytest.raises(ValueError, match="columns"):
            MetricGroup(item, columns=columns)
    with pytest.raises(TypeError, match="integer"):
        MetricGroup(item, highlight=True)
    for index in (-1, 1):
        with pytest.raises(ValueError, match="highlight"):
            MetricGroup(item, highlight=index)


def test_rich_content_in_every_before_after_slot(font, tmp_path):
    from pptx import Presentation

    component = BeforeAfter(
        before=PipelineStage(HStack(Text("Old"), Text("pipeline"))),
        after=Metric(
            VStack(Text("2.7×"), Rectangle().frame(width=pt(20), height=pt(5))),
            HStack(Text("New"), Text("pipeline")),
        ),
    )
    for theme_type in (ClarityTheme, EditorialTheme):
        result = Compiler(
            theme_type(),
            font_resolver=FileFontResolver({Font("Source Sans 3"): font}),
        ).compile_view(component)
        assert set(texts(result)) >= {
            "Old",
            "pipeline",
            "2.7×",
            "New",
        }
        assert "New" in svg.render(result.drawable)
        output = tmp_path / f"rich-{theme_type.__name__}.pptx"
        from deckkit import CompiledDeck

        pptx.render(CompiledDeck.from_views(result), output)
        assert any(
            s.has_text_frame and s.text == "New"
            for s in Presentation(output).slides[0].shapes
        )


def test_pill_accepts_any_view_and_before_after_uses_pills(compiler):
    pill = compiler.compile_view(Pill(HStack(Text("New"), Text("label"))))
    assert texts(pill) == ["New", "label"]
    background = next(
        node for node in pill.drawable.walk() if isinstance(node, DrawableRectangle)
    )
    style = compiler.environment[Pill.style_token]
    assert background.color == style.background.hex
    assert background.corner_radius == style.corner_radius

    label_style = compiler.environment[BeforeAfter.style_token]
    card_style = compiler.environment[Card.style_token]
    comparison = compiler.compile_view(BeforeAfter(Text("Old"), Text("New")))
    assert (
        sum(
            1
            for node in comparison.expanded_tree.walk()
            if getattr(node, "component_type", "").endswith(".Pill")
        )
        == 2
    )
    labels = [
        node
        for node in comparison.drawable.walk()
        if isinstance(node, DrawableText) and node.text in ("BEFORE", "AFTER")
    ]
    backgrounds = [
        node
        for node in comparison.drawable.walk()
        if isinstance(node, DrawableRectangle)
        and node.bounds.width == label_style.label_width
    ]
    assert len(labels) == len(backgrounds) == 2
    assert all(
        background.bounds.height >= label_style.label_height
        for background in backgrounds
    )
    for label, background in zip(labels, backgrounds):
        assert (
            label.content_bounds.x + label.content_bounds.width / 2
        ).points == pytest.approx(
            (background.bounds.x + background.bounds.width / 2).points
        )
        assert (
            label.content_bounds.y + label.content_bounds.height / 2
        ).points == pytest.approx(
            (background.bounds.y + background.bounds.height / 2).points
        )
    cards = [
        node
        for node in comparison.drawable.walk()
        if isinstance(node, DrawableRectangle)
        and node.bounds.width > label_style.label_width
    ]
    assert len(cards) == 2
    for pill_background, card_background in zip(backgrounds, cards):
        assert pill_background.bounds.x == card_background.bounds.x + card_style.padding
        assert (
            pill_background.bounds.y + pill_background.bounds.height / 2
            == card_background.bounds.y
            + card_style.padding
            + label_style.label_height / 2
        )


def test_theme_hook_applies_to_all_semantic_types(font):
    source = VStack(
        Metric(Text("Value"), Text("Label")),
        PipelineStage(Text("Parse")),
        CustomSemantic(Text("Content")),
    )
    normal = Compiler(
        ClarityTheme(),
        font_resolver=FileFontResolver({Font("Source Sans 3"): font}),
    ).compile_view(source)
    themed = Compiler(
        RecipeTheme(),
        font_resolver=FileFontResolver({Font("Source Sans 3"): font}),
    ).compile_view(source)
    assert texts(normal) == ["Value", "Label", "Parse", "Default", "Content"]
    assert texts(themed) == [
        "Label",
        "Value",
        "ClarityTheme stage",
        "Parse",
        "ClarityTheme custom",
        "Content",
    ]


def test_theme_can_replace_a_slide_recipe(font):
    resolver = FileFontResolver({Font("Source Sans 3"): font})
    slide = CustomSlide(Text("Content"))

    normal = Deck([slide], theme=ClarityTheme()).compile(font_resolver=resolver)
    themed = Deck([slide], theme=RecipeTheme()).compile(font_resolver=resolver)

    assert texts(normal.slides[0].initial) == ["Default slide", "Content"]
    assert texts(themed.slides[0].initial) == ["ClarityTheme slide", "Content"]


def test_slide_uses_the_authored_layout(compiler):
    class Inset(SlideWithMargins):
        def content(self, context):
            return "Content"

    content = Text("Content")
    deck = Deck(
        [
            Slide(content),
            Slide(SlideMargins(content)),
            SlideWithMargins(content),
            Inset(),
        ],
        theme=compiler.environment.theme,
    )
    result = compiler.compile_deck(deck)
    margin = compiler.environment[SlideMargin]
    for slide, inset in zip(result.slides, (pt(0), margin, margin, margin)):
        assert len(slide.states) == 1
        (text,) = (
            node
            for node in slide.initial.drawable.walk()
            if isinstance(node, DrawableText)
        )
        assert text.text == "Content"
        assert (text.bounds.x, text.bounds.y) == (inset, inset)


@pytest.mark.parametrize(
    "slide",
    [
        CustomTitledSlide(),
        TitledSlide("Title", "Content"),
        TitledSlide(Text("Title"), Text("Content")),
    ],
    ids=["subclass", "inline-string", "inline-view"],
)
def test_titled_slide_uses_default_and_theme_recipes(font, slide):
    resolver = FileFontResolver({Font("Source Sans 3"): font})

    normal = Deck([slide], theme=ClarityTheme()).compile(font_resolver=resolver)
    themed = Deck([slide], theme=RecipeTheme()).compile(font_resolver=resolver)

    assert texts(normal.slides[0].initial) == ["Title", "Content"]
    assert texts(themed.slides[0].initial) == [
        "ClarityTheme margins",
        "ClarityTheme title and content",
        "Title",
        "Content",
    ]


def test_titled_slide_accepts_independent_title_and_content_overrides(compiler):
    class Summary(TitledSlide):
        title = "Summary"

    class Results(TitledSlide):
        def content(self, context):
            return "210 ms"

    class Benchmark(TitledSlide):
        def __init__(self, name):
            super().__init__(content="210 ms")
            self.name = name

        @property
        def title(self):
            return Text(f"{self.name} time")

    for slide, expected in [
        (Summary(content="210 ms"), "Summary"),
        (Results("Results"), "Results"),
        (Benchmark("Build"), "Build time"),
    ]:
        assert isinstance(slide, SlideWithMargins)
        assert texts(compiler.compile_view(slide)) == [expected, "210 ms"]


def test_titled_slide_requires_one_source_for_each_slot():
    class Summary(TitledSlide):
        title = "Summary"

    with pytest.raises(TypeError, match="requires title"):
        TitledSlide(content="Ready")
    with pytest.raises(TypeError, match="requires.*content"):
        TitledSlide("Title")
    with pytest.raises(TypeError, match="overrides title"):
        Summary("Ignored", "Ready")
    with pytest.raises(TypeError, match="overrides content"):
        CustomTitledSlide(content="Ignored")


def test_section_slide_inherits_margins_and_accepts_custom_headings():
    class Overview(SectionSlide):
        title = "Performance"

        @property
        def subtitle(self):
            return "Build times"

    slide = Overview(notes="Introduce the benchmark").style(show_number=False)
    assert isinstance(slide, SlideWithMargins)
    themed = Deck([slide, SectionSlide("Details")], theme=RecipeTheme()).compile()
    assert themed.slides[0].notes == "Introduce the benchmark"
    assert texts(themed.slides[0].initial) == [
        "ClarityTheme margins",
        "Performance",
        "Build times",
    ]
    assert texts(themed.slides[1].initial) == ["ClarityTheme margins", "02", "Details"]
    with pytest.raises(TypeError, match="requires title"):
        SectionSlide()
    with pytest.raises(TypeError, match="overrides title"):
        Overview("Ignored")
    with pytest.raises(TypeError, match="overrides subtitle"):
        Overview(subtitle="Ignored")


def test_pipeline_connects_adjacent_stages(compiler):
    result = compiler.compile_view(
        Pipeline(
            PipelineStage(Text("Parse")),
            PipelineStage(Text("Lower")),
            PipelineStage(Text("Optimize")),
        )
    )

    connectors = [
        node for node in result.drawable.walk() if isinstance(node, DrawableConnector)
    ]
    assert len(connectors) == 2
    assert all(connector.start.x < connector.end.x for connector in connectors)


def test_pipeline_requires_stages_and_typed_annotations():
    with pytest.raises(ValueError, match="at least one"):
        Pipeline()
    with pytest.raises(TypeError, match="PipelineStage"):
        Pipeline(Text("Not a stage"))
    with pytest.raises(TypeError, match="annotations"):
        Pipeline(PipelineStage(Text("Parse")), annotations=("not an annotation",))


def test_keyed_children_survive_recipe_changes(font):
    content = Text("Same content").key("content")
    source = CustomSemantic(content).key("semantic")
    compiler = Compiler(
        ClarityTheme(),
        font_resolver=FileFontResolver({Font("Source Sans 3"): font}),
    )
    before = compiler.compile_view(source)
    after = Compiler(
        RecipeTheme(),
        font_resolver=FileFontResolver({Font("Source Sans 3"): font}),
    ).compile_view(source)
    changes = compiler.changes(before, after)
    assert not any(
        c.kind in ("insert", "remove") and "key:content:" in str(c.identity)
        for c in changes
    )
    assert content._modifiers == (("key", "content"),)


@pytest.mark.parametrize(
    "factory",
    [
        lambda text: BeforeAfter(text, text),
        lambda text: Metric(text, text),
        PipelineStage,
        Pill,
        Card,
        lambda text: Figure(text, caption=text),
        SlideMargins,
        SlideWithMargins,
        Slide,
        lambda text: SectionSlide(text, subtitle=text),
        lambda text: TitleAndContent(text, text),
        lambda text: TitledSlide(text, text),
    ],
)
def test_strings_are_normalized_at_construction(factory):
    assert factory("First\nSecond") == factory(Text("First\nSecond"))
    assert factory("") == factory(Text(""))


def test_mixed_content_preserves_the_supplied_view_and_its_modifiers():
    value = Text("42").key("answer").foreground_style(AccentColor)
    metric = Metric(value, "Answers")
    assert metric.value is value
    assert metric.label == Text("Answers")
    assert Card(metric).content is metric


@pytest.mark.parametrize(
    "factory",
    [
        lambda: BeforeAfter("old", 1),
        lambda: Metric(42, "label"),
        lambda: Metric("value", None),
        lambda: PipelineStage(1),
        lambda: Pill(False),
        lambda: Card(None),
        lambda: Figure("content", caption=42),
        lambda: SlideMargins(1),
        lambda: SlideWithMargins(1),
        lambda: Slide(None),
        lambda: SectionSlide(12),
        lambda: SectionSlide("Title", subtitle=12),
        lambda: TitleAndContent(1, "content"),
        lambda: TitledSlide("title", 1),
        lambda: TitledSlide(1, "content"),
    ],
)
def test_content_requires_a_string_or_view(factory):
    with pytest.raises(TypeError, match="string or a View"):
        factory()


@pytest.mark.parametrize("theme", [ClarityTheme(), EditorialTheme()])
def test_explicit_slot_styles_win_over_semantic_recipes(theme):
    supplied = Text("Custom").font(size=pt(31)).foreground_style(Color("#903366"))
    compiler = Compiler(theme)
    for view in (
        Card(supplied),
        Pill(supplied),
        PipelineStage(supplied),
        BeforeAfter("Before", supplied),
        Metric(supplied, "Label"),
        Metric("42", supplied),
        TitledSlide(supplied, "Details"),
        SectionSlide(supplied, subtitle=supplied),
    ):
        result = compiler.compile_view(view)
        labels = [
            d
            for d in result.drawable.walk()
            if isinstance(d, DrawableText) and d.text == "Custom"
        ]
        assert labels
        assert all(
            (label.font_size, label.color) == (pt(31), "#903366") for label in labels
        )


def test_component_defaults_override_ancestor_but_allow_explicit_content():
    compiler = Compiler(ClarityTheme())
    value = Text("42").font(weight="bold")
    view = (
        VStack(
            Metric(value, "Count").style(value_color=Color("#554411")),
            value,
        )
        .font(size=pt(19))
        .foreground_style(Color("#998822"))
    )
    nodes = compiler.compile_view(view).drawable.walk()
    metric, outer = [d for d in nodes if isinstance(d, DrawableText) and d.text == "42"]
    assert metric.color == "#554411"
    assert metric.font_size == compiler.environment[Metric.style_token].value_font.size
    assert outer.color == "#998822"
    assert outer.font_size == pt(19)
    assert metric.font.bold and outer.font.bold
