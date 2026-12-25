"""Tidy placement for ordered trees with variable-size nodes."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

from ..geometry import Point
from ..units import Length, pt, require_length
from .layout import GraphLayoutContext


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
    """Place siblings in edge order, then center their parent over the outer roots."""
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


@dataclass(frozen=True)
class TreeLayout:
    """Lay out a directed tree or forest, with edges pointing from parent to child."""

    direction: Literal["down", "up", "right", "left"] = "down"
    node_spacing: Length = pt(20)
    layer_spacing: Length = pt(36)

    def __post_init__(self) -> None:
        if self.direction not in ("down", "up", "right", "left"):
            raise ValueError("TreeLayout direction must be down, up, right or left")
        for gap in (self.node_spacing, self.layer_spacing):
            require_length(gap)
            if gap < pt(0):
                raise ValueError("TreeLayout spacing must be nonnegative")

    def positions(self, context: GraphLayoutContext) -> Mapping[str, Point]:
        children: dict[str, list[str]] = {key: [] for key in context.nodes}
        parents: dict[str, str] = {}
        for parent, child in context.edges:
            if child in parents:
                raise ValueError(
                    f"TreeLayout node {child!r} has multiple incoming edges"
                )
            children[parent].append(child)
            parents[child] = parent

        roots = [key for key in context.nodes if key not in parents]
        layers = []
        layer = roots
        while layer:
            layers.append(layer)
            layer = [child for key in layer for child in children[key]]
        if sum(map(len, layers)) != len(children):
            raise ValueError("TreeLayout requires an acyclic graph. Found a cycle")

        vertical = self.direction in ("up", "down")
        contours: dict[str, _Contour] = {}
        cross: dict[str, Length] = {}
        for layer in reversed(layers):
            for key in layer:
                outline = _pack(children[key], contours, cross, self.node_spacing)
                box = context.nodes[key]
                half = (box.width if vertical else box.height) / 2
                outline.levels.append((-half - outline.offset, half - outline.offset))
                contours[key] = outline
        forest = _pack(roots, contours, cross, self.node_spacing)
        start = -min(left for left, _ in forest.levels) - forest.offset

        # Convert parent-relative offsets to absolute centers in breadth-first order.
        depths = [
            max(
                context.nodes[k].height if vertical else context.nodes[k].width
                for k in row
            )
            for row in layers
        ]
        total = sum(depths, pt(0)) + self.layer_spacing * (len(layers) - 1)
        cursor = pt(0)
        result = {}
        for layer, depth in zip(layers, depths):
            along = cursor + depth / 2
            if self.direction in ("up", "left"):
                along = total - along
            for key in layer:
                cross[key] += cross[parents[key]] if key in parents else start
                result[key] = (
                    Point(cross[key], along) if vertical else Point(along, cross[key])
                )
            cursor += depth + self.layer_spacing
        return result
