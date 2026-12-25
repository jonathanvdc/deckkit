from dataclasses import FrozenInstanceError, dataclass

import pytest

from deckkit import Deck
from deckkit.animation import OnAdvance, SlideTimeline, Transition
from deckkit.backends import pptx, svg
from deckkit.themes import ClarityTheme
from deckkit.units import inch, pt
from deckkit.views import Slide, SlideNumber, State, Text, VStack
from deckkit.views.slides import SectionSlide, SlideWithMargins, TitleAndContentSlide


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


def test_default_theme_matches_explicit_clarity_and_is_local_to_each_deck():
    slide = TitleAndContentSlide.of("Results", "210 ms")
    deck = Deck([slide])
    assert isinstance(deck.theme, ClarityTheme)
    assert deck.theme is not Deck([slide]).theme
    assert isinstance(Deck([slide], theme=None).theme, ClarityTheme)
    assert deck[:].theme is deck.theme

    explicit = Deck([slide], theme=ClarityTheme())
    assert svg.render(deck.compile().slides[0].initial.drawable) == svg.render(
        explicit.compile().slides[0].initial.drawable
    )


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


def test_compile_slide_keeps_speaker_notes(compiler):
    for slide in (
        Slide(Text("Results"), notes="Mention the sample size."),
        SlideWithMargins("Results", notes="Mention the sample size."),
        TitleAndContentSlide.of(
            "Results", Text("26% faster"), notes="Mention the sample size."
        ),
        SectionSlide("Results", notes="Mention the sample size.").style(
            show_number=False
        ),
    ):
        assert compiler.compile_slide(slide).notes == "Mention the sample size."


def test_slide_accepts_static_or_dynamic_content(compiler):
    class Result(Slide):
        def content(self, context):
            return context.state["result"]

    value = Text("Saved").key("result")
    assert Slide(value).body(None) is value
    slide = Result(notes="Reveal the result")
    result = compiler.compile_slide(slide, State(result="Saved"))
    assert "Saved" in svg.render(result.initial.drawable)
    assert result.notes == "Reveal the result"

    with pytest.raises(TypeError, match="requires.*content"):
        Slide()
    with pytest.raises(TypeError, match="overrides content"):
        Result("Ignored")


def test_slide_rejects_conflicting_notes():
    class Summary(Slide):
        @property
        def speaker_notes(self):
            return "Ask for questions"

    assert Summary("Results").speaker_notes == "Ask for questions"
    with pytest.raises(TypeError, match="overrides speaker_notes"):
        Summary("Results", notes="Ignored")


def test_slide_notes_must_be_text(compiler):
    with pytest.raises(TypeError, match="Slide notes must be a string or None"):
        compiler.compile_slide(Slide(Text("Results"), notes=42))


def test_slide_subclass_can_keep_its_own_notes_field(compiler):
    @dataclass(frozen=True)
    class Walkthrough(Slide):
        notes: tuple[str, ...]

        def body(self, context):
            return Text(self.notes[0])

    slide = compiler.compile_slide(Walkthrough(("Visible takeaway",)))
    assert slide.notes is None
    assert "Visible takeaway" in svg.render(slide.initial.drawable)


def test_pptx_writes_speaker_notes_for_logical_and_expanded_slides(compiler, tmp_path):
    from pptx import Presentation

    notes = "Ask for guesses.\n\nAfter the reveal, explain 282 → 210 ms."

    class Results(Slide):
        @property
        def speaker_notes(self):
            return notes.replace("\n", "\r\n")

        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            return (
                Text("26% faster")
                .hidden(when=context.state["step"] == 0)
                .transition(Transition.fade())
            )

    deck = Deck(
        [Results(), Slide(Text("Summary"), notes=""), NamedSlide("End")],
        theme=compiler.environment.theme,
    )
    path = tmp_path / "animated.pptx"
    deck.write_pptx(path)
    animated, blank, unannotated = Presentation(path).slides
    assert animated.notes_slide.notes_text_frame.text == notes
    assert animated.element.xpath("p:timing")
    assert all("Ask for guesses" not in shape.text for shape in animated.shapes)
    assert not blank.has_notes_slide
    assert not unannotated.has_notes_slide

    path = tmp_path / "expanded.pptx"
    pptx.render(deck.compile().expanding_steps(), path)
    opening, reveal, blank, unannotated = Presentation(path).slides
    for slide in (opening, reveal):
        assert slide.notes_slide.notes_text_frame.text == notes
        assert not slide.element.xpath("p:timing")
    assert not blank.has_notes_slide
    assert not unannotated.has_notes_slide


def test_empty_deck(compiler):
    assert (
        compiler.compile_deck(Deck([], theme=compiler.environment.theme)).slides == ()
    )


def test_deck_writes_svg_states_in_presentation_order(compiler, tmp_path, monkeypatch):
    class AnimatedSlide(NamedSlide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            return VStack(super().body(context), SlideNumber())

    deck = Deck(
        [NamedSlide("Opening"), AnimatedSlide("Result")],
        theme=compiler.environment.theme,
    )
    directory = tmp_path / "previews"
    openings = deck.write_svgs(directory)
    assert [path.name for path in openings] == [
        "slide-01-state-00.svg",
        "slide-02-state-00.svg",
    ]
    assert ">Opening: 0</text>" in openings[0].read_text(encoding="utf-8")
    assert ">Result: 0</text>" in openings[1].read_text(encoding="utf-8")

    open_font = svg.open_embeddable_font
    encoded_faces = []

    def count_font(path, index):
        encoded_faces.append((path, index))
        return open_font(path, index)

    monkeypatch.setattr(svg, "open_embeddable_font", count_font)
    compiled = deck.compile()
    all_paths = svg.write_svgs(compiled, directory, all_states=True, embed_fonts=True)
    assert [path.name for path in all_paths] == [
        "slide-01-state-00.svg",
        "slide-02-state-00.svg",
        "slide-02-state-01.svg",
    ]
    assert len(encoded_faces) == 1

    single = deck.write_svg(tmp_path / "result.svg", slide=2, step=1, embed_fonts=True)
    assert len(encoded_faces) == 2
    markup = single.read_text(encoding="utf-8")
    assert markup == all_paths[-1].read_text(encoding="utf-8")
    assert ">Result: 1</text>" in markup
    assert ">2</text>" in markup
    assert "data:font/woff" in markup


@pytest.mark.parametrize(
    ("slide", "step", "error", "message"),
    [
        (0, 0, IndexError, "Slide 0"),
        (2, 0, IndexError, "Slide 2"),
        (1, -1, IndexError, "Build step -1"),
        (1, 1, IndexError, "Build step 1"),
        (True, 0, TypeError, "Slide number"),
        (1, False, TypeError, "Build step"),
    ],
)
def test_write_svg_rejects_invalid_slide_or_step(
    compiler, tmp_path, slide, step, error, message
):
    deck = Deck([NamedSlide("One")], theme=compiler.environment.theme)
    output = tmp_path / "invalid.svg"
    with pytest.raises(error, match=message):
        deck.write_svg(output, slide=slide, step=step)
    assert not output.exists()


def test_slide_number_previews_use_logical_slide_order_and_share_it_across_builds(
    compiler,
):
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
