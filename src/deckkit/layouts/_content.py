from __future__ import annotations

from collections.abc import Mapping

from ..geometry import Bounds, PathGeometry
from ..layout import LayoutPlan, Placement, VerticalAlignment
from ..units import Length


def content(
    width: Length,
    height: Length,
    placements: tuple[Placement, ...] = (),
    *,
    anchors: Mapping[str, Bounds | PathGeometry] | None = None,
    vertical_guides: Mapping[VerticalAlignment, Length] | None = None,
    fitting_bounds: Bounds | None = None,
    payload: object = None,
) -> LayoutPlan:
    return LayoutPlan.box(
        width,
        height,
        placements,
        payload=payload,
        anchors=anchors,
        vertical_guides=vertical_guides,
        fitting_bounds=fitting_bounds,
    )
