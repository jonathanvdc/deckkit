"""Classify visual changes in the coordinates shared by two states."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import fields, replace
from itertools import groupby

from ..drawables import (
    Drawable,
    DrawableGroup,
    DrawableRichText,
    DrawableText,
)
from ..drawables.rich_text import uniform_drawable
from ..geometry import Bounds, Point
from ..measurement import (
    MeasuredRichText,
    MeasuredText,
    MeasuredTextLine,
    MeasuredTextRun,
)
from ..structure import SlideLink
from ..units import Length, matches
from . import EffectKind, VisualState


def same_position(a: Point | Bounds, b: Point | Bounds) -> bool:
    """Use one tolerance for slide-space and local animation endpoints."""
    return matches(a.x, b.x) and matches(a.y, b.y)


def _same_bounds(a: Bounds, b: Bounds) -> bool:
    return (
        same_position(a, b)
        and matches(a.width, b.width)
        and matches(a.height, b.height)
    )


def _same_visual_value(before: object, after: object) -> bool:
    """Compare visual lengths pairwise. Quantization has unstable half-way ties."""
    if before == after:
        return True
    if type(before) is not type(after):
        return False
    if isinstance(before, Bounds) and isinstance(after, Bounds):
        return _same_bounds(before, after)
    if isinstance(before, Length) and isinstance(after, Length):
        return matches(before, after)
    if isinstance(before, tuple) and isinstance(after, tuple):
        return len(before) == len(after) and all(
            _same_visual_value(a, b) for a, b in zip(before, after)
        )
    if isinstance(before, MeasuredTextLine) and isinstance(after, MeasuredTextLine):
        before = replace(before, runs=tuple(before.paint_runs()))
        after = replace(after, runs=tuple(after.paint_runs()))
    if isinstance(
        before, (MeasuredText, MeasuredRichText, MeasuredTextLine, MeasuredTextRun)
    ):
        return all(
            _same_visual_value(getattr(before, f.name), getattr(after, f.name))
            for f in fields(before)
            if f.compare
        )
    return False


def _visual_properties(drawable: Drawable) -> tuple[tuple[str, object], ...]:
    clip = drawable.metadata.shadow_clip
    if clip is not None:
        clip = replace(clip, x=clip.x - drawable.bounds.x, y=clip.y - drawable.bounds.y)
    return (
        ("opacity", drawable.metadata.opacity),
        ("shadow", drawable.metadata.shadow),
        ("shadow_clip", clip),
        *drawable.local_appearance().items(),
    )


def _matches_uniform(plain: DrawableText, rich: DrawableRichText) -> bool:
    # Adding a link to otherwise uniform text switches the export form.
    # Compare the same measured glyphs in both forms, including line breaks.
    equivalent = uniform_drawable(
        rich.identity,
        rich.bounds,
        rich.metadata,
        rich.content_bounds,
        plain.text,
        rich.metrics,
        gradient=rich.gradient,
        rotation=rich.rotation,
        placement=rich.text_placement,
    )
    return equivalent is not None and _same_appearance(plain, equivalent)


def _same_appearance(before: Drawable, after: Drawable) -> bool:
    if isinstance(before, DrawableText) and isinstance(after, DrawableRichText):
        return _matches_uniform(before, after)
    if isinstance(after, DrawableText) and isinstance(before, DrawableRichText):
        return _matches_uniform(after, before)
    return type(before) is type(after) and _same_visual_value(
        _visual_properties(before), _visual_properties(after)
    )


def _links(drawable: Drawable) -> Iterator[tuple[int, int, int, SlideLink]]:
    if not isinstance(drawable, DrawableRichText):
        return
    for index, line in enumerate(drawable.metrics.lines):
        start = 0
        for link, runs in groupby(line.reflow_runs(), lambda run: run.link):
            end = start + sum(len(run.text) for run in runs)
            if link is not None:
                yield index, start, end, link
            start = end


def same_actions(before: Drawable, after: Drawable) -> bool:
    """Moving content retains its action until the target changes at the endpoint."""
    if before.metadata.link != after.metadata.link:
        return False
    return tuple(_links(before)) == tuple(_links(after))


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
        return (
            EffectKind.MOVE if not _same_bounds(before.bounds, after.bounds) else None
        )
    if not _same_appearance(before.drawable, after.drawable):
        return EffectKind.CHANGE
    if not _same_bounds(before.bounds, after.bounds):
        return EffectKind.MOVE
    if not same_actions(before.drawable, after.drawable):
        return EffectKind.ACTION
    return None
