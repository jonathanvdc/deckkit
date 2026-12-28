"""The boundary between graph placement algorithms and DeckKit layout."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Protocol, TypeVar, Union

from .._keys import K as _Key
from ..constraints import PreferenceViolation
from ..geometry import Bounds, Point
from ..layout import LayoutResult, LocalAnchor, ProposedSize
from ..units import Length, pt, require_length
from ._keys import _keyed
from .port import Port, as_port


@dataclass(frozen=True)
class NodeGeometry:
    """The attachment geometry of an ordinary layout result in graph coordinates."""

    reserved: Bounds
    visible: Bounds | None
    enclosure: Bounds
    members: Mapping[str, LocalAnchor] = field(default_factory=dict)
    available: bool = True

    def __post_init__(self) -> None:
        members = (
            dict(self.members)
            if self.available
            else {name: LocalAnchor(None) for name in self.members}
        )
        object.__setattr__(self, "members", MappingProxyType(members))

    @classmethod
    def from_result(cls, result: LayoutResult) -> NodeGeometry:
        exports = result.exports
        area = exports.attachment
        return cls(
            result.bounds,
            area.visible_in() if area else result.bounds,
            area.enclosure_in() if area else result.bounds,
            exports.anchors,
            exports.anchor_available,
        )


@dataclass(frozen=True)
class LabelSpace:
    """Minimum clear span for an edge's labels, including endpoint clearances."""

    width: Length
    height: Length

    def __post_init__(self) -> None:
        for dimension in (self.width, self.height):
            require_length(dimension)
            if dimension < pt(0):
                raise ValueError("Label space must be nonnegative")


@dataclass(frozen=True, init=False)
class LayoutEdge:
    """An edge occurrence, independent of its paint and visibility."""

    key: str
    source_port: Port
    target_port: Port
    automatic: bool
    constrain: bool
    label_space: LabelSpace | None

    def __init__(
        self,
        key: str,
        source_port: str | int | Port,
        target_port: str | int | Port,
        automatic: bool = True,
        constrain: bool = True,
        label_space: LabelSpace | None = None,
    ) -> None:
        if label_space is not None and not isinstance(label_space, LabelSpace):
            raise TypeError("Expected a LabelSpace for the measured edge")
        object.__setattr__(self, "key", key)
        object.__setattr__(self, "source_port", as_port(source_port))
        object.__setattr__(self, "target_port", as_port(target_port))
        object.__setattr__(self, "automatic", automatic)
        object.__setattr__(self, "constrain", constrain)
        object.__setattr__(self, "label_space", label_space)

    @property
    def source(self) -> str:
        return self.source_port.node

    @property
    def target(self) -> str:
        return self.target_port.node

    @property
    def distributed(self) -> bool:
        return self.source_port.distribute or self.target_port.distribute


@dataclass(frozen=True)
class GraphLayoutContext:
    """Intrinsic node bounds and keyed edges in declaration order."""

    nodes: Mapping[str, NodeGeometry]
    edges: tuple[LayoutEdge, ...]
    proposal: ProposedSize

    def port_bounds(self, port: Port) -> Bounds | None:
        """Lookup a declared port, retaining the distinction between absent and unavailable."""
        if port.node not in self.nodes:
            raise ValueError(f"Unknown graph node {port.node!r}")
        node = self.nodes[port.node]
        if port.member is None:
            return node.enclosure if node.available else None
        member = node.members.get(port.member)
        if member is None:
            raise ValueError(
                f"Unknown member {port.member!r} on graph node {port.node!r}"
            )
        return member.bounds

    def require_port_bounds(self, port: Port) -> Bounds:
        box = self.port_bounds(port)
        if box is None:
            if port.member is None:
                raise ValueError(f"Unavailable attachment on graph node {port.node!r}")
            raise ValueError(
                f"Unavailable member {port.member!r} on graph node {port.node!r}"
            )
        return box

    def port_position(self, port: Port) -> Point:
        """Return a fixed port in node-local coordinates before graph placement."""
        if port.distribute:
            raise ValueError("Distributed port positions depend on graph placement")
        box = self.require_port_bounds(port)
        return Point(
            box.x + box.width * port.position.x + port.offset_x,
            box.y + box.height * port.position.y + port.offset_y,
        )

    def place(self, strategy: GraphLayout) -> GraphLayoutResult:
        """Apply a strategy and check all node and edge keys at this boundary."""
        result = strategy.layout(self)
        if not isinstance(result, GraphLayoutResult):
            raise TypeError("Graph layout must return a GraphLayoutResult")
        centers = result.centers
        if self.nodes.keys() != centers.keys():
            missing = sorted(self.nodes.keys() - centers.keys())
            extra = sorted(centers.keys() - self.nodes.keys())
            raise ValueError(
                f"Graph positions must match nodes (missing {missing}, unknown {extra})"
            )
        unknown = result.waypoints.keys() - {edge.key for edge in self.edges}
        if unknown:
            raise ValueError(
                f"Graph waypoints refer to unknown edges {sorted(unknown)}"
            )

        return result

    @property
    def topology(self) -> tuple[LayoutEdge, ...]:
        """Edges that participate in placement, including hidden ones."""
        return tuple(edge for edge in self.edges if edge.constrain)


_EdgeKey = TypeVar("_EdgeKey", bound=Union[str, int])


@dataclass(frozen=True, init=False)
class GraphLayoutResult:
    """Node centers and optional edge guides in one graph-local coordinate system."""

    centers: Mapping[str, Point]
    waypoints: Mapping[str, tuple[Point, ...]]
    unmet: tuple[PreferenceViolation, ...]

    def __init__(
        self,
        centers: Mapping[_Key, Point],
        waypoints: Mapping[_EdgeKey, Iterable[Point]] | None = None,
        *,
        unmet: Iterable[PreferenceViolation] = (),
    ) -> None:
        positions = _keyed(centers)
        guides = (
            {k: tuple(path) for k, path in _keyed(waypoints).items()}
            if waypoints is not None
            else {}
        )
        if not all(isinstance(p, Point) for p in positions.values()):
            raise TypeError("Graph positions must be Points")
        if not all(isinstance(p, Point) for path in guides.values() for p in path):
            raise TypeError("Graph waypoints must be Points")
        object.__setattr__(self, "centers", MappingProxyType(positions))
        object.__setattr__(self, "waypoints", MappingProxyType(guides))
        issues = tuple(unmet)
        if not all(isinstance(item, PreferenceViolation) for item in issues):
            raise TypeError(
                "Graph unmet preferences must be PreferenceViolation values"
            )
        object.__setattr__(self, "unmet", issues)


class GraphLayout(Protocol):
    """Place the measured graph and optionally suggest paths for automatic edges."""

    def layout(self, context: GraphLayoutContext) -> GraphLayoutResult: ...
