from dataclasses import replace
from xml.etree import ElementTree

import pytest
from pptx import Presentation

from deckkit import CompiledDeck, Compiler
from deckkit.animation import Animation, EffectKind, SlideTimeline
from deckkit.backends import pptx, svg
from deckkit.drawables import DrawableRectangle, DrawableText
from deckkit.layout import LayoutOverflow
from deckkit.theme import Color, semantic_renderer
from deckkit.themes import ClarityTheme
from deckkit.units import pt
from deckkit.views import CodeLine, HStack, Rectangle, Slide, State, Text, unbounded
from deckkit.views.semantic import Diff, DiffHunk, DiffLine


def test_from_text_keeps_source_numbers_blank_lines_and_context():
    before = "head\r\n  old\r\n\r\none\r\ntwo\r\nthree\r\nlast\r\n"
    after = "head\n  new\n\none\ntwo\nthree\n"
    diff = Diff.from_text(before, after, context_lines=1)
    assert [hunk.header for hunk in diff.hunks] == ["@@ -1,3 +1,3 @@", "@@ -6,2 +6 @@"]
    assert [
        [
            (line.role, line.text, line.old_number, line.new_number)
            for line in hunk.lines
        ]
        for hunk in diff.hunks
    ] == [
        [
            ("context", "head", 1, 1),
            ("removed", "  old", 2, None),
            ("added", "  new", None, 2),
            ("context", "", 3, 3),
        ],
        [("context", "three", 6, 6), ("removed", "last", 7, None)],
    ]
    assert len(Diff.from_text(before, after, context_lines=None).hunks) == 1
    changes = Diff.from_text(before, after, context_lines=0)
    assert all(line.role != "context" for hunk in changes.hunks for line in hunk.lines)


def test_from_text_compares_lines_without_inventing_a_trailing_blank():
    assert not Diff.from_text("x\r\n", "x").hunks
    insertion = Diff.from_text("", "\n").hunks[0]
    assert insertion.header == "@@ -0,0 +1 @@"
    assert insertion.lines == (DiffLine("added", CodeLine(""), new_number=1),)


def test_highlighting_retains_lexical_context_on_each_side(compiler):
    before = 'value = """\nsame text\n"""\n'
    after = '# value = """\nsame text\n"""\n'
    diff = Diff.from_text(before, after, language="python", layout="split")
    old, new = sorted(
        (
            node
            for node in compiler.compile_view(diff).drawable.walk()
            if isinstance(node, DrawableText) and node.text == "same text"
        ),
        key=lambda node: node.bounds.x,
    )
    assert old.color == "#745137"
    assert new.color == "#132722"


def test_split_rows_align_changes_and_fill_offered_width(compiler):
    diff = Diff(
        DiffHunk(
            DiffLine("context", "before", old_number=8, new_number=98),
            DiffLine("removed", "old first", old_number=9),
            DiffLine("removed", "old second", old_number=10),
            DiffLine("added", "new first", new_number=99),
            DiffLine("context", "after", old_number=11, new_number=100),
            header="changes",
        ),
        layout="split",
        width=unbounded,
    ).style(
        column_gap=pt(12),
        added=Diff.LineStyle(marker="+", background=Color("#00FF00")),
        removed=Diff.LineStyle(
            marker="−", background=Color("#FF0000"), accent=Color("#990000")
        ),
    )
    view = HStack(Rectangle().frame(width=pt(80)), diff.flex(), spacing=pt(8)).frame(
        width=pt(520)
    )
    nodes = tuple(compiler.compile_view(view).drawable.walk())
    labels = {
        text: sorted(
            [
                node.content_bounds
                for node in nodes
                if isinstance(node, DrawableText) and node.text == text
            ],
            key=lambda bounds: bounds.x,
        )
        for text in ("before", "after", "old first", "old second", "new first")
    }
    panel = next(
        node.bounds
        for node in nodes
        if isinstance(node, DrawableRectangle) and node.color == "#E8EEEA"
    )
    left, right = labels["before"]
    assert left.x == labels["after"][0].x == labels["old first"][0].x
    assert right.x == labels["after"][1].x == labels["new first"][0].x
    assert labels["old first"][0].y == labels["new first"][0].y
    assert labels["old first"][0].y < labels["old second"][0].y < labels["after"][0].y
    assert labels["after"][0].y == labels["after"][1].y
    panels = [
        node
        for node in nodes
        if isinstance(node, DrawableRectangle)
        and node.color in {"#00FF00", "#FF0000", "#990000"}
    ]
    assert panel.width == pt(432)
    assert [node.bounds.width for node in panels if node.color == "#FF0000"] == [
        pt(210)
    ] * 2
    added = next(node.bounds for node in panels if node.color == "#00FF00")
    assert added.width == pt(210)
    assert added.x + added.width == panel.x + panel.width
    assert [node.bounds.width for node in panels if node.color == "#990000"] == [
        pt(2)
    ] * 2


def test_default_theme_and_local_overrides_control_unified_decoration(compiler):
    style_token = Diff.style_token
    theme = ClarityTheme(
        {
            style_token: style_token.derive(
                lambda style: replace(style, background=Color("#123456"))
            )
        }
    )
    themed = Compiler(theme, font_resolver=compiler.font_resolver)
    diff = Diff.from_text("old", "new", width=pt(180)).style(
        show_hunk_headers=False,
        show_line_numbers=False,
        added=Diff.LineStyle(background=Color("#ABCDEF")),
        removed=Diff.LineStyle(),
    )
    nodes = tuple(themed.compile_view(diff).drawable.walk())
    assert [node.text for node in nodes if isinstance(node, DrawableText)] == [
        "old",
        "new",
    ]
    fills = [node for node in nodes if isinstance(node, DrawableRectangle)]
    assert [(node.color, node.bounds.width) for node in fills] == [
        ("#123456", pt(180)),
        ("#ABCDEF", pt(180)),
    ]


def test_theme_recipe_can_read_the_same_public_hunks(compiler):
    class SummaryTheme(ClarityTheme):
        @semantic_renderer(Diff)
        def diff_summary(self, component, context):
            count = sum(len(hunk.lines) for hunk in component.hunks)
            return Text(f"{count} lines")

    themed = Compiler(SummaryTheme(), font_resolver=compiler.font_resolver)
    nodes = themed.compile_view(Diff.from_text("old", "new")).drawable.walk()
    assert any(
        isinstance(node, DrawableText) and node.text == "2 lines" for node in nodes
    )


def test_fixed_width_rejects_a_listing_that_cannot_fit(compiler):
    with pytest.raises(LayoutOverflow):
        compiler.compile_view(Diff.from_text("", "some text", width=pt(24)))


def test_keys_keep_an_unchanged_line_identifiable_across_builds(compiler):
    class Build(Slide):
        def timeline(self):
            return SlideTimeline.advance_through(
                State(insert=False), State(insert=True)
            )

        def body(self, context):
            added = (DiffLine("added", "inserted", key="insertion"),)
            lines = added if context.state["insert"] else ()
            return Diff(
                DiffHunk(*lines, DiffLine("context", "keep", key="stable"), key="hunk"),
                width=pt(250),
            ).animation(Animation.smooth())

    compiled = compiler.compile_slide(Build())
    before, after = (
        next(
            node
            for node in state.drawable.walk()
            if isinstance(node, DrawableText) and node.text == "keep"
        )
        for state in compiled.states
    )
    assert before.identity == after.identity
    assert before.bounds.y < after.bounds.y
    assert any(
        effect.kind is EffectKind.MOVE and effect.identity == before.identity
        for effect in compiled.animation.builds[0].effects
    )


@pytest.mark.parametrize("layout", ["unified", "split"])
def test_diff_exports_editable_text_in_svg_and_pptx(compiler, tmp_path, layout):
    class Changes(Slide):
        def body(self, context):
            return Diff.from_text(
                "def run():\n    old = 5\n    spare = 6\n    \n",
                "def run():\n    new = 7\n    \n",
                language="python",
                layout=layout,
                width=pt(600),
            )

    slide = compiler.compile_slide(Changes())
    root = ElementTree.fromstring(svg.render(slide.initial.drawable))
    ns = {"svg": "http://www.w3.org/2000/svg"}
    svg_text = {
        "".join(text.text or "" for text in group.findall(".//svg:text", ns))
        for group in root.findall(".//svg:g", ns)
    }
    assert {"    old = 5", "    spare = 6", "    new = 7"} <= svg_text

    output = tmp_path / f"{layout}.pptx"
    pptx.render(CompiledDeck((slide,)), output)
    shapes = Presentation(output).slides[0].shapes
    editable = {shape.text for shape in shapes if shape.has_text_frame}
    assert {"    old = 5", "    spare = 6", "    new = 7"} <= editable
