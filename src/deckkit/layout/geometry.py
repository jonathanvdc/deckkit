"""Independent allocation and fitting geometry."""

from __future__ import annotations

from collections.abc import Callable, Hashable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from ..geometry import Bounds, Point, RelativePoint
from ..units import Length, matches, pt
from .dimensions import LayoutDimension, LayoutRect, LayoutSize
from .proposals import ProposedSize
from .provenance import ProposalBinding, SizeDerivation

if TYPE_CHECKING:
    from .measurement import Measurement
    from .placement import Placement


@dataclass(frozen=True)
class LayoutGeometry:
    """Allocation and fitting rectangle in the same local coordinate system."""

    allocation: LayoutRect
    fitting: LayoutRect

    @property
    def shares_allocation(self) -> bool:
        """The fitting rectangle comes from the same calculation as the allocation."""
        return self.allocation is self.fitting

    @property
    def is_box(self) -> bool:
        """Whether the fitting bounds fill the local allocation."""
        a, b = self.allocation, self.fitting
        return (
            a.x.value == pt(0)
            and a.y.value == pt(0)
            and (a is b or (a.contains(b) and b.contains(a)))
        )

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

    def bound(self, binding: ProposalBinding) -> LayoutGeometry:
        return self.map_rectangles(lambda rect: rect.bound(binding))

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
        if (
            rectangles
            and all(
                p.contributes_to_fit and p.result.geometry.shares_allocation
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
        """Reserve the full allocation and any contributing content beyond it."""
        allocated = LayoutRect.box(allocation)
        overflowing = [
            p.projected
            for p in placements
            if p.contributes_to_fit and not allocated.contains(p.projected)
        ]
        return cls(
            allocated,
            LayoutRect.union([allocated, *overflowing]) if overflowing else allocated,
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
        # Align the allocation when it fits and contains the required
        # content. Otherwise align the fitting rectangle on that axis.
        outside = self.allocation.outside_axes(self.fitting)
        fit = self.fitting_bounds
        return Point(
            (width - self.bounds.width) * alignment.x
            if not outside.width and self.bounds.width <= width
            else (width - fit.width) * alignment.x - fit.x,
            (height - self.bounds.height) * alignment.y
            if not outside.height and self.bounds.height <= height
            else (height - fit.height) * alignment.y - fit.y,
        )


@dataclass(frozen=True)
class Arrangement:
    """Positioned children translated into a common local rectangle."""

    geometry: LayoutGeometry
    placements: tuple[Placement, ...]
    offset: Point

    @classmethod
    def centered(
        cls, measurements: Mapping[str, Measurement], centers: Mapping[str, Point]
    ) -> Arrangement:
        """Place measured items about centers, reserving the local origin."""
        arrangement = cls.normalized(
            tuple(
                measurement.place(
                    centers[key].x - measurement.width / 2,
                    centers[key].y - measurement.height / 2,
                    propagates_guides=False,
                )
                for key, measurement in measurements.items()
            ),
            include_origin=True,
        )
        return replace(
            arrangement,
            geometry=LayoutGeometry.enclosing(
                arrangement.geometry.allocation.size, arrangement.placements
            ),
        )

    @classmethod
    def normalized(
        cls, placements: Sequence[Placement], *, include_origin: bool = False
    ) -> Arrangement:
        """Allocate every child, preserving the fitting geometry of contributors."""
        boxes = [
            p.measurement.geometry.allocation.transformed(p.transform)
            for p in placements
        ]
        if include_origin or not boxes:
            boxes.append(LayoutGeometry.box(pt(0), pt(0)).allocation)
        extent = LayoutRect.union(boxes)
        offset = Point(-extent.x.value, -extent.y.value)
        shifted = tuple(
            replace(p, x=p.x + offset.x, y=p.y + offset.y) for p in placements
        )
        return cls(LayoutGeometry.container(extent.size, shifted), shifted, offset)
