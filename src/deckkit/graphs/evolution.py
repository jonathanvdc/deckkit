"""Structural changes between keyed graphs, independent of rendering order."""

from __future__ import annotations

from collections.abc import Hashable, Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Generic, TypeVar

from .._keys import Key
from ._keys import _key
from .graph import Graph
from .group import NodeGroup
from .port import Port

_K = TypeVar("_K", bound=Hashable)
_Member = tuple[str, str]


@dataclass(frozen=True, init=False)
class GraphElements:
    """A selection by identity. Member keys are local to their parent node."""

    nodes: frozenset[str]
    members: frozenset[_Member]
    edges: frozenset[str]

    def __init__(
        self,
        *,
        nodes: Iterable[Key] = (),
        members: Iterable[tuple[Key, Key]] = (),
        edges: Iterable[Key] = (),
    ) -> None:
        if any(isinstance(values, str) for values in (nodes, members, edges)):
            raise TypeError("Use a collection of graph keys, not a single string")

        def pair(value: tuple[Key, Key]) -> _Member:
            if not isinstance(value, tuple) or len(value) != 2:
                raise TypeError("Graph members must be (node, member) pairs")
            return _key(value[0]), _key(value[1])

        object.__setattr__(self, "nodes", frozenset(map(_key, nodes)))
        object.__setattr__(self, "members", frozenset(map(pair, members)))
        object.__setattr__(self, "edges", frozenset(map(_key, edges)))

    def __sub__(self, other: GraphElements) -> GraphElements:
        return GraphElements(
            nodes=self.nodes - other.nodes,
            members=self.members - other.members,
            edges=self.edges - other.edges,
        )

    def __or__(self, other: GraphElements) -> GraphElements:
        return GraphElements(
            nodes=self.nodes | other.nodes,
            members=self.members | other.members,
            edges=self.edges | other.edges,
        )


@dataclass(frozen=True, init=False)
class _Topology:
    """Active local names and port addresses, independent of their visibility source."""

    elements: GraphElements
    endpoints: Mapping[str, tuple[Port, Port]]

    def __init__(
        self,
        nodes: Iterable[str],
        members: Iterable[_Member],
        endpoints: dict[str, tuple[Port, Port]],
    ) -> None:
        elements = GraphElements(nodes=nodes, members=members, edges=endpoints)
        object.__setattr__(self, "elements", elements)
        object.__setattr__(self, "endpoints", MappingProxyType(endpoints))

    def changes_from(self, before: _Topology | None) -> GraphChanges:
        if before is None:
            return GraphChanges(self.elements, GraphElements(), frozenset())

        def retargeted(key: str) -> bool:
            return any(
                (a.node, a.member) != (b.node, b.member)
                for a, b in zip(before.endpoints[key], self.endpoints[key])
            )

        shared = before.elements.edges & self.elements.edges
        return GraphChanges(
            self.elements - before.elements,
            before.elements - self.elements,
            frozenset(key for key in shared if retargeted(key)),
        )


def _active(graph: Graph) -> _Topology:
    """Observe authored visibility, without expanding or measuring arbitrary views."""
    nodes = {key for key, view in graph.nodes.items() if not view._layout_hidden}
    members = {
        (key, member)
        for key, group in graph.nodes.items()
        if key in nodes and isinstance(group, NodeGroup)
        for member, view in group.members.items()
        if not view._layout_hidden
    }

    populated = {key for key, _ in members}

    def available(port: Port) -> bool:
        node, member = port.node, port.member
        return node in nodes and (
            not isinstance(graph.nodes[node], NodeGroup)
            or (node in populated if member is None else (node, member) in members)
        )

    endpoints = {
        str(edge.key): edge.ports
        for edge in graph.edges
        if edge.visible is True
        or (edge.visible is None and all(map(available, edge.ports)))
    }
    return _Topology(nodes, members, endpoints)


@dataclass(frozen=True)
class GraphChanges:
    """Changes to active elements. Style, layout and attachment policy are separate."""

    added: GraphElements
    removed: GraphElements
    retargeted: frozenset[str]

    @classmethod
    def between(cls, before: Graph | None, after: Graph) -> GraphChanges:
        return _active(after).changes_from(
            _active(before) if before is not None else None
        )


@dataclass(frozen=True, init=False)
class GraphEvolution(Generic[_K]):
    """Choose a graph by version. The mapping's iteration order defines predecessors."""

    versions: Mapping[_K, Graph]
    _previous: Mapping[_K, Graph | None] = field(repr=False)

    def __init__(self, versions: Mapping[_K, Graph]) -> None:
        versions = dict(versions)
        if not versions:
            raise ValueError("GraphEvolution requires at least one version")
        previous: dict[_K, Graph | None] = {}
        last = None
        for key, graph in versions.items():
            if not isinstance(graph, Graph):
                raise TypeError("GraphEvolution versions must be Graph values")
            previous[key] = last
            last = graph
        object.__setattr__(self, "versions", MappingProxyType(versions))
        object.__setattr__(self, "_previous", MappingProxyType(previous))

    @classmethod
    def revealing(
        cls, graph: Graph, stages: Mapping[_K, GraphElements]
    ) -> GraphEvolution[_K]:
        """Reveal selected elements cumulatively. Unscheduled elements start active.

        All versions reserve the complete topology. Ordinary visibility inheritance
        hides incident edges and labels until their targets are visible.
        """
        if not isinstance(graph, Graph):
            raise TypeError("GraphEvolution.revealing requires a Graph")
        active = _active(graph).elements
        later = GraphElements()
        versions: dict[_K, Graph] = {}
        for key, added in reversed(tuple(stages.items())):
            if not isinstance(added, GraphElements):
                raise TypeError("Each stage must select GraphElements")
            invalid = added - (active - later)
            if invalid != GraphElements():
                raise ValueError(
                    f"Unknown, inactive or repeated elements in {key!r}: {invalid!r}"
                )
            versions[key] = graph._reserving(
                nodes=later.nodes, members=later.members, edges=later.edges
            )
            later = later | added
        return cls({key: versions[key] for key in stages})

    def then(self, other: GraphEvolution[_K]) -> GraphEvolution[_K]:
        """Append independently prepared versions, retaining the transition between phases."""
        if not isinstance(other, GraphEvolution):
            raise TypeError("Expected a GraphEvolution")
        for key in other.versions:
            if key in self.versions:
                raise ValueError(f"Duplicate graph version {key!r}")
        return GraphEvolution({**self.versions, **other.versions})

    def at(self, version: _K) -> Graph:
        return self.versions[version]

    def changes(self, version: _K) -> GraphChanges:
        """Compare with the preceding version, or an empty graph at the start."""
        return GraphChanges.between(self._previous[version], self.at(version))
