"""Write native, workbook-backed PowerPoint charts."""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from typing import Any

from .._xml import require_xml_text
from ..drawables.chart import ChartAxis, ChartData, ChartText, DrawableChart
from ..units import pt
from ._pptx_drawing import apply_font, apply_stroke, xml_element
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
            self.source._workbook_writer._populate_worksheet(book, book.add_worksheet())
        return stream.getvalue()


def _check_label(node: DrawableChart, value: str) -> None:
    if len(value) > 32767:
        raise incompatible(node, "exceeds Excel's cell text limit")
    require_xml_text(value, "Chart label")


def _style(target: Any, style: ChartText) -> None:
    apply_font(target, style.font, style.size, style.color, 1, None)


def _axis(target: Any, spec: ChartAxis, data: ChartData) -> None:
    from pptx.enum.chart import XL_AXIS_CROSSES, XL_TICK_MARK

    target.minimum_scale, target.maximum_scale = spec.domain
    target.crosses = XL_AXIS_CROSSES.MINIMUM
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
    apply_stroke(target.format.line, data.axis_color, pt(1))
    target.major_tick_mark = XL_TICK_MARK.NONE
    assert data.ticks is not None
    _style(target.tick_labels.font, data.ticks)
    if spec.title:
        target.has_title = True
        frame = target.axis_title.text_frame
        frame.text = spec.title
        assert data.titles is not None
        _style(frame.paragraphs[0].font, data.titles)


def add_native_chart(shapes: Any, node: DrawableChart, name: str | None) -> Any:
    from pptx.chart.data import XyChartData
    from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
    from pptx.util import Pt

    data = node.data
    assert data is not None
    sheet = XyChartData()  # type: ignore[no-untyped-call]
    for line in data.plot.series:
        _check_label(node, line.name)
        series = sheet.add_series(line.name)  # type: ignore[no-untyped-call]
        for x, y in line.points:
            series.add_data_point(x, y)
    box = node.bounds
    shape = shapes.add_chart(
        XL_CHART_TYPE.XY_SCATTER_LINES_NO_MARKERS,
        Pt(box.x.points),
        Pt(box.y.points),
        Pt(box.width.points),
        Pt(box.height.points),
        _WorkbookData(sheet),
    )
    shape.name = name or node.identity
    chart = shape.chart
    if data.ticks:
        _style(chart.font, data.ticks)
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
    _axis(chart.category_axis, data.x, data)
    _axis(chart.value_axis, data.y, data)
    chart.has_legend = data.legend is not None
    if data.legend:
        chart.legend.position = {
            "right": XL_LEGEND_POSITION.RIGHT,
            "top": XL_LEGEND_POSITION.TOP,
            "bottom": XL_LEGEND_POSITION.BOTTOM,
        }[data.legend]
        assert data.legend_text is not None
        _style(chart.legend.font, data.legend_text)
    _position_plot(chart, node)
    return shape


def _position_plot(chart: Any, node: DrawableChart) -> None:
    """Pin the inner plot rectangle to the canvas's measured scale ranges."""
    assert node.data is not None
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
