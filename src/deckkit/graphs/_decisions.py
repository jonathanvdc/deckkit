"""Detached graph bindings in declaration order, independent of paint layers."""

from __future__ import annotations

from dataclasses import dataclass

from ..geometry import Point
from ..identity import ViewIdentity
from ..layout import LayoutDecisions
from .port import Port


@dataclass(frozen=True)
class PortBinding:
    port: Port
    # Fixed point in the node layout's space after distribution. Boundary ports
    # instead meet the enclosure where the route leaves the node.
    assigned: Point | None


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
        # Bindings contain only immutable geometry, identities and port values.
        return self
