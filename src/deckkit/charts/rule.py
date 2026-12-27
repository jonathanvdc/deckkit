from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from ..canvas import Line, Stroke
from ..geometry import Point
from ._marks import _DEFAULT_LINE_STROKE, PositionValue
from .content import DomainContribution, MarkLayout, MarkPlan, PreparedChartContent
from .context import ChartContext


@dataclass(frozen=True)
class RuleMark(PreparedChartContent):
    """Draw a vertical (x) or horizontal (y) reference across the plot."""

    x: PositionValue | None = None
    y: PositionValue | None = None
    stroke: Stroke = _DEFAULT_LINE_STROKE
    key: str | None = None
    include_in_domain: bool = True

    def __post_init__(self) -> None:
        if (self.x is None) == (self.y is None):
            raise ValueError("RuleMark requires exactly one of x or y")
        if not isinstance(self.stroke, Stroke):
            raise TypeError("RuleMark.stroke must be a Stroke")

    def domain_contributions(self) -> Iterable[DomainContribution]:
        if self.include_in_domain:
            if self.x is not None:
                yield DomainContribution("x", None, (self.x,), role="reference")
            elif self.y is not None:
                yield DomainContribution("y", None, (self.y,), role="reference")

    def plan(self, context: ChartContext) -> MarkPlan:
        return MarkPlan(self.layout)

    def layout(self, context: ChartContext) -> MarkLayout:
        plot = context.data_bounds
        if self.x is not None:
            if not context.contains("x", self.x):
                return MarkLayout(
                    anchors={self.key: None} if self.key is not None else {}
                )
            x = context.center("x", self.x)
            start, end = Point(x, plot.y), Point(x, plot.y + plot.height)
        else:
            assert self.y is not None
            if not context.contains("y", self.y):
                return MarkLayout(
                    anchors={self.key: None} if self.key is not None else {}
                )
            y = context.center("y", self.y)
            start, end = Point(plot.x, y), Point(plot.x + plot.width, y)
        return MarkLayout([Line(start, end, self.stroke, key=self.key)])
