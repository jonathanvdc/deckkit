"""Route long edges through the final, measured gaps between nodes."""

from __future__ import annotations

from collections.abc import Mapping
from itertools import groupby

from ..geometry import Point
from ..units import Length, exceeds, matches, pt
from ._layers import LayerGeometry
from ._ordering import LayerGraph, Vertex


def _tracks(
    graph: LayerGraph,
    geometry: LayerGeometry,
    points: Mapping[Vertex, Point],
    centers: Mapping[str, Point],
) -> dict[Vertex, Length]:
    """Keep each guide in its available space after moving the real nodes."""
    cross = geometry.axes.cross
    if all(matches(cross(centers[k]), cross(points[k])) for k in centers):
        return {k: cross(p) for k, p in points.items()}
    breadth, gap = geometry.breadth, geometry.gap
    coordinates: dict[Vertex, Length] = {k: cross(p) for k, p in centers.items()}
    for row in graph.layers:
        nodes = [i for i, key in enumerate(row) if isinstance(key, str)]
        first = str(row[nodes[0]])
        last = str(row[nodes[-1]])
        for idx, direction, neighbor in ((nodes[0], -1, first), (nodes[-1], 1, last)):
            limit = coordinates[neighbor] + breadth[neighbor] / 2 * direction
            for i in range(
                idx + direction, -1 if direction < 0 else len(row), direction
            ):
                target = (
                    cross(points[row[i]])
                    + coordinates[neighbor]
                    - cross(points[neighbor])
                )
                limit += gap * direction
                limit = min(limit, target) if direction < 0 else max(limit, target)
                coordinates[row[i]] = limit
        for i, j in zip(nodes, nodes[1:]):
            if i + 1 == j:
                continue
            a, b = row[i], row[j]
            # Fit offsets relative to the tightest legal packing. Scale
            # only slack, never the box widths or minimum clearances.
            required = geometry.separation(a, b, j - i)
            room = coordinates[b] - coordinates[a] - required
            old = cross(points[b]) - cross(points[a]) - required
            for k in range(i + 1, j):
                offset = breadth[a] / 2 + gap * (k - i)
                if exceeds(old, pt(0)):
                    slack = cross(points[row[k]]) - cross(points[a]) - offset
                    fraction = min(1.0, max(0.0, slack.points / old.points))
                else:
                    fraction = (k - i) / (j - i)
                coordinates[row[k]] = coordinates[a] + offset + room * fraction
    return coordinates


def _straighten(
    graph: LayerGraph,
    cross: dict[Vertex, Length],
    breadth: Mapping[Vertex, Length],
    gap: Length,
) -> None:
    """Use a single track if it clears the neighbors in every skipped layer."""
    slots = {
        key: (row, i)
        for row in graph.layers
        for i, key in enumerate(row)
        if isinstance(key, int)
    }
    origin = min(cross[key] - breadth[key] / 2 for key in cross)
    span = max(cross[key] + breadth[key] / 2 for key in cross)
    for indices in graph.guides.values():
        if len(indices) < 2:
            continue
        left, right = origin, span
        for key in indices:
            row, i = slots[key]
            if i:
                previous = row[i - 1]
                left = max(left, cross[previous] + breadth[previous] / 2 + gap)
            if i + 1 < len(row):
                following = row[i + 1]
                right = min(right, cross[following] - breadth[following] / 2 - gap)
        if not exceeds(left, right):
            target = sum((cross[k] for k in indices), pt(0)) / len(indices)
            for key in indices:
                cross[key] = min(right, max(left, target))


def waypoints(
    graph: LayerGraph,
    geometry: LayerGeometry,
    points: Mapping[Vertex, Point],
    centers: Mapping[str, Point],
) -> dict[str, tuple[Point, ...]]:
    if not graph.guides:
        return {}
    tracks = _tracks(graph, geometry, points, centers)
    _straighten(graph, tracks, geometry.breadth, geometry.gap)
    axes = geometry.axes
    # Traverse the full thickness of each skipped layer along its reserved
    # channel. Diagonal transitions happen in the gaps between layers.
    passes: dict[int, tuple[Point, Point]] = {}
    for row in graph.layers:
        half = max(axes.depth(geometry.boxes[k]) for k in row) / 2
        along = next(axes.along(centers[k]) for k in row if isinstance(k, str))
        for key in row:
            if isinstance(key, int):
                cross = tracks[key]
                entry = axes.point(cross, along - half)
                departure = axes.point(cross, along + half)
                passes[key] = (departure, entry) if axes.reverse else (entry, departure)

    def coordinate(index: int) -> Length:
        return tracks[index]

    waypoints = {}
    for name, indices in graph.guides.items():
        bends: list[Point] = []
        for _, run in groupby(indices, coordinate):
            aligned = list(run)
            bends.extend((passes[aligned[0]][0], passes[aligned[-1]][1]))
        waypoints[name] = tuple(bends)
    return waypoints
