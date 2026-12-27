"""Exterior return tracks for self-loops and enclosure feedback."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from .._routing import Endpoint, RoutingContext
from ..geometry import Bounds, PathGeometry, Point
from ..units import Length, pt
from ._detours import blocked, detour, exit_point


def _exits(endpoint: Endpoint, track: Bounds) -> list[Point]:
    """Project a fixed side or each automatic candidate onto the outer track."""
    p = endpoint.point
    left, top = track.x, track.y
    right, bottom = left + track.width, top + track.height
    choices = [Point(right, p.y), Point(p.x, top), Point(left, p.y), Point(p.x, bottom)]
    pos = endpoint.position
    if pos is None:
        return choices
    fixed = [
        q
        for q, match in zip(choices, (pos.x == 1, pos.y == 0, pos.x == 0, pos.y == 1))
        if match
    ]
    return fixed or choices


def _approach(
    endpoint: Endpoint,
    track_point: Point,
    obstacles: list[Bounds],
    margin: Length,
    gap: Length,
) -> list[Point] | None:
    """Bends between a port and its track, in outward order."""
    if endpoint.position is None:
        return detour(
            endpoint.point, track_point, obstacles, start_region=endpoint.region
        )
    if not blocked((endpoint.point, track_point), obstacles):
        return []
    stub = exit_point(endpoint, margin + gap + pt(1), obstacles)
    if stub == endpoint.point or blocked((endpoint.point, stub), obstacles):
        return None
    extra = detour(stub, track_point, [*obstacles, endpoint.bounds.expanded(margin)])
    return None if extra is None else [stub, *extra]


def _perimeter(a: Point, b: Point, track: Bounds) -> tuple[list[Point], list[Point]]:
    """Walk either way between two ports on a rectangular track."""
    x, y = track.x, track.y
    r, d = x + track.width, y + track.height
    corners = [Point(x, y), Point(r, y), Point(r, d), Point(x, d)]

    def distance(p: Point) -> Length:
        if p.y == y:
            return p.x - x
        if p.x == r:
            return track.width + p.y - y
        if p.y == d:
            return track.width + track.height + r - p.x
        return track.width * 2 + track.height + d - p.y

    def walk(start: Point, end: Point) -> list[Point]:
        low, high = distance(start), distance(end)
        if low < high:
            middle = [p for p in corners if low < distance(p) < high]
        else:
            middle = [p for p in corners if distance(p) > low] + [
                p for p in corners if distance(p) < high
            ]
        return [start, *middle, end]

    return walk(a, b), walk(b, a)[::-1]


@dataclass(frozen=True)
class Tracks:
    """One spacing choice for all return paths sharing the same ports."""

    box: Bounds
    margin: Length
    start: Length
    pitch: Length

    def at(self, index: int) -> Bounds:
        return self.box.expanded(self.start + self.pitch * index)


def tracks(
    box: Bounds, obstacles: Sequence[Bounds], gap: Length, clearance: Length, count: int
) -> Iterator[Tracks]:
    """Try each track family as a unit to keep lane ordering stable."""
    pitch = pt(12)
    radius = gap + pitch * count
    margins = tuple(dict.fromkeys((clearance, pt(0))))
    for margin in margins:
        yield Tracks(box, margin, gap + pitch + margin, pitch)
    # A loop may be boxed in on several sides. Try a smaller track
    # inside each closing gap, reserving separate lanes for parallel loops.
    limits = {
        max(
            b.x - box.x - box.width,
            b.y - box.y - box.height,
            box.x - b.x - b.width,
            box.y - b.y - b.height,
        )
        for b in obstacles
    }
    for limit in sorted(limits, reverse=True):
        if pt(0) < limit <= radius:
            spacing = limit / (count + 1)
            yield Tracks(box, pt(0), spacing, spacing)
    for margin in margins:
        distances = {
            max(
                box.x - b.x,
                box.y - b.y,
                b.x + b.width - box.x - box.width,
                b.y + b.height - box.y - box.height,
            )
            + pt(1)
            for b in obstacles
        }
        for d in sorted(distances):
            if d > radius:
                yield Tracks(box, margin, d + margin, pitch)


def _split_turn(p: Point, track: Bounds) -> tuple[Point, Point]:
    """Fan out coincident fixed exits on the local side of the track."""
    if p.x in (track.x, track.x + track.width):
        spread = min(pt(8), (p.y - track.y) / 2, (track.y + track.height - p.y) / 2)
        return Point(p.x, p.y - spread), Point(p.x, p.y + spread)
    spread = min(pt(8), (p.x - track.x) / 2, (track.x + track.width - p.x) / 2)
    return Point(p.x - spread, p.y), Point(p.x + spread, p.y)


def feedback_paths(
    context: RoutingContext,
    track: Bounds,
    obstacles: list[Bounds],
    margin: Length,
    *,
    reverse: bool,
) -> Iterator[PathGeometry]:
    """Try both directions on each track, including fixed-port approaches."""
    inner, outer = (
        (context.end, context.start) if reverse else (context.start, context.end)
    )

    def approaches(port: Endpoint) -> Iterator[tuple[Point, list[Point]]]:
        for p in _exits(port, track):
            bends = _approach(port, p, obstacles, margin, context.gap)
            if bends is not None:
                yield p, bends

    destinations = list(approaches(outer))
    for start, prefix in approaches(inner):
        for end, suffix in destinations:
            if start == end:
                if inner.position is None or outer.position is None:
                    continue
                if not prefix and not suffix:
                    first, second = _split_turn(start, track)
                    yield context.via(first, second)
                    yield context.via(second, first)
            for bends in _perimeter(start, end, track):
                route = [*prefix, *bends, *reversed(suffix)]
                yield context.via(*(reversed(route) if reverse else route))
