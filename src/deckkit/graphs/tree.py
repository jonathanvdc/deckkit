"""Tidy placement for ordered trees with variable-size nodes."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from ..units import Length, pt
from ._constraints import Constraints
from ._layers import Direction, _Layers
from ._ordering import ordered
from .constraints import LayerOrder
from .layout import GraphLayoutContext, GraphLayoutResult


@dataclass
class _Contour:
    """Cross-axis extents, deepest level first. Moving a subtree changes only offset."""

    levels: list[tuple[Length, Length]] = field(default_factory=list)
    offset: Length = pt(0)

    def beside(self, other: _Contour, gap: Length) -> Length:
        """Place the next subtree at the first position clear at every shared depth."""
        overlap = min(len(self.levels), len(other.levels))
        shift = max(
            self.levels[-i][1] - other.levels[-i][0] for i in range(1, overlap + 1)
        )
        return shift + self.offset - other.offset + gap

    def merge(self, other: _Contour) -> _Contour:
        # Reuse the longer contour. Deep descendants below the shorter tree
        # already have both outer extents, so only shared levels need updating.
        result = self if len(self.levels) >= len(other.levels) else other
        for i in range(1, min(len(self.levels), len(other.levels)) + 1):
            result.levels[-i] = (
                self.levels[-i][0] + self.offset - result.offset,
                other.levels[-i][1] + other.offset - result.offset,
            )
        return result


def _pack(
    siblings: list[str],
    contours: dict[str, _Contour],
    offsets: dict[str, Length],
    gap: Length,
) -> _Contour:
    """Place siblings in the chosen order, then center their parent over the outer roots."""
    if not siblings:
        return _Contour()
    combined = contours.pop(siblings[0])
    offsets[siblings[0]] = pt(0)
    for key in siblings[1:]:
        subtree = contours.pop(key)
        offsets[key] = combined.beside(subtree, gap)
        subtree.offset += offsets[key]
        combined = combined.merge(subtree)
    midpoint = offsets[siblings[-1]] / 2
    for key in siblings:
        offsets[key] -= midpoint
    combined.offset -= midpoint
    return combined


@dataclass(frozen=True, init=False)
class TreeLayout(_Layers):
    """Lay out a directed tree or forest, with edges pointing from parent to child."""

    constraints: tuple[LayerOrder, ...] = ()

    def __init__(
        self,
        direction: Direction = _Layers.direction,
        node_spacing: Length = _Layers.node_spacing,
        layer_spacing: Length = _Layers.layer_spacing,
        constraints: Iterable[LayerOrder] = (),
    ) -> None:
        super().__init__(direction, node_spacing, layer_spacing)
        rules = tuple(constraints)
        for rule in rules:
            if not isinstance(rule, LayerOrder):
                raise TypeError("TreeLayout supports only LayerOrder constraints")
        object.__setattr__(self, "constraints", rules)

    def layout(self, context: GraphLayoutContext) -> GraphLayoutResult:
        children: dict[str, list[str]] = {key: [] for key in context.nodes}
        parents: dict[str, str] = {}
        for edge in context.topology:
            parent, child = edge.source, edge.target
            if parents.get(child) == parent:
                continue
            if child in parents:
                raise ValueError(
                    f"TreeLayout node {child!r} has multiple incoming edges"
                )
            children[parent].append(child)
            parents[child] = parent

        roots = [key for key in context.nodes if key not in parents]
        constraints = Constraints.compile(context, self.constraints)
        orders = constraints.orders(parents.get, "to be siblings or both roots")
        for group, pairs in orders.items():
            if group is None:
                roots = ordered(roots, pairs)
            else:
                children[group] = ordered(children[group], pairs)

        layers = []
        layer = roots
        while layer:
            layers.append(layer)
            layer = [child for key in layer for child in children[key]]
        if sum(map(len, layers)) != len(children):
            raise ValueError("TreeLayout requires an acyclic graph. Found a cycle")

        axes = self._axes
        contours: dict[str, _Contour] = {}
        cross: dict[str, Length] = {}
        for layer in reversed(layers):
            for key in layer:
                outline = _pack(children[key], contours, cross, self.node_spacing)
                box = context.nodes[key].reserved
                half = axes.breadth(box) / 2
                outline.levels.append((-half - outline.offset, half - outline.offset))
                contours[key] = outline
        forest = _pack(roots, contours, cross, self.node_spacing)
        start = -min(left for left, _ in forest.levels) - forest.offset

        # Convert parent-relative offsets to absolute centers in breadth-first order.
        for layer in layers:
            for key in layer:
                cross[key] += cross[parents[key]] if key in parents else start
        return GraphLayoutResult(
            self._project(
                layers,
                {k: n.reserved for k, n in context.nodes.items()},
                cross,
                context.topology,
            ).points
        )
