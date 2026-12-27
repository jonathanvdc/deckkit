"""Optional, immutable derivations of local fitting extents."""

from __future__ import annotations

from collections.abc import Hashable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Literal

from .units import Length, pt

if TYPE_CHECKING:
    from .inspection.trace import MeasurementRequest
    from .layout import ConstraintFailure, Dimension, ProposedSize


@dataclass(frozen=True)
class SizeContribution:
    """A dimension and the inputs used by the policy to derive it."""

    axis: Dimension
    extent: Length
    operation: Literal[
        "forward",
        "maximum",
        "sum",
        "fixed",
        "clamp",
        "transform",
        "minimum",
        "multiply",
        "divide",
        "difference",
        "proposal",
    ]
    inputs: tuple[SizeContribution, ...] = ()
    label: str | None = None
    request: MeasurementRequest | None = field(default=None, repr=False)
    variants: tuple[Hashable, ...] = ()
    factor: float | None = None
    limits: tuple[Length | None, Length | None] | None = None

    @classmethod
    def maximum(
        cls, axis: Dimension, inputs: Sequence[SizeContribution]
    ) -> SizeContribution:
        return cls(
            axis,
            max((i.extent for i in inputs), default=pt(0)),
            "maximum",
            tuple(inputs),
        )

    @classmethod
    def total(
        cls, axis: Dimension, inputs: Sequence[SizeContribution]
    ) -> SizeContribution:
        return cls(axis, sum((i.extent for i in inputs), pt(0)), "sum", tuple(inputs))

    _has_parameter: bool = field(init=False, compare=False, repr=False)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "_has_parameter",
            self.operation == "proposal" or any(i._has_parameter for i in self.inputs),
        )

    def adding(self, amount: Length, label: str) -> SizeContribution:
        if amount == pt(0):
            return self
        return self.total(
            self.axis, (self, SizeContribution(self.axis, amount, "fixed", label=label))
        )

    @property
    def controlling(self) -> tuple[SizeContribution, ...]:
        if self.operation in ("maximum", "minimum"):
            return tuple(i for i in self.inputs if i.extent == self.extent)
        if (
            self.operation == "clamp"
            and self.inputs
            and self.inputs[0].extent != self.extent
        ):
            return ()
        return self.inputs

    def bound(self, proposal: ProposedSize) -> SizeContribution:
        """Substitute the request's actual offer for each symbolic input."""
        if not self._has_parameter:
            return self
        if self.operation == "proposal":
            return proposal.source(self.axis) or self
        inputs = tuple(item.bound(proposal) for item in self.inputs)
        if all(a is b for a, b in zip(inputs, self.inputs)):
            return self
        return replace(self, inputs=inputs)

    def paths(self) -> Iterator[tuple[SizeContribution, ...]]:
        """Follow forwarding and tied maxima. A combined sum has no single cause."""
        inputs = self.controlling
        if self.operation == "sum":
            inputs = tuple(i for i in inputs if i.operation != "fixed" or not i.label)
        if not inputs or (
            len(inputs) > 1 and self.operation not in ("maximum", "minimum")
        ):
            yield (self,)
        else:
            for item in inputs:
                for path in item.paths():
                    yield (self, *path)


@dataclass(frozen=True)
class SizeDerivation:
    width: SizeContribution
    height: SizeContribution

    def dimension(self, axis: Dimension) -> SizeContribution:
        return self.width if axis == "width" else self.height

    def padded(self, horizontal: Length, vertical: Length) -> SizeDerivation:
        return SizeDerivation(
            self.width.adding(horizontal, "padding"),
            self.height.adding(vertical, "padding"),
        )

    def bound(self, proposal: ProposedSize) -> SizeDerivation:
        return SizeDerivation(self.width.bound(proposal), self.height.bound(proposal))

    def attribute(self, cause: ConstraintFailure) -> Iterator[ConstraintFailure]:
        for path in self.dimension(cause.axis).paths():
            sources = [step.request for step in path if step.request is not None]
            named = [s for s in sources if s.key is not None]
            source = (named or sources)[-1].identity if sources else cause.source
            variants = tuple(v for step in path for v in step.variants)
            yield replace(
                cause, source=source, path=path, variants=(*cause.variants, *variants)
            )


@dataclass(frozen=True)
class LayoutDimension:
    """A numeric dimension. Only traced computations carry an expression."""

    axis: Dimension
    value: Length
    source: SizeContribution | None = field(default=None, compare=False, repr=False)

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

    def evidence(self) -> SizeContribution:
        return self.source or SizeContribution(self.axis, self.value, "fixed")

    def _operand(
        self, other: LayoutDimension | Length, label: str | None = None
    ) -> LayoutDimension:
        if isinstance(other, LayoutDimension):
            if self.axis != other.axis:
                raise ValueError("Dimension arithmetic requires the same axis")
            return other
        return self.fixed(self.axis, other, label=label, trace=self.source is not None)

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

    @classmethod
    def projected(
        cls,
        axis: Dimension,
        extent: Length,
        inputs: Sequence[LayoutDimension],
        label: str,
    ) -> LayoutDimension:
        """The extent of an already transformed rectangle in its new coordinates."""
        source = None
        if any(d.source for d in inputs):
            source = SizeContribution(
                axis, extent, "transform", tuple(d.evidence() for d in inputs), label
            )
        return cls(axis, extent, source)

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

    def dimension(self, axis: Dimension) -> LayoutDimension:
        return self.width if axis == "width" else self.height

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
