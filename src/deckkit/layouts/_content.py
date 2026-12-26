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
    fit_size: tuple[Length, Length] | None = None,
    payload: object = None,
) -> LayoutPlan:
    return LayoutPlan(
        width,
        height,
        placements,
        payload,
        anchors or {},
        vertical_guides or {},
        fit_size=fit_size,
    )
