"""Reuse graph coordinates without depending on a previous render pass."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Union

from ..constraints import Axis, Pin, PositionConstraint, Strength
from ._keys import _key
from .layout import GraphLayout, GraphLayoutContext, GraphLayoutResult


@dataclass(frozen=True, init=False)
class KeepPositions:
    """Prefer previous centers, or measure a reference layout on a subgraph."""

    reference: GraphLayout | GraphLayoutResult
    keys: tuple[str, ...]
    axis: Axis | None
    strength: Strength

    def __init__(
        self,
        reference: GraphLayout | GraphLayoutResult,
        *keys: str | int,
        axis: Axis | None = None,
        strength: Strength = "strong",
    ):
        if not isinstance(reference, GraphLayoutResult) and not callable(
            getattr(reference, "layout", None)
        ):
            raise TypeError("Expected a graph layout or layout result")
        if axis not in (None, "x", "y"):
            raise ValueError("KeepPositions axis must be x or y")
        if strength not in ("weak", "medium", "strong", "required"):
            raise ValueError("Unknown constraint strength")
        names = tuple(map(_key, keys))
        if len(set(names)) != len(names):
            raise ValueError("KeepPositions requires distinct keys")
        object.__setattr__(self, "reference", reference)
        object.__setattr__(self, "keys", names)
        object.__setattr__(self, "axis", axis)
        object.__setattr__(self, "strength", strength)

    def pins(self, context: GraphLayoutContext) -> Iterator[Pin]:
        """Bind to this measurement. Explicitly selected keys must be present."""
        selected = set(self.keys)
        missing = selected.difference(context.nodes)
        if missing:
            raise ValueError(
                f"Unknown graph nodes for KeepPositions: {sorted(missing)}"
            )
        if isinstance(self.reference, GraphLayoutResult):
            result = self.reference
            missing = selected.difference(result.centers)
            if missing:
                raise ValueError(f"Missing reference positions for {sorted(missing)}")
        else:
            nodes = {k: context.nodes[k] for k in self.keys or context.nodes}
            edges = tuple(
                e for e in context.edges if e.source in nodes and e.target in nodes
            )
            subgraph = replace(context, nodes=MappingProxyType(nodes), edges=edges)
            result = self.reference.layout(subgraph)
            if (
                not isinstance(result, GraphLayoutResult)
                or nodes.keys() != result.centers.keys()
            ):
                raise ValueError(
                    "Reference layout must position every selected graph node exactly once"
                )
        for key, point in result.centers.items():
            if key in context.nodes and (not selected or key in selected):
                yield Pin(
                    key,
                    x=None if self.axis == "y" else point.x,
                    y=None if self.axis == "x" else point.y,
                    strength=self.strength,
                )


GraphPosition = Union[PositionConstraint, KeepPositions]


def resolve_positions(
    context: GraphLayoutContext, rules: Iterable[GraphPosition]
) -> Iterator[PositionConstraint]:
    for rule in rules:
        if isinstance(rule, KeepPositions):
            # Keep the prior key in detached diagnostics without retaining
            # a chain of earlier layouts and their complete graph results.
            for pin in rule.pins(context):
                for rel in pin.relations():
                    yield replace(rel, label=f"previous center of {pin.key!r}")
        else:
            yield rule
