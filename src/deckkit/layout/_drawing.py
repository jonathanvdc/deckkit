"""Paint resolved placements in local drawing coordinates."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from ..drawables import Bounds, Drawable, DrawableGroup, DrawableMetadata
from ..effects import ResolvedShadow
from ..geometry import Transform
from ..units import Length, pt
from .measurement import LayoutOccurrence
from .placement import ResolvedPlacement

if TYPE_CHECKING:
    from ..expanded_views import ExpandedView
    from ..structure import SlideLink


def draw(
    resolved: ResolvedPlacement,
    views: dict[LayoutOccurrence, ExpandedView],
    parent_x: Length = pt(0),
    parent_y: Length = pt(0),
    opacity: float = 1.0,
    shadow: ResolvedShadow | None = None,
    link: SlideLink | None = None,
) -> Drawable:
    item = resolved.placement
    child = item.child
    x, y = parent_x + item.x, parent_y + item.y
    bounds = Bounds(x, y, item.result.width, item.result.height)
    drawable = _draw_body(resolved, views, bounds, opacity, shadow, link)
    if item.rotation:
        transform = Transform.rotation(item.rotation, bounds.center)
        return DrawableGroup(
            f"{child.identity}/rotation",
            transform.bounds(bounds),
            DrawableMetadata(
                grouped=True, group_rotation=item.rotation, owner=child.view_identity
            ),
            (drawable,),
        )
    return drawable


def _draw_body(
    resolved: ResolvedPlacement,
    views: dict[LayoutOccurrence, ExpandedView],
    bounds: Bounds,
    opacity: float,
    shadow: ResolvedShadow | None,
    link: SlideLink | None,
) -> Drawable:
    item = resolved.placement
    node = views[resolved.occurrence]
    child = item.child
    opacity *= node.metadata.opacity
    link = (node.metadata.link or link) if opacity else None
    metadata = DrawableMetadata(
        node.animation,
        node.transition,
        node.animation_boundary,
        opacity,
        name=node.metadata.name,
        link=link,
        owner=child.view_identity,
    )
    if resolved.hidden:
        return DrawableGroup(child.identity, bounds, metadata, ())
    shadow = shadow or node.metadata.shadow
    child_shadow = None
    if shadow is not None and len(item.children) == 1:
        placement = item.children[0]
        primary = views[placement.child.occurrence]
        if placement.forwards_shadow and primary.metadata.shadow is None:
            child_shadow, shadow = shadow, None
    children = tuple(
        draw(placement, views, bounds.x, bounds.y, opacity, child_shadow, link)
        for placement in resolved.children
    )
    drawable = node.make_drawable(
        replace(item, rotation=0) if item.rotation else item,
        bounds,
        metadata,
        children,
    )
    if shadow is None and not node.metadata.grouped:
        return drawable
    return replace(
        drawable,
        metadata=replace(
            drawable.metadata,
            shadow=shadow,
            grouped=node.metadata.grouped,
            name=node.metadata.name
            or (node.metadata.key if node.metadata.grouped else None),
        ),
    )
