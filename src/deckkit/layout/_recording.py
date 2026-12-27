"""Mutable bookkeeping scoped to one traced layout pass."""

from __future__ import annotations

from dataclasses import dataclass

from .constraints import FitSummary
from .evidence import (
    EnvironmentOverride,
    MeasurementRequest,
    MeasurementResult,
    snapshot_value,
)
from .measurement import LayoutChild, LayoutContext, LayoutRejection
from .plans import LayoutResult
from .proposals import ProposedSize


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
        result: LayoutResult | LayoutRejection | None,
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
                snapshot_value(value),
                child.dependencies.reads(key),
            )
            for key, value in sorted(
                context.environment._values, key=lambda pair: pair[0].name
            )
        )
        computed = cached if cached is not None else self._result(index, child, result)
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
        result: LayoutResult | LayoutRejection | None,
    ) -> MeasurementResult:
        if isinstance(result, LayoutResult):
            return MeasurementResult(
                index,
                result.summary,
                fit=result.fit.detached() if result.fit is not None else None,
                decisions=result.decisions.detached(),
            )
        owner = child.view_identity
        failures = result.failures(owner) if result is not None else ()
        return MeasurementResult(index, FitSummary(owner, None, exceptions=failures))

    def finish(self) -> tuple[MeasurementRequest, ...]:
        assert not self._stack
        return tuple(self._record(i) for i in range(len(self._records)))
