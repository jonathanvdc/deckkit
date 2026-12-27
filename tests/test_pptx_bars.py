from io import BytesIO
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest
from pptx import Presentation
from pptx.enum.chart import XL_CHART_TYPE, XL_DATA_LABEL_POSITION

from deckkit import Deck
from deckkit.charts import (
    Axis,
    BandScaleSpec,
    BarMark,
    Chart,
    DataLabel,
    Legend,
    LinearScaleSpec,
    value,
)
from deckkit.themes import Color
from deckkit.views import Slide


def _export(tmp_path, mark, **options):
    path = tmp_path / "bars.pptx"
    chart = Chart(mark, pptx="native", **options)
    Deck([Slide(chart)]).write_pptx(path)
    return Presentation(path).slides[0].shapes[0].chart


@pytest.mark.parametrize("horizontal", [False, True])
def test_native_bars_keep_domain_and_group_order_with_sparse_categories(
    tmp_path, horizontal
):
    rows = [("α", "A", 3), ("α", "B", 5), ("β", "B", -1)]
    category = value("Grade", lambda r: r[0])
    quantity = value("Score", lambda r: r[2])
    mark = BarMark(
        rows,
        x=quantity if horizontal else category,
        y=category if horizontal else quantity,
        orientation="horizontal" if horizontal else "vertical",
        color=value("Team", lambda r: r[1]),
        position="grouped",
    )
    band = BandScaleSpec(domain=("β", "α"))
    scale = LinearScaleSpec(domain=(-2, 10))
    chart = _export(
        tmp_path,
        mark,
        legend=Legend(title=""),
        x_scale=scale if horizontal else band,
        y_scale=band if horizontal else scale,
    )
    assert chart.chart_type == (
        XL_CHART_TYPE.BAR_CLUSTERED if horizontal else XL_CHART_TYPE.COLUMN_CLUSTERED
    )
    assert [s.name for s in chart.series] == ["A", "B"]
    assert [c.label for c in chart.plots[0].categories] == ["β", "α"]
    assert [s.values for s in chart.series] == [(None, 3), (-1, 5)]
    assert all(not s.invert_if_negative for s in chart.series)
    assert chart.category_axis._element.xpath("./c:crosses/@val") == ["autoZero"]
    assert chart.value_axis.minimum_scale == -2
    assert chart.value_axis.maximum_scale == 10
    assert chart.plots[0].overlap == -11 and chart.plots[0].gap_width == 36
    assert chart.has_legend and not chart.plots[0].has_data_labels


def _bars(data, **kwargs):
    return BarMark(
        data,
        x=value("Label", lambda r: r[0]),
        y=value("Time", lambda r: r[1]),
        **kwargs,
    )


def test_category_names_and_suffixes_stay_literal_in_the_workbook(tmp_path):
    rows = [("=2+2", 32), ("https://example.org/", 60)]
    chart = _export(
        tmp_path,
        _bars(
            rows,
            fill=lambda r: Color("#123456" if r[1] == 32 else "#FF0000"),
            label=DataLabel(position="inside", suffix="%"),
        ),
        x_axis=Axis(label_rotation=-45, grid=False, label_policy="all"),
    )
    labels = chart.plots[0].data_labels
    assert labels.number_format == 'General"%"' and not labels.number_format_is_linked
    assert labels.position == XL_DATA_LABEL_POSITION.INSIDE_END
    assert chart.category_axis._element.xpath("./c:tickLblSkip/@val") == ["1"]
    assert chart.category_axis._element.xpath("./c:txPr/a:bodyPr/@rot") == [
        str(-45 * 60000)
    ]
    assert [str(p.format.fill.fore_color.rgb) for p in chart.series[0].points] == [
        "123456",
        "FF0000",
    ]
    with ZipFile(tmp_path / "bars.pptx") as package:
        (book,) = [s for s in package.namelist() if s.endswith(".xlsx")]
        with ZipFile(BytesIO(package.read(book))) as workbook:
            sheet = ElementTree.fromstring(workbook.read("xl/worksheets/sheet1.xml"))
            assert not sheet.findall(".//{*}f") and not sheet.findall(".//{*}hyperlink")
            assert [
                c.find("{*}v").text
                for c in sheet.findall(".//{*}c")
                if c.get("t", "n") == "n"
            ] == ["32", "60"]


@pytest.mark.parametrize(
    "bars,reason",
    [
        (_bars([("a", 1), ("a", 2)]), "one bar"),
        (_bars([("a", 1)], label=lambda r: "Here"), "custom bar text"),
        (_bars([("a", 3)], baseline=1), "zero baseline"),
        (_bars([("a", 3)], visible=lambda _: False), "hidden"),
        (_bars([("a", None), ("b", 2)], missing_label="missing"), "missing"),
    ],
)
def test_unrepresentable_bar_features_suggest_shape_export(tmp_path, bars, reason):
    with pytest.raises(ValueError, match=f"Slide 1.*{reason}.*shapes"):
        _export(tmp_path, bars)


def test_boolean_magnitudes_are_serialized_as_numbers(tmp_path):
    bars = _bars([("x", True), ("y", False)], label=True)
    chart = _export(tmp_path, bars)
    from deckkit.drawables import DrawableText

    slide = Deck([Slide(Chart(bars, x_axis=None, y_axis=None))]).compile().slide(1)
    assert [
        d.text for d in slide.initial.drawable.walk() if isinstance(d, DrawableText)
    ] == ["1", "0"]
    assert chart.series[0].values == (1, 0)


def test_all_missing_group_keeps_its_series_color_and_blank_cells(tmp_path):
    mark = BarMark(
        [("x", "A", 3), ("x", "B", None)],
        x=value("x", lambda r: r[0]),
        y=value("y", lambda r: r[2]),
        color=value("G", lambda r: r[1]),
        position="grouped",
    )
    chart = _export(tmp_path, mark, legend=Legend(title=""))
    assert chart.has_legend and len(chart.series) == 2
    assert chart.series[1].values == (None,)
    assert (
        chart.series[0].format.fill.fore_color.rgb
        != chart.series[1].format.fill.fore_color.rgb
    )


def test_native_export_cannot_reveal_elided_automatic_labels(tmp_path):
    from deckkit.units import pt

    view = Chart(
        _bars([("a", 1), ("b", 1)], label=DataLabel(position="inside")),
        x_axis=None,
        y_axis=None,
        y_scale=LinearScaleSpec(domain=(0, 1000)),
        label_policy="automatic",
        pptx="native",
    ).frame(width=pt(100), height=pt(100))
    with pytest.raises(ValueError, match="omits bar labels"):
        Deck([Slide(view)]).write_pptx(tmp_path / "omitted.pptx")


def test_sparse_chart_stays_sparse_until_after_excel_limits_are_checked(tmp_path):
    from deckkit.drawables.chart import DrawableChart

    mark = BarMark(
        [(1, 2)],
        x=value("x", lambda r: r[0]),
        y=value("y", lambda r: r[1]),
        position="grouped",
        group=value("series", lambda _: 0),
        group_domain=range(1000),
    )
    chart = Chart(
        mark,
        x_scale=BandScaleSpec(domain=tuple(range(1000))),
        x_axis=None,
        legend=None,
        pptx="native",
    )
    deck = Deck([Slide(chart)])
    (source,) = [
        n
        for n in deck.compile().slide(1).initial.drawable.walk()
        if isinstance(n, DrawableChart)
    ]
    assert len(source.data.plot.series) == 1000
    assert sum(len(s.bars) for s in source.data.plot.series) == 1
    with pytest.raises(ValueError, match="255 series"):
        deck.write_pptx(tmp_path / "sparse.pptx")


def test_empty_declared_color_group_uses_its_ordinal_swatch(tmp_path):
    from deckkit.charts import OrdinalScaleSpec

    mark = BarMark(
        [("x", "A", 1)],
        x=value("x", lambda r: r[0]),
        y=value("y", lambda r: r[2]),
        color=value("Team", lambda r: r[1]),
        position="grouped",
        group_domain=("A", "B"),
    )
    scale = OrdinalScaleSpec([Color("#ABABAB"), Color("#123456")], domain=("A", "B"))
    chart = _export(tmp_path, mark, color_scale=scale, legend=Legend(title=""))
    assert chart.series[1].values == (None,)
    assert str(chart.series[1].format.fill.fore_color.rgb) == "123456"


def test_no_legend_does_not_resolve_colors_for_unpainted_cells(tmp_path):
    from deckkit.charts import OrdinalScaleSpec
    from deckkit.themes import DesignToken

    mark = BarMark(
        [("x", "A", 1), ("x", "B", None)],
        x=value("x", lambda r: r[0]),
        y=value("y", lambda r: r[2]),
        color=value("team", lambda r: r[1]),
        position="grouped",
    )
    scale = OrdinalScaleSpec(
        (Color("#ABABAB"), DesignToken("unused")), domain=("A", "B")
    )
    assert not _export(tmp_path, mark, legend=None, color_scale=scale).has_legend


@pytest.mark.parametrize("horizontal", [False, True])
@pytest.mark.parametrize("visible", [True, False])
def test_native_category_font_coverage_includes_thinned_ticks(
    tmp_path, horizontal, visible
):
    from deckkit.fonts import Font
    from deckkit.themes import ChartTickTextStyle, Typography
    from deckkit.units import pt

    labels = ["a", "Ɓ" * 32, "c"]
    category, amount = value("X", str), value("Y", len)
    mark = BarMark(
        labels,
        x=amount if horizontal else category,
        y=category if horizontal else amount,
        orientation="horizontal" if horizontal else "vertical",
    )
    axis = Axis() if visible else None
    view = (
        Chart(
            mark,
            pptx="native",
            x_axis=None if horizontal else axis,
            y_axis=axis if horizontal else None,
            legend=None,
        )
        .with_token(
            ChartTickTextStyle,
            Typography(
                Font("Source Code Pro"), pt(15), fallback_fonts=(Font("Source Sans 3"),)
            ),
        )
        .frame(width=pt(500) if horizontal else pt(200), height=pt(200))
    )
    deck = Deck([Slide(view)])
    path = tmp_path / "category.pptx"
    if visible:
        if not horizontal:
            assert all(
                "Ɓ" not in run.text
                for run in deck.inspect().slide(1).state().layout.font_samples()
            )
        with pytest.raises(ValueError, match="font fallback for category"):
            deck.write_pptx(path)
    else:
        deck.write_pptx(path)
        assert Presentation(path).slides[0].shapes[0].has_chart


def test_native_tick_coverage_uses_expanded_tabs_but_preserves_workbook_text(tmp_path):
    from deckkit.fonts import Font
    from deckkit.themes import ChartTickTextStyle, Typography
    from deckkit.units import pt

    labels = ["ab\tcd", "ef"]
    view = Chart(
        BarMark(labels, x=value("X", str), y=value("Y", len)),
        pptx="native",
        x_axis=Axis(),
        y_axis=None,
        legend=None,
    ).with_token(
        ChartTickTextStyle,
        Typography(
            Font("Source Code Pro"), pt(15), fallback_fonts=(Font("Source Sans 3"),)
        ),
    )
    path = tmp_path / "tabs.pptx"
    Deck([Slide(view)]).write_pptx(path)
    chart = Presentation(path).slides[0].shapes[0].chart
    assert [c.label for c in chart.plots[0].categories] == labels
