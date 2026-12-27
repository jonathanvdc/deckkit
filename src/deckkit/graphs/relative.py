"""Graph placement using the same measured relationships as ConstraintLayout."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ..constraints import PositionConstraint, solve_positions
from .layout import GraphLayoutContext, GraphLayoutResult


@dataclass(frozen=True)
class RelativeLayout:
    """Solve only the declared relationships. Edges are free to form cycles."""

    constraints: Sequence[PositionConstraint]

    def __post_init__(self) -> None:
        rules = tuple(self.constraints)
        if not all(callable(getattr(rule, "relations", None)) for rule in rules):
            raise TypeError("RelativeLayout requires position constraints")
        object.__setattr__(self, "constraints", rules)

    def layout(self, context: GraphLayoutContext) -> GraphLayoutResult:
        positions = solve_positions(
            {key: node.reserved for key, node in context.nodes.items()},
            self.constraints,
        )
        return GraphLayoutResult(positions.centers, unmet=positions.unmet)
