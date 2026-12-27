"""Mutable bookkeeping scoped to one traced layout pass."""

from __future__ import annotations

from dataclasses import replace

from ..identity import RootSegment, ViewIdentity
from ..layout import (
    LayoutContext,
    LayoutOverflow,
    LayoutPlan,
    Measurement,
    Overflow,
    ProposedSize,
    _Child,
)
from .trace import (
    FitConstraint,
    MeasurementAttempt,
    MeasurementFailure,
    MeasurementTrace,
)


class TraceRecorder:
    def __init__(self) -> None:
        self._records: list[MeasurementAttempt | None] = []
        self._stack: list[int] = []

    def _record(self, index: int) -> MeasurementAttempt:
        attempt = self._records[index]
        assert attempt is not None
        return attempt

    def _violations(
        self, owner: ViewIdentity, plan: LayoutPlan
    ) -> tuple[FitConstraint, ...]:
        findings = []
        for v in plan.violations:
            source = v.subject or v.source or owner
            a, b = v.available, v.required
            if v.axes.width:
                findings.append(
                    FitConstraint(
                        v.source or owner,
                        source,
                        "width",
                        a.width,
                        b.width,
                        Overflow(width=True).rotated(v.transform.angle)
                        if v.contribution is None
                        else v.contribution,
                        "violation",
                        b.x - a.x,
                    )
                )
            if v.axes.height:
                findings.append(
                    FitConstraint(
                        v.source or owner,
                        source,
                        "height",
                        a.height,
                        b.height,
                        Overflow(height=True).rotated(v.transform.angle)
                        if v.contribution is None
                        else v.contribution,
                        "violation",
                        b.y - a.y,
                    )
                )
        for p in plan.placements:
            if not p.contributes_to_fit or not p.plan.overflow:
                continue
            index = p.measurement._trace_id
            failures = (
                self._record(index).violations
                if index is not None
                else self._violations(p.child.view_identity, p.plan)
            )
            for cause in failures:
                findings.append(
                    replace(cause, contribution=cause.contribution.rotated(p.rotation))
                    if p.rotation
                    else cause
                )
        return tuple(findings)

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
            violations: tuple[FitConstraint, ...] = ()
            if source is not None and source != index:
                violations = self._record(source).violations
            elif result and result.plan.overflow:
                violations = self._violations(child.view_identity, result.plan)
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
                    FitConstraint(
                        origin,
                        origin,
                        "width" if i == 0 else "height",
                        failure.available[i],
                        required,
                        Overflow(i == 0, i == 1),
                        "exception",
                    )
                    for i, required in enumerate(failure.required)
                    if required is not None
                )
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
                violations,
            )

    def finish(self) -> MeasurementTrace:
        assert not self._stack
        return MeasurementTrace(tuple(r for r in self._records if r is not None))
