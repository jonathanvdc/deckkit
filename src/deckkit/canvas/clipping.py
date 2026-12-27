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
from ..units import pt
from ._contours import (
    ClippedContours,
    Contour,
    area_overlap,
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
    if isinstance(node, DrawableGroup):
        clipped = (clip_drawable(child, clip) for child in node.children)
        parts = tuple(
            p for p in clipped if not isinstance(p, DrawableGroup) or p.children
        )
        if not parts:
            return _empty(node)
        return replace(
            node, children=parts, bounds=Bounds.union(p.bounds for p in parts)
        )
    if isinstance(node, DrawableRectangle):
        if node.stroke is not None or node.corner_radius.points:
            geometry = clip_contours(
                (rectangle_contour(node.content_bounds, node.corner_radius),),
                clip,
                filled=True,
                stroked=node.stroke is not None,
            )
            return _paint_contours(node, geometry)
        bounds = area_overlap(clip, node.content_bounds)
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
        return node if area_overlap(clip, node.bounds) is not None else _empty(node)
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

    def path(runs: tuple[Contour, ...], *, fill: bool) -> DrawablePath:
        commands: list[DrawablePathCommand] = []
        for run in runs:
            commands.append(PathMove(run.points[0]))
            commands.extend(PathLine(p) for p in run.points[1:])
            if run.closed:
                commands.append(PathClose())
        part = "fill" if fill else "stroke"
        return DrawablePath(
            f"{node.identity}/{part}" if split else node.identity,
            Bounds.enclosing(tuple(p for run in runs for p in run.points)),
            node.metadata.for_part() if split else node.metadata,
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
