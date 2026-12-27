"""Write native, workbook-backed PowerPoint charts."""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from typing import Any

from .._xml import require_xml_text
from ..drawables.chart import (
    BarPlot,
    ChartAxis,
    ChartData,
    ChartText,
    DrawableChart,
    LinePlot,
    PlotData,
)
from ._pptx_drawing import apply_fill, apply_font, apply_stroke, xml_element
from ._pptx_native import incompatible


@dataclass(frozen=True)
class _WorkbookData:
    """Use the chart library's cell ranges while writing literal author labels."""

    source: Any

    def xml_bytes(self, chart_type: Any) -> bytes:
        return bytes(self.source.xml_bytes(chart_type))

    @property
    def xlsx_blob(self) -> bytes:
        from xlsxwriter import Workbook

        stream = BytesIO()
        with Workbook(
            stream,
            {
                "in_memory": True,
                "strings_to_formulas": False,
                "strings_to_urls": False,
            },
        ) as book:
            # Delegate layout to the writer used to compute chart references.
            sheet = book.add_worksheet()
            # Some releases still interpret array formulas despite the
            # strings_to_formulas flag. Force text for every label.
            sheet.add_write_handler(
                str,
                lambda ws, row, col, value, *args: ws.write_string(
                    row, col, value, *args
                ),
            )
            self.source._workbook_writer._populate_worksheet(book, sheet)
        return stream.getvalue()


def _check_label(node: DrawableChart, value: str) -> None:
    require_xml_text(value, "Chart label")
    if len(value.encode("utf-16-le")) > 2 * 32767:
        raise incompatible(node, "exceeds Excel's cell text limit")


def _style(target: Any, style: ChartText) -> None:
    apply_font(
        target,
        style.font,
        style.size,
        style.color,
        1,
        None,
        explicit_typeface=style.explicit_typeface,
    )


def _axis(target: Any, spec: ChartAxis, data: ChartData) -> None:
    from pptx.enum.chart import XL_AXIS_CROSSES, XL_TICK_LABEL_POSITION, XL_TICK_MARK

    if spec.domain:
        target.minimum_scale, target.maximum_scale = spec.domain
        target.crosses = (
            XL_AXIS_CROSSES.AUTOMATIC
            if isinstance(data.plot, BarPlot)
            else XL_AXIS_CROSSES.MINIMUM
        )
    else:
        target.tick_label_position = XL_TICK_LABEL_POSITION.LOW
    target.visible = spec.visible
    target.has_major_gridlines = spec.grid
    if spec.interval:
        target.major_unit = spec.interval
    if spec.grid:
        apply_stroke(
            target.major_gridlines.format.line, data.grid_color, data.grid_width
        )
    if not spec.visible:
        return
    apply_stroke(target.format.line, data.axis_color, data.axis_width)
    target.major_tick_mark = XL_TICK_MARK.NONE
    assert data.ticks is not None
    _style(target.tick_labels.font, data.ticks)
    if spec.all_categories:
        # CT_CatAx places the label interval ahead of tick marks and extLst.
        skip = xml_element("c:tickLblSkip", val=1)
        target._element.insert_element_before(
            skip, "c:tickMarkSkip", "c:noMultiLvlLbl", "c:extLst"
        )
    if spec.rotation:
        (body,) = target._element.xpath("./c:txPr/a:bodyPr")
        body.set("rot", str(round(spec.rotation * 60000)))
    if spec.title:
        target.has_title = True
        frame = target.axis_title.text_frame
        frame.text = spec.title
        assert data.titles is not None
        _style(frame.paragraphs[0].font, data.titles)


def _workbook(node: DrawableChart, plot: PlotData) -> tuple[Any, _WorkbookData]:
    from pptx.chart.data import CategoryChartData, XyChartData
    from pptx.enum.chart import XL_CHART_TYPE

    # Excel stores category series in columns and XY series in separate
    # tables stacked vertically with a heading and a spacer between them.
    if len(plot.series) > 255:
        raise incompatible(node, "exceeds Excel's limit of 255 series")
    rows = (
        sum(len(s.points) + 2 for s in plot.series) - 1
        if isinstance(plot, LinePlot)
        else len(plot.categories) + 1
    )
    if rows > 1048576:
        raise incompatible(node, "exceeds Excel's worksheet row limit")
    if isinstance(plot, LinePlot):
        xy = XyChartData()  # type: ignore[no-untyped-call]
        for line in plot.series:
            _check_label(node, line.name)
            series = xy.add_series(line.name)  # type: ignore[no-untyped-call]
            for x, y in line.points:
                series.add_data_point(x, y)
        return XL_CHART_TYPE.XY_SCATTER_LINES_NO_MARKERS, _WorkbookData(xy)
    table = CategoryChartData()  # type: ignore[no-untyped-call]
    for category in plot.categories:
        _check_label(node, category)
    table.categories = plot.categories
    for bars in plot.series:
        _check_label(node, bars.name)
        values: list[float | None] = [None] * len(plot.categories)
        for bar in bars.bars:
            values[bar.index] = bar.value
        table.add_series(bars.name, values)  # type: ignore[no-untyped-call]
    kind = (
        XL_CHART_TYPE.BAR_CLUSTERED
        if plot.horizontal
        else XL_CHART_TYPE.COLUMN_CLUSTERED
    )
    return kind, _WorkbookData(table)


def _label_format(prefix: str, suffix: str) -> str:
    def literal(text: str) -> str:
        if not text:
            return ""
        return '"' + text.replace('"', r'"\""') + '"'

    before, after = literal(prefix), literal(suffix)
    number = before + "General" + after
    return number if not prefix else number + ";" + before + "-General" + after


def _style_bars(chart: Any, data: ChartData, plot: BarPlot) -> None:
    from pptx.enum.chart import XL_DATA_LABEL_POSITION

    bars = chart.plots[0]
    bars.gap_width = min(500, round(100 * plot.group_gap))
    bars.overlap = -round(100 * plot.bar_gap)
    for native, series in zip(chart.series, plot.series):
        native.invert_if_negative = False
        if series.color is not None:
            apply_fill(native.format.fill, series.color, 1)
        else:
            for bar in series.bars:
                apply_fill(native.points[bar.index].format.fill, bar.color, 1)
    if plot.labels:
        bars.has_data_labels = True
        labels = bars.data_labels
        labels.show_value = True
        labels.position = (
            XL_DATA_LABEL_POSITION.INSIDE_END
            if plot.labels.inside
            else XL_DATA_LABEL_POSITION.OUTSIDE_END
        )
        labels.number_format = _label_format(plot.labels.prefix, plot.labels.suffix)
        assert data.label_text is not None
        _style(labels.font, data.label_text)


def add_native_chart(shapes: Any, node: DrawableChart, name: str | None) -> Any:
    from pptx.enum.chart import XL_LEGEND_POSITION
    from pptx.util import Pt

    data = node.data
    kind, sheet = _workbook(node, data.plot)
    box = node.bounds
    shape = shapes.add_chart(
        kind,
        Pt(box.x.points),
        Pt(box.y.points),
        Pt(box.width.points),
        Pt(box.height.points),
        sheet,
    )
    shape.name = name or node.identity
    chart = shape.chart
    if data.ticks:
        _style(chart.font, data.ticks)
    category, value = data.x, data.y
    if isinstance(data.plot, BarPlot):
        _style_bars(chart, data, data.plot)
        if data.plot.horizontal:
            category, value = value, category
    else:
        for native, line in zip(chart.series, data.plot.series):
            apply_stroke(
                native.format.line,
                line.color,
                line.width,
                line.dash,
                line.opacity,
                line.line_cap,
                line.line_join,
            )
    _axis(chart.category_axis, category, data)
    _axis(chart.value_axis, value, data)
    chart.has_legend = data.legend is not None
    if data.legend:
        chart.legend.position = {
            "right": XL_LEGEND_POSITION.RIGHT,
            "top": XL_LEGEND_POSITION.TOP,
            "bottom": XL_LEGEND_POSITION.BOTTOM,
        }[data.legend]
        assert data.legend_text is not None
        _style(chart.legend.font, data.legend_text)
    # python-pptx emits signed IDs. CT_UnsignedInt requires the same
    # unsigned 32-bit value on the definition and every crossing reference.
    for ref in chart._chartSpace.xpath(".//c:axId | .//c:crossAx"):
        ref.set("val", str(int(ref.get("val")) % (1 << 32)))
    _position_plot(chart, node)
    return shape


def _position_plot(chart: Any, node: DrawableChart) -> None:
    """Pin the inner plot rectangle to the canvas's measured scale ranges."""
    plot, frame = node.data.data_bounds, node.bounds
    area = chart._chartSpace.chart.plotArea
    for previous in area.xpath("./c:layout"):
        area.remove(previous)
    layout = xml_element("c:layout")
    manual = xml_element("c:manualLayout")
    manual.append(xml_element("c:layoutTarget", val="inner"))
    for name in ("xMode", "yMode"):
        manual.append(xml_element("c:" + name, val="edge"))
    for name, amount, total in (
        ("x", plot.x, frame.width),
        ("y", plot.y, frame.height),
        ("w", plot.width, frame.width),
        ("h", plot.height, frame.height),
    ):
        manual.append(xml_element("c:" + name, val=amount.points / total.points))
    layout.append(manual)
    area.insert(0, layout)
