"""Immutable fitting decisions and policy-local collection of measured probes."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Generic, Literal, Protocol, TypeVar

from .identity import ViewIdentity
from .layout import (
    Axes,
    AxisSet,
    ConstraintFailure,
    FitAssessment,
    FitMeasurement,
    LayoutChild,
    LayoutDecisions,
    LayoutPlan,
    LayoutRejection,
    Measurement,
    MeasurementEnvironment,
    ProposedSize,
)
from .layout.evidence import snapshot_value

if TYPE_CHECKING:
    from .layout.evidence import MeasurementRequest
    from .layout.provenance import ProposalBinding


MeasurementPhase = Literal["ideal", "proposed", "fallback", "font"]
_T_co = TypeVar("_T_co", covariant=True)
_Value = TypeVar("_Value")


@dataclass(frozen=True)
class MeasurementProbe:
    phase: MeasurementPhase
    request: MeasurementRequest
    assessment: FitAssessment

    def detached(self) -> MeasurementProbe:
        if type(self) is MeasurementProbe:
            return self
        return MeasurementProbe(self.phase, self.request, self.assessment)

    def bound(self, binding: ProposalBinding) -> MeasurementProbe:
        return replace(self, assessment=self.assessment.bound(binding))


@dataclass(frozen=True)
class FitCandidate(Generic[_T_co]):
    """One possible choice and its trials in measurement order."""

    value: _T_co
    probes: tuple[MeasurementProbe, ...]

    def __post_init__(self) -> None:
        if not self.probes:
            raise ValueError("A candidate requires at least one probe")

    def bound(self, binding: ProposalBinding) -> FitCandidate[_T_co]:
        return replace(self, probes=tuple(p.bound(binding) for p in self.probes))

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

    def _has_snapshot_values(self) -> bool:
        return all(
            type(c) is FitCandidate
            and snapshot_value(c.value) is c.value
            and all(type(p) is MeasurementProbe for p in c.probes)
            for c in self.candidates
        )

    def _detached_candidates(self) -> tuple[FitCandidate[object], ...]:
        return tuple(
            FitCandidate(snapshot_value(c.value), tuple(p.detached() for p in c.probes))
            for c in self.candidates
        )

    def detached(self) -> FitDecision[object]:
        """Project into inspection data without retaining custom policy fields."""
        return FitDecision(self.axes, self._detached_candidates(), self.selected_index)

    def bound(self, binding: ProposalBinding) -> FitDecision[_T_co]:
        return replace(
            self, candidates=tuple(c.bound(binding) for c in self.candidates)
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

    def detached(self) -> FitDecision[object]:
        if type(self) is AlternativeFitDecision and self._has_snapshot_values():
            return self
        return super().detached()

    @property
    def selected_alternative(self) -> ViewIdentity:
        return self.selected.value


@dataclass(frozen=True)
class LargestFitDecision(FitDecision[_T_co]):
    strategy: str
    ranks: tuple[int, ...]

    def detached(self) -> LargestFitDecision[object]:
        return LargestFitDecision(
            self.axes,
            self._detached_candidates(),
            self.selected_index,
            self.strategy,
            self.ranks,
        )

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
                request.probe(self.proposal, self.axes),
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
    measurement: Measurement
    decision: FitDecision[object] | None

    @property
    def child(self) -> LayoutChild:
        return self.measurement.child

    def wrapping(self, *, decisions: LayoutDecisions | None = None) -> LayoutPlan:
        return LayoutPlan.wrapping(
            self.measurement.place(),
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
        if ideal is not None:
            trial = child.probe(
                ideal, observe=search.observe(child.view_identity, "ideal")
            )
            if isinstance(trial, LayoutRejection) or not trial.fits(proposal, axes):
                continue
        attempt = child.probe(
            proposal, observe=search.observe(child.view_identity, "proposed")
        )
        if isinstance(attempt, LayoutRejection):
            continue
        measured = attempt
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
    return FitSelection(child.view_identity, measured, decision)


class SearchStrategy(Protocol):
    """Return a tested rank, using rank zero as the fallback."""

    @property
    def name(self) -> str: ...
    def select(self, count: int, fits: Callable[[int], bool]) -> int: ...


class DescendingSearch:
    """Search arbitrary, possibly disjoint fitting intervals."""

    name = "descending"

    def select(self, count: int, fits: Callable[[int], bool]) -> int:
        for index in reversed(range(count)):
            if fits(index):
                return index
        return 0


class BinarySearch:
    """Requires every smaller rank to fit whenever a rank fits."""

    name = "binary"

    def select(self, count: int, fits: Callable[[int], bool]) -> int:
        low, high = 0, count - 1
        if fits(high):
            return high
        if not high or not fits(low):
            return low
        while high - low > 1:
            mid = (low + high) // 2
            if fits(mid):
                low = mid
            else:
                high = mid
        return low


@dataclass(frozen=True)
class _RankedTrial(Generic[_Value]):
    value: _Value
    result: Measurement | LayoutRejection
    fits: bool


def select_largest_fitting(
    candidates: Sequence[_Value],
    child: LayoutChild,
    proposal: ProposedSize,
    *,
    axes: Axes = "both",
    propose: Callable[[_Value], ProposedSize] | None = None,
    environment: Callable[[_Value], MeasurementEnvironment] | None = None,
    strategy: SearchStrategy | None = None,
    phase: MeasurementPhase = "proposed",
    describe: Callable[[LargestFitDecision[_Value]], FitDecision[object]] | None = None,
) -> FitSelection[_Value]:
    """Try a domain in ascending preference order, with its first item as fallback.

    Binary search requires monotone fit. By default visit candidates from the
    highest rank downward, stopping on the first success.
    """
    count = len(candidates)
    if count == 0:
        raise ValueError("At least one candidate is required")
    if strategy is None:
        strategy = DescendingSearch()
    search = FitSearch[int](proposal, axes)
    trials: dict[int, _RankedTrial[_Value]] = {}

    def fits(index: int) -> bool:
        if not 0 <= index < count:
            raise IndexError("Search rank outside candidate domain")
        if index not in trials:
            value = candidates[index]
            offer = propose(value) if propose else proposal
            inputs = environment(value) if environment else None
            result = child.probe(
                offer, environment=inputs, observe=search.observe(index, phase)
            )
            trials[index] = _RankedTrial(
                value,
                result,
                isinstance(result, Measurement) and result.fits(proposal, axes),
            )
        return trials[index].fits

    index = strategy.select(count, fits)
    selected = trials.get(index)
    if selected is None or (index and not selected.fits):
        raise ValueError("Strategy must select a tested fit or the measured fallback")
    measured = selected.result
    if isinstance(measured, LayoutRejection):
        raise measured.exception()
    decision: FitDecision[object] | None = None
    if search.candidates:
        tested = LargestFitDecision(
            search.axes,
            tuple(
                FitCandidate(trials[c.value].value, c.probes) for c in search.candidates
            ),
            search.index(index),
            strategy.name,
            tuple(c.value for c in search.candidates),
        )
        decision = describe(tested) if describe else tested
    return FitSelection(selected.value, measured, decision)
