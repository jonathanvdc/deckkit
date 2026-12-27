"""Optional proposed dimensions and offer arithmetic."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import Enum, auto
from functools import cached_property

from ..units import Length, pt
from .axes import Axes, AxisSet, Dimension, StackAxis
from .dimensions import LayoutDimension
from .provenance import ProposalBinding, SizeExpression


class _Keep(Enum):
    VALUE = auto()


@dataclass(frozen=True, init=False)
class ProposedSize:
    """A dimension is either ideal or an inseparable value and origin."""

    width: LayoutDimension | None = None
    height: LayoutDimension | None = None
    stack_axis: StackAxis | None = None
    _traced: bool = field(default=False, compare=False, repr=False)

    def __init__(
        self,
        width: Length | LayoutDimension | None = None,
        height: Length | LayoutDimension | None = None,
        stack_axis: StackAxis | None = None,
        *,
        _traced: bool = False,
    ) -> None:
        def normalize(
            axis: Dimension, value: Length | LayoutDimension | None
        ) -> LayoutDimension | None:
            if value is None:
                return None
            d = (
                value
                if isinstance(value, LayoutDimension)
                else LayoutDimension.fixed(axis, value, trace=_traced)
            )
            if d.axis != axis:
                raise ValueError("Proposed dimension has the wrong axis")
            if d.value < pt(0):
                raise ValueError("Proposed dimensions must be nonnegative")
            return d

        object.__setattr__(self, "width", normalize("width", width))
        object.__setattr__(self, "height", normalize("height", height))
        object.__setattr__(self, "stack_axis", stack_axis)
        object.__setattr__(
            self,
            "_traced",
            _traced
            or any(
                d is not None and d.source is not None
                for d in (self.width, self.height)
            ),
        )

    def dimension(self, axis: Dimension) -> LayoutDimension | None:
        return self.width if axis == "width" else self.height

    @property
    def traced(self) -> bool:
        """Whether this proposal records provenance, even when unconstrained."""
        return self._traced

    def length(self, axis: Dimension) -> Length | None:
        d = self.dimension(axis)
        return d.value if d else None

    def source(self, axis: Dimension) -> SizeExpression | None:
        d = self.dimension(axis)
        return d.source if d else None

    def fixed(
        self, axis: Dimension, value: Length, label: str = "fixed"
    ) -> LayoutDimension:
        return LayoutDimension.fixed(axis, value, label=label, trace=self._traced)

    def resolved(self, axis: Dimension, fallback: Length = pt(0)) -> LayoutDimension:
        """Fill an offered axis, using a fixed length for an unconstrained axis."""
        return self.dimension(axis) or self.fixed(axis, fallback, "fallback")

    @cached_property
    def binding(self) -> ProposalBinding:
        return ProposalBinding(self)

    def _local(self) -> ProposedSize:
        def parameter(d: LayoutDimension | None) -> LayoutDimension | None:
            if d is None:
                return None
            return LayoutDimension(
                d.axis, d.value, SizeExpression(d.axis, d.value, "proposal")
            )

        return replace(
            self,
            width=parameter(self.width),
            height=parameter(self.height),
            _traced=True,
        )

    def _input(self, label: str) -> ProposedSize:
        """Give fresh lengths local origins and confine binding caches to this pass."""

        def attach(d: LayoutDimension | None) -> LayoutDimension | None:
            if d is None or d.source:
                return d
            return LayoutDimension.fixed(d.axis, d.value, label=label, trace=True)

        return replace(
            self, width=attach(self.width), height=attach(self.height), _traced=True
        )

    def _bound(self, parent: ProposedSize | None) -> ProposedSize:
        if parent is None:
            return self
        return replace(
            self,
            width=self.width.bound(parent.binding) if self.width else None,
            height=self.height.bound(parent.binding) if self.height else None,
        )

    def replacing(
        self,
        *,
        width: Length | LayoutDimension | None | _Keep = _Keep.VALUE,
        height: Length | LayoutDimension | None | _Keep = _Keep.VALUE,
        stack_axis: StackAxis | None | _Keep = _Keep.VALUE,
        label: str = "fixed",
    ) -> ProposedSize:
        def part(
            axis: Dimension, value: Length | LayoutDimension | None | _Keep
        ) -> LayoutDimension | None:
            if isinstance(value, _Keep):
                return self.dimension(axis)
            return (
                self.fixed(axis, value, label) if isinstance(value, Length) else value
            )

        return ProposedSize(
            part("width", width),
            part("height", height),
            self.stack_axis if isinstance(stack_axis, _Keep) else stack_axis,
            _traced=self._traced,
        )

    def transposed(self) -> ProposedSize:
        """Express an offer in a child's quarter-turned coordinate system."""
        stack_axis: StackAxis | None = None
        if self.stack_axis is not None:
            stack_axis = "vertical" if self.stack_axis == "horizontal" else "horizontal"
        return self.replacing(
            width=self.height.on_axis("width") if self.height else None,
            height=self.width.on_axis("height") if self.width else None,
            stack_axis=stack_axis,
        )

    def ideal(self, axes: Axes) -> ProposedSize:
        """Request ideal size only along the specified axes."""
        mask = AxisSet.of(axes)
        return self.replacing(
            width=None if mask.width else _Keep.VALUE,
            height=None if mask.height else _Keep.VALUE,
        )

    def remaining(
        self,
        *,
        width: Length | LayoutDimension = pt(0),
        height: Length | LayoutDimension = pt(0),
        label: str = "used",
    ) -> ProposedSize:
        def remainder(
            axis: Dimension, amount: Length | LayoutDimension
        ) -> LayoutDimension | None:
            available = self.dimension(axis)
            if available is None or amount == pt(0):
                return available
            return available.subtracting(amount, label).clamped(minimum=pt(0))

        return self.replacing(
            width=remainder("width", width), height=remainder("height", height)
        )

    def inset(self, horizontal: Length, vertical: Length) -> ProposedSize:
        return self.remaining(width=horizontal, height=vertical, label="padding")

    def constrained(
        self,
        *,
        min_width: Length | None = None,
        max_width: Length | None = None,
        min_height: Length | None = None,
        max_height: Length | None = None,
    ) -> ProposedSize:
        def limit(
            axis: Dimension, low: Length | None, high: Length | None
        ) -> LayoutDimension | None:
            value = self.dimension(axis)
            if value is None or (low is None and high is None):
                return value
            return value.clamped(low, high)

        return self.replacing(
            width=limit("width", min_width, max_width),
            height=limit("height", min_height, max_height),
        )
