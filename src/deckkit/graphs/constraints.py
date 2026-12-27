"""Key-based constraints on automatic graph layouts."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Union

from ..constraints import Axis, Relation, Strength, Term
from ..units import Length, pt
from ._keys import _key
from .layout import GraphLayoutContext
from .port import Port
from .reference import GraphPosition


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
class Align(_Group):
    """Align reserved centers or fixed attachment points across the graph."""

    targets: tuple[str | Port, ...]
    strength: Strength

    def __init__(
        self,
        first: Port | str | int,
        second: Port | str | int,
        *others: Port | str | int,
        strength: Strength = "required",
    ):
        if strength not in ("required", "strong", "medium", "weak"):
            raise ValueError(f"Unknown constraint strength {strength!r}")
        object.__setattr__(self, "strength", strength)
        targets = tuple(
            p if isinstance(p, Port) else _key(p) for p in (first, second, *others)
        )
        if any(isinstance(p, Port) and p.distribute for p in targets):
            raise ValueError(
                "Align requires fixed ports, which are known before distribution"
            )
        keys = tuple(p.node if isinstance(p, Port) else p for p in targets)
        super().__init__(keys[0], keys[1], *keys[2:])
        object.__setattr__(self, "targets", targets)


@dataclass(frozen=True, init=False)
class MeasuredAlignment:
    """The original node and port alignment with its measured offsets."""

    source: Align
    axis: Axis
    offsets: tuple[Length, ...]

    def __init__(self, context: GraphLayoutContext, rule: Align, *, vertical: bool):
        rule._check(context.nodes)
        offsets = []
        for target in rule.targets:
            if isinstance(target, str):
                offsets.append(pt(0))
            else:
                p = context.port_position(target)
                center = context.nodes[target.node].reserved.center
                offsets.append(p.x - center.x if vertical else p.y - center.y)
        object.__setattr__(self, "source", rule)
        object.__setattr__(self, "axis", "x" if vertical else "y")
        object.__setattr__(self, "offsets", tuple(offsets))

    def _pairs(self) -> Iterable[tuple[str, str, Length]]:
        for key, offset in zip(self.source.keys[1:], self.offsets[1:]):
            yield self.source.keys[0], key, self.offsets[0] - offset

    def relations(self) -> Iterable[Relation]:
        def name(index: int) -> str:
            target = self.source.targets[index]
            if isinstance(target, str):
                return repr(target)
            anchor = (
                repr(target.node)
                if target.member is None
                else f"{target.node!r}.{target.member!r}"
            )
            return f"{anchor} ({self.offsets[index].points:+g} pt)"

        for i, (a, b, delta) in enumerate(self._pairs(), 1):
            yield Relation(
                self.axis,
                (Term(b), Term(a, -1)),
                value=delta,
                strength=self.source.strength,
                label=f"alignment of {name(0)} and {name(i)}",
            )


LayerConstraint = Union[SameLayer, LayerGap, LayerOrder, Align, GraphPosition]
