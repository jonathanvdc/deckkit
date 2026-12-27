"""Independent allocation and fitting geometry."""

from __future__ import annotations

from collections.abc import Callable, Hashable, Sequence
from dataclasses import dataclass
from typing import (
    TYPE_CHECKING,
)

from ..drawables import (
    Bounds,
)
from ..geometry import Point, RelativePoint
from ..units import Length, pt
from .axes import Axes, AxisSet
from .dimensions import LayoutDimension, LayoutRect, LayoutSize
from .proposals import ProposedSize
from .provenance import SizeDerivation

if TYPE_CHECKING:
    from . import Placement


@dataclass(frozen=True)
class LayoutGeometry:
    """Allocation and fitting rectangle in the same local coordinate system."""

    allocation: LayoutRect
    fitting: LayoutRect

    @property
    def bounds(self) -> Bounds:
        return self.allocation.bounds

    @property
    def fitting_bounds(self) -> Bounds:
        return self.fitting.bounds

    @property
    def size(self) -> LayoutSize:
        return self.fitting.size

    @property
    def sizing(self) -> SizeDerivation | None:
        return self.size.sizing

    def map_rectangles(
        self, transform: Callable[[LayoutRect], LayoutRect]
    ) -> LayoutGeometry:
        allocation = transform(self.allocation)
        return LayoutGeometry(
            allocation,
            allocation if self.fitting is self.allocation else transform(self.fitting),
        )

    @classmethod
    def box(
        cls,
        width: Length | LayoutDimension,
        height: Length | LayoutDimension,
        *,
        fitting_bounds: Bounds | LayoutRect | None = None,
    ) -> LayoutGeometry:
        w = (
            width
            if isinstance(width, LayoutDimension)
            else LayoutDimension("width", width)
        )
        h = (
            height
            if isinstance(height, LayoutDimension)
            else LayoutDimension("height", height)
        )
        allocated = LayoutRect.box(LayoutSize(w, h))
        if isinstance(fitting_bounds, Bounds):
            fitting_bounds = LayoutRect.from_bounds(fitting_bounds)
        return cls(allocated, fitting_bounds or allocated)

    @classmethod
    def container(
        cls, allocation: LayoutSize, placements: Sequence[Placement]
    ) -> LayoutGeometry:
        """Keep allocation and the union of participating content distinct."""
        rectangles = [p.projected for p in placements if p.contributes_to_fit]
        allocated = LayoutRect.box(allocation)

        # A stack spanning its allocation can retain its more informative
        # spacing and guide arithmetic. Check the actual projected edges.
        def matches(a: Length, b: Length) -> bool:
            # Accumulating stack gaps and adding the final edge can differ by a few ulps.
            return abs(a.points - b.points) <= 1e-9

        if (
            rectangles
            and all(
                p.contributes_to_fit
                and p.plan.geometry.bounds == p.plan.geometry.fitting_bounds
                for p in placements
            )
            and matches(min(r.x.value for r in rectangles), pt(0))
            and matches(min(r.y.value for r in rectangles), pt(0))
            and matches(
                max(r.x.value + r.width.value for r in rectangles),
                allocation.width.value,
            )
            and matches(
                max(r.y.value + r.height.value for r in rectangles),
                allocation.height.value,
            )
        ):
            return cls(allocated, allocated)
        return cls(allocated, LayoutRect.union(rectangles))

    @classmethod
    def enclosing(
        cls, allocation: LayoutSize, placements: Sequence[Placement]
    ) -> LayoutGeometry:
        return cls(
            LayoutRect.box(allocation),
            LayoutRect.union([p.projected for p in placements if p.contributes_to_fit]),
        )

    @staticmethod
    def union(placements: Sequence[Placement]) -> Bounds:
        return LayoutRect.union(
            [p.projected for p in placements if p.contributes_to_fit]
        ).bounds

    def variant(self, key: Hashable) -> LayoutGeometry:
        return self.map_rectangles(lambda rect: rect.sized(rect.size.variant(key)))

    def filling(self, proposal: ProposedSize) -> LayoutGeometry:
        return self.map_rectangles(lambda rect: rect.filling(proposal))

    def padded(self, horizontal: Length, vertical: Length) -> LayoutGeometry:
        return self.map_rectangles(
            lambda rect: rect.sized(rect.size.padded(horizontal, vertical))
        )

    def aligned(self, width: Length, height: Length, alignment: RelativePoint) -> Point:
        # If the whole allocation fits, keep decorations in the frame too.
        # Otherwise align the primary content on each constrained axis.
        fit = self.fitting_bounds
        return Point(
            (width - self.bounds.width) * alignment.x
            if self.bounds.width <= width
            else (width - fit.width) * alignment.x - fit.x,
            (height - self.bounds.height) * alignment.y
            if self.bounds.height <= height
            else (height - fit.height) * alignment.y - fit.y,
        )

    def limits(self, proposal: ProposedSize, overflow: AxisSet, axes: Axes) -> AxisSet:
        return (overflow | self.exceeds(proposal)).on(axes)

    def exceeds(self, proposal: ProposedSize) -> AxisSet:
        """Compare just this fitting rectangle to the proposal."""
        box = self.fitting_bounds
        return AxisSet(
            proposal.width is not None and box.width > proposal.width.value,
            proposal.height is not None and box.height > proposal.height.value,
        )
