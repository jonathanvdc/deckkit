import pytest

from deckkit.annotations import Anchor, Annotated, Label
from deckkit.charts import (
    BandScaleSpec,
    Chart,
    ChartInsets,
    LogScaleSpec,
    PlotFraction,
    PlotPoint,
    PlotRegion,
    PointMark,
    RuleMark,
    value,
)
from deckkit.drawables import DrawableEllipse, DrawableRectangle, DrawableText
from deckkit.units import pt
from deckkit.views import Rectangle


def _draw(compiler, anchor, *, width=300, height=180, mark=None, **kwargs):
    chart = (
        Chart(
            mark or RuleMark(y=0.5),
            anchors={"target": anchor},
            x_axis=None,
            y_axis=None,
            **kwargs,
        )
        .frame(width=pt(width), height=pt(height))
        .key("plot")
    )
    view = Annotated(
        chart,
        Label(
            Anchor.descendant("plot", "target"),
            Rectangle().frame(width=pt(6), height=pt(6)),
        ),
    )
    return list(compiler.compile_view(view).drawable.walk())


@pytest.mark.parametrize("width", [160, 620])
def test_plot_point_resolves_band_and_log_positions_on_final_ranges(compiler, width):
    mark = PointMark(
        [10], x=value("category", lambda _: "New"), y=value("size", float), radius=pt(9)
    )
    nodes = _draw(
        compiler,
        PlotPoint("New", 10),
        width=width,
        mark=mark,
        x_scale=BandScaleSpec(domain=("Old", "New")),
        y_scale=LogScaleSpec(domain=(1, 1000)),
    )
    (point,) = [n for n in nodes if isinstance(n, DrawableEllipse)]
    (target,) = [n for n in nodes if isinstance(n, DrawableRectangle)]
    assert target.bounds.center == point.bounds.center


@pytest.mark.parametrize("pptx", ["shapes", "native"])
def test_fraction_measures_the_data_range_in_scale_order(compiler, pptx):
    nodes = _draw(
        compiler,
        PlotPoint(PlotFraction(0.25), PlotFraction(0.75)),
        x_scale=LogScaleSpec(domain=(1, 1000)),
        pptx=pptx,
    )
    (target,) = [n for n in nodes if isinstance(n, DrawableRectangle)]
    assert target.bounds.center.x == pt(12 + 276 / 4)
    assert target.bounds.center.y == pt(12 + 156 / 4)


def test_plot_attachments_are_clipped_without_extending_the_domain(compiler):
    for target in (PlotPoint(2, 0), lambda ctx: None):
        nodes = _draw(compiler, target)
        assert not any(isinstance(n, DrawableRectangle) for n in nodes)


def test_chart_snapshots_custom_anchor_mapping(compiler):
    mapping = {"data": lambda ctx: ctx.data_bounds}
    chart = Chart(RuleMark(x=0), anchors=mapping, x_axis=None, y_axis=None).key("chart")
    mapping.clear()
    result = compiler.compile_view(
        Annotated(chart, Label(Anchor.descendant("chart", "data"), "Center"))
    )
    assert any(
        isinstance(n, DrawableText) and n.text == "Center"
        for n in result.drawable.walk()
    )


@pytest.mark.parametrize("fraction", [1.01, -0.02, float("nan")])
def test_fraction_must_be_inside_the_plot(fraction):
    with pytest.raises(ValueError, match="fraction"):
        PlotFraction(fraction)


def test_invalid_coordinates_are_errors(compiler):
    with pytest.raises(TypeError, match="x coordinate"):
        _draw(compiler, PlotPoint("bad", 0))
    with pytest.raises(ValueError, match="finite"):
        _draw(compiler, PlotPoint(0, float("nan")))


def test_fraction_preserves_the_upper_endpoint_exactly(compiler):
    def endpoint(ctx):
        top = PlotPoint(PlotFraction(0), PlotFraction(1))(ctx)
        assert top.y == ctx.y_scale.output[1] == pt(12.1)
        return top

    _draw(compiler, endpoint, plot_insets=ChartInsets(top=pt(12.1)))


def test_named_plot_points_are_an_immutable_part_of_the_chart_value():
    from copy import deepcopy

    target = PlotPoint(1, 2)
    chart = Chart(RuleMark(y=1), anchors={"target": target})
    assert deepcopy(chart).anchors == chart.anchors
    assert hash(chart) == hash(Chart(RuleMark(y=1), anchors={"target": target}))
    with pytest.raises(TypeError):
        chart.anchors["target"] = PlotPoint(3, 4)


@pytest.mark.parametrize("domain", [(10, 10000), (1e4, 10)])
def test_region_clips_to_the_visible_log_domain(compiler, domain):
    (target,) = [
        n
        for n in _draw(
            compiler, PlotRegion(x=domain), x_scale=LogScaleSpec(domain=(1, 100))
        )
        if isinstance(n, DrawableRectangle)
    ]
    assert target.bounds.center.x == pt(12 + 276 * 0.75)
    assert target.bounds.center.y == pt(90)


def test_region_can_use_one_band_and_a_fraction(compiler):
    def resolve(ctx):
        bounds = PlotRegion(y=("A", "A"), x=(PlotFraction(0.25), PlotFraction(0.5)))(
            ctx
        )
        assert bounds.height.points == pytest.approx(ctx.y_scale.bandwidth.points)
        return bounds

    nodes = _draw(
        compiler,
        resolve,
        mark=RuleMark(x=0),
        y_scale=BandScaleSpec(domain=("A", "B"), padding_outer=0, padding_inner=0),
    )
    (target,) = [n for n in nodes if isinstance(n, DrawableRectangle)]
    assert target.bounds.center.x == pt(12 + 276 * 0.375)
    assert target.bounds.center.y == pt(12 + 156 * 0.75)


@pytest.mark.parametrize(
    "region", [PlotRegion(x=(0, 0)), PlotRegion(y=(3, 4)), PlotRegion(x=(2, 1))]
)
def test_empty_regions_are_unavailable(compiler, region):
    assert not any(isinstance(n, DrawableRectangle) for n in _draw(compiler, region))


def test_invalid_guide_geometry_fails_early(compiler):
    from decimal import Decimal

    from deckkit.geometry import Bounds

    for fraction in [True, Decimal("0.2")]:
        with pytest.raises(TypeError, match="fraction"):
            PlotFraction(fraction)
    with pytest.raises(ValueError, match="non-negative"):
        _draw(compiler, lambda _: Bounds(pt(0), pt(0), pt(-1), pt(10)))


def test_clipped_reference_suppresses_callouts_and_preserves_key_conflicts(compiler):
    rule = RuleMark(x=2, include_in_domain=False, key="reference")

    def chart(*marks, **options):
        return Chart(*marks, **options, x_axis=None, y_axis=None).key("plot")

    view = Annotated(
        chart(rule), Label(Anchor.descendant("plot", "reference"), "Outside")
    )
    assert not any(
        isinstance(n, DrawableText) for n in compiler.compile_view(view).drawable.walk()
    )
    for duplicate in (
        chart(rule, rule),
        chart(rule, anchors={"reference": PlotPoint(1, 1)}),
    ):
        with pytest.raises(ValueError, match="Duplicate chart anchor"):
            compiler.compile_view(duplicate)


def test_plot_anchor_callback_can_export_a_hidden_guide(compiler):
    from deckkit.layout import LocalAnchor

    view = Chart(
        PointMark([0, 1], x=value("x", float), y=value("y", float)),
        anchors={
            "future": lambda ctx: LocalAnchor(
                ctx.data_bounds, visible=False, obstacle=False
            )
        },
    ).key("plot")
    anchor = Anchor.descendant("plot", "future")
    scene = compiler.compile_view(
        Annotated(
            view, Label(anchor, "Hidden"), Label(anchor, "Override", visible=True)
        )
    )
    texts = {n.text for n in scene.drawable.walk() if isinstance(n, DrawableText)}
    assert "Hidden" not in texts and "Override" in texts
