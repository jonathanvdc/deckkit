"""Coordinate layout and materialize the selected scene."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..drawables import Bounds, Drawable, DrawableGroup, DrawableMetadata
from ..units import Length, pt
from . import _drawing
from ._pass import LayoutPass
from .measurement import LayoutContext
from .proposals import ProposedSize

if TYPE_CHECKING:
    from ..expanded_views import ExpandedView
    from ..inspection import LayoutSnapshot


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
        return _drawing.draw(
            measured.place(x, y).resolve(), layout_pass.views, opacity=opacity
        )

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
        root = measurement.place().resolve()
        canvas = DrawableGroup(
            "canvas",
            Bounds(pt(0), pt(0), width, height),
            DrawableMetadata(),
            (_drawing.draw(root, layout_pass.views),),
        )
        snapshot = None
        if inspect or trace:
            from ..inspection.snapshot import capture
            from ..inspection.trace import MeasurementTrace

            snapshot = capture(
                root,
                canvas,
                MeasurementTrace(recorder.finish()) if recorder else None,
            )
        return LayoutOutput(selected, canvas, snapshot)
