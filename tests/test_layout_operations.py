"""Composing layout operations must give identical traced and plain geometry."""

import pytest

from deckkit.sizing import LayoutDimension
from deckkit.units import pt


def test_dimension_operations_evaluate_once_with_optional_evidence():
    def evaluate(traced):
        w = LayoutDimension.fixed("width", pt(30), trace=traced)
        scaled = ((w + pt(4)) * 3 - pt(2)) / 2
        return scaled.clamped(maximum=pt(48))

    plain, traced = evaluate(False), evaluate(True)
    assert plain == traced and plain.value == pt(48)
    assert plain.source is None
    assert traced.source.inputs[0].extent == pt(50)
    assert traced.source.limits == (None, pt(48))
    assert not traced.source.controlling


def test_dimension_aggregations_keep_all_ties_and_validate_axes():
    widths = [
        LayoutDimension.fixed("width", pt(w), trace=True) for w in (10, 10, 20, 20)
    ]
    assert LayoutDimension.total("width", widths).value == pt(60)
    assert len(LayoutDimension.minimum("width", widths).source.controlling) == 2
    assert len(LayoutDimension.maximum("width", widths).source.controlling) == 2
    with pytest.raises(ValueError, match="axes"):
        LayoutDimension.maximum("height", widths)
