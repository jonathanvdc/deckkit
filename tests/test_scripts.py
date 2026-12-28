import pytest

from deckkit import Deck
from deckkit.drawables import DrawableRichText
from deckkit.themes import SpanStyle
from deckkit.units import pt
from deckkit.views import Slide, Text, TextSpan


def scripts(key="power"):
    return Text.compose(
        "x", TextSpan.superscript("2", key=key), TextSpan.subscript("i")
    ).font(size=pt(20))


def test_script_metrics_keep_distinct_baselines_and_anchors(compiler):
    scene = compiler.compile_view(scripts(), inspect=True)
    block = next(n for n in scene.drawable.walk() if isinstance(n, DrawableRichText))
    (line,) = block.metrics.lines
    x, square, i = line.runs
    assert [r.font_size for r in line.runs] == [pt(20)] * 3
    assert [r.glyph_size for r in line.runs] == [pt(20), pt(13), pt(13)]
    assert [r.rise for r in line.runs] == [pt(0), pt(6), pt(-5)]
    assert (
        scene.inspect().layout.find(view_type=Text).anchor("power").bounds.width
        == square.width
    )
    for glyph, r in zip(block.children, (x, square, i)):
        top = glyph.content_bounds.y - block.content_bounds.y
        assert top + glyph.metrics.baseline + r.rise == line.baseline
        assert top >= pt(0)
        assert top + r.metrics.line_height <= line.height


def test_script_reset_and_single_shifted_line(compiler):
    shift = SpanStyle(baseline_shift=0.4)
    assert shift.overlay(SpanStyle(baseline_shift=0)).baseline_shift == 0
    assert shift.overlay(SpanStyle(italic=True)).baseline_shift == 0.4
    assert SpanStyle(baseline_shift=1e-6).baseline_shift == 0
    for delta in [-1, 1]:
        view = Text.compose(TextSpan("x", SpanStyle(baseline_shift=delta)))
        line = next(
            n
            for n in compiler.compile_view(view).drawable.walk()
            if isinstance(n, DrawableRichText)
        ).metrics.lines[0]
        assert pt(0) <= line.baseline <= line.height
    for bad in (1.01, -1.01, float("nan")):
        with pytest.raises(ValueError, match="shift"):
            SpanStyle(baseline_shift=bad)


@pytest.mark.parametrize("table", [False, True])
def test_powerpoint_scripts_keep_parent_size_and_native_position(tmp_path, table):
    from pptx import Presentation

    from deckkit.views.semantic import Table, TableColumn

    view = scripts().font(size=pt(14))
    if table:
        view = Table(
            [0],
            columns=[
                TableColumn("Term", str, cell=lambda _: scripts(None).font(size=pt(14)))
            ],
            pptx="native",
        )
    path = tmp_path / "script.pptx"
    Deck([Slide(view)]).write_pptx(path)
    (shape,) = Presentation(path).slides[0].shapes
    frame = shape.table.cell(1, 0).text_frame if table else shape.text_frame
    runs = frame.paragraphs[0].runs
    assert [(r.text, r.font.size.pt, r._r.rPr.get("baseline")) for r in runs] == [
        ("x", 14, None),
        ("2", 14, "30000"),
        ("i", 14, "-25000"),
    ]


def test_explicit_pitch_and_script_boxes(compiler):
    view = Text.compose("A", TextSpan.subscript("i", key="index"), "B\nCrop").font(
        size=pt(11), line_height=pt(15)
    )
    result = compiler.compile_view(view, inspect=True)
    text = next(n for n in result.drawable.walk() if isinstance(n, DrawableRichText))
    assert [line.height for line in text.metrics.lines] == [pt(15)] * 2
    anchor = result.inspect().layout.find(view_type=Text).anchor("index").bounds
    glyph = text.children[1].bounds
    assert (anchor.x, anchor.y, anchor.height) == (glyph.x, glyph.y, glyph.height)
    assert anchor.width.points == pytest.approx(glyph.width.points)


@pytest.mark.parametrize("inline", [False, True])
def test_shifted_highlights_use_script_metrics_within_fixed_rows(inline):
    from deckkit.drawables import DrawableRectangle
    from deckkit.views import Inline, Rectangle, TextSelection

    marker = Inline(Rectangle().frame(width=pt(10), height=pt(8)))
    view = (
        Text.compose(
            "First\nx",
            TextSpan.superscript("2", key="power"),
            " H",
            TextSpan.subscript("2", key="count"),
            "O",
            *([marker] if inline else []),
            "\nLast",
        )
        .font(size=pt(16), line_height=pt(30))
        .highlight(TextSelection.span("power"))
        .highlight(TextSelection.span("count"))
        .key("words")
    )
    report = Deck([Slide(view)]).inspect()
    node = report.slide(1).state().layout.find(key="words")
    assert node.bounds.height == pt(90)
    boxes = [node.anchor(k).bounds for k in ("power", "count")]
    marks = [
        d.bounds
        for d in report.compiled.slides[0].initial.drawable.walk()
        if isinstance(d, DrawableRectangle)
    ]
    for box in boxes:
        assert pt(30) < box.y and box.y + box.height < pt(60)
        assert any(
            (m.y.points, m.height.points)
            == pytest.approx((box.y.points, box.height.points))
            for m in marks
        )
    assert (boxes[1].y - boxes[0].y).points == pytest.approx(16 * (0.3 + 0.25))
