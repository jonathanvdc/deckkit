"""Shared measurement and orientation for graph layers."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, TypeVar

from ..geometry import Bounds, Point
from ..units import Length, pt, require_length

_Key = TypeVar("_Key")


@dataclass(frozen=True)
class _Layers:
    direction: Literal["down", "up", "right", "left"] = "down"
    node_spacing: Length = pt(20)
    layer_spacing: Length = pt(36)

    def __post_init__(self) -> None:
        if self.direction not in ("down", "up", "right", "left"):
            raise ValueError(
                f"{type(self).__name__} direction must be down, up, right or left"
            )
        for gap in (self.node_spacing, self.layer_spacing):
            require_length(gap)
            if gap < pt(0):
                raise ValueError(f"{type(self).__name__} spacing must be nonnegative")

    def _breadth(self, box: Bounds) -> Length:
        return box.width if self.direction in ("up", "down") else box.height

    def _project(
        self,
        layers: Sequence[Sequence[_Key]],
        boxes: Mapping[_Key, Bounds],
        cross: Mapping[_Key, Length],
        ranks: Sequence[int] | None = None,
    ) -> dict[_Key, Point]:
        """Place the measured layers along the main axis, preserving sibling order."""
        vertical = self.direction in ("up", "down")
        depths = [
            max(boxes[k].height if vertical else boxes[k].width for k in row)
            for row in layers
        ]
        if ranks is None:
            ranks = range(len(layers))
        total = sum(depths, pt(0)) + self.layer_spacing * ranks[-1]
        cursor = pt(0)
        result = {}
        for layer, depth, rank in zip(layers, depths, ranks):
            along = cursor + self.layer_spacing * rank + depth / 2
            if self.direction in ("up", "left"):
                along = total - along
            for key in layer:
                result[key] = (
                    Point(cross[key], along) if vertical else Point(along, cross[key])
                )
            cursor += depth
        return result
