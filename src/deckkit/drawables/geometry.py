"""Slide-space geometry of painted primitives, independent of group allocations."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from ..geometry import Bounds, Point, Transform
from ..identity import DrawableIdentity, ViewIdentity
from . import (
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


@dataclass(frozen=True)
class DrawingElement:
    """One element with inherited ownership and group transforms resolved."""

    drawable: Drawable
    owner: ViewIdentity | None
    transform: Transform
    visible: bool
    include_in_bounds: bool

    @property
    def identity(self) -> DrawableIdentity:
        return DrawableIdentity(self.owner, self.drawable.identity)

    @property
    def painted_bounds(self) -> Bounds | None:
        if not self.include_in_bounds or isinstance(self.drawable, DrawableGroup):
            return None
        return _bounds(self.drawable, self.transform)


def drawing_elements(root: Drawable) -> Iterator[DrawingElement]:
    """Include fallback runs for queries while counting rich text bounds once."""

    def visit(
        item: Drawable,
        owner: ViewIdentity | None,
        transform: Transform,
        visible: bool,
        fallback: bool = False,
    ) -> Iterator[DrawingElement]:
        owner = item.metadata.owner or owner
        visible = visible and bool(item.metadata.opacity)
        angle = item.metadata.group_rotation
        if item.metadata.grouped and angle:
            transform = Transform.rotation(angle, item.bounds.center).then(transform)
        yield DrawingElement(item, owner, transform, visible, visible and not fallback)
        for child in item.children:
            yield from visit(
                child,
                owner,
                transform,
                visible,
                fallback or isinstance(item, DrawableRichText),
            )

    yield from visit(root, None, Transform(), True)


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
