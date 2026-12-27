"""Structural changes between keyed graphs, independent of rendering order."""

from __future__ import annotations

from collections.abc import Hashable, Iterable, Mapping
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Generic, TypeVar

from .._keys import Key
from ._keys import _key
from .graph import Edge, Graph
from .group import NodeGroup
from .port import as_port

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


def _reserve(graph: Graph, hidden: GraphElements) -> Graph:
    """Project a reference graph without changing order, layout or modifiers."""
    if not (hidden.nodes or hidden.members or hidden.edges):
        return graph
    nodes = dict(graph.nodes)
    for key, node in graph.nodes.items():
        if isinstance(node, NodeGroup):
            slots = frozenset(m for n, m in hidden.members if n == key)
            if slots:
                node = node._reserving(slots)
        nodes[key] = node.hidden(when=key in hidden.nodes)
    result = graph._copy()
    object.__setattr__(result, "nodes", MappingProxyType(nodes))
    object.__setattr__(
        result,
        "edges",
        tuple(
            replace(edge, visible=False) if str(edge.key) in hidden.edges else edge
            for edge in graph.edges
        ),
    )
    return result


def _endpoints(edge: Edge) -> tuple[tuple[str, str | None], ...]:
    return tuple(
        (name, port.member if port else None)
        for name, port in zip(edge.endpoints, (as_port(edge.start), as_port(edge.end)))
    )


def _active(graph: Graph) -> GraphElements:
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

    def available(node: str, member: str | None) -> bool:
        return node in nodes and (
            not isinstance(graph.nodes[node], NodeGroup)
            or (node in populated if member is None else (node, member) in members)
        )

    return GraphElements(
        nodes=nodes,
        members=members,
        edges=(
            str(edge.key)
            for edge in graph.edges
            if edge.visible is True
            or (edge.visible is None and all(available(*e) for e in _endpoints(edge)))
        ),
    )


@dataclass(frozen=True)
class GraphChanges:
    """Changes to active elements. Style, layout and attachment policy are separate."""

    added: GraphElements
    removed: GraphElements
    retargeted: frozenset[str]

    @classmethod
    def between(cls, before: Graph | None, after: Graph) -> GraphChanges:
        old = _active(before) if before is not None else GraphElements()
        new = _active(after)
        previous = {str(e.key): _endpoints(e) for e in before.edges} if before else {}
        shared = old.edges & new.edges
        return cls(
            new - old,
            old - new,
            frozenset(
                str(e.key)
                for e in after.edges
                if str(e.key) in shared and previous[str(e.key)] != _endpoints(e)
            ),
        )


@dataclass(frozen=True, init=False)
class GraphEvolution(Generic[_K]):
    """Choose a graph by version. The mapping's iteration order defines predecessors."""

    versions: Mapping[_K, Graph]
    _previous: Mapping[_K, Graph | None]

    def __init__(self, versions: Mapping[_K, Graph]) -> None:
        if not versions:
            raise ValueError("GraphEvolution requires at least one version")
        previous: dict[_K, Graph | None] = {}
        last = None
        for key, graph in versions.items():
            if not isinstance(graph, Graph):
                raise TypeError("GraphEvolution versions must be Graph values")
            previous[key] = last
            last = graph
        object.__setattr__(self, "versions", MappingProxyType(dict(versions)))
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
        active = _active(graph)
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
            versions[key] = _reserve(graph, later)
            later = later | added
        return cls({key: versions[key] for key in stages})

    def at(self, version: _K) -> Graph:
        return self.versions[version]

    def changes(self, version: _K) -> GraphChanges:
        """Compare with the preceding version, or an empty graph at the start."""
        return GraphChanges.between(self._previous[version], self.at(version))
