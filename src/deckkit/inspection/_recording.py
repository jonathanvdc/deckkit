"""Mutable bookkeeping scoped to one traced layout pass."""

from __future__ import annotations

from collections.abc import Hashable, Sequence
from dataclasses import dataclass, field, replace

from ..identity import RootSegment, ViewIdentity
from ..layout import (
    Axes,
    AxisSet,
    ConstraintFailure,
    LayoutContext,
    LayoutOverflow,
    LayoutPlan,
    Measurement,
    ProposedSize,
    _Child,
)
from ..units import Length
from .trace import (
    EnvironmentOverride,
    FitCandidate,
    FitExplanation,
    MeasurementFailure,
    MeasurementRequest,
    MeasurementResult,
    MeasurementTrace,
    ProbePhase,
    SearchStrategy,
    SizingInput,
)


@dataclass
class _Frame:
    index: int
    axes: Axes = "both"
    strategy: SearchStrategy = "first-fit"
    minimum: Length | None = None
    maximum: Length | None = None
    variants: tuple[Hashable, ...] = ()
    reservation: Axes | None = None
    sizing: tuple[SizingInput, ...] = ()
    probes: list[tuple[int, ProbePhase, Length | None]] = field(default_factory=list)


class TraceRecorder:
    def __init__(self) -> None:
        self._records: list[MeasurementRequest | None] = []
        self._stack: list[_Frame] = []

    def variant_keys(self, keys: tuple[Hashable, ...]) -> None:
        self._stack[-1].variants = keys

    def reserve(self, axes: Axes, plans: Sequence[Measurement]) -> None:
        frame = self._stack[-1]
        frame.reservation = axes
        boxes = [p.geometry.fitting_bounds for p in plans]
        width = max(b.width for b in boxes)
        height = max(b.height for b in boxes)
        inputs = []
        for i, (plan, box) in enumerate(zip(plans, boxes)):
            assert plan._trace_id is not None
            controls = AxisSet(
                i == 0 if not AxisSet.of(axes).width else box.width == width,
                i == 0 if not AxisSet.of(axes).height else box.height == height,
            )
            inputs.append(
                SizingInput(
                    self._record(plan._trace_id),
                    controls,
                    frame.variants[i] if frame.variants else None,
                    bool(frame.variants),
                )
            )
        frame.sizing = tuple(inputs)

    def stack(self, plan: LayoutPlan, horizontal: bool) -> None:
        """Only a full cross-axis extent has an individual controlling child."""
        box = plan.geometry.fitting_bounds
        controls = AxisSet(width=not horizontal, height=horizontal)
        inputs = []
        for placement in plan.placements:
            child = placement.measurement
            bounds = child.geometry.fitting_bounds
            extent = bounds.height if horizontal else bounds.width
            if extent == (box.height if horizontal else box.width):
                assert child._trace_id is not None
                inputs.append(SizingInput(self._record(child._trace_id), controls))
        self._stack[-1].sizing = tuple(inputs)

    def _sizing(self, frame: _Frame, plan: LayoutPlan) -> tuple[SizingInput, ...]:
        if frame.sizing:
            return frame.sizing
        # Transparent wrappers, including FontParticipant, retain the same fit.
        if len(plan.placements) == 1:
            placed = plan.placements[0]
            origin = placed.measurement._trace_id
            if (
                origin is not None
                and placed.contributes_to_fit
                and not placed.rotation
                and plan.geometry == placed.plan.geometry
            ):
                return self._record(origin).result.sizing
        return ()

    def font_search(self, minimum: Length, maximum: Length, monotone: bool) -> None:
        frame = self._stack[-1]
        frame.strategy = "binary" if monotone else "descending"
        frame.minimum, frame.maximum = minimum, maximum

    def candidate(
        self, axes: Axes, phase: ProbePhase, size: Length | None = None
    ) -> None:
        """Associate the next child request with this policy's fit decision."""
        frame = self._stack[-1]
        frame.axes = axes
        frame.probes.append((len(self._records), phase, size))

    def _fit(
        self, frame: _Frame, result: Measurement, proposal: ProposedSize
    ) -> FitExplanation:
        (placed,) = result.plan.placements
        selected = placed.measurement._trace_id
        candidates = []
        for index, phase, size in frame.probes:
            attempt = self._record(index)
            original = attempt.cached_from if attempt.cache_hit else index
            candidates.append(
                FitCandidate(
                    phase,
                    attempt,
                    attempt.constraints_for(proposal, frame.axes),
                    (
                        result.plan.decisions.font_size == size
                        if phase == "font"
                        else phase != "ideal" and original == selected
                    ),
                    size,
                )
            )
        return FitExplanation(
            frame.axes, tuple(candidates), frame.strategy, frame.minimum, frame.maximum
        )

    def _record(self, index: int) -> MeasurementRequest:
        attempt = self._records[index]
        assert attempt is not None
        return attempt

    def _violations(
        self, owner: ViewIdentity, plan: LayoutPlan, frame: _Frame | None = None
    ) -> tuple[ConstraintFailure, ...]:
        findings: list[ConstraintFailure] = []
        if frame and frame.reservation:
            # Project each original cause separately. Aggregated reference
            # violations can lose the mapping between rotated and reserved axes.
            for i, item in enumerate(frame.sizing):
                for cause in item.measurement.result.violations:
                    contribution = (
                        cause.contribution
                        if i == 0
                        else cause.contribution.on(frame.reservation)
                    )
                    if contribution:
                        findings.append(
                            replace(
                                cause,
                                contribution=contribution,
                                sizing=item
                                if item.has_variant or not cause.sizing
                                else cause.sizing,
                            )
                        )
            return tuple(findings)
        for v in plan.violations:
            inputs = next(
                (
                    self._record(p.measurement._trace_id).result.sizing
                    for p in plan.placements
                    if p.child.view_identity == v.subject
                    and p.measurement._trace_id is not None
                ),
                (),
            )
            for cause in v.failures(owner):
                matches = [s for s in inputs if s.controls.on(cause.axis)]
                if matches:
                    findings.extend(
                        replace(cause, source=s.measurement.identity, sizing=s)
                        for s in matches
                    )
                else:
                    findings.append(cause)
        for p in plan.placements:
            if not p.contributes_to_fit or not p.plan.overflow:
                continue
            index = p.measurement._trace_id
            failures = (
                self._record(index).result.violations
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
        parent = self._stack[-1].index if self._stack else None
        self._records.append(None)
        frame = _Frame(index)
        self._stack.append(frame)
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
            self._complete(frame, parent, child, proposal, context, result, failure)

    def _complete(
        self,
        frame: _Frame,
        parent: int | None,
        child: _Child,
        proposal: ProposedSize,
        context: LayoutContext,
        result: Measurement | None,
        failure: MeasurementFailure | None,
    ) -> None:
        index = frame.index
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
            else self._result(frame, child, proposal, result, failure)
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
        frame: _Frame,
        child: _Child,
        proposal: ProposedSize,
        result: Measurement | None,
        failure: MeasurementFailure | None,
    ) -> MeasurementResult:
        index = frame.index
        violations: tuple[ConstraintFailure, ...] = ()
        fit = None
        if result and frame.probes:
            fit = self._fit(frame, result, proposal)
        if result and result.plan.overflow:
            violations = self._violations(child.view_identity, result.plan, frame)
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
            fit=fit,
            sizing=self._sizing(frame, result.plan) if result else (),
            decisions=result.plan.decisions if result else None,
        )

    def finish(self) -> MeasurementTrace:
        assert not self._stack
        return MeasurementTrace(
            tuple(self._record(i) for i in range(len(self._records)))
        )
