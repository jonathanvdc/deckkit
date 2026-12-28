"""Typeset a formula without a deck, layout pass or rendering backend."""

from __future__ import annotations

from uharfbuzz import OTMathConstant

from ..fonts import ResolvedFont
from ..units import Length, pt, require_length
from ._font import MathMetrics
from ._typeset import Typesetter
from .expressions import MathExpr, term_paths
from .geometry import MathGeometry


def typeset(
    expression: MathExpr, *, font: ResolvedFont, size: Length, display: bool = True
) -> MathGeometry:
    """Include minimum line metrics and leading around the expression's ink."""
    require_length(size)
    if size <= pt(0):
        raise ValueError("Math size must be positive")
    term_paths(expression)
    engine = Typesetter(MathMetrics(font, size.points), display)
    box = engine.layout(expression)
    leading = engine.metrics.constant(OTMathConstant.MATH_LEADING) / 2
    baseline = pt(max(box.ascent, 0.68 * engine.em) + leading)
    height = baseline + pt(max(box.descent, 0.18 * engine.em) + leading)
    root = box.at(y=baseline.points)
    return MathGeometry(font, size, root, expression, height, pt(engine.axis))
