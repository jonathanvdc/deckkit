"""Bridge the mathematical baseline and term boxes to ordinary layout."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ..._font_fitting import FontSize
from ...fonts import Font
from ...math.expressions import MathExpr
from ...math.geometry import MathGeometry
from ...math.selection import Match
from ...math.typesetting import typeset
from ...units import Length
from .. import (
    CAP_CENTER,
    FIRST_BASELINE,
    LAST_BASELINE,
    LayoutChild,
    LayoutChildInfo,
    LayoutContext,
    LayoutDecisions,
    LayoutDependencies,
    LayoutExports,
    LayoutPlan,
    LocalAnchor,
    ProposedSize,
)


@dataclass(frozen=True)
class MathDecisions(LayoutDecisions):
    """Retain the immutable, unsplit formula without any layout handles."""

    equation: MathGeometry | None = None

    def detached(self) -> MathDecisions:
        return self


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
        geometry = typeset(self.expression, font=face, size=size, display=self.display)
        anchors = {
            name: LocalAnchor(geometry.bounds_for(paths))
            for name, paths in self.anchors
        }
        return LayoutPlan.box(
            geometry.width,
            geometry.height,
            decisions=MathDecisions(equation=geometry),
            exports=LayoutExports(
                anchors=anchors,
                vertical_guides={
                    FIRST_BASELINE: geometry.baseline,
                    LAST_BASELINE: geometry.baseline,
                    CAP_CENTER: geometry.axis,
                },
            ),
        )
