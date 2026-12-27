"""Backend-independent rectangular clipping for Canvas drawables."""

from __future__ import annotations

from dataclasses import replace

from ..drawables import (
    Bounds,
    Drawable,
    DrawableEllipse,
    DrawableGroup,
    DrawableLine,
    DrawableMetadata,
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
from ..units import pt
from ._contours import (
    ClippedContours,
    clip_contours,
    clip_segment,
    ellipse_contour,
    encloses,
    flatten_path,
    rectangle_contour,
)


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
        if node.stroke is not None or node.corner_radius.points:
            geometry = clip_contours(
                (rectangle_contour(node.content_bounds, node.corner_radius),),
                clip,
                filled=True,
                stroked=node.stroke is not None,
            )
            return _paint_contours(node, geometry)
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
    if isinstance(node, (DrawableEllipse, DrawablePath)):
        contours = (
            (ellipse_contour(node.content_bounds),)
            if isinstance(node, DrawableEllipse)
            else flatten_path(node.commands)
        )
        geometry = clip_contours(
            contours,
            clip,
            filled=node.fill is not None,
            stroked=node.stroke is not None,
        )
        return _paint_contours(node, geometry)
    if isinstance(node, (DrawableText, DrawableRichText)):
        return node if node.bounds.intersection(clip) is not None else _empty(node)
    return node


def _empty(node: Drawable) -> DrawableGroup:
    return DrawableGroup(node.identity, node.bounds, node.metadata, ())


def _paint_contours(
    node: DrawableEllipse | DrawablePath | DrawableRectangle, contours: ClippedContours
) -> Drawable:
    bounds = contours.bounds
    if bounds is None:
        return _empty(node)
    color = node.color if isinstance(node, DrawableRectangle) else node.fill
    split = bool(contours.fills and contours.strokes)

    def path(runs: tuple[tuple[Point, ...], ...], *, fill: bool) -> DrawablePath:
        commands: list[DrawablePathCommand] = []
        for run in runs:
            commands.append(PathMove(run[0]))
            commands.extend(PathLine(p) for p in run[1:])
            if fill:
                commands.append(PathClose())
        part = "fill" if fill else "stroke"
        return DrawablePath(
            f"{node.identity}/{part}" if split else node.identity,
            Bounds.enclosing(tuple(p for run in runs for p in run)),
            DrawableMetadata(owner=node.metadata.owner) if split else node.metadata,
            tuple(commands),
            color if fill else None,
            None if fill else node.stroke,
            pt(0) if fill else node.stroke_width,
            () if fill else node.dash,
            node.fill_opacity,
            node.stroke_opacity,
            node.line_cap,
            node.line_join,
        )

    if not contours.fills:
        return path(contours.strokes, fill=False)
    area = path(contours.fills, fill=True)
    if not contours.strokes:
        return area
    return DrawableGroup(
        node.identity, bounds, node.metadata, (area, path(contours.strokes, fill=False))
    )
