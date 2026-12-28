import pytest

from deckkit import Compiler, Deck
from deckkit.animation import SlideTimeline
from deckkit.backends import pptx, svg
from deckkit.citations import (
    Author,
    Bibliography,
    BibliographyEntry,
    Citation,
    Citations,
    Reference,
)
from deckkit.drawables import DrawableText
from deckkit.theme import semantic_renderer
from deckkit.themes import ClarityTheme
from deckkit.variables import Counter, Variable
from deckkit.views import SectionNumber, Slide, SlideNumber, Text, VStack
from deckkit.views.semantic import Figure
from deckkit.views.slides import SectionSlide, TitleAndContent


class Content(Slide):
    def __init__(self, *children):
        self.children = children

    def body(self, context):
        return VStack(*self.children)


def labels(compiled):
    return [
        node.text for node in compiled.drawable.walk() if isinstance(node, DrawableText)
    ]


def compile_deck(compiler, *slides, variables=()):
    return compiler.compile_deck(
        Deck(slides, theme=compiler.environment.theme, variables=variables)
    )


def test_section_openers_count_even_when_the_label_is_hidden(compiler):
    deck = compile_deck(
        compiler,
        Content(SectionNumber(), SlideNumber()),
        SectionSlide("Performance", subtitle="Measurements"),
        SectionSlide("Deployment").style(show_number=False),
        Content(SectionNumber(format="02d"), SlideNumber()),
        SectionSlide(Text("Results")),
    )
    assert [labels(slide.initial) for slide in deck.slides] == [
        ["1"],
        ["01", "Performance", "Measurements"],
        ["Deployment"],
        ["02", "4"],
        ["03", "Results"],
    ]
    assert labels(compiler.compile_view(SectionSlide(Text("Preview")))) == [
        "01",
        "Preview",
    ]


def test_occurrences_survive_build_reordering_and_reappearance(compiler):
    examples = Counter(start=9)
    cache = examples.occurrence("cache")
    queries = examples.occurrence("queries")

    class Examples(Slide):
        def timeline(self):
            return SlideTimeline.steps(3)

        def body(self, context):
            examples_by_step = (
                (cache.anchor(cache.label()),),
                (queries.anchor(queries.label()),),
                (queries.anchor(queries.label()), cache.anchor(cache.label())),
            )
            return VStack(
                *examples_by_step[context.state["step"]],
                examples.view(format="02d"),
                SlideNumber(),
            )

    compiled = compile_deck(
        compiler, Examples(), Content(cache.label(), examples.view())
    )
    assert [labels(build) for build in compiled.slides[0].states] == [
        ["9", "09", "1"],
        ["10", "10", "1"],
        ["10", "9", "10", "1"],
    ]
    assert labels(compiled.slides[1].initial) == ["9", "10"]


def test_variable_snapshots_forward_references_and_reset_boundaries(compiler):
    topic = Variable(initial="Introduction")
    cache = topic.set("Caching", key="cache")
    queries = topic.update(lambda value: value + " and queries", key="queries")
    figures = Counter(reset_on=lambda slide: isinstance(slide, SectionSlide))
    first = figures.occurrence("first")
    second = figures.occurrence("second")

    slides = (
        Content(topic.view(), queries.view(), topic.view(final=True)),
        Content(cache.anchor(topic.view()), Figure(Text("Chart"), number=first)),
        SectionSlide(Text("Next")),
        Content(queries.anchor(topic.view()), Figure(Text("Chart"), number=second)),
    )
    deck = compile_deck(compiler, *slides, variables=(figures,))
    assert [labels(slide.initial) for slide in deck.slides] == [
        ["Introduction", "Caching and queries", "Caching and queries"],
        ["Caching", "Chart", "Figure 1"],
        ["01", "Next"],
        ["Caching and queries", "Chart", "Figure 1"],
    ]
    assert labels(compiler.compile_view(topic.view())) == ["Introduction"]


def test_boundary_counters_reset_then_advance_and_survive_deck_slicing(compiler):
    sections = Counter(
        start=3,
        reset_on=lambda slide: isinstance(slide, SectionSlide),
        advance_on=lambda slide: isinstance(slide, SectionSlide),
    )

    class Opener(SectionSlide):
        def body(self, context):
            return VStack(self.title, sections.view())

    deck = Deck(
        [Content(Text("Cover")), Opener(Text("First")), Opener(Text("Second"))],
        theme=compiler.environment.theme,
        variables=(sections,),
    )
    assert [
        labels(slide.initial) for slide in compiler.compile_deck(deck[1:]).slides
    ] == [
        ["First", "3"],
        ["Second", "3"],
    ]


def test_registered_variables_apply_slide_updates_before_build_occurrences(compiler):
    def read_section(previous, slide):
        return slide.title.text if isinstance(slide, SectionSlide) else previous

    title = Variable(initial="Cover", on_slide=read_section)
    visits = Variable(initial=0, on_slide=lambda previous, slide: previous + 1)
    detail = title.update(lambda previous: previous + " details", key="detail")

    class Details(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            label = title.view()
            if context.state["step"]:
                label = detail.anchor(label)
            return VStack(label, visits.view())

    deck = compile_deck(
        compiler,
        Content(title.view(), visits.view()),
        SectionSlide(Text("Performance")),
        Details(),
        Content(title.view(), visits.view()),
        SectionSlide(Text("Deployment")),
        Content(title.view(), visits.view()),
        variables=(title, visits),
    )
    assert labels(deck.slides[0].initial) == ["Cover", "1"]
    assert [labels(build) for build in deck.slides[2].states] == [
        ["Performance", "3"],
        ["Performance details", "3"],
    ]
    assert labels(deck.slides[3].initial) == ["Performance details", "4"]
    assert labels(deck.slides[5].initial) == ["Deployment", "6"]


def test_theme_reordering_or_omitting_authored_slots_preserves_numbers(compiler):
    class Alternate(ClarityTheme):
        @semantic_renderer(TitleAndContent)
        def render_title_and_content(self, component, context):
            return component.content

        @semantic_renderer(SectionSlide)
        def render_section(self, component, context):
            return VStack(component.title, SectionNumber(format="02d"))

    figures = Counter()
    first = figures.occurrence("first")
    second = figures.occurrence("second")
    theme = Alternate()
    alternate = Compiler(theme, font_resolver=compiler.font_resolver)
    compiled = alternate.compile_deck(
        Deck(
            [
                SectionSlide(Text("Section")),
                Content(
                    TitleAndContent(
                        first.anchor("Omitted"), second.anchor(second.view())
                    )
                ),
                Content(first.view(), second.view()),
            ],
            theme=theme,
        )
    )
    assert [labels(slide.initial) for slide in compiled.slides] == [
        ["Section", "01"],
        ["2"],
        ["1", "2"],
    ]


def test_citations_follow_first_build_and_export_as_editable_text(compiler, tmp_path):
    from pptx import Presentation

    references = Citations(
        {
            "smith": Reference(
                "First source", authors=(Author("Smith", "Sam"),), year=2024
            ),
            "chen": Reference(
                "Second source", authors=(Author("Chen", "Lin"),), year=2025
            ),
        }
    )

    class Claims(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            return VStack(
                references.cite("smith"),
                references.cite("chen") if context.state["step"] else None,
                references.cite("smith"),
                references.bibliography(),
            )

    compiled = compile_deck(
        compiler,
        Content(references.bibliography(final=True)),
        Claims(),
        Content(references.bibliography()),
    )
    bibliography = [
        "[1] Sam Smith (2024). First source",
        "[2] Lin Chen (2025). Second source",
    ]
    assert labels(compiled.slides[0].initial) == bibliography
    assert [labels(build) for build in compiled.slides[1].states] == [
        ["[1]", "[1]", bibliography[0]],
        ["[1]", "[2]", "[1]", *bibliography],
    ]
    assert labels(compiled.slides[2].initial) == bibliography
    assert bibliography[1] in svg.render(compiled.slides[2].initial.drawable)

    output = tmp_path / "citations.pptx"
    pptx.render(compiled, output)
    slide = Presentation(output).slides[2]
    assert [shape.text for shape in slide.shapes] == bibliography
    assert not any(shape.element.xpath(".//a:fld") for shape in slide.shapes)


def test_citation_catalog_requires_reference_records():
    with pytest.raises(TypeError, match="Citation sources must be Reference records"):
        Citations({"legacy": "Previously formatted entry"})


def test_citation_theme_can_format_and_sort_structured_references(compiler):
    class AuthorDate(ClarityTheme):
        @semantic_renderer(Citation)
        def render_citation(self, citation, context):
            author = citation.reference.authors[0]
            location = f", {citation.locator}" if citation.locator else ""
            return Text(f"({author.family} {citation.reference.year}{location})")

        @semantic_renderer(Bibliography)
        def render_bibliography(self, bibliography, context):
            return VStack(
                *sorted(
                    bibliography.entries,
                    key=lambda entry: entry.reference.authors[0].family,
                )
            )

        @semantic_renderer(BibliographyEntry)
        def render_entry(self, entry, context):
            author = entry.reference.authors[0]
            return Text(f"{author.family}, {author.given}. {entry.reference.title}")

    references = Citations(
        {
            "smith": Reference(
                "First source", authors=(Author("Smith", "Sam"),), year=2024
            ),
            "chen": Reference(
                "Second source", authors=(Author("Chen", "Lin"),), year=2025
            ),
        }
    )
    slides = [
        Content(references.bibliography(final=True)),
        Content(references.cite("smith", locator="p. 4"), references.cite("chen")),
    ]
    theme = AuthorDate()
    themed = Compiler(theme, font_resolver=compiler.font_resolver)
    result = themed.compile_deck(Deck(slides, theme=theme))
    assert labels(result.slides[0].initial) == [
        "Chen, Lin. Second source",
        "Smith, Sam. First source",
    ]
    assert labels(result.slides[1].initial) == ["(Smith 2024, p. 4)", "(Chen 2025)"]
    numeric = compile_deck(compiler, *slides)
    assert labels(numeric.slides[1].initial) == ["[1, p. 4]", "[2]"]


def test_counter_formatters_receive_only_present_values(compiler):
    counter = Counter(start=3)
    first = counter.occurrence("item")
    absent = counter.occurrence("absent")

    def render(number: int) -> str:
        return f"#{number:02d}"

    intro = Content(
        counter.view(format=render),
        absent.label(format=render),
        Text.compose("Current", counter.inline(format=render)),
        Text.compose("See ", first.inline(format=render), absent.inline(format=render)),
        Text.compose("Total ", counter.inline(format=render, final=True)),
    )
    body = Content(first.anchor(first.view(format=render)))
    start, end = compile_deck(compiler, intro, body).slides
    assert labels(start.initial) == ["Current", "See #03", "Total #03"]
    assert labels(end.initial) == ["#03"]
