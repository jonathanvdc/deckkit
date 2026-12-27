"""Dimension arithmetic and rectangles used by layout policies."""

from __future__ import annotations

from collections.abc import Hashable, Sequence
from dataclasses import dataclass, field, replace
from functools import cached_property
from typing import TYPE_CHECKING, Literal

from ..geometry import Bounds, RelativePoint, Transform, _components
from ..units import Length, pt, require_length
from .axes import AxisSet
from .comparison import exceeds
from .provenance import Binding, SizeContribution, SizeDerivation

if TYPE_CHECKING:
    from .axes import Dimension
    from .proposals import ProposedSize


@dataclass(frozen=True)
class LayoutDimension:
    """A numeric dimension. Only traced computations carry an expression."""

    axis: Dimension
    value: Length
    source: SizeContribution | None = field(default=None, compare=False, repr=False)

    def __post_init__(self) -> None:
        require_length(self.value)
        if self.source and (
            self.source.axis != self.axis or self.source.extent != self.value
        ):
            raise ValueError("Dimension and its expression must agree")

    @classmethod
    def fixed(
        cls,
        axis: Dimension,
        value: Length,
        *,
        label: str | None = None,
        trace: bool = False,
    ) -> LayoutDimension:
        return cls(
            axis,
            value,
            SizeContribution(axis, value, "fixed", label=label) if trace else None,
        )

    def bound(self, binding: Binding) -> LayoutDimension:
        source = binding.resolve(self.source) if self.source else None
        return self if source is self.source else replace(self, source=source)

    def labeled(self, label: str) -> LayoutDimension:
        """Name a subcalculation without losing the underlying expression."""
        if self.source is None:
            return self
        return replace(self, source=replace(self.source, label=label))

    def constant(self, value: Length, label: str | None = None) -> LayoutDimension:
        return self.fixed(self.axis, value, label=label, trace=self.source is not None)

    def evidence(self) -> SizeContribution:
        return self.source or SizeContribution(self.axis, self.value, "fixed")

    def _operand(
        self, other: LayoutDimension | Length, label: str | None = None
    ) -> LayoutDimension:
        if isinstance(other, LayoutDimension):
            if self.axis != other.axis:
                raise ValueError("Dimension arithmetic requires the same axis")
            return other
        return self.constant(other, label)

    def adding(
        self, other: LayoutDimension | Length, label: str | None = None
    ) -> LayoutDimension:
        return self.total(self.axis, (self, self._operand(other, label)))

    def __add__(self, other: LayoutDimension | Length) -> LayoutDimension:
        return self.adding(other)

    def subtracting(
        self, other: LayoutDimension | Length, label: str | None = None
    ) -> LayoutDimension:
        right = self._operand(other, label)
        value = self.value - right.value
        source = None
        if self.source or right.source:
            source = SizeContribution(
                self.axis, value, "difference", (self.evidence(), right.evidence())
            )
        return LayoutDimension(self.axis, value, source)

    def __sub__(self, other: LayoutDimension | Length) -> LayoutDimension:
        return self.subtracting(other)

    @classmethod
    def spaced(
        cls, axis: Dimension, items: Sequence[LayoutDimension], gap: Length
    ) -> tuple[tuple[Length, ...], LayoutDimension]:
        """Compute origins and the total with identical rounding for both."""
        if any(i.axis != axis for i in items):
            raise ValueError("Cannot combine different axes")
        origins = []
        cursor = pt(0)
        for part in items:
            origins.append(cursor)
            cursor += part.value + gap
        value = max(pt(0), cursor - gap)
        source = None
        if any(i.source for i in items):
            parts = tuple(i.evidence() for i in items)
            if len(items) > 1 and gap != pt(0):
                parts = (
                    *parts,
                    SizeContribution(
                        axis, gap * (len(items) - 1), "fixed", label="spacing"
                    ),
                )
            source = SizeContribution(axis, value, "sum", parts)
        return tuple(origins), cls(axis, value, source)

    def on_axis(self, axis: Dimension) -> LayoutDimension:
        """Express a projected component in the destination coordinate system."""
        if axis == self.axis:
            return self
        source = (
            SizeContribution(
                axis,
                self.value,
                "transform",
                (self.source,),
                label=f"projected {self.axis}",
            )
            if self.source
            else None
        )
        return LayoutDimension(axis, self.value, source)

    def _scaled(
        self, value: Length, factor: float, operation: Literal["multiply", "divide"]
    ) -> LayoutDimension:
        source = None
        if self.source:
            source = SizeContribution(
                self.axis, value, operation, (self.source,), factor=factor
            )
        return LayoutDimension(self.axis, value, source)

    def __mul__(self, factor: float) -> LayoutDimension:
        return self._scaled(self.value * factor, factor, "multiply")

    def __truediv__(self, factor: float) -> LayoutDimension:
        return self._scaled(self.value / factor, factor, "divide")

    def interpolated(
        self,
        upper: LayoutDimension,
        *,
        at: LayoutDimension,
        start: LayoutDimension,
        end: LayoutDimension,
    ) -> LayoutDimension:
        """Interpolate between two sizes over a bounded range of proposals."""
        items = (self, upper, at, start, end)
        if any(d.axis != self.axis for d in items):
            raise ValueError("Cannot interpolate different axes")
        if end.value <= start.value:
            raise ValueError("Interpolation requires an increasing range")
        fraction = min(
            1.0, max(0.0, (at.value - start.value) / (end.value - start.value))
        )
        value = self.value + (upper.value - self.value) * fraction
        source = None
        if any(d.source for d in items):
            source = SizeContribution(
                self.axis,
                value,
                "interpolate",
                tuple(d.evidence() for d in items),
                factor=fraction,
            )
        return LayoutDimension(self.axis, value, source)

    def clamped(
        self,
        minimum: Length | None = None,
        maximum: Length | None = None,
        *,
        label: str | None = None,
    ) -> LayoutDimension:
        value = self.value
        if minimum is not None:
            value = max(minimum, value)
        if maximum is not None:
            value = min(maximum, value)
        source = None
        if self.source:
            source = SizeContribution(
                self.axis,
                value,
                "clamp",
                (self.source,),
                label,
                limits=(minimum, maximum),
            )
        return LayoutDimension(self.axis, value, source)

    @classmethod
    def _combine(
        cls,
        axis: Dimension,
        items: Sequence[LayoutDimension],
        op: Literal["maximum", "minimum", "sum"],
    ) -> LayoutDimension:
        if any(i.axis != axis for i in items):
            raise ValueError("Cannot combine different axes")
        values = (i.value for i in items)
        if op == "sum":
            value = sum(values, pt(0))
        else:
            value = (max if op == "maximum" else min)(values, default=pt(0))
        source = None
        if any(i.source for i in items):
            source = SizeContribution(
                axis, value, op, tuple(i.evidence() for i in items)
            )
        return cls(axis, value, source)

    @classmethod
    def maximum(
        cls, axis: Dimension, items: Sequence[LayoutDimension]
    ) -> LayoutDimension:
        return cls._combine(axis, items, "maximum")

    @classmethod
    def minimum(
        cls, axis: Dimension, items: Sequence[LayoutDimension]
    ) -> LayoutDimension:
        return cls._combine(axis, items, "minimum")

    @classmethod
    def total(
        cls, axis: Dimension, items: Sequence[LayoutDimension]
    ) -> LayoutDimension:
        return cls._combine(axis, items, "sum")


@dataclass(frozen=True)
class LayoutSize:
    width: LayoutDimension
    height: LayoutDimension

    def __post_init__(self) -> None:
        if self.width.axis != "width" or self.height.axis != "height":
            raise ValueError("Invalid axes for a layout size")

    def dimension(self, axis: Dimension) -> LayoutDimension:
        return self.width if axis == "width" else self.height

    def bound(self, binding: Binding) -> LayoutSize:
        return LayoutSize(self.width.bound(binding), self.height.bound(binding))

    def variant(self, key: Hashable) -> LayoutSize:
        def mark(d: LayoutDimension) -> LayoutDimension:
            if not d.source:
                return d
            return replace(
                d, source=replace(d.source, variants=(key, *d.source.variants))
            )

        return LayoutSize(mark(self.width), mark(self.height))

    @property
    def sizing(self) -> SizeDerivation | None:
        if self.width.source is None and self.height.source is None:
            return None
        return SizeDerivation(self.width.evidence(), self.height.evidence())

    def padded(self, horizontal: Length, vertical: Length) -> LayoutSize:
        return LayoutSize(
            self.width.adding(horizontal, "padding"),
            self.height.adding(vertical, "padding"),
        )

    @classmethod
    def maximum(
        cls, sizes: Sequence[LayoutSize], *, width: bool = True, height: bool = True
    ) -> LayoutSize:
        return cls(
            LayoutDimension.maximum("width", [s.width for s in sizes])
            if width
            else sizes[0].width,
            LayoutDimension.maximum("height", [s.height for s in sizes])
            if height
            else sizes[0].height,
        )


@dataclass(frozen=True)
class LayoutRect:
    """Local geometry whose coordinates and extents retain their derivations."""

    x: LayoutDimension
    y: LayoutDimension
    width: LayoutDimension
    height: LayoutDimension

    def bound(self, binding: Binding) -> LayoutRect:
        return LayoutRect(
            self.x.bound(binding),
            self.y.bound(binding),
            self.width.bound(binding),
            self.height.bound(binding),
        )

    def __post_init__(self) -> None:
        if (
            self.x.axis != "width"
            or self.y.axis != "height"
            or self.width.axis != "width"
            or self.height.axis != "height"
        ):
            raise ValueError("Invalid axes for a layout rectangle")

    @classmethod
    def box(cls, size: LayoutSize, x: Length = pt(0), y: Length = pt(0)) -> LayoutRect:
        return cls(
            LayoutDimension("width", x),
            LayoutDimension("height", y),
            size.width,
            size.height,
        )

    @classmethod
    def from_bounds(cls, box: Bounds) -> LayoutRect:
        return cls.box(
            LayoutSize(
                LayoutDimension("width", box.width),
                LayoutDimension("height", box.height),
            ),
            box.x,
            box.y,
        )

    @cached_property
    def bounds(self) -> Bounds:
        return Bounds(self.x.value, self.y.value, self.width.value, self.height.value)

    @property
    def size(self) -> LayoutSize:
        return LayoutSize(self.width, self.height)

    def sized(self, size: LayoutSize) -> LayoutRect:
        return LayoutRect(self.x, self.y, size.width, size.height)

    def translated(
        self, dx: LayoutDimension | Length, dy: LayoutDimension | Length
    ) -> LayoutRect:
        return LayoutRect(self.x + dx, self.y + dy, self.width, self.height)

    def inset(self, horizontal: Length, vertical: Length) -> LayoutRect:
        return LayoutRect(
            self.x + horizontal,
            self.y + vertical,
            self.width.subtracting(2 * horizontal, "inset").clamped(minimum=pt(0)),
            self.height.subtracting(2 * vertical, "inset").clamped(minimum=pt(0)),
        )

    def aligned(self, size: LayoutSize, anchor: RelativePoint) -> LayoutRect:
        return LayoutRect(
            self.x + (self.width - size.width) * anchor.x,
            self.y + (self.height - size.height) * anchor.y,
            size.width,
            size.height,
        )

    def filling(self, offer: ProposedSize) -> LayoutRect:
        return LayoutRect(
            LayoutDimension("width", pt(0)) if offer.width else self.x,
            LayoutDimension("height", pt(0)) if offer.height else self.y,
            offer.width or self.width,
            offer.height or self.height,
        )

    def contains(self, other: LayoutRect) -> bool:
        return not self.outside_axes(other)

    def outside_axes(self, other: LayoutRect) -> AxisSet:
        a, b = self.bounds, other.bounds
        return AxisSet(
            exceeds(a.x, b.x) or exceeds(b.x + b.width, a.x + a.width),
            exceeds(a.y, b.y) or exceeds(b.y + b.height, a.y + a.height),
        )

    def exceeds(self, available: LayoutRect | ProposedSize) -> AxisSet:
        """Compare extents, leaving unconstrained axes unrestricted."""
        return AxisSet(
            available.width is not None
            and exceeds(self.width.value, available.width.value),
            available.height is not None
            and exceeds(self.height.value, available.height.value),
        )

    def rotated_size(self, degrees: float) -> LayoutSize:
        c, s = map(abs, _components(degrees))
        if not s:
            return self.size
        if not c:
            return LayoutSize(
                self.height.on_axis("width"), self.width.on_axis("height")
            )
        return LayoutSize(
            self.width * c + self.height.on_axis("width") * s,
            self.height * c + self.width.on_axis("height") * s,
        )

    def transformed(self, transform: Transform) -> LayoutRect:
        if not transform.angle:
            return self.translated(transform.x, transform.y)
        c, s = _components(transform.angle)
        x, y = self.x + self.width / 2, self.y + self.height / 2
        center_x = x * c - y.on_axis("width") * s + transform.x
        center_y = x.on_axis("height") * s + y * c + transform.y
        size = self.rotated_size(transform.angle)
        return LayoutRect(
            center_x - size.width / 2,
            center_y - size.height / 2,
            size.width,
            size.height,
        )

    @classmethod
    def union(cls, rectangles: Sequence[LayoutRect]) -> LayoutRect:
        """Enclose the extremal edges, including the origins of displaced children."""
        if len(rectangles) == 1:
            return rectangles[0]
        left = LayoutDimension.minimum("width", [r.x for r in rectangles])
        top = LayoutDimension.minimum("height", [r.y for r in rectangles])
        right = LayoutDimension.maximum("width", [r.x + r.width for r in rectangles])
        bottom = LayoutDimension.maximum("height", [r.y + r.height for r in rectangles])
        return cls(left, top, right - left, bottom - top)
