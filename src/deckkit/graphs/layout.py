"""The boundary between graph placement algorithms and DeckKit layout."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import Literal, Protocol, TypeVar, Union

from ..annotations import Anchor
from ..geometry import Bounds, PathGeometry, Point, RelativePoint
from ..identity import ViewIdentity
from ..layout import ProposedSize
from ..layouts.annotations import ResolvedAnchor
from ..units import Length, pt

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


_Side = Literal["left", "right", "top", "bottom"]
_SIDES = {
    "left": RelativePoint.left,
    "right": RelativePoint.right,
    "top": RelativePoint.top,
    "bottom": RelativePoint.bottom,
}


@dataclass(frozen=True, init=False)
class Port(Anchor):
    """Attach to a node or one of its members, optionally fixing a side."""

    side: _Side | None = None
    distribute: bool = False

    def __init__(
        self,
        node: str | int,
        member: str | int | None = None,
        *,
        side: _Side | None = None,
        distribute: bool = False,
        offset_x: Length = pt(0),
        offset_y: Length = pt(0),
    ) -> None:
        if side is not None and side not in _SIDES:
            raise ValueError(f"Unknown port side {side!r}")
        if not isinstance(distribute, bool):
            raise TypeError("Port distribute must be a bool")
        if distribute and side is None:
            raise ValueError("Port distribution requires a side")
        super().__init__(
            _key(node),
            _SIDES[side] if side else RelativePoint.center,
            offset_x,
            offset_y,
            None if member is None else _key(member),
        )
        tangent = offset_x if side in ("top", "bottom") else offset_y
        if distribute and tangent != pt(0):
            raise ValueError("A distributed port cannot have an offset along its side")
        object.__setattr__(self, "side", side)
        object.__setattr__(self, "distribute", distribute)

    @property
    def node(self) -> str:
        return str(self.target)

    @property
    def member(self) -> str | None:
        return self.exported

    def resolve(self, lookup: Callable[[str], ViewIdentity]) -> ResolvedAnchor:
        anchor = super().resolve(lookup)
        # A bare port clips to the boundary along the incident edge.
        return anchor if self.side else replace(anchor, position=None)


@dataclass(frozen=True)
class LayoutEdge:
    """An edge occurrence, independent of its paint and visibility."""

    key: str
    source: str
    target: str
    automatic: bool = True
    constrain: bool = True
    source_port: Port | None = None
    target_port: Port | None = None

    @property
    def distributed(self) -> bool:
        return any(
            p is not None and p.distribute for p in (self.source_port, self.target_port)
        )


@dataclass(frozen=True)
class GroupBounds:
    """Node-local rectangles measured before graph placement."""

    reserved: Bounds
    visible: Bounds | None
    enclosure: Bounds
    members: Mapping[str, Bounds]


@dataclass(frozen=True)
class GraphLayoutContext:
    """Intrinsic node bounds and keyed edges in declaration order."""

    nodes: Mapping[str, Bounds]
    edges: tuple[LayoutEdge, ...]
    proposal: ProposedSize
    groups: Mapping[str, GroupBounds] = field(default_factory=dict)
    anchors: Mapping[str, Mapping[str, Bounds | PathGeometry]] = field(
        default_factory=dict
    )

    def port_position(self, port: Port) -> Point:
        """Return a fixed port in node-local coordinates before graph placement."""
        if port.distribute:
            raise ValueError("Distributed port positions depend on graph placement")
        if port.node not in self.nodes:
            raise ValueError(f"Unknown graph node {port.node!r}")
        group = self.groups.get(port.node)
        box = group.enclosure if group else self.nodes[port.node]
        if port.member is not None:
            anchor = self.anchors.get(port.node, {}).get(port.member)
            if anchor is None and group:
                anchor = group.members.get(port.member)
            if anchor is None:
                raise ValueError(
                    f"Unknown member {port.member!r} on graph node {port.node!r}"
                )
            box = anchor.bounds if isinstance(anchor, PathGeometry) else anchor
        return Point(
            box.x + box.width * port.position.x + port.offset_x,
            box.y + box.height * port.position.y + port.offset_y,
        )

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
