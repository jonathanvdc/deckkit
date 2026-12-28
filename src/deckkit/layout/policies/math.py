"""Bridge the mathematical baseline and term boxes to ordinary layout."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from uharfbuzz import OTMathConstant

from ..._font_fitting import FontSize
from ...fonts import Font
from ...geometry import Bounds
from ...math._boxes import MathGeometry
from ...math._font import MathMetrics
from ...math._typeset import Typesetter
from ...math.expressions import MathExpr
from ...math.selection import Match
from ...units import Length, pt
from .. import (
    CAP_CENTER,
    FIRST_BASELINE,
    LAST_BASELINE,
    LayoutChild,
    LayoutChildInfo,
    LayoutContext,
    LayoutDependencies,
    LayoutExports,
    LayoutPlan,
    LocalAnchor,
    ProposedSize,
)


@dataclass(frozen=True)
class MathLayout:
    expression: MathExpr
    font: Font
    size: Length
    display: bool
    anchors: tuple[tuple[str, Match], ...]

    @staticmethod
    def dependencies(children: Sequence[LayoutChildInfo]) -> LayoutDependencies:
        keys = frozenset((FontSize,))
        return LayoutDependencies(keys, keys, simple_box=True)

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        size = context.environment.get(FontSize) or self.size
        face = context.font_resolver.resolve(self.font)
        engine = Typesetter(MathMetrics(face, size.points), self.display)
        box = engine.layout(self.expression)
        leading = engine.metrics.constant(OTMathConstant.MATH_LEADING) / 2
        baseline = pt(max(box.ascent, 0.68 * engine.em) + leading)
        height = baseline + pt(max(box.descent, 0.18 * engine.em) + leading)
        root = box.at(y=baseline.points)
        terms = dict(root.walk()) if self.anchors else {}
        anchors = {
            name: LocalAnchor(Bounds.union(terms[p].bounds for p in paths))
            for name, paths in self.anchors
        }
        return LayoutPlan.box(
            pt(box.width),
            height,
            presentation_data=MathGeometry(face, size, root),
            exports=LayoutExports(
                anchors=anchors,
                vertical_guides={
                    FIRST_BASELINE: baseline,
                    LAST_BASELINE: baseline,
                    CAP_CENTER: baseline - pt(engine.axis),
                },
            ),
        )
