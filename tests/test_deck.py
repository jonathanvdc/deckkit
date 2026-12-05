from dataclasses import FrozenInstanceError

import pytest

from deckkit import Deck
from deckkit.animation import OnAdvance, SlideTimeline
from deckkit.backends import pptx
from deckkit.units import inch, pt
from deckkit.views import Slide, SlideNumber, State, Text, VStack


class NamedSlide(Slide):
    def __init__(self, title):
        self.title = title

    def body(self, context):
        return Text(f"{self.title}: {context.state.get('step', 0)}").key("title")


def test_deck_is_an_immutable_sequence(compiler):
    slides = [NamedSlide("One"), NamedSlide("Two")]
    deck = Deck(iter(slides), theme=compiler.environment.theme)
    slides.clear()
    assert len(deck) == 2
    assert deck[-1].title == "Two"
    assert isinstance(deck[:1], Deck)
    assert list(deck[:1]) == [deck[0]]
    with pytest.raises(FrozenInstanceError):
        deck.slides = ()
    with pytest.raises(TypeError, match="Slide"):
        Deck([Text("Not a slide")], theme=compiler.environment.theme)


def test_deck_slice_preserves_presentation_configuration(compiler):
    deck = Deck(
        [NamedSlide("One"), NamedSlide("Two")],
        theme=compiler.environment.theme,
        width=inch(10),
        height=inch(5.625),
    )

    sliced = deck[:1]
    assert sliced.theme is deck.theme
    assert sliced.width == deck.width
    assert sliced.height == deck.height


def test_deck_validates_presentation_configuration(compiler):
    with pytest.raises(TypeError, match="theme"):
        Deck([], theme="not a theme")
    with pytest.raises(TypeError, match="theme"):
        Deck([], theme=None)
    with pytest.raises(TypeError, match="Expected Length"):
        Deck([], theme=compiler.environment.theme, width=960)
    with pytest.raises(ValueError, match="positive"):
        Deck([], theme=compiler.environment.theme, height=pt(0))


def test_deck_compiles_and_writes_pptx(compiler, font, tmp_path):
    from pptx import Presentation

    from deckkit.fonts import FileFontResolver, Font

    deck = Deck(
        [NamedSlide("One")],
        theme=compiler.environment.theme,
        width=inch(10),
        height=inch(5.625),
    )
    resolver = FileFontResolver({Font("Source Sans 3"): font})
    compiled = deck.compile(State(step=3), font_resolver=resolver)
    assert compiled.slides[0].initial.drawable.bounds.width == inch(10)
    assert compiled.slides[0].initial.drawable.bounds.height == inch(5.625)

    output = tmp_path / "deck-method.pptx"
    deck.write_pptx(output, State(step=3), font_resolver=resolver)
    presentation = Presentation(output)
    assert presentation.slide_width == 10 * 914400
    assert presentation.slides[0].shapes[0].text == "One: 3"


def test_compile_deck_and_export_order(compiler, tmp_path):
    from pptx import Presentation

    deck = Deck(
        [NamedSlide("One"), NamedSlide("Two")], theme=compiler.environment.theme
    )
    result = compiler.compile_deck(deck, State(step=2))
    assert len(result.slides) == 2
    assert [
        slide.initial.drawable.children[0].children[0].text for slide in result.slides
    ] == [
        "One: 2",
        "Two: 2",
    ]
    # Repeated keys are scoped per slide, not per deck.
    output = tmp_path / "deck.pptx"
    pptx.render(result, output)
    assert [slide.shapes[0].text for slide in Presentation(output).slides] == [
        "One: 2",
        "Two: 2",
    ]


def test_empty_deck(compiler):
    assert (
        compiler.compile_deck(Deck([], theme=compiler.environment.theme)).slides == ()
    )


def test_slide_number_previews_use_logical_slide_order_and_share_it_across_builds(
    compiler,
):
    from deckkit.backends import svg
    from deckkit.drawables import DrawableText

    class NumberedSlide(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            return VStack(Text(str(context.state["step"])), SlideNumber())

    deck = Deck([NumberedSlide()] * 2, theme=compiler.environment.theme)
    compiled = compiler.compile_deck(deck)
    for index, slide in enumerate(compiled.slides, start=1):
        for state in slide.states:
            number = next(
                node
                for node in state.drawable.walk()
                if isinstance(node, DrawableText) and node.is_slide_number
            )
            assert number.text == str(index)
            assert f">{index}</text>" in svg.render(state.drawable)

    preview = compiler.compile_view(SlideNumber(), slide_number=12)
    assert ">12</text>" in svg.render(preview.drawable)


def test_pptx_slide_number_fields_follow_physical_slide_order(compiler, tmp_path):
    from uuid import UUID

    from pptx import Presentation

    from deckkit.themes import Color

    class NumberedSlide(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            return VStack(
                Text("Ordinary text"),
                SlideNumber().foreground_style(Color("#123456")),
            )

    deck = Deck([NumberedSlide()] * 2, theme=compiler.environment.theme)
    compiled = compiler.compile_deck(deck)
    for result, expected in (
        (compiled, [1, 2]),
        (compiled.expanding_steps(), [1, 2, 3, 4]),
    ):
        output = tmp_path / f"numbers-{len(expected)}.pptx"
        pptx.render(result, output)
        ids = set()
        for slide, number in zip(Presentation(output).slides, expected):
            text, numbered = slide.shapes
            assert text.element.xpath(".//a:fld") == []
            assert numbered.text == str(number)
            (field,) = numbered.element.xpath(".//a:fld")
            assert field.get("type") == "slidenum"
            ids.add(UUID(field.get("id")))
            assert numbered.element.xpath(
                ".//a:fld/a:rPr/a:solidFill/a:srgbClr/@val"
            ) == ["123456"]
        assert len(ids) == len(expected)


def test_slide_timeline_and_static_expansion(compiler):
    class NumberedSlide(NamedSlide):
        def timeline(self):
            return SlideTimeline.steps(3)

    slide = NumberedSlide("One")
    compiled = compiler.compile_deck(Deck([slide], theme=compiler.environment.theme))
    assert compiled.slides[0].is_animated
    assert all(
        isinstance(build.trigger, OnAdvance)
        for build in compiled.slides[0].animation.builds
    )
    static = compiled.expanding_steps()
    assert len(static.slides) == 3
    assert all(not item.is_animated for item in static.slides)
    assert [
        item.initial.drawable.children[0].children[0].text for item in static.slides
    ] == ["One: 0", "One: 1", "One: 2"]


def test_steps_require_a_positive_integer():
    with pytest.raises(ValueError, match="at least one"):
        SlideTimeline.steps(0)
    with pytest.raises(TypeError, match="integer"):
        SlideTimeline.steps(True)


def test_slide_timeline_must_return_a_timeline(compiler):
    class InvalidSlide(NamedSlide):
        def timeline(self):
            return None

    with pytest.raises(TypeError, match="must return SlideTimeline"):
        compiler.compile_slide(InvalidSlide("Invalid"))


def test_canvas_root_preserves_content_bounds(compiler):
    from deckkit.drawables import Drawable
    from deckkit.units import pt

    compiled = compiler.compile_view(Text("Small"))
    canvas = compiled.drawable
    assert isinstance(canvas, Drawable)
    from deckkit.drawables import DrawableGroup

    assert isinstance(canvas, DrawableGroup)
    assert canvas.bounds.x == canvas.bounds.y == pt(0)
    assert canvas.bounds.width == compiler.width
    assert canvas.bounds.height == compiler.height
    (content,) = canvas.children
    assert content.bounds.width < canvas.bounds.width
    assert content.identity == compiled.expanded_tree.identity
