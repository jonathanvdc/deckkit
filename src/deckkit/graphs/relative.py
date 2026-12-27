"""Graph placement using the same measured relationships as ConstraintLayout."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from ..constraints import solve_positions
from ..constraints._model import is_position_constraint
from .layout import GraphLayoutContext, GraphLayoutResult
from .reference import GraphPosition, KeepPositions, resolve_positions


@dataclass(frozen=True, init=False)
class RelativeLayout:
    """Solve only the declared relationships. Edges are free to form cycles."""

    constraints: tuple[GraphPosition, ...]

    def __init__(self, constraints: Iterable[GraphPosition]) -> None:
        rules = tuple(constraints)
        if not all(
            isinstance(rule, KeepPositions) or is_position_constraint(rule)
            for rule in rules
        ):
            raise TypeError("RelativeLayout requires position constraints")
        object.__setattr__(self, "constraints", rules)

    def layout(self, context: GraphLayoutContext) -> GraphLayoutResult:
        positions = solve_positions(
            {key: node.reserved for key, node in context.nodes.items()},
            resolve_positions(context, self.constraints),
        )
        return GraphLayoutResult(positions.centers, unmet=positions.unmet)
