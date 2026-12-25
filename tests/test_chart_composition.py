"""Invariants shared by marks, scales, legends and the chart layout pass."""

import pytest

from deckkit.charts import (
    BandScaleSpec,
    BarMark,
    Chart,
    Legend,
    LegendEntry,
    OrdinalScaleSpec,
    RuleMark,
    value,
)
from deckkit.drawables import (
    DrawableLine,
    DrawableRectangle,
    DrawableText,
)
from deckkit.themes import Color
from deckkit.units import pt

RED = Color("#DD0000")
BLUE = Color("#0000DD")


def draw(compiler, *marks, width=380, height=220, **opts):
    options = {
        "x_axis": None,
        "y_axis": None,
        "legend": None,
    }
    options.update(opts)
    view = Chart(*marks, **options).frame(width=pt(width), height=pt(height))
    return list(compiler.compile_view(view).drawable.walk())


def of_type(nodes, kind):
    return [node for node in nodes if isinstance(node, kind)]


@pytest.mark.parametrize("scale", [None, BandScaleSpec(domain=(2024, 2025))])
def test_reference_inherits_integer_band_kind(compiler, scale):
    nodes = draw(
        compiler,
        RuleMark(x=2024),
        BarMark([2024, 2025], x=value("Year", int), y=value("Value", lambda _: 1)),
        x_scale=scale,
    )
    bar = of_type(nodes, DrawableRectangle)[0].bounds
    (rule,) = of_type(nodes, DrawableLine)
    assert rule.start.x == bar.x + bar.width / 2


def test_annotation_can_opt_out_of_expanding_domain(compiler):
    bars = BarMark([2], x=value("Name", str), y=value("Amount", float))
    nodes = draw(compiler, bars, RuleMark(y=5, include_in_domain=False))
    assert not of_type(nodes, DrawableLine)
    assert of_type(nodes, DrawableRectangle)[0].bounds.height == pt(196)


def test_explicit_palette_alone_creates_no_legend(compiler):
    nodes = draw(
        compiler,
        RuleMark(x=1),
        color_scale=OrdinalScaleSpec((RED,), domain=("Unused",)),
        legend=Legend(),
    )
    assert not of_type(nodes, DrawableText)


def test_oversized_legend_entry_wraps_within_frame(compiler):
    title = "Measurements from two consecutive observations"
    legend = Legend(position="bottom", entries=(LegendEntry(title, BLUE, "line"),))
    nodes = draw(compiler, RuleMark(y=1), width=210, height=350, legend=legend)
    labels = of_type(nodes, DrawableText)
    assert len(labels) > 1 and " ".join(n.text for n in labels) == title
    assert all(
        pt(12) <= n.bounds.x and n.bounds.x + n.bounds.width <= pt(198.001)
        for n in labels
    )
    with pytest.raises(ValueError, match="Legend is too tall"):
        draw(compiler, RuleMark(y=1), width=210, height=60, legend=legend)
