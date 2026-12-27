"""Detached evidence from a single layout pass, in measurement request order."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Union

from ..identity import ViewIdentity
from ..units import Length
from .axes import Axes, AxisSet
from .constraints import ConstraintFailure, FitAssessment, assess_fit
from .geometry import LayoutGeometry
from .measurement import ChildRole, Layout
from .placement import LayoutDecisions
from .proposals import (
    ProposedSize,
)
from .provenance import SizeDerivation

if TYPE_CHECKING:
    from ..fitting import FitDecision
    from ..views import View


@dataclass(frozen=True)
class _MeasurementRef:
    """A producing request in exactly one layout pass."""

    scope: object
    index: int
    parent: int | None


@dataclass(frozen=True)
class MeasurementFailure:
    """An overflow raised during a probe and caught by a layout policy."""

    identity: str | None
    available: tuple[Length, Length]
    required: tuple[Length | None, Length | None]


@dataclass(frozen=True)
class OpaqueValue:
    """Type information retained in place of an arbitrary live object."""

    type_name: str


SnapshotValue = Union[bool, int, float, str, Length, ViewIdentity, None, OpaqueValue]


@dataclass(frozen=True)
class EnvironmentOverride:
    """Safe snapshot of a named input. Opaque objects retain only their type name."""

    name: str
    type_name: str
    value: SnapshotValue
    relevant: bool


@dataclass(frozen=True)
class MeasurementResult:
    """One computation. Reuse of its plan shares this detached result."""

    origin: int
    geometry: LayoutGeometry | None
    overflow: AxisSet
    failure: MeasurementFailure | None = None
    violations: tuple[ConstraintFailure, ...] = ()
    fit: FitDecision[object] | None = None
    decisions: LayoutDecisions | None = None

    @property
    def sizing(self) -> SizeDerivation | None:
        return self.geometry.sizing if self.geometry else None


@dataclass(frozen=True)
class MeasurementRequest:
    """One request, including cache hits. Indices are local to this scene."""

    index: int
    parent: int | None
    identity: ViewIdentity
    key: str | None
    view_type: type[View]
    layout_type: type[Layout]
    role: ChildRole
    proposal: ProposedSize
    environment: tuple[EnvironmentOverride, ...]
    result: MeasurementResult
    _input: ProposedSize = field(repr=False, compare=False)

    @property
    def sizing(self) -> SizeDerivation | None:
        return (
            self.proposal.binding.sizing(self.result.sizing)
            if self.result.sizing
            else None
        )

    @property
    def cached_from(self) -> int | None:
        return self.result.origin if self.result.origin != self.index else None

    @property
    def constraints(self) -> tuple[ConstraintFailure, ...]:
        return self.constraints_for(self.proposal)

    def constraints_for(
        self, proposal: ProposedSize, axes: Axes = "both"
    ) -> tuple[ConstraintFailure, ...]:
        """Apply a fit test to recorded geometry, including ideal-size probes."""
        return self.assess(proposal, axes).constraints

    def probe(self, proposal: ProposedSize, axes: Axes) -> FitAssessment:
        """Keep the test relative to the search's input for later reuse."""
        return self.assess(proposal, axes, measured=self._input)

    def assess(
        self,
        proposal: ProposedSize,
        axes: Axes = "both",
        *,
        measured: ProposedSize | None = None,
    ) -> FitAssessment:
        binding = (measured or self.proposal).binding
        return assess_fit(
            self.result.geometry,
            self.result.overflow,
            proposal,
            axes,
            self.identity,
            tuple(binding.failure(v) for v in self.result.violations),
            binding.sizing(self.result.sizing) if self.result.sizing else None,
        )

    @property
    def cache_hit(self) -> bool:
        return self.cached_from is not None
