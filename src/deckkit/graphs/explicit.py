"""Graph placement at authored points."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from .._keys import K as _Key
from ..geometry import Point, RelativePoint
from ._keys import _keyed
from .layout import GraphLayoutContext, GraphLayoutResult


@dataclass(frozen=True, init=False)
class ExplicitLayout:
    """Place the same relative anchor of every node at its supplied point."""

    points: Mapping[str, Point]
    anchor: RelativePoint

    def __init__(
        self,
        points: Mapping[_Key, Point],
        *,
        anchor: RelativePoint = RelativePoint.center,
    ) -> None:
        if not isinstance(anchor, RelativePoint):
            raise TypeError("ExplicitLayout anchor must be a RelativePoint")
        normalized = _keyed(points)
        if not all(isinstance(p, Point) for p in normalized.values()):
            raise TypeError("ExplicitLayout requires a Point for each node")
        object.__setattr__(self, "points", MappingProxyType(normalized))
        object.__setattr__(self, "anchor", anchor)

    def layout(self, context: GraphLayoutContext) -> GraphLayoutResult:
        if self.anchor == RelativePoint.center:
            return GraphLayoutResult(self.points)
        # Keep unmatched keys for the shared layout's mismatch diagnostic.
        result = dict(self.points)
        for key in self.points.keys() & context.nodes.keys():
            box = context.nodes[key].reserved
            point = self.points[key]
            result[key] = Point(
                point.x + box.width * (0.5 - self.anchor.x),
                point.y + box.height * (0.5 - self.anchor.y),
            )
        return GraphLayoutResult(result)
