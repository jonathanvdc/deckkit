"""Mutable bookkeeping scoped to one traced layout pass."""

from __future__ import annotations

from ..identity import RootSegment
from ..layout import (
    AxisSet,
    ConstraintFailure,
    LayoutContext,
    LayoutOverflow,
    Measurement,
    ProposedSize,
    _Child,
)
from ..units import Length
from .trace import (
    EnvironmentOverride,
    MeasurementFailure,
    MeasurementRequest,
    MeasurementResult,
    MeasurementTrace,
    _MeasurementRef,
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
        self._stack.append((index, proposal._bound(offer), proposal))
        return _MeasurementRef(self._scope, index, parent)

    def complete(
        self,
        reference: _MeasurementRef,
        child: _Child,
        context: LayoutContext,
        result: Measurement | None,
        error: LayoutOverflow | None,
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
        source = result._request if result else None
        environment = tuple(
            EnvironmentOverride(
                key.name,
                type(value).__name__,
                value
                if isinstance(value, (int, float, str, Length))
                and type(value) in (bool, int, float, str, Length)
                else None,
                child.capabilities.reads(key),
            )
            for key, value in sorted(
                context.environment._values, key=lambda pair: pair[0].name
            )
        )
        computed = (
            source.result
            if source is not None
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
        result: Measurement | None,
        failure: MeasurementFailure | None,
    ) -> MeasurementResult:
        violations: tuple[ConstraintFailure, ...] = ()
        if result and result.plan.overflow:
            violations = result.plan.failures(child.view_identity)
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
                    "width" if i == 0 else "height",
                    failure.available[i],
                    required,
                    AxisSet(i == 0, i == 1),
                    "exception",
                )
                for i, required in enumerate(failure.required)
                if required is not None
            )
        return MeasurementResult(
            index,
            result.plan.geometry if result else None,
            result.plan.overflow if result else AxisSet(),
            failure=failure,
            violations=violations,
            fit=result.plan.fit if result else None,
            sizing=result.plan.sizing if result else None,
            decisions=result.plan.decisions if result else None,
        )

    def finish(self) -> MeasurementTrace:
        assert not self._stack
        return MeasurementTrace(
            tuple(self._record(i) for i in range(len(self._records)))
        )
