"""Mutable bookkeeping scoped to one traced layout pass."""

from __future__ import annotations

from collections.abc import Callable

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
)


class TraceRecorder:
    def __init__(self) -> None:
        self._records: list[MeasurementRequest | None] = []
        self._stack: list[int] = []

    def request_for(self, measurement: Measurement) -> MeasurementRequest | None:
        return (
            self._record(measurement._trace_id)
            if measurement._trace_id is not None
            else None
        )

    def _record(self, index: int) -> MeasurementRequest:
        attempt = self._records[index]
        assert attempt is not None
        return attempt

    def measure(
        self,
        child: _Child,
        proposal: ProposedSize,
        context: LayoutContext,
        observe: Callable[[MeasurementRequest], None] | None,
    ) -> Measurement:
        index = len(self._records)
        parent = self._stack[-1] if self._stack else None
        self._records.append(None)
        self._stack.append(index)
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
            self._complete(index, parent, child, proposal, context, result, failure)
            if observe is not None and (result or failure):
                observe(self._record(index))

    def _complete(
        self,
        index: int,
        parent: int | None,
        child: _Child,
        proposal: ProposedSize,
        context: LayoutContext,
        result: Measurement | None,
        failure: MeasurementFailure | None,
    ) -> None:
        segment = child.view_identity.segments[-1]
        assert not isinstance(segment, RootSegment)
        source = result._trace_id if result is not None else None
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
            self._record(source).result
            if source is not None and source != index
            else self._result(index, child, result, failure)
        )
        self._records[index] = MeasurementRequest(
            index,
            parent,
            child.view_identity,
            child.node.metadata.key,
            segment.view_type,
            type(child.node.layout),
            child.role,
            proposal,
            environment,
            computed,
        )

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
            result.geometry if result else None,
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
