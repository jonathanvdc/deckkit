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


@dataclass(frozen=True)
class GraphLayoutResult:
    """Node centers and optional edge guides in one graph-local coordinate system."""

    centers: Mapping[str, Point]
    waypoints: Mapping[str, tuple[Point, ...]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        centers = _keyed(self.centers)
        guides = {k: tuple(path) for k, path in _keyed(self.waypoints).items()}
        if not all(isinstance(p, Point) for p in centers.values()):
            raise TypeError("Graph positions must be Points")
        if not all(isinstance(p, Point) for path in guides.values() for p in path):
            raise TypeError("Graph waypoints must be Points")
        object.__setattr__(self, "centers", MappingProxyType(centers))
        object.__setattr__(self, "waypoints", MappingProxyType(guides))


class GraphLayout(Protocol):
    """Place the measured graph and optionally suggest paths for automatic edges."""

    def layout(self, context: GraphLayoutContext) -> GraphLayoutResult: ...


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
        result = self.strategy.layout(
            GraphLayoutContext(MappingProxyType(nodes), self.edges, proposal)
        )
        if not isinstance(result, GraphLayoutResult):
            raise TypeError("Graph layout must return a GraphLayoutResult")
        centers = result.centers
        if nodes.keys() != centers.keys():
            missing = sorted(nodes.keys() - centers.keys())
            extra = sorted(centers.keys() - nodes.keys())
            raise ValueError(
                f"Graph positions must match nodes (missing {missing}, unknown {extra})"
            )
        unknown = result.waypoints.keys() - {edge.key for edge in self.edges}
        if unknown:
            raise ValueError(
                f"Graph waypoints refer to unknown edges {sorted(unknown)}"
            )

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
        guides = {
            i: tuple(Point(p.x - left, p.y - top) for p in result.waypoints[edge.key])
            for i, edge in enumerate(self.edges)
            if edge.automatic and edge.key in result.waypoints
        }
        return _NodePlan(
            right - left,
            bottom - top,
            tuple(
                Placement(child, plan, b.x - left, b.y - top, propagates_guides=False)
                for child, plan, b in zip(children, plans, frames)
            ),
            waypoints=MappingProxyType(guides),
        )
