"""The boundary between graph placement algorithms and DeckKit layout."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Protocol, TypeVar, Union

from ..geometry import Bounds, Point
from ..layout import ProposedSize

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
    constrain: bool = True


@dataclass(frozen=True)
class GraphLayoutContext:
    """Intrinsic node bounds and keyed edges in declaration order."""

    nodes: Mapping[str, Bounds]
    edges: tuple[LayoutEdge, ...]
    proposal: ProposedSize

    @property
    def topology(self) -> tuple[LayoutEdge, ...]:
        """Edges that participate in placement, including hidden ones."""
        return tuple(edge for edge in self.edges if edge.constrain)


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
