"""Local comparisons, overflow and fit assessments."""

from __future__ import annotations

from collections.abc import Hashable, Sequence
from dataclasses import dataclass, field, replace
from functools import cached_property
from typing import (
    TYPE_CHECKING,
    Literal,
    Protocol,
)

from ..drawables import (
    Bounds,
)
from ..geometry import Transform
from ..identity import ViewIdentity
from ..units import Length, pt
from .axes import DIMENSIONS, Axes, AxisSet, Dimension
from .proposals import ProposedSize
from .provenance import SizeContribution, SizeDerivation

if TYPE_CHECKING:
    from .geometry import LayoutGeometry
if TYPE_CHECKING:
    from . import Placement


@dataclass(frozen=True)
class LayoutViolation:
    """An unsatisfied constraint in its original coordinates, relative to its owner."""

    axes: AxisSet
    available: Bounds
    required: Bounds
    source: ViewIdentity | None = None
    transform: Transform = field(default_factory=Transform)
    # A sizing reference can contribute on a subset of the owner's axes.
    contribution: AxisSet | None = None
    # The child whose measured extent violated this constraint, when known.
    subject: ViewIdentity | None = None
    kind: Literal["extent", "containment"] = "extent"
    _projected: tuple[AxisSet, AxisSet] | None = None
    sizing: SizeDerivation | None = field(default=None, compare=False, repr=False)
    variants: tuple[Hashable, ...] = ()

    available_sizing: SizeDerivation | None = field(
        default=None, compare=False, repr=False
    )

    def contribution_for(self, axis: Dimension) -> AxisSet:
        if self._projected is not None:
            return self._projected[0 if axis == "width" else 1]
        return self.axes.on(axis).rotated(self.transform.angle) & self.overflow

    def failures(self, owner: ViewIdentity) -> tuple[ConstraintFailure, ...]:
        cause = self.source or owner
        return tuple(
            ConstraintFailure(
                cause,
                self.subject or cause,
                axis,
                getattr(self.available, axis),
                getattr(self.required, axis),
                mask,
                self.kind,
                self.available,
                self.required,
                variants=self.variants,
                required_source=self.sizing.dimension(axis) if self.sizing else None,
                available_source=self.available_sizing.dimension(axis)
                if self.available_sizing
                else None,
            )
            for axis in DIMENSIONS
            if (mask := self.contribution_for(axis))
        )

    def __post_init__(self) -> None:
        if not self.axes:
            raise ValueError("A layout violation must affect at least one axis")

    @property
    def overflow(self) -> AxisSet:
        return (
            self.contribution
            if self.contribution is not None
            else self.axes.rotated(self.transform.angle)
        )


@dataclass(frozen=True)
class ConstraintFailure:
    """One cause in local coordinates and the dimensions affected at the test."""

    owner: ViewIdentity
    source: ViewIdentity
    axis: Dimension
    available: Length
    required: Length
    contribution: AxisSet
    kind: Literal["extent", "containment", "exception"]
    available_bounds: Bounds | None = None
    required_bounds: Bounds | None = None
    path: tuple[SizeContribution, ...] = ()
    variants: tuple[Hashable, ...] = ()

    available_source: SizeContribution | None = field(
        default=None, compare=False, repr=False
    )

    required_source: SizeContribution | None = field(
        default=None, compare=False, repr=False
    )

    @property
    def offset(self) -> Length:
        a, b = self.available_bounds, self.required_bounds
        if a is None or b is None:
            return pt(0)
        return b.x - a.x if self.axis == "width" else b.y - a.y


@dataclass(frozen=True)
class FitAssessment:
    fits: bool
    limiting_axes: AxisSet
    failures: tuple[ConstraintFailure, ...]

    @cached_property
    def constraints(self) -> tuple[ConstraintFailure, ...]:
        """Expand the local comparisons only when attribution is requested."""
        return tuple(
            cause
            for failure in self.failures
            for cause in (
                failure.required_source.attribute(failure)
                if failure.required_source
                else (failure,)
            )
        )


def assess_fit(
    geometry: LayoutGeometry | None,
    overflow: AxisSet,
    proposal: ProposedSize,
    axes: Axes,
    owner: ViewIdentity,
    violations: tuple[ConstraintFailure, ...],
    sizing: SizeDerivation | None = None,
) -> FitAssessment:
    """Evaluate the same geometry for live plans and detached requests."""
    mask = AxisSet.of(axes)
    if geometry is None:
        affected = AxisSet()
        for cause in violations:
            affected |= cause.contribution
        return FitAssessment(False, affected, violations)
    affected = geometry.limits(proposal, overflow, mask)
    causes = [
        replace(c, contribution=c.contribution & mask)
        for c in violations
        if c.contribution & mask
    ]
    required = geometry.fitting_bounds
    exceeded = geometry.exceeds(proposal) & mask
    for axis in DIMENSIONS:
        if exceeded.on(axis):
            available = proposal.length(axis)
            assert available is not None
            failure = ConstraintFailure(
                owner,
                owner,
                axis,
                available,
                getattr(required, axis),
                AxisSet.of(axis),
                "extent",
                required_bounds=required,
                available_source=proposal.source(axis),
                required_source=sizing.dimension(axis) if sizing else None,
            )
            causes.append(failure)
    return FitAssessment(not affected, affected, tuple(causes))


class LayoutConstraint(Protocol):
    """A local requirement evaluated once when a plan is built."""

    def evaluate(self, available: Bounds) -> LayoutViolation | None: ...


@dataclass(frozen=True)
class FitsWithin:
    """Constrain the projected extent, independently of the placement offset."""

    placement: Placement
    axes: Axes = "both"

    def _excess(self, a: Bounds, b: Bounds) -> AxisSet:
        return AxisSet(b.width > a.width, b.height > a.height)

    def evaluate(self, available: Bounds) -> LayoutViolation | None:
        p = self.placement
        required = p.fitting_bounds
        excess = self._excess(available, required).on(self.axes)
        if not excess:
            return None
        return LayoutViolation(
            excess,
            available,
            required,
            subject=p.child.view_identity,
            kind=self.kind,
            sizing=p.projected.size.sizing,
        )

    @property
    def kind(self) -> Literal["extent", "containment"]:
        return "extent"


class Contains(FitsWithin):
    """Require the projected fitting rectangle to stay inside the frame."""

    @property
    def kind(self) -> Literal["extent", "containment"]:
        return "containment"

    def _excess(self, a: Bounds, b: Bounds) -> AxisSet:
        return AxisSet(
            b.x < a.x or b.x + b.width > a.x + a.width,
            b.y < a.y or b.y + b.height > a.y + a.height,
        )


def _evaluate(
    constraints: Sequence[LayoutConstraint], geometry: LayoutGeometry
) -> tuple[LayoutViolation, ...]:
    return tuple(
        replace(v, available_sizing=geometry.allocation.size.sizing)
        if v.available_sizing is None and v.available == geometry.bounds
        else v
        for rule in constraints
        if (v := rule.evaluate(geometry.bounds)) is not None
    )
