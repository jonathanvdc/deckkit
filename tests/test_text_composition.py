import pytest

from deckkit import Deck
from deckkit.inspection import require_font
from deckkit.themes import CodeFont, SpanStyle
from deckkit.units import pt
from deckkit.views import Slide, Text, TextBoundary, TextLine, TextSpan


def test_compose_normalizes_adjacent_breaks_and_preserves_empty_lines():
    text = Text.compose("\r", "\n", TextBoundary("start"), TextSpan.code("x"), "\r\n\n")
    assert text.text == "\nx\n\n"
    assert text.source.boundary("start") == 1
    assert text.lines == (
        TextLine(""),
        TextLine(TextBoundary("start"), TextSpan.code("x")),
        TextLine(""),
        TextLine(""),
    )
    assert Text.compose() == Text("")
    with pytest.raises(TypeError, match="TextLine"):
        Text.compose("unsupported ", Text("view"))


def test_code_fragment_inherits_size_and_uses_complete_code_face_for_audit():
    part = TextSpan.code("map", SpanStyle(italic=True))
    prose = Text.compose("A map calls ", part, " twice").font(
        size=pt(23), weight="bold"
    )
    report = Deck([Slide(prose)]).inspect()
    scene = report.slide(1).state()
    assert not report.check(require_font(text_role="code", fixed_pitch=True))
    (code,) = scene.layout.font_samples(text_role="code")
    assert code.text == "map"
    assert code.size == pt(23)
    assert code.requested.weight == "regular"
    assert code.requested.italic
    assert part.style.face is CodeFont
    assert part.style.text_role == "code"


def test_composed_paragraph_wraps_and_styles_across_fragments(compiler):
    paragraph = Text.compose("one ", TextSpan.code("two"), " three").highlight(
        "two three"
    )
    reference = Text(TextLine("one ", TextSpan.code("two"), " three")).highlight(
        "two three"
    )

    def measure(view):
        return (
            compiler.compile_view(view.frame(width=pt(100)), inspect=True)
            .inspect()
            .layout.find(view_type=Text)
        )

    assert measure(paragraph).bounds == measure(reference).bounds
    assert measure(paragraph).font_samples() == measure(reference).font_samples()
