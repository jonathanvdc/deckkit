"""Local comparisons, overflow and fit assessments."""

from __future__ import annotations

from collections.abc import Callable, Hashable
from dataclasses import dataclass, field, replace
from functools import cached_property
from typing import TYPE_CHECKING, Literal, Protocol

from ..geometry import Bounds, Transform
from ..identity import ViewIdentity
from ..units import Length, pt
from .axes import DIMENSIONS, Axes, AxisSet, Dimension
from .dimensions import LayoutDimension, LayoutRect
from .proposals import ProposedSize
from .provenance import ProposalBinding, SizeExpression

if TYPE_CHECKING:
    from .geometry import LayoutGeometry
    from .placement import Placement


@dataclass(frozen=True)
class LayoutViolation:
    """An unsatisfied constraint in its original coordinates, relative to its owner."""

    axes: AxisSet
    frame: LayoutRect
    content: LayoutRect
    source: ViewIdentity | None = None
    transform: Transform = field(default_factory=Transform)
    # A sizing reference can contribute on a subset of the owner's axes.
    contribution: AxisSet | None = None
    # The child whose measured extent violated this constraint, when known.
    subject: ViewIdentity | None = None
    kind: Literal["extent", "containment"] = "extent"
    _projected: tuple[AxisSet, AxisSet] | None = None
    variants: tuple[Hashable, ...] = ()

    @property
    def available(self) -> Bounds:
        return self.frame.bounds

    @property
    def required(self) -> Bounds:
        return self.content.bounds

    def bound(self, binding: ProposalBinding) -> LayoutViolation:
        return replace(
            self, frame=self.frame.bound(binding), content=self.content.bound(binding)
        )

    def translated(self, dx: Length, dy: Length) -> LayoutViolation:
        return replace(self, transform=self.transform.then(Transform(dx, dy)))

    def contribution_for(self, axis: Dimension) -> AxisSet:
        if self._projected is not None:
            return self._projected[0 if axis == "width" else 1]
        return self.axes.on(axis).rotated(self.transform.angle) & self.overflow

    @property
    def contributing_axes(self) -> AxisSet:
        """Original axes whose failures survive projection and reservation."""
        return AxisSet(
            width=bool(self.contribution_for("width")),
            height=bool(self.contribution_for("height")),
        )

    def projected(
        self, owner: ViewIdentity, transform: Transform, axes: Axes
    ) -> LayoutViolation | None:
        """Project each local axis through one placement, preserving the comparison."""

        def project(axis: Dimension) -> AxisSet:
            return self.contribution_for(axis).rotated(transform.angle).on(axes)

        width, height = project("width"), project("height")
        if not (width or height):
            return None
        return replace(
            self,
            source=self.source or owner,
            transform=self.transform.then(transform),
            contribution=width | height,
            _projected=(width, height),
        )

    def failures(self, owner: ViewIdentity) -> tuple[ConstraintFailure, ...]:
        cause = self.source or owner
        return tuple(
            ConstraintFailure(
                cause,
                self.subject or cause,
                self.frame.size.dimension(axis),
                self.content.size.dimension(axis),
                mask,
                self.kind,
                self.available,
                self.required,
                variants=self.variants,
                transform=self.transform,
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
    limit: LayoutDimension
    demand: LayoutDimension
    contribution: AxisSet
    kind: Literal["extent", "containment", "exception"]
    available_bounds: Bounds | None = None
    required_bounds: Bounds | None = None
    path: tuple[SizeExpression, ...] = ()
    variants: tuple[Hashable, ...] = ()
    transform: Transform = field(default_factory=Transform)

    def __post_init__(self) -> None:
        if self.limit.axis != self.demand.axis:
            raise ValueError("Cannot compare different axes")

    def bound(self, binding: ProposalBinding) -> ConstraintFailure:
        return replace(
            self, limit=self.limit.bound(binding), demand=self.demand.bound(binding)
        )

    @property
    def axis(self) -> Dimension:
        return self.limit.axis

    @property
    def available(self) -> Length:
        return self.limit.value

    @property
    def required(self) -> Length:
        return self.demand.value

    @property
    def available_source(self) -> SizeExpression | None:
        return self.limit.source

    @property
    def required_source(self) -> SizeExpression | None:
        return self.demand.source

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

    def bound(self, binding: ProposalBinding) -> FitAssessment:
        if not self.failures:
            return self
        return replace(self, failures=tuple(f.bound(binding) for f in self.failures))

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


@dataclass(frozen=True)
class FitSummary:
    """Owner and local comparisons shared by live and recorded measurements."""

    owner: ViewIdentity
    geometry: LayoutGeometry | None
    violations: tuple[LayoutViolation, ...] = ()
    exceptions: tuple[ConstraintFailure, ...] = ()

    @cached_property
    def overflow(self) -> AxisSet:
        axes = AxisSet()
        for v in self.violations:
            axes |= v.overflow
        return axes

    @cached_property
    def failures(self) -> tuple[ConstraintFailure, ...]:
        return self.exceptions + tuple(
            f for v in self.violations for f in v.failures(self.owner)
        )

    def projected_violations(
        self, transform: Transform, axes: Axes = "both"
    ) -> tuple[LayoutViolation, ...]:
        """Project each comparison one placement at a time, including reference axes."""
        return tuple(
            projected
            for v in self.violations
            if (projected := v.projected(self.owner, transform, axes)) is not None
        )

    def bound(self, binding: ProposalBinding) -> FitSummary:
        return replace(
            self,
            geometry=self.geometry.bound(binding) if self.geometry else None,
            violations=tuple(v.bound(binding) for v in self.violations),
            exceptions=tuple(f.bound(binding) for f in self.exceptions),
        )

    def fits(self, proposal: ProposedSize, axes: Axes = "both") -> bool:
        return self.geometry is not None and not (
            self.geometry.fitting.exceeds(proposal) | self.overflow
        ).on(axes)

    def assess(self, proposal: ProposedSize, axes: Axes = "both") -> FitAssessment:
        geometry, overflow = self.geometry, self.overflow
        owner, violations = self.owner, self.failures
        mask = AxisSet.of(axes)
        if geometry is None:
            affected = AxisSet()
            for cause in violations:
                affected |= cause.contribution
            return FitAssessment(False, affected, violations)
        exceeded = geometry.fitting.exceeds(proposal) & mask
        affected = exceeded | (overflow & mask)
        causes = [
            replace(c, contribution=c.contribution & mask)
            for c in violations
            if c.contribution & mask
        ]
        for axis in DIMENSIONS:
            if exceeded.on(axis):
                available = proposal.dimension(axis)
                assert available is not None
                failure = ConstraintFailure(
                    owner,
                    owner,
                    available,
                    geometry.size.dimension(axis),
                    AxisSet.of(axis),
                    "extent",
                    required_bounds=geometry.fitting_bounds,
                )
                causes.append(failure)
        return FitAssessment(not affected, affected, tuple(causes))


class LayoutConstraint(Protocol):
    """A local requirement evaluated once when a plan is resolved."""

    def evaluate(
        self,
        available: LayoutRect,
        projected: Callable[[ViewIdentity], LayoutRect],
        /,
    ) -> LayoutViolation | None: ...


@dataclass(frozen=True, init=False)
class FitsWithin:
    """Constrain the projected extent, independently of the placement offset."""

    content: ViewIdentity | LayoutRect
    axes: Axes

    def __init__(
        self, content: Placement | ViewIdentity | LayoutRect, axes: Axes = "both"
    ):
        if not isinstance(content, (ViewIdentity, LayoutRect)):
            content = content.child.view_identity
        object.__setattr__(self, "content", content)
        object.__setattr__(self, "axes", axes)

    def _excess(self, a: LayoutRect, b: LayoutRect) -> AxisSet:
        return b.exceeds(a)

    def evaluate(
        self,
        available: LayoutRect,
        projected: Callable[[ViewIdentity], LayoutRect],
        /,
    ) -> LayoutViolation | None:
        p = self.content
        required = p if isinstance(p, LayoutRect) else projected(p)
        excess = self._excess(available, required).on(self.axes)
        if not excess:
            return None
        return LayoutViolation(
            excess,
            available,
            required,
            subject=None if isinstance(p, LayoutRect) else p,
            kind=self.kind,
        )

    @property
    def kind(self) -> Literal["extent", "containment"]:
        return "extent"


class Contains(FitsWithin):
    """Require the projected fitting rectangle to stay inside the frame."""

    @property
    def kind(self) -> Literal["extent", "containment"]:
        return "containment"

    def _excess(self, frame: LayoutRect, content: LayoutRect) -> AxisSet:
        return frame.outside_axes(content)
