"""Optional, immutable derivations of local fitting extents."""

from __future__ import annotations

from collections.abc import Hashable, Iterator
from dataclasses import dataclass, field, replace
from functools import cached_property
from typing import TYPE_CHECKING, Literal

from ..units import Length

if TYPE_CHECKING:
    from ..fitting import FitDecision
    from .axes import Dimension
    from .constraints import ConstraintFailure, FitAssessment, LayoutViolation
    from .dimensions import LayoutDimension
    from .evidence import MeasurementRequest
    from .geometry import LayoutGeometry
    from .proposals import ProposedSize


class Binding:
    """Resolve one symbolic calculation in the context of one concrete offer.

    A derived expression keeps its template and this binding. Only callers
    inspecting its inputs force the next layer of the graph.
    """

    def __init__(self, proposal: ProposedSize):
        self._width = proposal.source("width")
        self._height = proposal.source("height")
        self.symbolic = any(d and d._has_parameter for d in (self._width, self._height))
        self._memo: dict[SizeContribution, SizeContribution] = {}

    def resolve(self, expr: SizeContribution) -> SizeContribution:
        if not expr._has_parameter:
            return expr
        if expr.operation == "proposal":
            source = self._width if expr.axis == "width" else self._height
            return source or expr
        if expr not in self._memo:
            self._memo[expr] = replace(expr, _operands=_BoundInputs(self, expr))
        return self._memo[expr]

    def sizing(self, sizing: SizeDerivation) -> SizeDerivation:
        width, height = self.resolve(sizing.width), self.resolve(sizing.height)
        if width is sizing.width and height is sizing.height:
            return sizing
        return SizeDerivation(width, height)

    def dimension(self, d: LayoutDimension) -> LayoutDimension:
        if d.source is None or not d.source._has_parameter:
            return d
        return replace(d, source=self.resolve(d.source))

    def geometry(self, geometry: LayoutGeometry) -> LayoutGeometry:
        from .dimensions import LayoutRect

        return geometry.map_rectangles(
            lambda rect: LayoutRect(
                self.dimension(rect.x),
                self.dimension(rect.y),
                self.dimension(rect.width),
                self.dimension(rect.height),
            )
        )

    def violation(self, violation: LayoutViolation) -> LayoutViolation:
        return replace(
            violation,
            sizing=self.sizing(violation.sizing) if violation.sizing else None,
            available_sizing=self.sizing(violation.available_sizing)
            if violation.available_sizing
            else None,
        )

    def failure(self, failure: ConstraintFailure) -> ConstraintFailure:
        return replace(
            failure,
            required_source=self.resolve(failure.required_source)
            if failure.required_source
            else None,
            available_source=self.resolve(failure.available_source)
            if failure.available_source
            else None,
        )

    def assessment(self, assessment: FitAssessment) -> FitAssessment:
        if not assessment.failures:
            return assessment
        return replace(
            assessment, failures=tuple(self.failure(c) for c in assessment.failures)
        )

    def decision(self, decision: FitDecision[object]) -> FitDecision[object]:
        return replace(
            decision,
            candidates=tuple(
                replace(
                    c,
                    probes=tuple(
                        replace(p, assessment=self.assessment(p.assessment))
                        for p in c.probes
                    ),
                )
                for c in decision.candidates
            ),
        )


@dataclass(frozen=True)
class _BoundInputs:
    binding: Binding
    template: SizeContribution


@dataclass(frozen=True, eq=False)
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
    _operands: tuple[SizeContribution, ...] | _BoundInputs = field(
        default=(), repr=False
    )
    label: str | None = None
    request: MeasurementRequest | None = field(default=None, repr=False)
    variants: tuple[Hashable, ...] = ()
    factor: float | None = None
    limits: tuple[Length | None, Length | None] | None = None

    _has_parameter: bool = field(init=False, compare=False, repr=False)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "_has_parameter",
            self._operands.binding.symbolic
            if isinstance(self._operands, _BoundInputs)
            else self.operation == "proposal"
            or any(i._has_parameter for i in self._operands),
        )

    @cached_property
    def inputs(self) -> tuple[SizeContribution, ...]:
        raw = self._operands
        if isinstance(raw, _BoundInputs):
            return tuple(raw.binding.resolve(i) for i in raw.template.inputs)
        return raw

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

    def paths(self) -> Iterator[tuple[SizeContribution, ...]]:
        """Attribute each contributing computation once per axis and variant."""
        stack: list[
            tuple[SizeContribution, tuple[SizeContribution, ...], tuple[Hashable, ...]]
        ] = [(self, (), ())]
        visited: set[tuple[object, Dimension, tuple[Hashable, ...]]] = set()
        while stack:
            current, prefix, variants = stack.pop()
            variants = (*variants, *current.variants)
            origin = current.request.result.origin if current.request else current
            key = (origin, current.axis, variants)
            if key in visited:
                continue
            visited.add(key)
            path = (*prefix, current)
            inputs = current.controlling
            if current.operation == "sum":
                inputs = tuple(
                    i for i in inputs if i.operation != "fixed" or not i.label
                )
            if not inputs or (
                len(inputs) > 1 and current.operation not in ("maximum", "minimum")
            ):
                yield path
            else:
                stack.extend((child, path, variants) for child in reversed(inputs))

    def attribute(self, cause: ConstraintFailure) -> Iterator[ConstraintFailure]:
        seen = set()
        for path in self.paths():
            sources = [step.request for step in path if step.request is not None]
            named = [s for s in sources if s.key is not None]
            source = (named or sources)[-1].identity if sources else cause.source
            variants = tuple(v for step in path for v in step.variants)
            # Separate passes may measure the same contributor under different offers.
            key = (source, variants, path[-1].axis)
            if key in seen:
                continue
            seen.add(key)
            yield replace(
                cause, source=source, path=path, variants=(*cause.variants, *variants)
            )


@dataclass(frozen=True)
class SizeDerivation:
    width: SizeContribution
    height: SizeContribution

    def dimension(self, axis: Dimension) -> SizeContribution:
        return self.width if axis == "width" else self.height
