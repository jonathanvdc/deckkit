"""Optional, immutable derivations of local fitting extents."""

from __future__ import annotations

from collections.abc import Hashable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Literal

from .units import Length, pt

if TYPE_CHECKING:
    from .inspection.trace import MeasurementRequest
    from .layout import ConstraintFailure, Dimension


@dataclass(frozen=True)
class SizeContribution:
    """A dimension and the inputs used by the policy to derive it."""

    axis: Dimension
    extent: Length
    operation: Literal["forward", "maximum", "sum", "fixed", "clamp", "transform"]
    inputs: tuple[SizeContribution, ...] = ()
    label: str | None = None
    request: MeasurementRequest | None = field(default=None, repr=False)
    variants: tuple[Hashable, ...] = ()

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

    def adding(self, amount: Length, label: str) -> SizeContribution:
        if amount == pt(0):
            return self
        return self.total(
            self.axis, (self, SizeContribution(self.axis, amount, "fixed", label=label))
        )

    @property
    def controlling(self) -> tuple[SizeContribution, ...]:
        if self.operation == "maximum":
            return tuple(i for i in self.inputs if i.extent == self.extent)
        if (
            self.operation == "clamp"
            and self.inputs
            and self.inputs[0].extent != self.extent
        ):
            return ()
        return self.inputs

    def paths(self) -> Iterator[tuple[SizeContribution, ...]]:
        """Follow forwarding and tied maxima. A combined sum has no single cause."""
        inputs = self.controlling
        if self.operation == "sum":
            inputs = tuple(i for i in inputs if i.operation != "fixed" or not i.label)
        if not inputs or (len(inputs) > 1 and self.operation != "maximum"):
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

    def attribute(self, cause: ConstraintFailure) -> Iterator[ConstraintFailure]:
        for path in self.dimension(cause.axis).paths():
            sources = [step.request for step in path if step.request is not None]
            named = [s for s in sources if s.key is not None]
            source = (named or sources)[-1].identity if sources else cause.source
            variants = tuple(v for step in path for v in step.variants)
            yield replace(
                cause, source=source, path=path, variants=(*cause.variants, *variants)
            )
