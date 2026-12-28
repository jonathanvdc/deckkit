from dataclasses import dataclass, replace
from xml.etree import ElementTree

import pytest
from pptx import Presentation
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn

from deckkit import CompiledDeck
from deckkit.animation import SlideTimeline
from deckkit.backends import pptx, svg
from deckkit.canvas import CanvasScene, Stroke
from deckkit.drawables import DrawableLine, DrawableRectangle, DrawableText
from deckkit.geometry import RelativePoint
from deckkit.layout import LayoutOverflow
from deckkit.themes import Color
from deckkit.units import pt
from deckkit.views import Canvas, Grid, GridRow, Rectangle, Slide, State, Text, VStack
from deckkit.views.semantic import (
    CellStyle,
    ColumnWidth,
    RowStyle,
    Table,
    TableColumn,
    fr,
)


@dataclass(frozen=True)
class Timing:
    key: str
    label: str
    value: int
    history: tuple[int, ...] = ()


ROWS = (
    Timing("parse", "Parse", 38, (40, 38)),
    Timing("types", "Type checking and inference", 73, (89, 73)),
    Timing("total", "Total", 111, (129, 111)),
)
STRIPE = Color("#F0F4F2")
TINT = Color("#CDEBDD")
ACCENT = Color("#276349")
HEADER = Color("#E6EDF8")
BODY = Color("#233C2D")


def test_table_measures_shared_columns_and_paints_row_and_cell_styles(
    compiler, tmp_path
):
    calls = []

    def style_row(row, index, base):
        calls.append((row.key, index))
        return replace(base, rule_above=Stroke(ACCENT)) if row.key == "total" else base

    design = Table(
        ROWS,
        row_key=lambda row: row.key,
        row_style=style_row,
        columns=(
            TableColumn("Pass", lambda row: row.label, width=ColumnWidth(weight=1)),
            TableColumn(
                "After (ms)",
                lambda row: row.value,
                width=pt(100),
                format=lambda value: f"{value} ms",
                style_cell=lambda value, base: (
                    replace(base, background=TINT) if value == 73 else base
                ),
                separator=Stroke(ACCENT),
            ),
            TableColumn(
                VStack(Text("Trend", flow="verbatim"), spacing=pt(0)),
                lambda row: row.history,
                cell=lambda values: (
                    Rectangle(fill=ACCENT)
                    .frame(width=pt(32), height=pt(10))
                    .key("spark")
                ),
                style=CellStyle(alignment=RelativePoint.center),
                width=pt(100),
            ),
        ),
    ).style(
        body=RowStyle(foreground=BODY),
        alternate_row=RowStyle(background=STRIPE),
        header=RowStyle(background=HEADER, rule_below=Stroke(ACCENT)),
    )
    compiled = compiler.compile_view(design.frame(width=pt(342)))
    assert calls == [("parse", 0), ("types", 1), ("total", 2)]
    nodes = tuple(compiled.drawable.walk())
    text = {node.text: node for node in nodes if isinstance(node, DrawableText)}
    assert len(text["Type checking and inference"].metrics.lines) > 1
    assert text["Type checking and inference"].color == BODY.hex
    assert {
        text[label].bounds.x + text[label].bounds.width
        for label in ("After (ms)", "38 ms", "73 ms", "111 ms")
    } == {pt(230)}
    fills = {
        node.color: node
        for node in nodes
        if isinstance(node, DrawableRectangle) and node.color != ACCENT.hex
    }
    stripe = fills[STRIPE.hex]
    tint = fills[TINT.hex]
    assert fills[HEADER.hex].bounds.width == pt(342)
    assert stripe.bounds.width == pt(342)
    assert tint.bounds.width == pt(100)
    assert tint.bounds.x == pt(142)
    assert tint.bounds.y == stripe.bounds.y
    assert tint.bounds.height == stripe.bounds.height
    sparks = [
        node
        for node in nodes
        if isinstance(node, DrawableRectangle) and node.color == ACCENT.hex
    ]
    assert len(sparks) == 3
    assert all(spark.bounds.x == pt(276) for spark in sparks)
    assert sparks[1].bounds.y == stripe.bounds.y + (stripe.bounds.height - pt(10)) / 2

    rules = [node for node in nodes if isinstance(node, DrawableLine)]
    assert len(rules) == 4
    assert sum(rule.start.x == rule.end.x for rule in rules) == 1
    assert sum(rule.color == ACCENT.hex for rule in rules) == 3
    ElementTree.fromstring(svg.render(compiled.drawable))
    path = tmp_path / "shapes.pptx"
    pptx.render(CompiledDeck.from_views(compiled), path)
    shapes = Presentation(path).slides[0].shapes
    assert any(shape.has_text_frame and shape.text == "73 ms" for shape in shapes)
    assert not any(shape.has_table for shape in shapes)


def test_table_redistributes_width_after_a_column_reaches_its_maximum(compiler):
    table = Table(
        [("A", "B", 5)],
        columns=(
            TableColumn(
                "A",
                lambda row: row[0],
                width=ColumnWidth(
                    minimum=pt(50), ideal=pt(65), maximum=pt(75), weight=2
                ),
            ),
            TableColumn(
                "B",
                lambda row: row[1],
                width=ColumnWidth(minimum=pt(50), ideal=pt(65), weight=1),
            ),
            TableColumn("C", lambda row: row[2], width=pt(60)),
        ),
    )
    layout = compiler.compile_view(table.frame(width=pt(240))).drawable
    labels = [node for node in layout.walk() if isinstance(node, DrawableText)]
    assert labels[1].bounds.x == pt(75 + 12)
    assert labels[2].bounds.x + labels[2].bounds.width == pt(240 - 12)
    with pytest.raises(LayoutOverflow) as failure:
        compiler.compile_view(table.frame(width=pt(159)))
    assert failure.value.required[0] == pt(160)


def test_fractional_table_widths_include_padding_and_export_to_powerpoint(
    compiler, tmp_path
):
    table = Table(
        ROWS,
        pptx="native",
        columns=(
            TableColumn("Key", lambda row: row.key, width=pt(100)),
            TableColumn("Pass", lambda row: row.label, width=fr(2)),
            TableColumn(
                "After each compiler pass (ms)", lambda row: row.value, width=fr(1)
            ),
        ),
    ).frame(width=pt(520))
    compiled = compiler.compile_view(table)
    labels = {
        n.text: n for n in compiled.drawable.walk() if isinstance(n, DrawableText)
    }
    assert len(labels["After each compiler pass (ms)"].metrics.lines) > 1
    assert labels["Pass"].bounds.x == pt(112)
    assert labels["111"].bounds.x + labels["111"].bounds.width == pt(508)
    output = tmp_path / "fractions.pptx"
    pptx.render(CompiledDeck.from_views(compiled), output)
    native = Presentation(output).slides[0].shapes[0].table
    assert [column.width.pt for column in native.columns] == [100, 280, 140]


def test_fractional_table_columns_keep_formatted_numbers_together(compiler):
    table = Table(
        [1234],
        columns=(
            TableColumn("A", str, width=fr(2)),
            TableColumn("B", lambda n: n, format=lambda n: f"{n} ms", width=fr(1)),
        ),
    )
    with pytest.raises(LayoutOverflow):
        compiler.compile_view(table.frame(width=pt(240)))
    compiled = compiler.compile_view(table.frame(width=pt(480)))
    number = next(
        n
        for n in compiled.drawable.walk()
        if isinstance(n, DrawableText) and n.text == "1234 ms"
    )
    assert len(number.metrics.lines) == 1


def test_fractional_table_in_grid_wraps_custom_cell_views(compiler):
    table = Table(
        ["A long label that wraps across lines"],
        columns=(
            TableColumn("Label", str, cell=Text, width=fr(1)),
            TableColumn("Key", lambda _: "A", width=fr(1)),
        ),
    )
    grid = Grid(GridRow(table), columns=(pt(300),))
    compiled = compiler.compile_view(grid)
    first, second, label, _ = [
        n for n in compiled.drawable.walk() if isinstance(n, DrawableText)
    ]
    assert second.bounds.x - first.bounds.x == pt(150)
    assert len(label.metrics.lines) > 1


def test_table_reports_a_cell_that_cannot_fit_a_fixed_column(compiler):
    table = Table(
        ["unbreakable"],
        columns=(TableColumn("Label", lambda row: row, width=pt(70), key="label"),),
    )
    with pytest.raises(LayoutOverflow, match="key:label"):
        compiler.compile_view(table)


def test_fixed_and_ideal_column_widths_support_proposal_dependent_cells(compiler):
    proposals = []

    def cell(value):
        def draw(context, size):
            proposals.append(size.width)
            assert size.width >= pt(50)
            return CanvasScene()

        return Canvas(draw).frame(height=pt(10))

    view = Table(
        [1],
        columns=(
            TableColumn("Fixed", lambda row: row, cell=cell, width=pt(80)),
            TableColumn(
                "Ideal",
                lambda row: row,
                cell=cell,
                width=ColumnWidth(minimum=pt(83), ideal=pt(110)),
            ),
        ),
    )
    compiler.compile_view(view)
    assert proposals == [pt(56), pt(86)]


def test_table_accepts_header_only_and_rejects_duplicate_keys(compiler):
    column = TableColumn("Caption", lambda row: row, key="label")
    header = Table([], columns=(column,))
    result = compiler.compile_view(header)
    assert [n.text for n in result.drawable.walk() if isinstance(n, DrawableText)] == [
        "Caption"
    ]
    with pytest.raises(ValueError, match="column keys must be unique"):
        compiler.compile_view(Table([], columns=(column, column)))
    with pytest.raises(ValueError, match="row keys must be unique"):
        compiler.compile_view(Table(["a", "a"], columns=(column,), row_key=str))


def test_table_exports_native_cells_with_borders_styles_and_alignment(
    compiler, tmp_path
):
    table = Table(
        [("Longer label wraps across two lines", 75), ("Other", 25)],
        pptx="native",
        columns=(
            TableColumn(
                "Pass", lambda row: row[0], width=pt(163), separator=Stroke(ACCENT)
            ),
            TableColumn("After (ms)", lambda row: row[1], width=pt(99)),
        ),
    ).style(
        header=RowStyle(background=HEADER, rule_below=Stroke(ACCENT)),
        alternate_row=RowStyle(background=STRIPE),
    )
    compiled = compiler.compile_view(table)
    output = tmp_path / "native.pptx"
    pptx.render(CompiledDeck.from_views(compiled), output)
    shapes = Presentation(output).slides[0].shapes
    assert len(shapes) == 1 and shapes[0].has_table
    assert shapes[0].name.startswith("Table")
    native = shapes[0].table
    assert native.first_row
    assert [column.width.pt for column in native.columns] == [163, 99]
    assert native.rows[1].height > native.rows[2].height
    assert native.cell(1, 0).text == "Longer label wraps across two lines"
    assert native.cell(1, 0).text_frame.word_wrap
    assert native.cell(1, 1).text_frame.paragraphs[0].alignment == PP_ALIGN.RIGHT
    assert native.cell(1, 1).vertical_anchor == MSO_ANCHOR.MIDDLE
    assert str(native.cell(0, 0).fill.fore_color.rgb) == HEADER.hex[1:]
    assert str(native.cell(2, 0).fill.fore_color.rgb) == STRIPE.hex[1:]
    props = native.cell(0, 0)._tc.tcPr
    for edge in ("R", "B"):
        color = props.find(qn(f"a:ln{edge}")).find(".//" + qn("a:srgbClr"))
        assert color.get("val") == ACCENT.hex[1:]


def test_native_requested_with_custom_cells_identifies_column(compiler, tmp_path):
    result = compiler.compile_view(
        Table(
            ROWS,
            columns=(
                TableColumn(
                    "Trend",
                    lambda row: row.history,
                    cell=lambda _: VStack(Text("Trend")),
                ),
            ),
            pptx="native",
        )
    )
    assert "Trend" in svg.render(result.drawable)
    with pytest.raises(ValueError, match="column 'Trend'.*custom view"):
        pptx.render(CompiledDeck.from_views(result), tmp_path / "native.pptx")


def test_table_row_and_column_keys_retain_shape_identity_across_builds(
    compiler, tmp_path
):
    class Reveal(Slide):
        def timeline(self):
            return SlideTimeline.advance_through(State(show=False), State(show=True))

        def body(self, context):
            columns = [TableColumn("Label", lambda row: row.label, key="label")]
            if context.state["show"]:
                columns.insert(
                    0, TableColumn("After", lambda row: row.value, key="value")
                )
            return Table(
                ROWS if context.state["show"] else ROWS[1:],
                columns=columns,
                row_key=lambda row: row.key,
            )

    slide = compiler.compile_slide(Reveal())
    labels = [
        next(
            node
            for node in state.drawable.walk()
            if isinstance(node, DrawableText) and node.text == "Total"
        )
        for state in slide.states
    ]
    assert labels[0].identity == labels[1].identity
    assert labels[0].bounds != labels[1].bounds
    pptx.render(CompiledDeck((slide,)), tmp_path / "animated.pptx")


@pytest.mark.parametrize("change_table", [False, True])
def test_native_tables_allow_unrelated_builds_but_require_static_cells(
    compiler, tmp_path, change_table
):
    class Reveal(Slide):
        def timeline(self):
            return SlideTimeline.advance_through(State(show=False), State(show=True))

        def body(self, context):
            shown = context.state["show"]
            return VStack(
                Table(
                    ROWS if not change_table or shown else ROWS[:-1],
                    columns=(TableColumn("Label", lambda row: row.label),),
                    pptx="native",
                ),
                Text("More") if shown else None,
            )

    deck = CompiledDeck((compiler.compile_slide(Reveal()),))
    output = tmp_path / "animated.pptx"
    if change_table:
        with pytest.raises(
            ValueError,
            match=r"^Slide 1 \(Reveal\), build step 1: .*changes across slide builds",
        ):
            pptx.render(deck, output)
    else:
        pptx.render(deck, output)
        assert any(shape.has_table for shape in Presentation(output).slides[0].shapes)


def test_table_tracks_are_scoped_to_the_row_including_nested_tables(compiler):
    from deckkit.layout import ProposedSize
    from deckkit.layout.policies.table import TableRowLayout

    inner = Table(["a"], columns=[TableColumn("Inner", str, width=pt(80))])
    table = Table(
        ["b"],
        columns=[
            TableColumn("Outer", str, width=pt(180), cell=lambda _: inner.key("nested"))
        ],
    )
    scene = compiler.compile_view(table, trace=True).inspect()
    assert scene.layout.find(key="nested").bounds.width == pt(80)
    rows = scene.layout.find_all(layout_type=TableRowLayout)
    assert len(rows) == 4
    for row in rows:
        assert type(row.proposal) is ProposedSize
        assert [v.name for v in row.measurement.environment] == ["table.columns"]
        assert all(not cell.measurement.environment for cell in row.children)


def test_table_tracks_retain_keyed_cell_measurements_and_padding(compiler):
    table = Table(
        ["short", "longest label"],
        row_key=str,
        columns=[TableColumn("Name", str, key="name")],
    )
    layout = compiler.compile_view(table, trace=True).layout
    width = layout.root.sizing.width
    assert width.extent == layout.root.bounds.width
    (path,) = width.paths()
    cell = next(step.request for step in path if step.request)
    assert cell.key == "name"
    assert cell.identity.segments[-2].key == "row:longest label"
    assert "padding" in layout.root.explain()
    assert "row:longest label" in layout.root.explain().split("Height set")[0]
    assert [part.request.key for part in layout.root.sizing.height.inputs] == [
        "header",
        "row:short",
        "row:longest label",
    ]


def test_native_and_shape_tables_use_identical_layout_policies(compiler):
    from deckkit.layout.policies.table import TableLayout, TableRowLayout

    def policies(mode):
        view = Table(["cell"], columns=[TableColumn("Title", str)], pptx=mode)
        tree = compiler.compile_view(view).expanded_tree
        return [
            node
            for node in tree.walk()
            if isinstance(node.layout, (TableLayout, TableRowLayout))
        ]

    shapes, native = policies("shapes"), policies("native")
    assert len(shapes) == 3
    assert [n.layout for n in shapes] == [n.layout for n in native]
    assert not shapes[0].presentation.native and native[0].presentation.native


@pytest.mark.parametrize("trace", [False, True])
def test_fractional_ideal_width_does_not_split_an_exactly_fitting_number(
    compiler, trace
):
    from deckkit.views import HStack

    table = Table(
        [1234],
        columns=[
            TableColumn("X", int, format=lambda n: f"{n} ms", width=fr(5)),
            TableColumn("A", lambda _: "", width=fr(6)),
        ],
    )
    scene = compiler.compile_view(HStack(table), trace=trace)
    number = next(
        d
        for d in scene.drawable.walk()
        if isinstance(d, DrawableText) and d.text == "1234 ms"
    )
    assert len(number.metrics.lines) == 1


@pytest.mark.parametrize("trace", [False, True])
def test_content_sized_table_wraps_custom_text_like_plain_text(compiler, trace):
    def wrap(cell):
        table = Table(
            ["A long label that wraps across lines"],
            columns=[TableColumn("Label", str, cell=cell)],
        )
        scene = compiler.compile_view(table.frame(width=pt(150)), trace=trace)
        return [
            d.metrics.lines
            for d in scene.drawable.walk()
            if isinstance(d, DrawableText)
        ][-1]

    actual = wrap(Text)
    assert len(actual) > 1
    assert actual == wrap(None)


@pytest.mark.parametrize("trace", [False, True])
def test_table_publishes_its_column_widths_to_the_parent_only(compiler, trace):
    from deckkit.layout import LayoutPlan
    from deckkit.layout.policies import ResolvedTracks
    from deckkit.views import CompositeView, LayoutView

    table = Table(
        ["cell"],
        columns=(
            TableColumn("Label", str, width=fr(1)),
            TableColumn("Other", str, width=fr(2)),
        ),
    )

    class Private(CompositeView):
        def body(self, context):
            return table

    class First(LayoutView):
        def resolve_layout(self, lookup):
            return self

        def measure(self, proposal, children, context):
            direct, wrapped = children
            offer = proposal.replacing(width=pt(390), label="tracks")
            assert wrapped.measure(offer).values.get(ResolvedTracks) is None
            tracks = direct.measure(offer).values.require(ResolvedTracks)
            return LayoutPlan.box(tracks.span(0, 1), pt(10))

    scene = compiler.compile_view(First(table, Private()), inspect=True, trace=trace)
    assert scene.layout.root.bounds.width == pt(130)
    if trace:
        assert "390 pt tracks" in scene.layout.root.explain()


def test_native_table_accepts_inline_faces_and_roles_in_cell_text(tmp_path):
    from deckkit import Deck
    from deckkit.themes import CodeFont, SpanStyle

    table = Table(
        ["gemm"],
        columns=[
            TableColumn(
                Text("Calls"),
                lambda x: x,
                cell=lambda s: Text("2 × " + s).style(
                    s,
                    SpanStyle(
                        face=CodeFont,
                        text_role="code",
                        foreground=ACCENT,
                        weight="bold",
                    ),
                ),
            )
        ],
        pptx="native",
    )
    report = Deck([Slide(table)]).inspect()
    assert [
        s.text for s in report.slide(1).state().layout.font_samples(text_role="code")
    ] == ["gemm"]
    path = tmp_path / "rich-table.pptx"
    pptx.render(report.compiled, path)
    (graphic,) = Presentation(path).slides[0].shapes
    assert graphic.has_table and graphic.table.cell(0, 0).text == "Calls"
    cell = graphic.table.cell(1, 0)
    assert cell.text == "2 × gemm"
    code = cell.text_frame.paragraphs[0].runs[-1]
    assert (
        code.text == "gemm" and code.font.name == "Source Code Pro" and code.font.bold
    )
    assert str(code.font.color.rgb) == ACCENT.hex[1:]


@pytest.mark.parametrize(
    "draw", [lambda t: t.highlight("x"), lambda t: t.opacity(0.5), lambda t: t.hidden()]
)
def test_native_cells_reject_unsupported_paint_and_hidden_content(
    compiler, tmp_path, draw
):
    table = Table(
        ["x"],
        columns=[TableColumn("Call", lambda x: x, cell=lambda s: draw(Text(s)))],
        pptx="native",
    )
    result = compiler.compile_view(table)
    with pytest.raises(ValueError, match="column 'Call', row 2"):
        pptx.render(CompiledDeck.from_views(result), tmp_path / "unsupported.pptx")


def test_native_table_forwards_whole_graphic_links_and_rejects_cell_only_actions(
    tmp_path,
):
    from deckkit import Deck
    from deckkit.views import SlideNumber

    def table(content):
        return Table(
            ["x"],
            columns=[TableColumn("Call", lambda x: x, cell=lambda s: content)],
            pptx="native",
        )

    def export(view):
        path = tmp_path / "linked.pptx"
        Deck([Slide(view), Slide(Text("End")).key("end")]).write_pptx(path)
        return Presentation(path).slides

    slides = export(table(Text("x")).link_to("end"))
    (graphic,) = slides[0].shapes
    assert graphic.click_action.target_slide == slides[1]
    for view, reason in ((Text("x").link_to("end"), "link"), (SlideNumber(), "field")):
        with pytest.raises(ValueError, match=f"column 'Call', row 2.*{reason}"):
            export(table(view))


@pytest.mark.parametrize("rich", [False, True])
def test_native_cells_preserve_authored_paragraphs_and_expand_verbatim_tabs(
    tmp_path, rich
):
    from deckkit import Deck
    from deckkit.themes import CodeFont, SpanStyle

    phrase = "a b cde fg h ijk lm nop qr stuv wx yz\n\nagain"

    def cell(value):
        text = Text(phrase) if value else Text("x\ty", flow="verbatim")
        if rich:
            return text.style("cde" if value else "y", SpanStyle(face=CodeFont))
        return text

    table = Table(
        [1, 0],
        columns=[TableColumn("Word", lambda x: x, cell=cell, width=pt(135))],
        pptx="native",
    )
    output = tmp_path / "words.pptx"
    Deck([Slide(table)]).write_pptx(output)
    native = Presentation(output).slides[0].shapes[0].table
    assert native.cell(1, 0).text == phrase
    assert native.cell(2, 0).text == "x   y"


@pytest.mark.parametrize("header", [False, True])
def test_cells_that_resolve_to_text_respect_intrinsic_column_minima(compiler, header):
    width = ColumnWidth(ideal=pt(50))
    title, value = ("identifier", "x") if header else ("x", "identifier")

    def measure(column):
        return compiler.compile_view(
            Table([value], columns=[column])
        ).drawable.bounds.width

    assert measure(TableColumn(Text(title), str, width=width, cell=Text)) == measure(
        TableColumn(title, str, width=width)
    )


def test_native_wrapped_separators_retain_their_own_style_and_validation(tmp_path):
    from deckkit import Deck
    from deckkit.themes import CodeFont, SpanStyle

    def render(label, width):
        table = Table(
            ["x"],
            columns=[TableColumn("Name", str, width=pt(width), cell=lambda _: label)],
            pptx="native",
        )
        path = tmp_path / "words.pptx"
        Deck([Slide(table)]).write_pptx(path)
        cell = Presentation(path).slides[0].shapes[0].table.cell(1, 0)
        return [(r.text, r.font.name) for r in cell.text_frame.paragraphs[0].runs]

    label = Text("hello gemm").style("gemm", SpanStyle(face=CodeFont))
    parts = render(label, 120)
    assert parts == render(label, 240)
    assert [text for text, _ in parts] == ["hello ", "gemm"]
    assert parts[0][1] != parts[-1][1]
    with pytest.raises(ValueError, match="highlights"):
        render(label.highlight(" "), 120)
    with pytest.raises(ValueError, match="fixed text row"):
        render(label.anchor("word", "gemm"), 120)


def test_native_wrapped_paragraphs_allow_mixed_line_heights(tmp_path):
    from deckkit import Deck
    from deckkit.fonts import Font
    from deckkit.themes import SpanStyle, Typography

    label = Text("aa bb cc dd ee ff").style(
        "bb", SpanStyle(font=Typography(Font("Source Code Pro"), pt(52)))
    )
    table = Table(
        ["x"],
        columns=[TableColumn("Name", str, width=pt(120), cell=lambda _: label)],
        pptx="native",
    )
    path = tmp_path / "mixed.pptx"
    Deck([Slide(table)]).write_pptx(path)
    cell = Presentation(path).slides[0].shapes[0].table.cell(1, 0)
    assert cell.text_frame.paragraphs[0].line_spacing == 1.0


def test_native_tables_distinguish_paragraphs_from_identically_wrapped_text(tmp_path):
    from deckkit import Deck
    from deckkit.themes import CodeFont, SpanStyle

    class Changes(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            label = "hello\ngemm" if context.state["step"] else "hello gemm"
            return Table(
                [label],
                columns=[
                    TableColumn(
                        "ID",
                        str,
                        width=pt(120),
                        cell=lambda s: Text(s).style("gemm", SpanStyle(face=CodeFont)),
                    )
                ],
                pptx="native",
            )

    with pytest.raises(ValueError, match="changes across slide builds"):
        Deck([Changes()]).write_pptx(tmp_path / "break.pptx")


def test_native_table_preserves_ligatures_across_equivalent_requests(tmp_path):
    from deckkit import Deck
    from deckkit.fonts import Font
    from deckkit.themes import SpanStyle, Typography

    def content(text):
        primary = Typography(Font("Source Sans 3"), pt(20))
        chain = replace(primary, fallback_fonts=(Font("Source Code Pro"),))
        return Text(text).font(primary).style("t", SpanStyle(font=chain))

    table = Table(["ft"], columns=[TableColumn("ID", str, cell=content)], pptx="native")
    output = tmp_path / "joined.pptx"
    Deck([Slide(table)]).write_pptx(output)
    (run,) = (
        Presentation(output)
        .slides[0]
        .shapes[0]
        .table.cell(1, 0)
        .text_frame.paragraphs[0]
        .runs
    )
    assert run.text == "ft"
    assert run._r.xpath("./a:rPr/a:sym/@typeface") == ["Source Sans 3"]


@pytest.mark.parametrize("native", [False, True])
def test_deferred_text_and_literal_text_share_intrinsic_column_limits(tmp_path, native):
    from deckkit import Deck
    from deckkit.variables import Variable

    word = "HippoSupercalifragilistic"
    value = Variable(initial=word)

    def slide(content):
        return Slide(
            Table(
                [0],
                columns=[
                    TableColumn(
                        "H",
                        str,
                        cell=lambda _: content,
                        width=ColumnWidth(ideal=pt(50)),
                    )
                ],
                pptx="native" if native else "shapes",
            ).key("table")
        )

    deck = Deck(
        [
            slide(content)
            for content in (Text(word), Text.compose(value.inline()), value.view())
        ]
    )
    widths = [
        scene.layout.find(key="table").bounds.width for scene in deck.inspect().scenes()
    ]
    assert widths[0] > pt(50)
    assert widths == [widths[0]] * 3
    deck.write_pptx(tmp_path / "inline-ideal.pptx")
