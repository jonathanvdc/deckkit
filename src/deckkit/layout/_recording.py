"""Mutable bookkeeping scoped to one traced layout pass."""

from __future__ import annotations

from dataclasses import replace
from typing import cast

from ..fitting import FitDecision
from ..identity import RootSegment, ViewIdentity
from ..units import Length
from .axes import DIMENSIONS, AxisSet
from .constraints import ConstraintFailure
from .dimensions import LayoutDimension
from .engine import _Child
from .evidence import (
    EnvironmentOverride,
    MeasurementFailure,
    MeasurementRequest,
    MeasurementResult,
    OpaqueValue,
    SnapshotValue,
    _MeasurementRef,
)
from .measurement import LayoutContext, LayoutOverflow
from .plans import LayoutPlan
from .proposals import ProposedSize


def _snapshot(value: object) -> SnapshotValue:
    # A subclass of an immutable scalar can still hold arbitrary state.
    if value is None or type(value) in (bool, int, float, str, Length, ViewIdentity):
        return cast("SnapshotValue", value)
    return OpaqueValue(type(value).__name__)


def _detach(decision: FitDecision[object] | None) -> FitDecision[object] | None:
    if decision is None:
        return None
    return replace(
        decision,
        candidates=tuple(
            replace(c, value=_snapshot(c.value)) for c in decision.candidates
        ),
    )


class TraceRecorder:
    def __init__(self) -> None:
        self._records: list[MeasurementRequest | None] = []
        self._stack: list[tuple[int, ProposedSize, ProposedSize]] = []
        self._scope = object()

    def _record(self, index: int) -> MeasurementRequest:
        attempt = self._records[index]
        assert attempt is not None
        return attempt

    def begin(self, proposal: ProposedSize) -> _MeasurementRef:
        index = len(self._records)
        parent, offer = self._stack[-1][:2] if self._stack else (None, None)
        self._records.append(None)
        local = proposal._input("canvas" if parent is None else "proposal")
        self._stack.append((index, local._bound(offer), local))
        return _MeasurementRef(self._scope, index, parent)

    def complete(
        self,
        reference: _MeasurementRef,
        child: _Child,
        context: LayoutContext,
        result: LayoutPlan | None,
        error: LayoutOverflow | None,
        cached: MeasurementResult | None,
    ) -> MeasurementRequest:
        index, offer, original = self._stack.pop()
        assert reference.index == index and reference.scope is self._scope
        failure = (
            MeasurementFailure(error.identity, error.available, error.required)
            if error
            else None
        )
        segment = child.view_identity.segments[-1]
        assert not isinstance(segment, RootSegment)
        environment = tuple(
            EnvironmentOverride(
                key.name,
                type(value).__name__,
                _snapshot(value),
                child.capabilities.reads(key),
            )
            for key, value in sorted(
                context.environment._values, key=lambda pair: pair[0].name
            )
        )
        computed = (
            cached
            if cached is not None
            else self._result(index, child, result, failure)
        )
        self._records[index] = MeasurementRequest(
            index,
            reference.parent,
            child.view_identity,
            child.node.metadata.key,
            segment.view_type,
            type(child.node.layout),
            child.role,
            offer,
            environment,
            computed,
            original,
        )

        return self._record(index)

    def _result(
        self,
        index: int,
        child: _Child,
        result: LayoutPlan | None,
        failure: MeasurementFailure | None,
    ) -> MeasurementResult:
        violations: tuple[ConstraintFailure, ...] = ()
        if result and result.overflow:
            violations = result.failures(child.view_identity)
        elif failure:
            origin = child.view_identity
            if failure.identity != child.identity:
                origin = next(
                    (
                        r.identity
                        for r in reversed(self._records[index + 1 :])
                        if r and str(r.identity) == failure.identity
                    ),
                    origin,
                )
            violations = tuple(
                ConstraintFailure(
                    origin,
                    origin,
                    LayoutDimension(DIMENSIONS[i], failure.available[i]),
                    LayoutDimension(DIMENSIONS[i], required),
                    AxisSet(i == 0, i == 1),
                    "exception",
                )
                for i, required in enumerate(failure.required)
                if required is not None
            )
        return MeasurementResult(
            index,
            result.geometry if result else None,
            result.overflow if result else AxisSet(),
            failure=failure,
            violations=violations,
            fit=_detach(result.fit) if result else None,
            decisions=result.decisions if result else None,
        )

    def finish(self) -> tuple[MeasurementRequest, ...]:
        assert not self._stack
        return tuple(self._record(i) for i in range(len(self._records)))
