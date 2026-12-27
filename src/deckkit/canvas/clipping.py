"""Backend-independent rectangular clipping for Canvas drawables."""

from __future__ import annotations

from dataclasses import replace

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
    PathLine,
    PathMove,
)
from ..geometry import Point
from ._contours import clip_segment, clipped_contours, clipped_ellipse, encloses


def clip_drawable(node: Drawable, clip: Bounds) -> Drawable:
    if not clip.width.points or not clip.height.points:
        return _empty(node)
    # Preserve native commands and shapes when clipping is a no-op. Compare
    # the same geometry as the attachment pass, including for zero-width lines.
    bounds_to_test = (
        node.content_bounds
        if isinstance(node, (DrawableRectangle, DrawableEllipse))
        else node.bounds
    )
    if encloses(clip, bounds_to_test):
        return node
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
        return _polygon_drawable(node, clipped_ellipse(node.content_bounds, clip))
    if isinstance(node, DrawablePath):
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
