"""The boundary between graph placement algorithms and DeckKit layout."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Protocol, TypeVar, Union

from ..geometry import Bounds, Point
from ..layout import LayoutChild, LayoutContext, LayoutPlan, Placement, ProposedSize
from ..units import pt

_Key = TypeVar("_Key", bound=Union[str, int])
_T = TypeVar("_T")


def _key(key: str | int) -> str:
    if not isinstance(key, (str, int)):
        raise TypeError("Graph keys must be strings or integers")
    if key == "":
        raise ValueError("Graph keys must not be empty")
    return str(key)


def _keyed(values: Mapping[_Key, _T]) -> dict[str, _T]:
    """Match View.key's string namespace, including integer zero."""
    result: dict[str, _T] = {}
    for key, value in values.items():
        name = _key(key)
        if name in result:
            raise ValueError(f"Duplicate graph key {name!r}")
        result[name] = value
    return result


@dataclass(frozen=True)
class LayoutEdge:
    """An edge occurrence, independent of its paint and visibility."""

    key: str
    source: str
    target: str
    automatic: bool = True


@dataclass(frozen=True)
class GraphLayoutContext:
    """Intrinsic node bounds and keyed edges in declaration order."""

    nodes: Mapping[str, Bounds]
    edges: tuple[LayoutEdge, ...]
    proposal: ProposedSize


class GraphLayout(Protocol):
    """Return one center per key in graph-local coordinates."""

    def positions(self, context: GraphLayoutContext) -> Mapping[str, Point]: ...


class _RoutedPositions(dict[str, Point]):
    """Node centers with suggested intermediate points by edge key."""

    def __init__(
        self,
        centers: Mapping[str, Point],
        waypoints: Mapping[str, tuple[Point, ...]],
    ) -> None:
        super().__init__(centers)
        self.waypoints = waypoints


@dataclass(frozen=True)
class _NodePlan(LayoutPlan):
    waypoints: Mapping[int, tuple[Point, ...]] = field(default_factory=dict)


@dataclass(frozen=True)
class _NodeLayout:
    keys: tuple[str, ...]
    edges: tuple[LayoutEdge, ...]
    strategy: GraphLayout

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        plans = [child.measure(ProposedSize()) for child in children]
        nodes = {key: plan.bounds for key, plan in zip(self.keys, plans)}
        centers = self.strategy.positions(
            GraphLayoutContext(MappingProxyType(nodes), self.edges, proposal)
        )
        if nodes.keys() != centers.keys():
            missing = sorted(nodes.keys() - centers.keys())
            extra = sorted(centers.keys() - nodes.keys())
            raise ValueError(
                f"Graph positions must match nodes (missing {missing}, unknown {extra})"
            )
        if not all(isinstance(p, Point) for p in centers.values()):
            raise TypeError("Graph positions must be Points")

        # Preserve space between the authored origin and the first node.
        # Expand to the left or above it if a node extends past zero.
        frames = [
            box.translated(centers[k].x - box.width / 2, centers[k].y - box.height / 2)
            for k, box in nodes.items()
        ]
        left = min(pt(0), min(b.x for b in frames))
        top = min(pt(0), min(b.y for b in frames))
        right = max(pt(0), max(b.x + b.width for b in frames))
        bottom = max(pt(0), max(b.y + b.height for b in frames))
        guides = {}
        if isinstance(centers, _RoutedPositions):
            for i, edge in enumerate(self.edges):
                if edge.automatic and edge.key in centers.waypoints:
                    guides[i] = tuple(
                        Point(p.x - left, p.y - top)
                        for p in centers.waypoints[edge.key]
                    )
        return _NodePlan(
            right - left,
            bottom - top,
            tuple(
                Placement(child, plan, b.x - left, b.y - top, propagates_guides=False)
                for child, plan, b in zip(children, plans, frames)
            ),
            waypoints=MappingProxyType(guides),
        )
