"""Slide-space geometry of painted primitives, independent of group allocations."""

from __future__ import annotations

from collections.abc import Iterator

from ..drawables import (
    Drawable,
    DrawableConnector,
    DrawableEllipse,
    DrawableGroup,
    DrawableImage,
    DrawableLine,
    DrawablePath,
    DrawableRectangle,
    DrawableRichText,
    DrawableText,
)
from ..geometry import Bounds, Point, Transform
from .snapshot import LayoutNode


def artwork(
    root: Drawable, owner: LayoutNode
) -> Iterator[tuple[LayoutNode, Drawable, Bounds]]:
    # Generated parts of charts, code listings and other composite drawings
    # belong to the nearest enclosing placement with a matching identity.
    nodes = {str(n.identity): n for n in owner.walk()}

    def visit(
        item: Drawable, parent: LayoutNode, transform: Transform
    ) -> Iterator[tuple[LayoutNode, Drawable, Bounds]]:
        if not item.metadata.opacity:
            return
        node = nodes.get(item.identity, parent)
        angle = item.metadata.group_rotation
        if item.metadata.grouped and angle:
            transform = Transform.rotation(angle, item.bounds.center).then(transform)
        if isinstance(item, DrawableGroup):
            for child in item.children:
                yield from visit(child, node, transform)
        else:
            bounds = _bounds(item, transform)
            if bounds is not None:
                yield node, item, bounds

    yield from visit(root, owner, Transform())


def _bounds(item: Drawable, transform: Transform) -> Bounds | None:
    if isinstance(item, (DrawableRectangle, DrawableEllipse, DrawablePath)):
        filled = item.fill_opacity and (
            isinstance(item, DrawableRectangle) or item.fill
        )
        if not filled and not (
            item.stroke and item.stroke_opacity and item.stroke_width.points
        ):
            return None
    if isinstance(item, (DrawableLine, DrawableConnector)):
        if not item.opacity or not item.width.points:
            return None
        points: tuple[Point, ...]
        if isinstance(item, DrawableLine):
            points = (item.start, item.end)
        else:
            points = tuple(p for fragment in item.fragments() for p in fragment.points)
        return (
            Bounds.enclosing(tuple(transform.point(p) for p in points))
            if points
            else None
        )
    if isinstance(item, (DrawableText, DrawableRichText)):
        # Rich text's fallback runs represent the same content.
        if isinstance(item, DrawableText) and not item.text.strip():
            return None
        if item.rotation:
            transform = Transform.rotation(
                item.rotation, item.content_bounds.center
            ).then(transform)
        return transform.bounds(item.content_bounds)
    if isinstance(item, (DrawableRectangle, DrawableEllipse, DrawableImage)):
        return transform.bounds(item.content_bounds)
    if isinstance(item, DrawablePath):
        return Bounds.enclosing(
            tuple(transform.point(p) for cmd in item.commands for p in cmd.points)
        )
    return transform.bounds(item.bounds)
