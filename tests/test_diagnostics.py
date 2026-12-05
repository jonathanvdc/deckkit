import traceback

import pytest

from deckkit import Deck
from deckkit.animation import AfterPrevious, Animation, SlideTimeline, TimelineStep
from deckkit.backends.pptx_animation import PptxLoweringError
from deckkit.fonts import FileFontResolver, Font, FontEmbeddingError, FontNotFoundError
from deckkit.layout import LayoutOverflow
from deckkit.themes import ClarityTheme, Typography
from deckkit.units import pt
from deckkit.views import Grid, GridRow, Slide, State, Text
from deckkit.views.slides import TitleAndContentSlide


def test_layout_overflow_names_slide_and_step_and_keeps_geometry():
    class Results(TitleAndContentSlide):
        @property
        def title(self):
            return Text("Results")

        def timeline(self):
            return SlideTimeline.steps(2)

        def content(self, context):
            if context.state["step"] == 0:
                return Text("Opening")
            return Grid(
                GridRow(Text("First"), Text("Second")),
                columns=(pt(500), pt(500)),
                horizontal_spacing=pt(16),
            )

    deck = Deck([Slide.from_view(Text("Cover")), Results()], theme=ClarityTheme())
    with pytest.raises(
        LayoutOverflow,
        match=r"^Slide 2 \(Results\), build step 1: "
        r"Grid needs 1,016 pt of width, but only 864 pt is available",
    ) as caught:
        deck.compile()

    error = caught.value
    assert error.identity is not None and error.identity.endswith(".Grid")
    assert error.required == (pt(1016), None)
    assert error.available[0] == pt(864)


def test_font_resolution_names_the_inline_slide():
    face = Font("Missing Typeface")
    slide = TitleAndContentSlide.of(
        "Traffic", Text("Results").font(Typography(face, pt(18)))
    )
    deck = Deck([slide], theme=ClarityTheme(font=face))

    with pytest.raises(
        FontNotFoundError,
        match=r"^Slide 1 \(Traffic\), opening state: .*Missing Typeface",
    ):
        deck.compile(font_resolver=FileFontResolver({}))


def test_author_exception_keeps_its_key_and_reports_build_in_traceback():
    class Results(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            if context.state["step"]:
                return Text(context.state["missing"])
            return Text("Opening")

    deck = Deck([Results()], theme=ClarityTheme())
    with pytest.raises(KeyError) as caught:
        deck.compile()
    error = caught.value
    assert error.args == ("missing",)
    rendered = "".join(
        traceback.format_exception(type(error), error, error.__traceback__)
    )
    assert "Slide 1 (Results), build step 1" in rendered


def test_powerpoint_error_reports_the_failing_build(tmp_path):
    class Results(Slide):
        def timeline(self):
            return SlideTimeline(
                State(step=0),
                (
                    TimelineStep(State(step=1)),
                    TimelineStep(State(step=2), trigger=AfterPrevious()),
                ),
            )

        def body(self, context):
            text = "After" if context.state["step"] == 2 else "Before"
            return Text(text).key("result").animation(Animation.smooth())

    deck = Deck([Slide.from_view(Text("Cover")), Results()], theme=ClarityTheme())
    with pytest.raises(
        PptxLoweringError,
        match=r"^Slide 2 \(Results\), build step 2: .*Visual content changed",
    ):
        deck.write_pptx(tmp_path / "results.pptx")


@pytest.mark.parametrize("extension", ["pptx", "svg"])
def test_embedding_error_reports_first_use_of_the_face(make_font, tmp_path, extension):
    face = Font("Restricted Typeface")
    font = make_font(face.family, fs_type=2)

    class Results(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            if context.state["step"]:
                return Text("A").font(Typography(face, pt(18)))
            return Text("A")

    # Give the opening state its own embeddable face so the failure belongs to step 1.
    body_face = Font("Body Typeface")
    body_font = make_font(body_face.family)
    resolver = FileFontResolver({face: str(font), body_face: str(body_font)})
    deck = Deck([Results()], theme=ClarityTheme(font=body_face))
    output = tmp_path / f"results.{extension}"

    with pytest.raises(
        FontEmbeddingError,
        match=r"^Slide 1 \(Results\), build step 1: .*forbid embedding",
    ):
        if extension == "pptx":
            deck.write_pptx(output, font_resolver=resolver, embed_fonts=True)
        else:
            deck.write_svg(output, step=1, font_resolver=resolver, embed_fonts=True)
    assert not output.exists()
