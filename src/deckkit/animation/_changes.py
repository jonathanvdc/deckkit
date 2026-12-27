"""Classify visual changes in the coordinates shared by two states."""

from __future__ import annotations

from dataclasses import fields, replace
from typing import Any

from ..drawables import Drawable, DrawableGroup, DrawableLine, DrawablePath
from ..geometry import Point
from . import EffectKind, VisualState


def _visual_properties(drawable: Drawable) -> tuple[tuple[str, Any], ...]:
    # Rich-text metrics describe its runs and highlights in local coordinates.
    # Fallback drawables have absolute positions that change when the block moves.
    ignored = {
        "identity",
        "bounds",
        "content_bounds",
        "metadata",
        "targets",
        "children",
        "_children",
    }
    properties = {
        item.name: getattr(drawable, item.name)
        for item in fields(drawable)
        if item.name not in ignored
    }

    def local(point: Point) -> tuple[float, float]:
        return (
            round((point.x - drawable.bounds.x).points, 9),
            round((point.y - drawable.bounds.y).points, 9),
        )

    # These drawables store scene-space points. Compare their geometry relative
    # to their layout bounds so ordinary translations can use motion effects.
    if isinstance(drawable, DrawableLine):
        properties["start"] = local(drawable.start)
        properties["end"] = local(drawable.end)
    elif isinstance(drawable, DrawablePath):
        properties["commands"] = tuple(
            (type(command), tuple(local(point) for point in command.points))
            for command in drawable.commands
        )
    clip = drawable.metadata.shadow_clip
    if clip is not None:
        clip = replace(clip, x=clip.x - drawable.bounds.x, y=clip.y - drawable.bounds.y)
    return (
        ("opacity", drawable.metadata.opacity),
        ("shadow", drawable.metadata.shadow),
        ("shadow_clip", clip),
        *properties.items(),
    )


def effect_kind(
    before: VisualState | None, after: VisualState | None
) -> EffectKind | None:
    """Classify both authored endpoints and local slot intermediates."""
    if before is None:
        return EffectKind.INSERT if after is not None else None
    if after is None:
        return EffectKind.REMOVE
    if isinstance(before.drawable, DrawableGroup) and isinstance(
        after.drawable, DrawableGroup
    ):
        # Motion spaces only track their origins. Child effects carry content
        # and navigation when delayed group moves supersede one another.
        return EffectKind.MOVE if before.bounds != after.bounds else None
    if type(before.drawable) is not type(after.drawable) or _visual_properties(
        before.drawable
    ) != _visual_properties(after.drawable):
        return EffectKind.CHANGE
    if before.bounds != after.bounds:
        return EffectKind.MOVE
    if before.drawable.metadata.link != after.drawable.metadata.link:
        return EffectKind.ACTION
    return None
