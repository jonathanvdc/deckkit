"""Immutable fitting decisions and policy-local collection of measured probes."""

from __future__ import annotations

from collections.abc import Callable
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
class FontFitDecision(FitDecision[Length]):
    sizes: FontSizeRange | FontSizeSet
    strategy: Literal["binary", "descending"]

    @property
    def selected_size(self) -> Length:
        return self.selected.value

    @property
    def limiting_candidate(self) -> FitCandidate[Length] | None:
        if not self.selected.fits:
            return self.selected
        return min(
            (c for c in self.rejected if c.value > self.selected_size),
            key=lambda c: c.value,
            default=None,
        )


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
                phase, request, request.assess(self.proposal, self.axes)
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
