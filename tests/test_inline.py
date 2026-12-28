from deckkit.fonts import FileFontResolver, Font
from deckkit.measurement import (
    InlineBox,
    PillowMeasurer,
    StyledTextLine,
    StyledTextSpan,
    layout_styled_text,
)
from deckkit.units import pt


def test_adjacent_inline_objects_set_row_extents(font):
    face = Font("Face")
    result = layout_styled_text(
        PillowMeasurer(),
        FileFontResolver({face: font}),
        (
            StyledTextLine(
                tuple(
                    StyledTextSpan("\ufffc", face, pt(12), 1, "#111111", inline_index=i)
                    for i in range(2)
                )
            ),
        ),
        pt(50),
        "wrapped",
        inline_boxes=(
            InlineBox(pt(12), pt(22), pt(20)),
            InlineBox(pt(16), pt(25), pt(12)),
        ),
    )
    (line,) = result.lines
    assert (line.width, line.height, line.baseline) == (pt(28), pt(33), pt(20))
    assert [line.run_bounds(run).y for run in line.runs] == [pt(0), pt(8)]
    assert line.source_offsets == (1, 2)
