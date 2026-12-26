"""Key-based constraints on automatic graph layouts."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from ._keys import _key
from .port import Port


@dataclass(frozen=True, init=False)
class _Group:
    keys: tuple[str, ...]

    def __init__(self, first: str | int, second: str | int, *others: str | int):
        keys = tuple(map(_key, (first, second, *others)))
        if len(set(keys)) != len(keys):
            raise ValueError(f"{type(self).__name__} requires distinct node keys")
        object.__setattr__(self, "keys", keys)

    def _check(self, nodes: Mapping[str, object]) -> None:
        for key in self.keys:
            if key not in nodes:
                raise ValueError(
                    f"{type(self).__name__} refers to unknown node {key!r}"
                )


@dataclass(frozen=True, init=False)
class SameLayer(_Group):
    """Place these nodes at the same depth in a layered graph."""


@dataclass(frozen=True, init=False)
class LayerGap(_Group):
    """Require at least minimum layer steps from source to target."""

    minimum: int

    def __init__(self, source: str | int, target: str | int, minimum: int = 1):
        super().__init__(source, target)
        if isinstance(minimum, bool) or not isinstance(minimum, int) or minimum < 1:
            raise ValueError("LayerGap minimum must be a positive integer")
        object.__setattr__(self, "minimum", minimum)


@dataclass(frozen=True, init=False)
class LayerOrder(_Group):
    """Order nodes within a layer, allowing other nodes between them."""

    def _pairs(self) -> Iterable[tuple[str, str]]:
        return zip(self.keys, self.keys[1:])


@dataclass(frozen=True, init=False)
class AlignCenters(_Group):
    """Give nodes in different layers a common cross-axis center."""


@dataclass(frozen=True, init=False)
class AlignPorts(_Group):
    """Align fixed attachment points on different layers along the cross axis."""

    ports: tuple[Port, ...]

    def __init__(
        self,
        first: Port | str | int,
        second: Port | str | int,
        *others: Port | str | int,
    ):
        ports = tuple(
            p if isinstance(p, Port) else Port(p) for p in (first, second, *others)
        )
        if any(p.distribute for p in ports):
            raise ValueError(
                "AlignPorts requires fixed ports, which are known before distribution"
            )
        super().__init__(ports[0].node, ports[1].node, *(p.node for p in ports[2:]))
        object.__setattr__(self, "ports", ports)


def _groups(keys: Iterable[str], rules: Iterable[_Group]) -> dict[str, str]:
    """Collapse overlapping equality groups, preserving the original key order."""
    parent = {key: key for key in keys}

    def root(key: str) -> str:
        while parent[key] != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    for rule in rules:
        first = root(rule.keys[0])
        for other in rule.keys[1:]:
            parent[root(other)] = first
    return {key: root(key) for key in parent}
