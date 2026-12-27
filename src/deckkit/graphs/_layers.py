"""Shared measurement and orientation for graph layers."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import cached_property
from typing import Generic, Literal, TypeVar

from ..geometry import Bounds, Point
from ..units import Length, pt, require_length
from ._ordering import Vertex
from .layout import LayoutEdge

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
        edges: Sequence[LayoutEdge],
        ranks: Sequence[int] | None = None,
    ) -> Projection[_Key]:
        """Place the measured layers along the main axis, preserving sibling order."""
        axes = self._axes
        depths = [max(axes.depth(boxes[k]) for k in row) for row in layers]
        if ranks is None:
            ranks = range(len(layers))
        # Index a bound by the layer it reaches. Long edges can use all the
        # intervening depth. An earlier layer need never move to make room.
        spans: list[dict[int, tuple[Length, str]]] = [{} for _ in layers]
        for end in range(1, len(layers)):
            amount = self.layer_spacing * (ranks[end] - ranks[end - 1])
            spans[end][end - 1] = (amount, "minimum layer spacing")
        indices: dict[str, int] = {
            key: i
            for i, row in enumerate(layers)
            for key in row
            if isinstance(key, str)
        }
        for edge in edges:
            space = edge.label_space
            if not edge.constrain or space is None:
                continue
            start, end = indices[edge.source], indices[edge.target]
            extent = space.height if axes.vertical else space.width
            existing = spans[end].get(start)
            if existing is None or extent > existing[0]:
                spans[end][start] = (extent, f"label space on edge {edge.key!r}")

        names = [next(k for k in row if isinstance(k, str)) for row in layers]
        centers: list[Length] = [depths[0] / 2]
        distances = []
        for end in range(1, len(layers)):
            position = pt(0)
            for start, (extent, label) in spans[end].items():
                distance = (depths[start] + depths[end]) / 2 + extent
                position = max(position, centers[start] + distance)
                a, b = names[start], names[end]
                if axes.reverse:
                    a, b = b, a
                distances.append(LayerDistance(a, b, distance, label))
            centers.append(position)

        total = centers[-1] + depths[-1] / 2
        points = {
            key: axes.point(cross[key], total - center if axes.reverse else center)
            for row, center in zip(layers, centers)
            for key in row
        }
        return Projection(points, tuple(distances))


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
