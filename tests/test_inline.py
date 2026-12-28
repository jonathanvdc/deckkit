import pytest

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


def test_inline_contents_wrap_and_keep_range_anchors(tmp_path):
    from zipfile import ZipFile

    from pptx import Presentation

    from deckkit import Deck
    from deckkit.views import (
        Inline,
        InlineField,
        Rectangle,
        Slide,
        Text,
        TextSelection,
        TextSpan,
    )

    badge = Inline(
        Rectangle().frame(width=pt(60), height=pt(30)).key("badge"), key="mark"
    )
    paragraph = (
        Text.compose(
            InlineField(lambda c: "Start"), " ", badge, TextSpan("!", key="tail")
        )
        .font(size=pt(18))
        .highlight(TextSelection.span("mark"))
        .key("label")
    )
    deck = Deck([Slide(paragraph.frame(width=pt(90)))])
    layout = deck.inspect().slide(1).state().layout
    view = layout.find(key="badge")
    label = layout.find(key="label")
    anchor = label.anchor("mark").bounds
    assert anchor.center == view.bounds.center
    assert anchor.height.points == pytest.approx(30)
    assert label.anchor("tail").bounds.x == view.bounds.x + view.bounds.width
    assert view.bounds.y > label.bounds.y
    path = tmp_path / "inline.pptx"
    deck.write_pptx(path)
    assert "\ufffc" not in ZipFile(path).read("ppt/slides/slide1.xml").decode()
    assert [
        s.text
        for s in Presentation(path).slides[0].shapes
        if s.has_text_frame and s.text
    ] == ["Start", "!"]
    svg = deck.write_svgs(tmp_path / "svg")[0].read_text()
    assert "\ufffc" not in svg and "Start" in svg


def test_inline_view_contributes_its_custom_baseline_and_never_splits(compiler):
    from deckkit.views import Inline, Rectangle, Text

    bar = (
        Rectangle()
        .frame(width=pt(36), height=pt(42))
        .alignment_guide("first_baseline", lambda box: pt(23))
        .key("bar")
    )
    view = (
        Text.compose("x", Inline(bar, key="object"), "y")
        .anchor("left", "x")
        .key("caption")
    )
    layout = compiler.compile_view(view, inspect=True).inspect().layout
    label = layout.find(key="caption")
    assert label.anchor("object").bounds == layout.find(key="bar").bounds
    assert label.bounds.height == pt(42)


def test_hidden_inline_objects_reserve_their_anchor_without_paint(compiler):
    from deckkit.drawables import DrawableRectangle
    from deckkit.views import Inline, Text, TextSelection

    def build(hidden):
        obj = Text("icon")
        view = (
            Text.compose(
                "before ", Inline(obj.hidden() if hidden else obj, key="slot"), " after"
            )
            .highlight(TextSelection.span("slot"))
            .key("parent")
        )
        scene = compiler.compile_view(view, inspect=True)
        anchor = scene.inspect().layout.find(key="parent").anchor("slot")
        assert anchor.visible is not hidden
        assert (
            any(isinstance(n, DrawableRectangle) for n in scene.drawable.walk())
            is not hidden
        )
        return anchor.bounds

    assert build(True) == build(False)


def test_inline_preserves_paragraph_identity(compiler):
    from deckkit.views import Inline, Rectangle, Text

    def label(view):
        return (
            compiler.compile_view(view.key("label"), inspect=True)
            .inspect()
            .layout.find(key="label", view_type=Text)
        )

    assert (
        label(Text("one")).identity
        == label(
            Text.compose("one", Inline(Rectangle().frame(width=pt(10), height=pt(10))))
        ).identity
    )

    class Bad:
        def as_inline(self):
            return None

    with pytest.raises(TypeError, match="as_inline"):
        Text.compose(Bad())


def test_object_does_not_resize_an_unrelated_row(compiler):
    from deckkit.drawables import DrawableRichText
    from deckkit.themes import SpanStyle, Typography
    from deckkit.views import Inline, Text, TextSpan

    title = TextSpan("A", SpanStyle(font=Typography(Font("Source Sans 3"), pt(38))))

    def height(*parts):
        scene = compiler.compile_view(Text.compose(title, "B", *parts))
        return next(
            x for x in scene.drawable.walk() if isinstance(x, DrawableRichText)
        ).content_bounds.height

    assert height() == height("\n", Inline(Text("icon")), " next")


def test_nested_citations_are_numbered_in_reading_order():
    from deckkit import Deck
    from deckkit.citations import Citations, Reference
    from deckkit.drawables import DrawableText
    from deckkit.views import Inline, Slide, Text

    papers = Citations({name: Reference(name) for name in "abc"})
    paragraph = Text.compose(
        papers.inline("a"),
        " ",
        Inline(Text.compose(papers.inline("b"))),
        " ",
        papers.inline("c"),
    )
    canvas = Deck([Slide(paragraph)]).compile().slides[0].initial.drawable
    assert [
        n.text.strip()
        for n in sorted(
            (n for n in canvas.walk() if isinstance(n, DrawableText)),
            key=lambda x: x.bounds.x,
        )
    ] == ["[1]", "[2]", "[3]"]


def test_small_inline_view_preserves_the_exact_pitch_of_scripted_text():
    from deckkit import Deck
    from deckkit.views import Inline, Rectangle, Slide, Text, TextSpan

    def paragraph(*extra):
        return (
            Text.compose("A", TextSpan.subscript("i"), *extra)
            .font(size=pt(11), line_height=pt(15))
            .key("line")
        )

    tiny = Inline(Rectangle().frame(width=pt(1), height=pt(1)))
    report = Deck([Slide(paragraph()), Slide(paragraph(tiny))]).inspect()
    assert [s.layout.find(key="line").bounds.height for s in report.scenes()] == [
        pt(15),
        pt(15),
    ]


def test_inline_object_preserves_mixed_size_highlight_and_text_geometry():
    from deckkit import Deck
    from deckkit.drawables import DrawableRectangle, DrawableText
    from deckkit.theme import SpanStyle, Typography
    from deckkit.views import Math, Slide, Text, TextSelection, TextSpan

    large = SpanStyle(font=Typography(Font("Source Sans 3"), pt(40)))
    paragraph = (
        Text.compose(TextSpan("A", large), TextSpan("b", key="small"), Math("c"))
        .highlight(TextSelection.span("small"))
        .key("para")
    )
    report = Deck([Slide(paragraph)]).inspect()
    anchor = report.slide(1).state().layout.find(key="para").anchor("small")
    canvas = report.compiled.slides[0].initial.drawable
    mark = next(d for d in canvas.walk() if isinstance(d, DrawableRectangle))
    glyph = next(
        d for d in canvas.walk() if isinstance(d, DrawableText) and d.text == "b"
    )

    def extent(box):
        return (box.x.points, box.y.points, box.width.points, box.height.points)

    assert extent(mark.bounds) == pytest.approx(extent(glyph.bounds))
    assert extent(mark.bounds) == pytest.approx(extent(anchor.bounds))


def test_hidden_inline_slots_follow_transparent_wrappers_and_line_selections():
    from deckkit import Deck
    from deckkit.drawables import DrawableRectangle
    from deckkit.views import Inline, Math, MathEvolution, Slide, Text, TextSelection

    hidden = Math("x").hidden()
    for obj in (
        hidden,
        hidden.frame(width=pt(45)),
        hidden.padding(pt(1)),
        hidden.reserve_size(Math("y")),
        MathEvolution({0: hidden, 1: "y"}).at(0, reserve="both"),
    ):
        paragraph = (
            Text.compose(Inline(obj, key="slot"), "\nvisible")
            .highlight(TextSelection.lines(1), key="first")
            .anchor("two", TextSelection.lines(1, 2))
            .key("paragraph")
        )
        report = Deck([Slide(paragraph)]).inspect()
        body = report.slide(1).state().layout.find(key="paragraph")
        assert not body.anchor("slot").visible
        assert not body.anchor("first").visible
        assert body.anchor("two").visible
        assert not any(
            isinstance(n, DrawableRectangle)
            for n in report.compiled.slides[0].initial.drawable.walk()
        )


def test_paragraph_export_interleaves_editable_shapes_in_reading_order(tmp_path):
    from xml.etree import ElementTree as ET
    from zipfile import ZipFile

    from deckkit import Deck
    from deckkit.views import Math, Slide, Text

    paragraph = Text.compose("If ", Math("x>0"), ", then ", Math("y<0"), ".")
    deck = Deck([Slide(paragraph)])
    root = ET.parse(deck.write_svgs(tmp_path / "svg")[0])
    labels = [
        t.text
        for t in root.iter()
        if t.tag.rsplit("}", 1)[-1] in ("title", "text") and t.text
    ]
    file = tmp_path / "inline.pptx"
    deck.write_pptx(file)
    with ZipFile(file) as z:
        slide = ET.fromstring(z.read("ppt/slides/slide1.xml"))
    sequence = []
    for item in slide.find(".//{*}spTree"):
        if item.tag.endswith("}sp"):
            sequence.append("".join(t.text for t in item.findall(".//{*}t")))
        elif item.tag.endswith("}AlternateContent"):
            sequence.append(item.find(".//{*}cNvPr").get("descr"))
    assert sequence == labels == ["If ", "x>0", ", then ", "y<0", "."]


def test_inline_text_inspection_matches_the_authored_paragraph_once():
    from deckkit import Deck
    from deckkit.views import InlineField, Math, Slide, Text

    for prefix in ("Value ", InlineField(lambda _: "Value ")):
        content = Text.compose(prefix, Math("x")).key("author")
        report = Deck([Slide(content)]).inspect()
        assert report.slide(1).state().layout.find(view_type=Text).key == "author"


def test_inline_slot_tracks_insertions_and_explicit_keys_take_precedence():
    from deckkit import Deck
    from deckkit.views import Math, Slide, Text, VStack

    def identity(prefix, formula, slot):
        row = Text.compose(*prefix, formula.as_inline(key=slot)).key("row")
        other = Text.compose(Math("z").as_inline(key=slot))
        layout = Deck([Slide(VStack(row, other))]).inspect().slide(1).state().layout
        return layout.find(key="row").equations()[-1].root.identity

    assert identity([], Math("x"), "x/a") == identity([Math("y")], Math("x"), "x/a")
    assert identity([], Math("x").key("source"), "a") == identity(
        [Math("y")], Math("x").key("source"), "b"
    )
