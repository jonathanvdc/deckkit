"""Topology of a line series before its data coordinates are projected."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace

from ..canvas import Stroke
from ..canvas._contours import clip_segment
from ..geometry import Point
from ..units import Length, pt
from ._marks import PositionValue
from .context import ChartContext


@dataclass(frozen=True)
class LineSegment:
    """Style one connection between two consecutive observations.

    Inherit the series stroke by default. Set starts_run at an intentional
    boundary to give the next path its own anchor even when the paint matches.
    """

    stroke: Stroke | None = None
    visible: bool = True
    starts_run: bool = False

    def __post_init__(self) -> None:
        if self.stroke is not None and not isinstance(self.stroke, Stroke):
            raise TypeError("LineSegment.stroke must be a Stroke")
        if not isinstance(self.visible, bool) or not isinstance(self.starts_run, bool):
            raise TypeError("LineSegment.visible and starts_run must be booleans")


@dataclass(frozen=True)
class Vertex:
    index: int
    x: PositionValue
    y: float
    visible: bool


class Projection:
    """Project one series into a single provisional or final plot.

    Keys are indices local to this series. Width, paint and attachment
    queries share the same decision about every clipped edge.
    """

    def __init__(self, context: ChartContext):
        self.context = context
        self._points: dict[int, Point] = {}
        self._connections: dict[tuple[int, int], bool] = {}

    def contains(self, vertex: Vertex) -> bool:
        return self.context.contains("x", vertex.x) and self.context.contains(
            "y", vertex.y
        )

    def point(self, vertex: Vertex) -> Point:
        if vertex.index not in self._points:
            self._points[vertex.index] = Point(
                self.context.center("x", vertex.x), self.context.position("y", vertex.y)
            )
        return self._points[vertex.index]

    def connects(self, a: Vertex, b: Vertex) -> bool:
        if a.index > b.index:
            a, b = b, a
        key = a.index, b.index
        if key not in self._connections:
            self._connections[key] = (
                clip_segment(self.point(a), self.point(b), self.context.data_bounds)
                is not None
            )
        return self._connections[key]


@dataclass(frozen=True)
class Run:
    vertices: tuple[Vertex, ...]
    stroke: Stroke
    visible: bool


@dataclass(frozen=True)
class Span:
    """Consecutive usable observations. Resolve each edge exactly once."""

    vertices: tuple[Vertex, ...]
    base: Stroke
    connections: tuple[LineSegment | None, ...]

    def runs(self, *, reveal_all: bool = False) -> Iterable[Run]:
        start = 0
        paint = self.base
        show = reveal_all or self.vertices[0].visible
        for i, segment in enumerate(self.connections, 1):
            previous, current = self.vertices[i - 1 : i + 1]
            # A missing connection or a change of row visibility splits
            # observations. A change of paint shares the boundary vertex.
            if segment is None or (
                not reveal_all and previous.visible != current.visible
            ):
                yield Run(self.vertices[start:i], paint, show)
                start = i
                paint = self.base
                show = reveal_all or current.visible
                continue
            stroke = segment.stroke or self.base
            active = reveal_all or (current.visible and segment.visible)
            if i - start > 1 and (
                segment.starts_run or paint != stroke or show != active
            ):
                yield Run(self.vertices[start:i], paint, show)
                start = i - 1
            paint, show = stroke, active
        yield Run(self.vertices[start:], paint, show)

    def max_stroke_width(self, projection: Projection) -> Length:
        """Reserve all potentially drawn strokes, including future reveals."""
        width = pt(0)
        for i, segment in enumerate(self.connections):
            if segment is None:
                continue
            candidate = (segment.stroke or self.base).width
            if candidate <= width:
                continue
            a, b = self.vertices[i : i + 2]
            if projection.connects(a, b):
                width = candidate
        return width


@dataclass(frozen=True)
class Site:
    """Coincident observations connected within a line, possibly across styles."""

    first: int
    vertex: Vertex
    visible: bool
    fallback: Stroke
    incoming: tuple[Vertex, Stroke] | None
    outgoing: tuple[Vertex, Stroke] | None

    def incident_stroke(self, projection: Projection, *, marker: bool) -> Stroke | None:
        for edge in (self.outgoing, self.incoming):
            if edge is not None:
                neighbour, stroke = edge
                if projection.connects(self.vertex, neighbour):
                    return stroke
        return self.fallback if marker else None


def sites(runs: tuple[Run, ...]) -> Iterable[Site]:
    previous = None
    for run in runs:
        vertices = run.vertices
        i = 0
        while i < len(vertices):
            first = i
            v = vertices[i]
            while i + 1 < len(vertices) and (vertices[i + 1].x, vertices[i + 1].y) == (
                v.x,
                v.y,
            ):
                i += 1
            current = Site(
                vertices[first].index,
                vertices[i],
                run.visible,
                run.stroke,
                (vertices[first - 1], run.stroke) if first else None,
                (vertices[i + 1], run.stroke) if i + 1 < len(vertices) else None,
            )
            # A style boundary repeats the shared vertex in two runs. Keep
            # both incident edges until clipping against the final plot.
            if previous is not None:
                if (
                    previous.vertex.index == current.first
                    and previous.visible == current.visible
                ):
                    current = replace(
                        current, first=previous.first, incoming=previous.incoming
                    )
                else:
                    yield previous
            previous = current
            i += 1
    if previous is not None:
        yield previous


def last_endpoint(
    projection: Projection, locations: tuple[Site, ...], *, marker: bool
) -> Site | None:
    return next(
        (
            site
            for site in reversed(locations)
            if site.visible
            and projection.contains(site.vertex)
            and site.incident_stroke(projection, marker=marker) is not None
        ),
        None,
    )
