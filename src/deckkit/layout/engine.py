"""Coordinate layout and materialize the selected scene."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from ..drawables import Bounds, Drawable, DrawableGroup, DrawableMetadata
from ..effects import ResolvedShadow
from ..geometry import Transform
from ..units import Length, pt
from ._pass import LayoutPass
from .measurement import LayoutContext, LayoutOccurrence
from .placement import Placement
from .proposals import ProposedSize

if TYPE_CHECKING:
    from ..expanded_views import ExpandedView
    from ..inspection import LayoutSnapshot


def _draw(
    item: Placement,
    views: dict[LayoutOccurrence, ExpandedView],
    parent_x: Length = pt(0),
    parent_y: Length = pt(0),
    opacity: float = 1.0,
    shadow: ResolvedShadow | None = None,
) -> Drawable:
    child = item.child
    node = views[child.occurrence]
    x, y = parent_x + item.x, parent_y + item.y
    bounds = Bounds(x, y, item.result.width, item.result.height)
    if item.rotation:
        transform = Transform.rotation(item.rotation, bounds.center)
        return DrawableGroup(
            f"{child.identity}/rotation",
            transform.bounds(bounds),
            DrawableMetadata(
                grouped=True, group_rotation=item.rotation, owner=child.view_identity
            ),
            (
                _draw(
                    replace(item, rotation=0),
                    views,
                    parent_x,
                    parent_y,
                    opacity,
                    shadow,
                ),
            ),
        )
    opacity *= node.metadata.opacity
    metadata = DrawableMetadata(
        node.animation,
        node.transition,
        node.animation_boundary,
        opacity,
        owner=child.view_identity,
    )
    if item.is_hidden:
        return DrawableGroup(child.identity, bounds, metadata, ())
    shadow = shadow or node.metadata.shadow
    child_shadow = None
    if shadow is not None and len(item.children) == 1:
        placement = item.children[0]
        primary = views[placement.child.occurrence]
        if placement.forwards_shadow and primary.metadata.shadow is None:
            child_shadow, shadow = shadow, None
    children = tuple(
        _draw(placement, views, x, y, opacity, child_shadow)
        for placement in item.children
    )
    drawable = node.make_drawable(
        item,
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
            group_name=node.metadata.key if node.metadata.grouped else None,
        ),
    )


@dataclass(frozen=True)
class LayoutOutput:
    """The selected logical tree, drawing and optional inspection snapshot."""

    expanded_tree: ExpandedView
    drawable: Drawable
    layout: LayoutSnapshot | None = None


class LayoutEngine:
    """Coordinate measurement, validate plans, then materialize the layout once."""

    def __init__(self, context: LayoutContext) -> None:
        self.context = context

    def measure(
        self,
        node: ExpandedView,
        proposal: ProposedSize,
        *,
        x: Length = pt(0),
        y: Length = pt(0),
        opacity: float = 1.0,
    ) -> Drawable:
        layout_pass = LayoutPass(self.context)
        measured = layout_pass.run(node, proposal)
        return _draw(measured.place(x, y), layout_pass.views, opacity=opacity)

    def layout_view(
        self, node: ExpandedView, width: Length = pt(960), height: Length = pt(540)
    ) -> Drawable:
        return self.layout_result(node, width, height).drawable

    def layout_result(
        self,
        node: ExpandedView,
        width: Length,
        height: Length,
        *,
        inspect: bool = False,
        trace: bool = False,
    ) -> LayoutOutput:
        layout_pass = LayoutPass(self.context, trace=trace)
        measurement = layout_pass.run(node, ProposedSize(width, height))
        recorder = layout_pass.recorder
        result = measurement.result
        selected = node.applying_selections(result)
        canvas = DrawableGroup(
            "canvas",
            Bounds(pt(0), pt(0), width, height),
            DrawableMetadata(),
            (_draw(measurement.place(), layout_pass.views),),
        )
        snapshot = None
        if inspect or trace:
            from ..inspection.snapshot import capture
            from ..inspection.trace import MeasurementTrace

            snapshot = capture(
                measurement,
                canvas,
                MeasurementTrace(recorder.finish()) if recorder else None,
            )
        return LayoutOutput(selected, canvas, snapshot)
