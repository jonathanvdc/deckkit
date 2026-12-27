"""Shared measurement and orientation for graph layers."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import cached_property
from typing import Generic, Literal, TypeVar

from ..geometry import Bounds, Point
from ..units import Length, pt, require_length
from ._ordering import Vertex

_Key = TypeVar("_Key", bound=Vertex)
Direction = Literal["down", "up", "right", "left"]


@dataclass(frozen=True)
class LayerAxes:
    """Distance across a row and depth along the directed layout."""

    vertical: bool
    reverse: bool

    def breadth(self, box: Bounds) -> Length:
        return box.width if self.vertical else box.height

    def depth(self, box: Bounds) -> Length:
        return box.height if self.vertical else box.width

    def cross(self, point: Point) -> Length:
        return point.x if self.vertical else point.y

    def along(self, point: Point) -> Length:
        return point.y if self.vertical else point.x

    def point(self, cross: Length, along: Length) -> Point:
        return Point(cross, along) if self.vertical else Point(along, cross)


@dataclass(frozen=True)
class LayerDistance:
    """A minimum distance between two layer centers, in drawing order."""

    first: str
    second: str
    minimum: Length
    label: str


@dataclass(frozen=True)
class Projection(Generic[_Key]):
    points: dict[_Key, Point]
    distances: tuple[LayerDistance, ...]


@dataclass(frozen=True)
class _Layers:
    direction: Direction = "down"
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

    @property
    def _axes(self) -> LayerAxes:
        return LayerAxes(
            self.direction in ("up", "down"), self.direction in ("up", "left")
        )

    def _project(
        self,
        layers: Sequence[Sequence[_Key]],
        boxes: Mapping[_Key, Bounds],
        cross: Mapping[_Key, Length],
        ranks: Sequence[int] | None = None,
    ) -> Projection[_Key]:
        """Place the measured layers along the main axis, preserving sibling order."""
        axes = self._axes
        depths = [max(axes.depth(boxes[k]) for k in row) for row in layers]
        if ranks is None:
            ranks = range(len(layers))
        total = sum(depths, pt(0)) + self.layer_spacing * ranks[-1]
        cursor = pt(0)
        result: dict[_Key, Point] = {}
        distances = []
        previous = None
        for layer, depth, rank in zip(layers, depths, ranks):
            along = cursor + self.layer_spacing * rank + depth / 2
            if axes.reverse:
                along = total - along
            for key in layer:
                result[key] = axes.point(cross[key], along)
            representative = next(k for k in layer if isinstance(k, str))
            if previous is not None:
                a, b = (
                    (representative, previous)
                    if axes.reverse
                    else (previous, representative)
                )
                distance = axes.along(result[b]) - axes.along(result[a])
                distances.append(LayerDistance(a, b, distance, "minimum layer spacing"))
            previous = representative
            cursor += depth
        return Projection(result, tuple(distances))


@dataclass(frozen=True)
class LayerGeometry:
    """Measured reservations shared by node placement and routing guides."""

    axes: LayerAxes
    boxes: Mapping[Vertex, Bounds]
    gap: Length

    @cached_property
    def breadth(self) -> Mapping[Vertex, Length]:
        return {k: self.axes.breadth(box) for k, box in self.boxes.items()}

    def separation(self, a: Vertex, b: Vertex, steps: int = 1) -> Length:
        return (self.breadth[a] + self.breadth[b]) / 2 + self.gap * steps
