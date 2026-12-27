"""Detached graph bindings in declaration order, independent of paint layers."""

from __future__ import annotations

from dataclasses import dataclass

from ..geometry import Point, RelativePoint
from ..identity import ViewIdentity
from ..layout import LayoutDecisions
from ..units import pt
from .port import Attachment, Boundary, Distributed, Port, Side


@dataclass(frozen=True)
class PortBinding:
    port: Port
    # Fixed point in the node layout's space after distribution. Boundary ports
    # instead meet the enclosure where the route leaves the node.
    assigned: Point | None

    def detached(self) -> PortBinding:
        # User-supplied Port and attachment subclasses can carry mutable state.
        p = self.port
        policy = p.attachment
        value: Attachment
        if isinstance(policy, Distributed):
            value = Distributed(
                policy.side,
                pt(policy.inset.points),
                pt(policy.spacing.points) if policy.spacing is not None else None,
                policy.order,
            )
        elif isinstance(policy, Side):
            value = Side(policy.side, float(policy.at))
        elif isinstance(policy, RelativePoint):
            value = RelativePoint(float(policy.x), float(policy.y))
        else:
            value = Boundary()
        port = Port(
            p.node,
            p.member,
            value,
            offset_x=pt(p.offset_x.points),
            offset_y=pt(p.offset_y.points),
        )
        point = self.assigned
        return PortBinding(
            port, Point(pt(point.x.points), pt(point.y.points)) if point else None
        )


@dataclass(frozen=True)
class EdgeBinding:
    key: str
    identity: ViewIdentity
    source: PortBinding
    target: PortBinding


@dataclass(frozen=True)
class GraphDecisions(LayoutDecisions):
    content: ViewIdentity | None = None
    nodes: tuple[tuple[str, ViewIdentity], ...] = ()
    edges: tuple[EdgeBinding, ...] = ()

    def detached(self) -> GraphDecisions:
        return GraphDecisions(
            content=self.content,
            nodes=self.nodes,
            edges=tuple(
                EdgeBinding(e.key, e.identity, e.source.detached(), e.target.detached())
                for e in self.edges
            ),
        )
