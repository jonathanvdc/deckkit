"""Backend-independent rectangular clipping for Canvas drawables."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import replace
from math import cos, pi, sin

from ..drawables import (
    Bounds,
    Drawable,
    DrawableEllipse,
    DrawableGroup,
    DrawableLine,
    DrawablePath,
    DrawablePathCommand,
    DrawableRectangle,
    DrawableRichText,
    DrawableText,
    PathClose,
    PathCubic,
    PathLine,
    PathMove,
    PathQuadratic,
)
from ..geometry import Point
from ..units import Length


def clip_drawable(node: Drawable, clip: Bounds) -> Drawable:
    if not clip.width.points or not clip.height.points:
        return _empty(node)
    if isinstance(node, DrawableRectangle):
        bounds = node.content_bounds.intersection(clip)
        if bounds is None:
            return _empty(node)
        return replace(
            node,
            bounds=bounds,
            content_bounds=bounds,
            corner_radius=min(node.corner_radius, bounds.width / 2, bounds.height / 2),
        )
    if isinstance(node, DrawableLine):
        segment = clip_segment(node.start, node.end, clip)
        if segment is None:
            return _empty(node)
        start, end = segment
        return replace(node, bounds=Bounds.enclosing(segment), start=start, end=end)
    if isinstance(node, DrawableEllipse):
        if clip.contains(node.content_bounds):
            return node
        return _polygon_drawable(node, clipped_ellipse(node.content_bounds, clip))
    if isinstance(node, DrawablePath):
        # The path bounds enclose even its control points. Keep Bézier
        # commands and explicit closes intact when there is nothing to clip.
        if clip.contains(node.bounds):
            return node
        commands: list[DrawablePathCommand] = []
        for run in clipped_contours(node.commands, clip, filled=node.fill is not None):
            commands.append(PathMove(run[0]))
            commands.extend(PathLine(point) for point in run[1:])
            if node.fill is not None:
                commands.append(PathClose())
        if not commands:
            return _empty(node)
        bounds = Bounds.enclosing(
            tuple(p for command in commands for p in command.points)
        )
        return replace(node, bounds=bounds, commands=tuple(commands))
    if isinstance(node, (DrawableText, DrawableRichText)):
        return node if node.bounds.intersection(clip) is not None else _empty(node)
    return node


def _empty(node: Drawable) -> DrawableGroup:
    return DrawableGroup(node.identity, node.bounds, node.metadata, ())


def clip_segment(start: Point, end: Point, clip: Bounds) -> tuple[Point, Point] | None:
    interval = clip.clip_interval(start, end, include_touch=True)
    if interval is None:
        return None
    lo, hi = interval
    return start.interpolate(end, lo), start.interpolate(end, hi)


def clipped_runs(
    points: tuple[Point, ...], clip: Bounds
) -> Iterable[tuple[Point, ...]]:
    """Yield connected visible runs without bridging a trip outside the frame."""
    run: list[Point] = []
    for start, end in zip(points, points[1:]):
        segment = clip_segment(start, end, clip)
        if run and (segment is None or run[-1] != segment[0]):
            yield tuple(run)
            run = []
        if segment is not None:
            if not run:
                run.append(segment[0])
            run.append(segment[1])
    if run:
        yield tuple(run)


def flatten_path(
    commands: Iterable[DrawablePathCommand],
) -> Iterable[tuple[Point, ...]]:
    """Iterate the separate contours of a path as polylines."""
    result: list[Point] = []
    current = None
    start = None
    for command in commands:
        if isinstance(command, PathMove):
            if result:
                yield tuple(result)
            current = start = command.point
            result = [current]
        elif isinstance(command, PathLine) and current is not None:
            current = command.point
            result.append(current)
        elif isinstance(command, PathQuadratic) and current is not None:
            origin = current
            for index in range(1, 17):
                amount = index / 16
                inverse = 1 - amount
                result.append(
                    Point(
                        origin.x * (inverse * inverse)
                        + command.control.x * (2 * inverse * amount)
                        + command.end.x * (amount * amount),
                        origin.y * (inverse * inverse)
                        + command.control.y * (2 * inverse * amount)
                        + command.end.y * (amount * amount),
                    )
                )
            current = command.end
        elif isinstance(command, PathCubic) and current is not None:
            origin = current
            for index in range(1, 17):
                amount = index / 16
                inverse = 1 - amount
                result.append(
                    Point(
                        origin.x * (inverse**3)
                        + command.control1.x * (3 * inverse * inverse * amount)
                        + command.control2.x * (3 * inverse * amount * amount)
                        + command.end.x * (amount**3),
                        origin.y * (inverse**3)
                        + command.control1.y * (3 * inverse * inverse * amount)
                        + command.control2.y * (3 * inverse * amount * amount)
                        + command.end.y * (amount**3),
                    )
                )
            current = command.end
        elif isinstance(command, PathClose) and start is not None:
            result.append(start)
            current = start
    if result:
        yield tuple(result)


def clipped_ellipse(bounds: Bounds, clip: Bounds) -> tuple[Point, ...]:
    """Use one polygon for partially clipped ellipses in all consumers."""
    if bounds.intersection(clip) is None:
        return ()
    center = Point(
        bounds.x + bounds.width / 2,
        bounds.y + bounds.height / 2,
    )
    points = tuple(
        Point(
            center.x + bounds.width / 2 * cos(i * 2 * pi / 48),
            center.y + bounds.height / 2 * sin(i * 2 * pi / 48),
        )
        for i in range(48)
    )
    return _clip_polygon(points, clip)


def clipped_contours(
    commands: Iterable[DrawablePathCommand], clip: Bounds, *, filled: bool
) -> Iterable[tuple[Point, ...]]:
    """Return clipped contours, closing open subpaths implicitly for fills."""
    for points in flatten_path(commands):
        if filled:
            polygon = _clip_polygon(points, clip)
            if len(polygon) >= 3:
                yield polygon
        else:
            yield from clipped_runs(points, clip)


def _clip_polygon(points: tuple[Point, ...], clip: Bounds) -> tuple[Point, ...]:
    result = list(points)
    edges: tuple[
        tuple[Callable[[Point], bool], Callable[[Point, Point], Point]], ...
    ] = (
        (lambda p: p.x >= clip.x, lambda a, b: _vertical(a, b, clip.x)),
        (
            lambda p: p.x <= clip.x + clip.width,
            lambda a, b: _vertical(a, b, clip.x + clip.width),
        ),
        (lambda p: p.y >= clip.y, lambda a, b: _horizontal(a, b, clip.y)),
        (
            lambda p: p.y <= clip.y + clip.height,
            lambda a, b: _horizontal(a, b, clip.y + clip.height),
        ),
    )
    for inside, intersection in edges:
        source, result = result, []
        if not source:
            break
        previous = source[-1]
        for current in source:
            if inside(current):
                if not inside(previous):
                    result.append(intersection(previous, current))
                result.append(current)
            elif inside(previous):
                result.append(intersection(previous, current))
            previous = current
    # Tangency can leave three or more repeated or collinear vertices.
    # Test for a triangle rather than signed area, which can cancel for
    # self-intersecting paths.
    if len(result) >= 3:
        a = result[0]
        b = next((p for p in result if p != a), a)
        dx, dy = (b.x - a.x).points, (b.y - a.y).points
        if any(dx * (p.y - a.y).points != dy * (p.x - a.x).points for p in result):
            return tuple(result)
    return ()


def _vertical(start: Point, end: Point, x: Length) -> Point:
    amount = (x - start.x) / (end.x - start.x)
    return Point(x, start.y + (end.y - start.y) * amount)


def _horizontal(start: Point, end: Point, y: Length) -> Point:
    amount = (y - start.y) / (end.y - start.y)
    return Point(start.x + (end.x - start.x) * amount, y)


def _polygon_drawable(
    node: DrawableEllipse | DrawablePath, points: tuple[Point, ...]
) -> Drawable:
    if len(points) < 3:
        return _empty(node)
    commands: tuple[DrawablePathCommand, ...] = (
        PathMove(points[0]),
        *(PathLine(point) for point in points[1:]),
        PathClose(),
    )
    return DrawablePath(
        node.identity,
        Bounds.enclosing(points),
        node.metadata,
        commands,
        node.fill,
        node.stroke,
        node.stroke_width,
        node.dash,
        node.fill_opacity,
        node.stroke_opacity,
        node.line_cap,
        node.line_join,
    )
