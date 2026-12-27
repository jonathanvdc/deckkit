"""Mutable bookkeeping scoped to one traced layout pass."""

from __future__ import annotations

from ..identity import RootSegment
from ..layout import (
    LayoutContext,
    LayoutOverflow,
    Measurement,
    Overflow,
    ProposedSize,
    _Child,
)
from .trace import MeasurementAttempt, MeasurementFailure, MeasurementTrace


class TraceRecorder:
    def __init__(self) -> None:
        self._records: list[MeasurementAttempt | None] = []
        self._stack: list[int] = []

    def measure(
        self, child: _Child, proposal: ProposedSize, context: LayoutContext
    ) -> Measurement:
        index = len(self._records)
        parent = self._stack[-1] if self._stack else None
        self._records.append(None)
        self._stack.append(index)
        segment = child.view_identity.segments[-1]
        assert not isinstance(segment, RootSegment)
        result = None
        failure = None
        try:
            result = child._measure(proposal, context, index)
            return result
        except LayoutOverflow as exc:
            failure = MeasurementFailure(exc.identity, exc.available, exc.required)
            raise
        finally:
            self._stack.pop()
            source = result._trace_id if result is not None else None
            self._records[index] = MeasurementAttempt(
                index,
                parent,
                child.view_identity,
                child.node.metadata.key,
                segment.view_type,
                type(child.node.layout),
                child.role,
                proposal,
                result.geometry if result else None,
                result.plan.overflow if result else Overflow(),
                source if source != index else None,
                failure,
            )

    def finish(self) -> MeasurementTrace:
        assert not self._stack
        return MeasurementTrace(tuple(r for r in self._records if r is not None))
