"""Detached evidence from a single layout pass, in measurement request order."""

from __future__ import annotations

from collections.abc import Callable, Hashable, Iterator
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Literal, TypedDict

from typing_extensions import Unpack

from ..identity import ViewIdentity
from ..layout import (
    Axes,
    AxisSet,
    ChildRole,
    ConstraintFailure,
    FitAssessment,
    Layout,
    LayoutDecisions,
    LayoutGeometry,
    ProposedSize,
    assess_fit,
)
from ..units import Length, pt
from .queries import Query

if TYPE_CHECKING:
    from ..views import View


@dataclass(frozen=True)
class SizingInput:
    """A measured input controlling a fitting extent, including ties on either axis."""

    measurement: MeasurementAttempt
    controls: AxisSet
    variant: Hashable | None = None
    has_variant: bool = False


@dataclass(frozen=True)
class MeasurementFailure:
    """An overflow raised during a probe and caught by a layout policy."""

    identity: str | None
    available: tuple[Length, Length]
    required: tuple[Length | None, Length | None]


@dataclass(frozen=True)
class MeasurementAttempt:
    """One request, including cache hits. Indices are local to this scene."""

    index: int
    parent: int | None
    identity: ViewIdentity
    key: str | None
    view_type: type[View]
    layout_type: type[Layout]
    role: ChildRole
    proposal: ProposedSize
    geometry: LayoutGeometry | None
    overflow: AxisSet
    cached_from: int | None = None
    failure: MeasurementFailure | None = None
    violations: tuple[ConstraintFailure, ...] = ()
    sizing: tuple[SizingInput, ...] = ()
    fit: FitExplanation | None = None
    decisions: LayoutDecisions | None = None

    @property
    def constraints(self) -> tuple[ConstraintFailure, ...]:
        return self.constraints_for(self.proposal)

    def constraints_for(
        self, proposal: ProposedSize, axes: Axes = "both"
    ) -> tuple[ConstraintFailure, ...]:
        """Apply a fit test to recorded geometry, including ideal-size probes."""
        return self.assess(proposal, axes).constraints

    def assess(self, proposal: ProposedSize, axes: Axes = "both") -> FitAssessment:
        assessment = assess_fit(
            self.geometry, self.overflow, proposal, axes, self.identity, self.violations
        )
        if not self.sizing:
            return assessment
        failures: list[ConstraintFailure] = []
        for c in assessment.constraints:
            items = [
                s
                for s in self.sizing
                if c.kind == "extent"
                and c.available_bounds is None
                and s.controls.on(c.axis)
            ]
            if items:
                failures.extend(
                    replace(c, source=s.measurement.identity, sizing=s) for s in items
                )
            else:
                failures.append(c)
        return replace(assessment, constraints=tuple(failures))

    @property
    def cache_hit(self) -> bool:
        return self.cached_from is not None


ProbePhase = Literal["ideal", "proposed", "fallback", "font"]
SearchStrategy = Literal["first-fit", "binary", "descending"]


@dataclass(frozen=True)
class FitCandidate:
    """A real probe tested against the fitting policy's outer proposal."""

    phase: ProbePhase
    measurement: MeasurementAttempt
    constraints: tuple[ConstraintFailure, ...]
    selected: bool
    font_size: Length | None = None

    @property
    def fits(self) -> bool:
        return self.measurement.failure is None and not self.constraints


@dataclass(frozen=True)
class FitExplanation:
    axes: Axes
    candidates: tuple[FitCandidate, ...]
    strategy: SearchStrategy = "first-fit"
    minimum: Length | None = None
    maximum: Length | None = None

    @property
    def selected(self) -> FitCandidate:
        return next(c for c in self.candidates if c.selected)

    @property
    def rejected(self) -> tuple[FitCandidate, ...]:
        return tuple(c for c in self.candidates if not c.selected and not c.fits)

    @property
    def limiting_candidate(self) -> FitCandidate | None:
        """Use the next larger tested size, or the previous alternative."""
        selected = self.selected
        if not selected.fits:
            return selected
        rejected = self.rejected
        if not rejected:
            return None
        if selected.font_size is not None:
            larger = [
                c
                for c in rejected
                if c.font_size is not None and c.font_size > selected.font_size
            ]
            return min(larger, key=lambda c: c.font_size or pt(0), default=None)
        return rejected[-1]

    @property
    def limiting_constraints(self) -> tuple[ConstraintFailure, ...]:
        candidate = self.limiting_candidate
        return candidate.constraints if candidate else ()

    @property
    def limiting_axes(self) -> AxisSet:
        result = AxisSet()
        for c in self.limiting_constraints:
            result |= (
                c.contribution
                if c.kind == "exception"
                else c.contribution.on(self.axes)
            )
        return result


class _Filters(TypedDict, total=False):
    key: str | int
    identity: ViewIdentity
    view_type: type[object]
    layout_type: type[object]
    role: ChildRole
    cache_hit: bool
    where: Callable[[MeasurementAttempt], bool]


@dataclass(frozen=True)
class MeasurementTrace(Query[MeasurementAttempt]):
    attempts: tuple[MeasurementAttempt, ...]

    def walk(self) -> Iterator[MeasurementAttempt]:
        return iter(self.attempts)

    def children(self, attempt: MeasurementAttempt) -> tuple[MeasurementAttempt, ...]:
        """Requests issued directly by this call. Cache hits have no children."""
        if (
            not 0 <= attempt.index < len(self.attempts)
            or self.attempts[attempt.index] is not attempt
        ):
            raise ValueError("Measurement does not belong to this trace")
        return tuple(a for a in self.attempts if a.parent == attempt.index)

    def find_all(
        self,
        *,
        key: str | int | None = None,
        identity: ViewIdentity | None = None,
        view_type: type[object] | None = None,
        layout_type: type[object] | None = None,
        role: ChildRole | None = None,
        cache_hit: bool | None = None,
        where: Callable[[MeasurementAttempt], bool] | None = None,
    ) -> tuple[MeasurementAttempt, ...]:
        return self._select(
            lambda a: (
                (key is None or a.key == str(key))
                and (identity is None or a.identity == identity)
                and (view_type is None or issubclass(a.view_type, view_type))
                and (layout_type is None or issubclass(a.layout_type, layout_type))
                and (role is None or a.role is role)
                and (cache_hit is None or a.cache_hit == cache_hit)
            ),
            where,
        )

    def find(self, **filters: Unpack[_Filters]) -> MeasurementAttempt:
        return self._one(self.find_all(**filters), filters)
