"""Immutable fitting decisions and policy-local collection of measured probes."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Generic, Literal, TypeVar

from ._font_fitting import FontSizeRange, FontSizeSet
from .identity import ViewIdentity
from .layout import (
    Axes,
    AxisSet,
    ConstraintFailure,
    FitAssessment,
    FitMeasurement,
    LayoutChild,
    LayoutDecisions,
    LayoutOverflow,
    LayoutPlan,
    Measurement,
    MeasurementEnvironment,
    Placement,
    ProposedSize,
)
from .units import Length

if TYPE_CHECKING:
    from .inspection.trace import MeasurementRequest


MeasurementPhase = Literal["ideal", "proposed", "fallback", "font"]
_T_co = TypeVar("_T_co", covariant=True)
_Value = TypeVar("_Value")


@dataclass(frozen=True)
class MeasurementProbe:
    phase: MeasurementPhase
    request: MeasurementRequest
    assessment: FitAssessment


@dataclass(frozen=True)
class FitCandidate(Generic[_T_co]):
    """One possible choice and its trials in measurement order."""

    value: _T_co
    probes: tuple[MeasurementProbe, ...]

    def __post_init__(self) -> None:
        if not self.probes:
            raise ValueError("A candidate requires at least one probe")

    @property
    def outcome(self) -> MeasurementProbe:
        return self.probes[-1]

    @property
    def constraints(self) -> tuple[ConstraintFailure, ...]:
        return self.outcome.assessment.constraints

    @property
    def fits(self) -> bool:
        return self.outcome.assessment.fits


@dataclass(frozen=True)
class FitDecision(Generic[_T_co]):
    axes: AxisSet
    candidates: tuple[FitCandidate[_T_co], ...]
    selected_index: int

    def __post_init__(self) -> None:
        if not 0 <= self.selected_index < len(self.candidates):
            raise ValueError("Selected index must refer to a tested candidate")

    def bound(self, proposal: ProposedSize) -> FitDecision[_T_co]:
        """Resolve the local evidence of a shared decision at one placement."""

        def bind(p: MeasurementProbe) -> MeasurementProbe:
            a = p.assessment
            if not a.constraints:
                return p
            return replace(
                p,
                assessment=replace(
                    a, constraints=tuple(c.bound(proposal) for c in a.constraints)
                ),
            )

        return replace(
            self,
            candidates=tuple(
                replace(c, probes=tuple(bind(p) for p in c.probes))
                for c in self.candidates
            ),
        )

    @property
    def selected(self) -> FitCandidate[_T_co]:
        return self.candidates[self.selected_index]

    @property
    def rejected(self) -> tuple[FitCandidate[_T_co], ...]:
        return tuple(
            c for c in self.candidates if c is not self.selected and not c.fits
        )

    @property
    def limiting_candidate(self) -> FitCandidate[_T_co] | None:
        if not self.selected.fits:
            return self.selected
        rejected = self.rejected
        return rejected[-1] if rejected else None

    @property
    def limiting_constraints(self) -> tuple[ConstraintFailure, ...]:
        limit = self.limiting_candidate
        return limit.constraints if limit else ()

    @property
    def limiting_axes(self) -> AxisSet:
        limit = self.limiting_candidate
        return limit.outcome.assessment.limiting_axes if limit else AxisSet()


@dataclass(frozen=True)
class AlternativeFitDecision(FitDecision[ViewIdentity]):
    measurement: FitMeasurement

    @property
    def selected_alternative(self) -> ViewIdentity:
        return self.selected.value


@dataclass(frozen=True)
class LargestFitDecision(FitDecision[_T_co]):
    strategy: Literal["binary", "descending"]
    ranks: tuple[int, ...]

    @property
    def limiting_candidate(self) -> FitCandidate[_T_co] | None:
        if not self.selected.fits:
            return self.selected
        selected = self.ranks[self.selected_index]
        larger = [
            (rank, c)
            for rank, c in zip(self.ranks, self.candidates)
            if rank > selected and not c.fits
        ]
        return min(larger, key=lambda pair: pair[0])[1] if larger else None


@dataclass(frozen=True)
class FontFitDecision(LargestFitDecision[Length]):
    sizes: FontSizeRange | FontSizeSet

    @property
    def selected_size(self) -> Length:
        return self.selected.value


class FitSearch(Generic[_Value]):
    """Collect only the requests a policy explicitly associates with its choices."""

    def __init__(self, proposal: ProposedSize, axes: Axes) -> None:
        self.proposal = proposal
        self.axes = AxisSet.of(axes)
        self._candidates: list[FitCandidate[_Value]] = []

    def observe(
        self, value: _Value, phase: MeasurementPhase
    ) -> Callable[[MeasurementRequest], None]:
        def record(request: MeasurementRequest) -> None:
            probe = MeasurementProbe(
                phase,
                request,
                request._assess(request._input, self.proposal, self.axes),
            )
            if self._candidates and self._candidates[-1].value == value:
                last = self._candidates[-1]
                self._candidates[-1] = replace(last, probes=(*last.probes, probe))
            else:
                self._candidates.append(FitCandidate(value, (probe,)))

        return record

    @property
    def candidates(self) -> tuple[FitCandidate[_Value], ...]:
        return tuple(self._candidates)

    def index(self, value: _Value) -> int:
        return next(i for i, c in enumerate(self._candidates) if c.value == value)


@dataclass(frozen=True)
class FitSelection(Generic[_T_co]):
    """The winning value and live measurement, with optional detached evidence."""

    value: _T_co
    child: LayoutChild
    measurement: Measurement
    decision: FitDecision[object] | None

    def wrapping(self, *, decisions: LayoutDecisions | None = None) -> LayoutPlan:
        return LayoutPlan.wrapping(
            Placement(self.child, self.measurement),
            decisions=decisions or LayoutDecisions(),
            fit=self.decision,
        )


def select_first_fitting(
    candidates: Sequence[LayoutChild],
    proposal: ProposedSize,
    *,
    axes: Axes = "both",
    measurement: FitMeasurement = "proposed",
) -> FitSelection[ViewIdentity]:
    """Prefer the first fitting alternative. Always place the final fallback."""
    if not candidates:
        raise ValueError("At least one alternative is required")
    if measurement not in ("ideal", "proposed"):
        raise ValueError("Expected ideal or proposed measurement")
    search = FitSearch[ViewIdentity](proposal, axes)
    ideal = proposal.ideal(axes) if measurement == "ideal" else None
    for child in candidates[:-1]:
        try:
            if ideal is not None:
                trial = child.measure(
                    ideal, observe=search.observe(child.view_identity, "ideal")
                )
                if not trial.fits(proposal, axes):
                    continue
            measured = child.measure(
                proposal, observe=search.observe(child.view_identity, "proposed")
            )
        except LayoutOverflow:
            continue
        if measured.fits(proposal, axes):
            break
    else:
        child = candidates[-1]
        measured = child.measure(
            proposal, observe=search.observe(child.view_identity, "fallback")
        )
    decision = None
    if search.candidates:
        decision = AlternativeFitDecision(
            search.axes,
            search.candidates,
            search.index(child.view_identity),
            measurement,
        )
    return FitSelection(child.view_identity, child, measured, decision)


def _largest_index(
    count: int,
    probe: Callable[[int], Measurement],
    proposal: ProposedSize,
    axes: Axes,
    *,
    monotone: bool,
) -> tuple[int, Measurement]:
    last = count - 1

    def candidate(index: int) -> Measurement | None:
        try:
            plan = probe(index)
        except LayoutOverflow:
            return None
        return plan if plan.fits(proposal, axes) else None

    if last:
        largest = candidate(last)
        if largest is not None:
            return last, largest
    if not monotone:
        # Wrapping, alternative selection and user layouts can create
        # multiple disjoint intervals of feasible sizes.
        for index in range(last - 1, 0, -1):
            trial = candidate(index)
            if trial is not None:
                return index, trial
    # A failing minimum must retain its normal bounds or diagnostic.
    low = 0
    best = probe(low)
    if monotone and best.fits(proposal, axes):
        high = last
        while high - low > 1:
            mid = (low + high) // 2
            trial = candidate(mid)
            if trial is None:
                high = mid
            else:
                low, best = mid, trial
    return low, best


def select_largest_fitting(
    candidates: Sequence[_Value],
    child: LayoutChild,
    proposal: ProposedSize,
    *,
    axes: Axes = "both",
    propose: Callable[[_Value], ProposedSize] | None = None,
    environment: Callable[[_Value], MeasurementEnvironment] | None = None,
    monotone: bool = False,
) -> FitSelection[_Value]:
    """Try a domain in ascending preference order, with its first item as fallback.

    Binary search requires monotone fit. By default visit candidates from the
    highest rank downward, stopping on the first success.
    """
    if not candidates:
        raise ValueError("At least one candidate is required")
    search = FitSearch[int](proposal, axes)
    phase: MeasurementPhase = (
        "font" if isinstance(candidates, (FontSizeRange, FontSizeSet)) else "proposed"
    )

    def probe(index: int) -> Measurement:
        value = candidates[index]
        return child.measure(
            propose(value) if propose else proposal,
            environment=environment(value) if environment else None,
            observe=search.observe(index, phase),
        )

    index, measured = _largest_index(
        len(candidates), probe, proposal, axes, monotone=monotone
    )
    decision: FitDecision[object] | None = None
    if search.candidates:
        ranks = tuple(c.value for c in search.candidates)
        selected = search.index(index)
        strategy: Literal["binary", "descending"] = (
            "binary" if monotone else "descending"
        )
        if isinstance(candidates, (FontSizeRange, FontSizeSet)):
            decision = FontFitDecision(
                search.axes,
                tuple(
                    FitCandidate(candidates[c.value], c.probes)
                    for c in search.candidates
                ),
                selected,
                strategy,
                ranks,
                candidates,
            )
        else:
            decision = LargestFitDecision(
                search.axes,
                tuple(
                    FitCandidate(candidates[c.value], c.probes)
                    for c in search.candidates
                ),
                selected,
                strategy,
                ranks,
            )
    return FitSelection(candidates[index], child, measured, decision)
