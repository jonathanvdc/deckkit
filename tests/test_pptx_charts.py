from io import BytesIO
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest
from pptx import Presentation
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION

from deckkit import Deck
from deckkit.animation import SlideTimeline
from deckkit.charts import (
    Axis,
    Chart,
    Legend,
    LinearScaleSpec,
    LineMark,
    LineSegment,
    OrdinalScaleSpec,
    value,
)
from deckkit.themes import Color
from deckkit.units import pt
from deckkit.views import Slide, Text, VStack


def _line(*, factor=1, **kwargs):
    return LineMark(
        [("Old", 1, 4), ("New", 2, 6), ("Old", 3, 8), ("Old", 9, 10), ("New", 9, 7)],
        x=value("Size", lambda r: r[1]),
        y=value("Cost", lambda r: r[2] * factor),
        color=value("Series", lambda r: r[0]),
        **kwargs,
    )


def _chart(*, factor=1, **kwargs):
    return Chart(
        _line(factor=factor),
        pptx="native",
        x_axis=Axis(title="Size", grid=False),
        y_axis=Axis(title="Cost"),
        x_scale=LinearScaleSpec(domain=(0, 10)),
        y_scale=LinearScaleSpec(domain=(0, 20)),
        color_scale=OrdinalScaleSpec([Color("#114488"), Color("#D27512")]),
        legend=Legend(position="bottom", title=""),
        **kwargs,
    ).frame(width=pt(500), height=pt(280))


def test_native_chart_preserves_numeric_spacing_style_and_editable_data(tmp_path):
    deck = Deck([Slide(_chart().named("Trend"))])
    path = tmp_path / "lines.pptx"
    deck.write_pptx(path)
    (shape,) = Presentation(path).slides[0].shapes
    assert shape.name == "Trend" and shape.width.pt == 500 and shape.height.pt == 280
    chart = shape.chart
    assert chart.chart_type == XL_CHART_TYPE.XY_SCATTER_LINES_NO_MARKERS
    assert [s.name for s in chart.series] == ["Old", "New"]
    first, second = chart.series
    assert first.values == (4, 8, 10) and second.values == (6, 7)
    assert str(second.format.line.color.rgb) == "D27512"
    assert first.format.line.width.pt == 1.5
    assert chart.legend.position == XL_LEGEND_POSITION.BOTTOM
    x, y = chart.category_axis, chart.value_axis
    assert (
        x.axis_title.text_frame.text == "Size"
        and y.axis_title.text_frame.text == "Cost"
    )
    assert x.maximum_scale == 10 and y.maximum_scale == 20
    assert y.has_major_gridlines and not x.has_major_gridlines
    with ZipFile(path) as package:
        xml = ElementTree.fromstring(package.read("ppt/charts/chart1.xml"))
        ids = [int(v.get("val")) for v in xml.findall(".//{*}axId")]
        crossed = {int(v.get("val")) for v in xml.findall(".//{*}crossAx")}
        assert len(crossed) == 2 and set(ids) == crossed
        assert all(0 <= n < 2**32 for n in ids)
        assert [float(v.text) for v in xml.findall(".//{*}xVal//{*}v")] == [
            1,
            3,
            9,
            2,
            9,
        ]
        assert [n.text for n in xml.findall(".//{*}f")] == [
            "Sheet1!$B$1",
            "Sheet1!$A$2:$A$4",
            "Sheet1!$B$2:$B$4",
            "Sheet1!$B$6",
            "Sheet1!$A$7:$A$8",
            "Sheet1!$B$7:$B$8",
        ]
        (workbook,) = [name for name in package.namelist() if name.endswith(".xlsx")]
        data_id = xml.find("{*}externalData").get(
            "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
        )
        relations = ElementTree.fromstring(
            package.read("ppt/charts/_rels/chart1.xml.rels")
        )
        assert [r.get("Target") for r in relations if r.get("Id") == data_id] == [
            "../" + workbook.removeprefix("ppt/")
        ]
        with ZipFile(BytesIO(package.read(workbook))) as data:
            sheet = ElementTree.fromstring(data.read("xl/worksheets/sheet1.xml"))
            assert [
                float(cell.find("{*}v").text)
                for cell in sheet.findall(".//{*}c")
                if cell.get("t", "n") == "n"
            ] == [1, 4, 3, 8, 9, 10, 2, 6, 9, 7]
            strings = ElementTree.fromstring(data.read("xl/sharedStrings.xml"))
            assert [v.text for v in strings.findall(".//{*}t")] == ["Old", "New"]


def test_shapes_remain_default_and_svg_keeps_measured_geometry(tmp_path):
    from deckkit.backends import svg

    def build(mode):
        return Deck(
            [Slide(Chart(_line(), **mode).frame(width=pt(520), height=pt(300)))]
        )

    plain, native = build({}), build({"pptx": "native"})
    assert svg.render(plain.compile().slide(1).initial.drawable) == svg.render(
        native.compile().slide(1).initial.drawable
    )
    path = tmp_path / "chart.pptx"
    plain.write_pptx(path)
    with ZipFile(path) as package:
        assert not any(name.startswith("ppt/charts") for name in package.namelist())
    with pytest.raises(ValueError, match="pptx"):
        Chart(_line(), pptx="yes")


@pytest.mark.parametrize(
    "chart, reason",
    [
        (
            Chart(_line(segment=lambda a, b: LineSegment()), pptx="native"),
            "segment callback",
        ),
        (Chart(_line(label=True), pptx="native"), "direct line labels"),
        (Chart(_line(), x_axis=Axis(tick_mark=None), pptx="native"), "custom x-axis"),
        (Chart(_line(), y_axis=Axis(line=None), pptx="native"), "custom y-axis"),
        (
            Chart(_line(), y_axis=Axis(label_policy="none"), pptx="native"),
            "custom y-axis",
        ),
        (Chart(_line(), x_axis=Axis(formatter=str), pptx="native"), "custom x-axis"),
        (Chart(_line(), legend=Legend(title="Custom"), pptx="native"), "custom legend"),
        (Chart(_line(visible=lambda v: v[0] == "New"), pptx="native"), "visible"),
        (
            Chart(_line(), y_scale=LinearScaleSpec(domain=(0, 8)), pptx="native"),
            "clipped",
        ),
    ],
)
def test_native_chart_does_not_silently_lose_unsupported_content(
    chart, reason, tmp_path
):
    deck = Deck([Slide("Introduction"), Slide(chart)])
    with pytest.raises(ValueError, match=f"Slide 2.*chart.*{reason}.*pptx='shapes'"):
        deck.write_pptx(tmp_path / "chart.pptx")


@pytest.mark.parametrize("dynamic", [False, True])
def test_only_static_native_chart_is_allowed_in_an_animated_slide(tmp_path, dynamic):
    class Report(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            step = context.state["step"]
            return VStack(Text(str(step)), _chart(factor=1 + step if dynamic else 1))

    path = tmp_path / "chart.pptx"
    deck = Deck([Report()])
    if dynamic:
        with pytest.raises(ValueError, match="changes across slide builds"):
            deck.write_pptx(path)
    else:
        deck.write_pptx(path)
        assert sum(s.has_chart for s in Presentation(path).slides[0].shapes) == 1


def test_editor_cannot_reassign_colors_between_groups_and_legend_entries(tmp_path):
    mark = LineMark(
        [(0, 0, "A", "B"), (0, 1, "B", "A"), (1, 1, "A", "B"), (1, 0, "B", "A")],
        x=value("X", lambda r: r[0]),
        y=value("Y", lambda r: r[1]),
        group=value("Group", lambda r: r[2]),
        color=value("Style", lambda r: r[3]),
    )
    chart = Chart(
        mark,
        legend=Legend(title=""),
        pptx="native",
        color_scale=OrdinalScaleSpec(
            [Color("#880000"), Color("#000088")], domain=("A", "B")
        ),
    )
    with pytest.raises(ValueError, match="matching legend"):
        Deck([Slide(chart)]).write_pptx(tmp_path / "chart.pptx")


def test_native_chart_suggests_how_to_omit_the_color_channel_heading(tmp_path):
    with pytest.raises(ValueError, match="Set Legend"):
        Deck([Slide(Chart(_line(), pptx="native"))]).write_pptx(tmp_path / "chart.pptx")


@pytest.mark.parametrize(
    "label", ["{=2+2}", "=2+2", "mailto:info@example.org", "R&D <2026>"]
)
def test_native_series_names_are_written_as_literal_workbook_text(tmp_path, label):
    line = LineMark([1, 2], x=value("X", float), y=value("Y", float), series=label)
    path = tmp_path / "literal.pptx"
    Deck([Slide(Chart(line, pptx="native"))]).write_pptx(path)
    assert Presentation(path).slides[0].shapes[0].chart.series[0].name == label
    with ZipFile(path) as package:
        (workbook,) = [n for n in package.namelist() if n.endswith(".xlsx")]
        with ZipFile(BytesIO(package.read(workbook))) as data:
            sheet = ElementTree.fromstring(data.read("xl/worksheets/sheet1.xml"))
            assert not sheet.findall(".//{*}f") and not sheet.findall(".//{*}hyperlink")
            strings = ElementTree.fromstring(data.read("xl/sharedStrings.xml"))
            assert [t.text for t in strings.findall(".//{*}t")] == [label]


@pytest.mark.parametrize("name", ["s" * 32768, "😀" * 16384], ids=["ascii", "utf16"])
def test_native_series_names_cannot_truncate_in_the_workbook(tmp_path, name):
    line = LineMark([1, 2], x=value("X", float), y=value("Y", float), series=name)
    with pytest.raises(ValueError, match="cell text limit"):
        Deck([Slide(Chart(line, pptx="native"))]).write_pptx(tmp_path / "long.pptx")


def test_native_plot_retains_custom_insets_and_stroke_and_uses_only_visible_fonts(
    tmp_path,
):
    from deckkit.canvas import Stroke
    from deckkit.charts import ChartInsets, CompositeChartContent
    from deckkit.fonts import Font
    from deckkit.theme import (
        ChartAxisTitleTextStyle,
        ChartLegendTextStyle,
        ChartTickTextStyle,
        Typography,
    )

    line = _line(
        stroke=Stroke(
            dash=(pt(4), pt(2)), line_cap="round", line_join="bevel", opacity=0.5
        )
    )
    view = Chart(
        CompositeChartContent(line),
        pptx="native",
        x_axis=None,
        y_axis=None,
        legend=None,
        plot_insets=ChartInsets(left=pt(100)),
    ).frame(width=pt(500), height=pt(260))
    for token in (ChartLegendTextStyle, ChartAxisTitleTextStyle, ChartTickTextStyle):
        view = view.with_token(
            token, token.set(Typography(Font("Unavailable font"), pt(12)))
        )
    path = tmp_path / "style.pptx"
    Deck([Slide(view)]).write_pptx(path)
    chart = Presentation(path).slides[0].shapes[0].chart
    assert not chart.has_legend and not chart.category_axis.visible
    (pos,) = chart._chartSpace.xpath(".//c:manualLayout/c:x/@val")
    assert float(pos) == pytest.approx((100 + 2) / 500)
    assert (
        len(
            chart._chartSpace.xpath(
                ".//c:ser/c:spPr/a:ln[@cap='rnd'][a:bevel][a:custDash]//a:alpha[@val='50000']"
            )
        )
        == 2
    )


def test_workbook_rejects_more_series_than_office_can_display(tmp_path):
    mark = LineMark(
        range(512),
        x=value("n", float),
        y=value("v", float),
        group=value("Series", lambda n: n // 2),
    )
    with pytest.raises(ValueError, match="limit of 255 series"):
        Deck([Slide(Chart(mark, legend=None, pptx="native"))]).write_pptx(
            tmp_path / "many.pptx"
        )


@pytest.mark.parametrize("two_charts", [False, True])
def test_swapping_layers_cannot_fork_a_native_workbook(tmp_path, two_charts):
    from deckkit.views import ZStack

    class Stack(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            chart = _chart().key("data")
            other = (_chart() if two_charts else Text("Overlay")).key("other")
            return (
                ZStack(chart, other) if context.state["step"] else ZStack(other, chart)
            )

    path = tmp_path / "swap.pptx"
    if two_charts:
        with pytest.raises(ValueError, match="stacking order"):
            Deck([Stack()]).write_pptx(path)
    else:
        Deck([Stack()]).write_pptx(path)
        slide = Presentation(path).slides[0]
        assert [s.has_chart for s in slide.shapes] == [False, True, False]
        with ZipFile(path) as package:
            assert len([n for n in package.namelist() if n.endswith(".xlsx")]) == 1


def test_native_major_unit_follows_collision_thinning_in_the_measured_plot(tmp_path):
    chart = Chart(
        LineMark([0, 1], x=value("x", float), y=value("y", float)),
        x_axis=Axis(tick_count=30),
        y_axis=None,
        pptx="native",
    ).frame(width=pt(180), height=pt(120))
    path = tmp_path / "ticks.pptx"
    Deck([Slide(chart)]).write_pptx(path)
    x = Presentation(path).slides[0].shapes[0].chart.category_axis
    assert x.major_unit == pytest.approx(0.2)


def test_native_chart_anchor_uses_the_exported_manual_plot_area(tmp_path):
    from deckkit.annotations import Anchor, Annotated, Label
    from deckkit.charts import PlotPoint
    from deckkit.views import Rectangle

    chart = _chart(anchors={"point": PlotPoint(2.5, 15)}).key("plot")
    target = Label(
        Anchor.descendant("plot", "point"),
        Rectangle().frame(width=pt(10), height=pt(10)),
    )
    path = tmp_path / "anchor.pptx"
    Deck([Slide(Annotated(chart, target))]).write_pptx(path)
    plot, marker = Presentation(path).slides[0].shapes

    def component(name):
        (v,) = plot.chart._chartSpace.xpath(f".//c:manualLayout/c:{name}/@val")
        return float(v)

    assert marker.left + marker.width / 2 == pytest.approx(
        plot.left + plot.width * (component("x") + component("w") * 0.25), abs=1
    )
    assert marker.top + marker.height / 2 == pytest.approx(
        plot.top + plot.height * (component("y") + component("h") * 0.25), abs=1
    )


@pytest.mark.parametrize("title", ["Ɓ", "xƁ", "x", "∑", None])
def test_native_chart_never_substitutes_the_primary_for_a_used_fallback(
    tmp_path, title
):
    from deckkit.fonts import Font
    from deckkit.theme import ChartAxisTitleTextStyle, Typography

    view = Chart(
        _line(), pptx="native", x_axis=Axis(title=title), y_axis=None, legend=None
    ).with_token(
        ChartAxisTitleTextStyle,
        Typography(
            Font("Source Code Pro"), pt(15), fallback_fonts=(Font("Source Sans 3"),)
        ),
    )
    deck = Deck([Slide(view)])
    path = tmp_path / "title.pptx"
    if title and "Ɓ" in title:
        scene = deck.inspect().slide(1).state()
        assert any(
            "Ɓ" in run.text and run.resolved.family == "Source Sans 3"
            for run in scene.layout.font_samples()
        )
        with pytest.raises(ValueError, match="fallback font.*Ɓ.*pptx='shapes'"):
            deck.write_pptx(path)
    else:
        deck.write_pptx(path)
        chart = Presentation(path).slides[0].shapes[0].chart
        if title:
            (style,) = chart._chartSpace.xpath(".//c:title//a:defRPr")
            for slot in ("latin", "ea", "cs", "sym"):
                assert style.xpath(f"./a:{slot}/@typeface") == ["Source Code Pro"]
