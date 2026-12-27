"""Mutable bookkeeping scoped to one traced layout pass."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import cast

from ..fitting import FitDecision
from ..identity import ViewIdentity
from ..units import Length
from .constraints import FitSummary
from .evidence import (
    EnvironmentOverride,
    MeasurementRequest,
    MeasurementResult,
    OpaqueValue,
    SnapshotValue,
)
from .measurement import LayoutChild, LayoutContext, LayoutOverflow
from .plans import LayoutResult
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


@dataclass(frozen=True)
class _PendingRequest:
    index: int
    parent: int | None
    local_proposal: ProposedSize
    proposal: ProposedSize


class TraceRecorder:
    def __init__(self) -> None:
        self._records: list[MeasurementRequest | None] = []
        self._stack: list[_PendingRequest] = []

    def _record(self, index: int) -> MeasurementRequest:
        attempt = self._records[index]
        assert attempt is not None
        return attempt

    def begin(self, proposal: ProposedSize) -> _PendingRequest:
        parent = self._stack[-1] if self._stack else None
        local = proposal._input("canvas" if parent is None else "proposal")
        pending = _PendingRequest(
            len(self._records),
            parent.index if parent else None,
            local,
            local._bound(parent.proposal if parent else None),
        )
        self._records.append(None)
        self._stack.append(pending)
        return pending

    def complete(
        self,
        pending: _PendingRequest,
        child: LayoutChild,
        context: LayoutContext,
        result: LayoutResult | None,
        error: LayoutOverflow | None,
        cached: MeasurementResult | None,
    ) -> MeasurementRequest:
        current = self._stack.pop()
        assert current is pending
        index = pending.index
        occurrence = child.occurrence
        environment = tuple(
            EnvironmentOverride(
                key.name,
                type(value).__name__,
                _snapshot(value),
                child.dependencies.reads(key),
            )
            for key, value in sorted(
                context.environment._values, key=lambda pair: pair[0].name
            )
        )
        computed = (
            cached if cached is not None else self._result(index, child, result, error)
        )
        self._records[index] = MeasurementRequest(
            index,
            pending.parent,
            child.view_identity,
            occurrence.key,
            occurrence.view_type,
            occurrence.layout_type,
            occurrence.role,
            pending.proposal,
            environment,
            computed,
            pending.local_proposal,
        )

        return self._record(index)

    def _result(
        self,
        index: int,
        child: LayoutChild,
        result: LayoutResult | None,
        failure: LayoutOverflow | None,
    ) -> MeasurementResult:
        owner = child.view_identity
        return MeasurementResult(
            index,
            result.summary
            if result
            else FitSummary(
                owner, None, exceptions=failure.failures(owner) if failure else ()
            ),
            fit=_detach(result.fit) if result else None,
            decisions=result.decisions if result else None,
        )

    def finish(self) -> tuple[MeasurementRequest, ...]:
        assert not self._stack
        return tuple(self._record(i) for i in range(len(self._records)))
