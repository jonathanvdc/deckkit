import pytest

from deckkit.annotations import Anchor, Annotated, Label
from deckkit.charts import (
    Axis,
    Chart,
    CompositeChartContent,
    LinearScaleSpec,
    PlotFraction,
    PlotRegion,
    PointMark,
    RegionMark,
    RuleMark,
    value,
)
from deckkit.drawables import DrawableLine, DrawableRectangle, DrawableText
from deckkit.themes import Color
from deckkit.units import pt


def _view(*marks, x_axis=None, **kwargs):
    return (
        Chart(*marks, x_axis=x_axis, y_axis=None, **kwargs)
        .frame(width=pt(424), height=pt(224))
        .key("plot")
    )


def test_region_paints_under_grid_and_does_not_hide_automatic_labels(compiler):
    point = PointMark(
        [5], x=value("Test", float), y=value("Y", float), label=lambda _: "Peak"
    )
    band = RegionMark(PlotRegion(), fill=Color("#EACD99"), fill_opacity=0.5)
    view = _view(
        CompositeChartContent(point, band),
        x_axis=Axis(ticks=(5,)),
        label_policy="automatic",
    )
    nodes = list(compiler.compile_view(view).drawable.walk())
    (shape,) = [n for n in nodes if isinstance(n, DrawableRectangle)]
    assert shape.fill_opacity == 0.5
    assert nodes.index(shape) < min(
        i for i, n in enumerate(nodes) if isinstance(n, DrawableLine)
    )
    assert any(isinstance(n, DrawableText) and n.text == "Peak" for n in nodes)


def test_clipped_region_exports_just_its_visible_area(compiler):
    view = _view(
        RegionMark(PlotRegion(x=(-1, 5)), key="window"),
        x_scale=LinearScaleSpec(domain=(0, 10)),
    )
    result = compiler.compile_view(
        Annotated(view, Label(Anchor.descendant("plot", "window"), "Half"))
    )
    nodes = list(result.drawable.walk())
    (area,) = [n for n in nodes if isinstance(n, DrawableRectangle)]
    (text,) = [n for n in nodes if isinstance(n, DrawableText)]
    assert area.bounds.width == pt(200)
    assert text.bounds.center == area.bounds.center


def test_empty_region_retains_unavailable_attachment(compiler):
    view = _view(
        RegionMark(PlotRegion(y=(5, 10)), key="later", include_in_domain=False)
    )
    result = compiler.compile_view(
        Annotated(view, Label(Anchor.descendant("plot", "later"), "Later"))
    )
    assert not any(
        isinstance(n, (DrawableRectangle, DrawableText)) for n in result.drawable.walk()
    )


def test_only_data_coordinates_contribute_to_domain(compiler):
    view = _view(
        RuleMark(x=PlotFraction(0.25)),
        RegionMark(PlotRegion(x=(0, 10), y=(PlotFraction(0.5), PlotFraction(1)))),
    )
    nodes = list(compiler.compile_view(view).drawable.walk())
    (area,) = [n for n in nodes if isinstance(n, DrawableRectangle)]
    (line,) = [n for n in nodes if isinstance(n, DrawableLine)]
    assert area.bounds.width == pt(400) and area.bounds.height == pt(100)
    assert line.start.x == pt(112)


def test_invalid_region_mark_arguments():
    with pytest.raises(TypeError, match="pair"):
        PlotRegion(x=(1,))
    with pytest.raises(TypeError, match="PlotRegion"):
        RegionMark((2, 4))
    with pytest.raises(ValueError, match="opacity"):
        RegionMark(PlotRegion(), fill_opacity=float("nan"))


def test_reference_survives_roundoff_at_the_data_boundary(compiler):
    marker = PointMark([0.5], x=value("x", float), y=value("y", float), radius=pt(4.08))
    rule = RuleMark(y=PlotFraction(0), key="bottom")
    plot = (
        Chart(marker, rule, x_axis=None, y_axis=None)
        .frame(width=pt(300), height=pt(180))
        .key("plot")
    )
    view = Annotated(plot, Label(Anchor.descendant("plot", "bottom"), "Bottom"))
    nodes = list(compiler.compile_view(view).drawable.walk())
    (line,) = [n for n in nodes if isinstance(n, DrawableLine)]
    (caption,) = [n for n in nodes if isinstance(n, DrawableText)]
    assert caption.bounds.center.y.points == pytest.approx(line.start.y.points)


@pytest.mark.parametrize("paint", [True, False])
@pytest.mark.parametrize("padding", [0, 5])
def test_named_background_does_not_block_external_automatic_callouts(
    compiler, paint, padding
):
    from deckkit.annotations import Beside
    from deckkit.charts import PlotPoint

    plot = (
        _view(
            RegionMark(PlotRegion(), key="window"),
            anchors={"point": PlotPoint(0.5, 0.5)},
        )
        if paint
        else _view(
            RuleMark(x=2, include_in_domain=False),
            anchors={"window": PlotRegion(), "point": PlotPoint(0.5, 0.5)},
        )
    )
    if padding:
        plot = plot.padding(pt(padding)).key("host")
    caption = Label(
        Anchor.descendant("host" if padding else "plot", "point"),
        "Value",
        placement=Beside("right", fallback="error"),
    )
    result = compiler.compile_view(Annotated(plot, caption))
    assert any(
        isinstance(n, DrawableText) and n.text == "Value"
        for n in result.drawable.walk()
    )


def test_fill_opacity_must_be_serializable_as_a_number():
    from decimal import Decimal
    from fractions import Fraction

    for alpha in [True, Decimal("0.2"), Fraction(1, 2)]:
        with pytest.raises(TypeError, match="opacity"):
            RegionMark(PlotRegion(), fill_opacity=alpha)


def test_region_opacity_always_serializes_as_a_number(compiler):
    from enum import Enum

    from deckkit.backends import svg

    class Alpha(float, Enum):
        FAINT = 0.12

    chart = _view(RegionMark(PlotRegion(), fill_opacity=Alpha.FAINT))
    assert 'fill-opacity="0.12"' in svg.render(compiler.compile_view(chart).drawable)


@pytest.mark.parametrize("paint", [False, True])
def test_roundoff_does_not_create_phantom_bands_or_captions(compiler, paint):
    from deckkit.charts import LogScaleSpec

    window = PlotRegion(x=(100, PlotFraction(0.5)))
    mark = (
        RegionMark(window, key="window")
        if paint
        else RuleMark(y=2, include_in_domain=False)
    )
    plot = _view(
        mark,
        anchors={} if paint else {"window": window},
        x_scale=LogScaleSpec(domain=(10, 1000)),
    )
    view = Annotated(plot, Label(Anchor.descendant("plot", "window"), "Empty"))
    assert not any(
        isinstance(n, (DrawableRectangle, DrawableText))
        for n in compiler.compile_view(view).drawable.walk()
    )


def test_chart_can_host_its_own_automatic_label_in_a_stack(compiler):
    from deckkit.annotations import Beside
    from deckkit.charts import PlotPoint
    from deckkit.views import Text, VStack

    plot = _view(
        RegionMark(PlotRegion(), key="window"), anchors={"point": PlotPoint(0.5, 0.5)}
    )
    label = Label(
        Anchor.descendant("plot", "point"),
        "Here",
        placement=Beside("right", fallback="error"),
    )
    compiler.compile_view(Annotated(VStack(plot, Text("Title")), label))
