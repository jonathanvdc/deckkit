import pytest
from test_text_ranges import expanded_texts, measured_anchor

from deckkit.views import (
    Code,
    CodeLine,
    CodeSelection,
    CodeSpan,
    Text,
    TextBoundary,
    TextLine,
    TextRange,
    TextSelection,
)


def test_source_selections(compiler):
    text = Text(
        TextLine("abc", TextBoundary("a"), "def", TextBoundary("b")),
        TextLine(""),
        TextLine("ghi"),
    )
    assert text.source.resolve(TextSelection.between("a", "b")).ranges == (
        TextRange(3, 6),
    )
    assert text.source.resolve(TextSelection.lines(2, 3)).ranges == (TextRange(7, 11),)
    assert (
        measured_anchor(compiler, text.range_anchor("focus", TextSelection.lines(2)))[
            0
        ].height.points
        > 0
    )
    with pytest.raises(ValueError, match="boundary"):
        text.source.resolve(TextSelection.between("a", "missing"))


@pytest.mark.parametrize("animated", [True, False])
def test_disjoint_selections_follow_code_keys_and_scopes(compiler, animated):
    listing = Code(
        CodeLine(
            CodeSpan("x", "name"), " + ", CodeSpan("x", "name.variable"), key="sum"
        ),
        CodeLine("x", key="result"),
        animate_lines=animated,
    )
    names = CodeSelection.token("name")
    assert listing.source.resolve(names).ranges == (TextRange(0, 1), TextRange(4, 5))
    assert listing.source.resolve(CodeSelection.within("result", "x")).ranges == (
        TextRange(6, 7),
    )
    assert listing.source.resolve(TextSelection.literal("x", occurrence="all")).ranges[
        -1
    ] == TextRange(6, 7)
    boxes = [
        measured_anchor(compiler, listing.range_anchor("focus", sel))[0]
        for sel in (names, CodeSelection.line("sum"))
    ]
    assert boxes[0] == boxes[1]
    lines = expanded_texts(compiler, listing.highlight_range(names))
    assert [s.background is not None for s in lines[0].styled_lines[0].spans] == [
        True,
        False,
        True,
    ]
