import pytest

from deckkit import Deck
from deckkit.views import Slide, Text, VStack


def test_group_labels_are_independent_of_keys_and_build_identity(tmp_path):
    from pptx import Presentation

    from deckkit.backends import svg

    pair = VStack(Text("Revenue"), Text("Margin")).key("stats")
    deck = Deck([Slide(pair.grouped("Quarterly results"))])
    compiled = deck.compile()
    plain = Deck([Slide(pair)]).compile()
    assert [d.identity for d in compiled.slide(1).initial.drawable.walk()] == [
        d.identity for d in plain.slide(1).initial.drawable.walk()
    ]
    assert 'data-deckkit-name="Quarterly results"' in svg.render(
        compiled.slide(1).initial.drawable
    )
    path = tmp_path / "groups.pptx"
    deck.write_pptx(path)
    group = Presentation(path).slides[0].shapes[0]
    assert group.name == "Quarterly results"
    assert [s.text for s in group.shapes] == ["Revenue", "Margin"]
    with pytest.raises(ValueError, match="object name"):
        pair.grouped(" ")


def test_readable_names_are_unique_even_for_nested_duplicate_labels(tmp_path):
    from pptx import Presentation

    slide = Slide(
        VStack(
            Text("Overridden").named("Summary"),
            Text("Item"),
            Text("Item"),
            Text("Item").named("Item (2)"),
            Text("△" * 120),
        ).grouped("Heading")
    )
    path = tmp_path / "names.pptx"
    Deck([slide]).write_pptx(path)
    shapes = Presentation(path).slides[0].shapes[0].shapes
    names = [s.name for s in shapes]
    assert names[:3] == ["Summary", "Item", "Item (2)"]
    assert len(set(names)) == 5
    assert len(names[-1]) == 64 and names[-1].endswith("…")


def test_named_animated_objects_keep_distinct_names_and_a_debug_mode(tmp_path):
    from pptx import Presentation

    from deckkit.animation import SlideTimeline

    class Walk(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            return Text(str(context.state["step"])).key("k").named("Result")

    deck = Deck([Walk()])
    path = tmp_path / "animation.pptx"
    deck.write_pptx(path)
    assert [s.name for s in Presentation(path).slides[0].shapes] == [
        "Result",
        "Result · Build 1",
    ]
    deck.write_pptx(path, shape_names="identity")
    names = [s.name for s in Presentation(path).slides[0].shapes]
    assert all("key:k:" in name for name in names)
    assert names[1].endswith("#build-1")


def test_names_on_layout_wrappers_reach_leaf_shapes(tmp_path):
    from pptx import Presentation

    from deckkit.units import pt

    path = tmp_path / "wrapper.pptx"
    Deck([Slide(Text("Content").frame(width=pt(200)).named("Title"))]).write_pptx(path)
    assert Presentation(path).slides[0].shapes[0].name == "Title"


def test_object_labels_reject_characters_forbidden_in_svg_and_drawingml():
    with pytest.raises(ValueError, match="XML"):
        Text("x").named("Bad\x00Name")
    with pytest.raises(ValueError, match="XML"):
        VStack(Text("x")).grouped("Bad\udc80")


def test_fallback_group_names_are_derived_only_for_pptx(tmp_path):
    from xml.etree import ElementTree as ET

    from pptx import Presentation

    deck = Deck([Slide(VStack(Text("Body")).grouped().key("raw\x01label"))])
    target = tmp_path / "names.pptx"
    deck.write_pptx(target)
    assert Presentation(target).slides[0].shapes[0].name == "raw label"
    assert (
        ET.parse(deck.write_svg(tmp_path / "names.svg")).find(
            ".//*[@data-deckkit-name]"
        )
        is None
    )


def test_highlights_do_not_take_the_authored_text_name(tmp_path):
    from pptx import Presentation

    from deckkit.themes import Color
    from deckkit.views import TextLine

    view = Text(TextLine("Content", background_style=Color("#ABCDEF"))).named("Summary")
    path = tmp_path / "highlight.pptx"
    Deck([Slide(view)]).write_pptx(path)
    assert [s.name for s in Presentation(path).slides[0].shapes] == [
        "Summary · Highlight",
        "Summary",
    ]


def test_canvas_group_label_stays_on_the_group(tmp_path):
    from pptx import Presentation

    from deckkit.canvas import CanvasScene, Rect
    from deckkit.geometry import Bounds
    from deckkit.units import pt
    from deckkit.views import Canvas

    def scene(context, size):
        return CanvasScene(Rect(Bounds(pt(0), pt(0), pt(50), pt(50))))

    view = Canvas(scene).grouped("Diagram")
    path = tmp_path / "canvas.pptx"
    Deck([Slide(view)]).write_pptx(path)
    group = Presentation(path).slides[0].shapes[0]
    assert group.name == "Diagram"
    assert group.shapes[0].name == "Rectangle"


def test_editable_group_keeps_text_and_highlight_together(tmp_path):
    from pptx import Presentation

    from deckkit.themes import Color
    from deckkit.views import TextLine

    view = Text(TextLine("Content", background_style=Color("#ABCDEF"))).grouped(
        "Summary"
    )
    path = tmp_path / "highlight.pptx"
    Deck([Slide(view)]).write_pptx(path)
    (group,) = Presentation(path).slides[0].shapes
    assert group.name == "Summary"
    assert [s.text for s in group.shapes] == ["", "Content"]


def test_grouped_rows_keep_their_individual_captions(tmp_path):
    from pptx import Presentation

    path = tmp_path / "rows.pptx"
    deck = Deck([Slide(Text("Top\nBottom").preserve_row_positions().grouped("Lines"))])
    deck.write_pptx(path)
    (group,) = Presentation(path).slides[0].shapes
    assert group.name == "Lines"
    assert [s.name for s in group.shapes] == ["Top", "Bottom"]


def test_canvas_keys_are_safe_for_exported_drawing_paths():
    from deckkit.canvas import Rect
    from deckkit.geometry import Bounds
    from deckkit.units import pt

    with pytest.raises(ValueError, match="XML"):
        Rect(Bounds(pt(0), pt(0), pt(10), pt(10)), key="raw\x01key")


def test_rich_text_decorations_have_roles_and_versioned_identities(tmp_path):
    from pptx import Presentation

    from deckkit.animation import SlideTimeline
    from deckkit.themes import Color, SpanStyle
    from deckkit.views import Strikethrough, TextLine, TextSpan, Underline

    class Walk(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            ink = Color("#123456")
            style = SpanStyle(
                underline=Underline(ink), strikethrough=Strikethrough(ink)
            )
            return Text(
                TextLine(
                    TextSpan(str(context.state["step"]), style),
                    background_style=Color("#ABCDEF"),
                )
            ).grouped("Content")

    deck = Deck([Walk()])
    path = tmp_path / "animation.pptx"
    deck.write_pptx(path)
    shapes = Presentation(path).slides[0].shapes[0].shapes
    assert [s.name for s in shapes][:3] == ["Highlight", "Underline", "Strikethrough"]
    deck.write_pptx(path, shape_names="identity")
    groups = Presentation(path).slides[0].shapes
    names = [s.name for g in groups for s in (g, *g.shapes)]
    assert len(set(names)) == len(names)
    assert all("#build-1" in s.name for s in groups[1].shapes)
