"""Reusable plans and layout composition."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import InitVar, dataclass, field, replace
from typing import TYPE_CHECKING, TypeVar

from ..drawables import Bounds
from ..geometry import PathGeometry, RelativePoint, Transform
from ..identity import ViewIdentity
from ..units import Length, pt, require_length
from .axes import Axes, AxisSet
from .constraints import (
    ConstraintFailure,
    FitAssessment,
    FitsWithin,
    LayoutConstraint,
    LayoutViolation,
    _evaluate,
    assess_fit,
)
from .dimensions import LayoutDimension, LayoutRect, LayoutSize
from .geometry import LayoutGeometry
from .measurement import LayoutChild, Measurement
from .placement import (
    LayoutDecisions,
    LayoutExports,
    LayoutSelection,
    MemberGeometry,
    NodeGeometry,
    Placement,
    VerticalAlignment,
    VerticalAlignmentName,
    resolve_vertical_alignment,
)
from .proposals import ProposedSize
from .provenance import SizeDerivation

if TYPE_CHECKING:
    from ..fitting import FitDecision


_Payload = TypeVar("_Payload")


@dataclass(frozen=True)
class LayoutPlan:
    geometry: LayoutGeometry
    placements: tuple[Placement, ...] = ()
    payload: object = None
    exports: LayoutExports = field(default_factory=LayoutExports)
    violations: tuple[LayoutViolation, ...] = ()
    decisions: LayoutDecisions = field(default_factory=LayoutDecisions)
    fit: FitDecision[object] | None = field(default=None, compare=False, repr=False)

    constraints: InitVar[Sequence[LayoutConstraint]] = ()
    local_overflow: AxisSet = field(init=False)
    overflow: AxisSet = field(init=False)
    selection: LayoutSelection = field(init=False)

    @property
    def sizing(self) -> SizeDerivation | None:
        return self.geometry.sizing

    @classmethod
    def box(
        cls,
        width: Length | LayoutDimension,
        height: Length | LayoutDimension,
        placements: tuple[Placement, ...] = (),
        *,
        fitting_bounds: Bounds | LayoutRect | None = None,
        violations: tuple[LayoutViolation, ...] = (),
        constraints: Sequence[LayoutConstraint] = (),
        payload: object = None,
        exports: LayoutExports | None = None,
    ) -> LayoutPlan:
        geometry = LayoutGeometry.box(width, height, fitting_bounds=fitting_bounds)
        return cls(
            geometry,
            placements,
            payload,
            exports or LayoutExports(),
            violations,
            constraints=constraints,
        )

    @property
    def width(self) -> Length:
        return self.geometry.bounds.width

    @property
    def height(self) -> Length:
        return self.geometry.bounds.height

    def reference_violations(
        self,
        source: ViewIdentity,
        transform: Transform,
        axes: Axes,
        *,
        offer: ProposedSize | None = None,
    ) -> tuple[LayoutViolation, ...]:
        """Preserve evidence from measured-only children without retaining their plans."""
        if not self.overflow.rotated(transform.angle).on(axes):
            return ()
        # Project axes one placement at a time, exactly as fitting does.
        # Two nested non-orthogonal rotations may cancel geometrically while
        # each still propagates the constraint to both axes.
        evidence = list(self.violations)
        for placement in self.placements:
            if placement.contributes_to_fit and placement.plan.overflow:
                nested = placement.plan.reference_violations(
                    placement.child.view_identity,
                    placement.transform,
                    "both",
                    offer=placement.measurement.proposal,
                )
                if self.decisions.has_variant:
                    nested = tuple(
                        replace(v, variants=(self.decisions.variant, *v.variants))
                        for v in nested
                    )
                evidence.extend(nested)
        results = []
        for v in evidence:
            contribution = v.overflow.rotated(transform.angle).on(axes)
            if contribution:
                results.append(
                    replace(
                        offer.binding.violation(v) if offer else v,
                        source=v.source or source,
                        transform=v.transform.then(transform),
                        contribution=contribution,
                        _projected=(
                            v.contribution_for("width")
                            .rotated(transform.angle)
                            .on(axes),
                            v.contribution_for("height")
                            .rotated(transform.angle)
                            .on(axes),
                        ),
                    )
                )
        return tuple(results)

    def require_payload(self, kind: type[_Payload]) -> _Payload:
        if not isinstance(self.payload, kind):
            raise TypeError(
                f"Layout requires a {kind.__name__} payload, got {type(self.payload).__name__}"
            )
        return self.payload

    def fits(self, proposal: ProposedSize, axes: Axes = "both") -> bool:
        return not self.geometry.limits(proposal, self.overflow, axes)

    def assess(self, proposal: ProposedSize, axes: Axes = "both") -> FitAssessment:
        owner = ViewIdentity.root("measurement")
        return assess_fit(
            self.geometry,
            self.overflow,
            proposal,
            axes,
            owner,
            self.failures(owner),
            self.sizing,
        )

    def failures(self, owner: ViewIdentity) -> tuple[ConstraintFailure, ...]:
        return tuple(
            c
            for v in self.reference_violations(owner, Transform(), "both")
            for c in v.failures(owner)
        )

    @classmethod
    def rotating(
        cls, child: LayoutChild, measurement: Measurement, degrees: float
    ) -> LayoutPlan:
        allocation = measurement.geometry.allocation.rotated_size(degrees)
        width, height = allocation.width.value, allocation.height.value
        p = Placement(
            child,
            measurement,
            (width - measurement.width) / 2,
            (height - measurement.height) / 2,
            rotation=degrees,
        )
        geometry = LayoutGeometry(
            LayoutRect.box(allocation),
            p.projected,
        )
        return cls(geometry, (p,)).forwarding(p)

    @classmethod
    def framing(
        cls,
        child: LayoutChild,
        measured: Measurement,
        allocation: LayoutSize,
        alignment: RelativePoint = RelativePoint.center,
        *,
        required: LayoutSize | None = None,
        violations: tuple[LayoutViolation, ...] = (),
    ) -> LayoutPlan:
        """Align content and constrain its fitting extent within an allocation."""
        width, height = allocation.width.value, allocation.height.value
        size = required or allocation
        offset = measured.geometry.aligned(width, height, alignment)
        fit = measured.geometry.fitting.translated(offset.x, offset.y).aligned(
            size, alignment
        )
        geometry = LayoutGeometry(LayoutRect.box(allocation), fit)
        p = Placement(child, measured, offset.x, offset.y)
        return cls.wrapping(
            p, geometry=geometry, violations=violations, constraints=(FitsWithin(p),)
        )

    @classmethod
    def wrapping(
        cls,
        primary: Placement,
        *,
        geometry: LayoutGeometry | None = None,
        violations: tuple[LayoutViolation, ...] = (),
        constraints: Sequence[LayoutConstraint] = (),
        decisions: LayoutDecisions | None = None,
        fit: FitDecision[object] | None = None,
    ) -> LayoutPlan:
        """Place one child, forwarding its exports and shadow in the wrapper's frame."""
        if geometry is None:
            geometry = primary.plan.geometry
            if primary.measurement.proposal:
                geometry = primary.measurement.proposal.binding.geometry(geometry)
        return cls(
            geometry,
            (replace(primary, forwards_shadow=True),),
            violations=violations,
            constraints=constraints,
            decisions=decisions or LayoutDecisions(),
            fit=fit,
        ).forwarding(primary)

    def __post_init__(self, constraints: Sequence[LayoutConstraint]) -> None:
        if constraints:
            object.__setattr__(
                self,
                "violations",
                self.violations + _evaluate(constraints, self.geometry),
            )
        combined = AxisSet()
        for violation in self.violations:
            combined |= violation.overflow
        object.__setattr__(self, "local_overflow", combined)
        for p in self.placements:
            if p.contributes_to_fit and p.plan.overflow:
                combined |= p.plan.overflow.rotated(p.rotation)
        object.__setattr__(self, "overflow", combined)
        if self.exports.node is not None and self.exports.node.reserved != self.bounds:
            raise ValueError("Reserved geometry must match the layout size")
        object.__setattr__(self, "exports", self.exports.inheriting(self.placements))
        selection = LayoutSelection.from_placements(self.placements)
        object.__setattr__(self, "selection", selection)
        if selection.alternatives != self.decisions.alternatives:
            object.__setattr__(
                self,
                "decisions",
                replace(self.decisions, alternatives=selection.alternatives),
            )

    @property
    def bounds(self) -> Bounds:
        return self.geometry.bounds

    @property
    def anchor_bounds(self) -> Bounds:
        """Local attachment rectangle for annotations targeting this view."""
        return self.exports.node.enclosure if self.exports.node else self.bounds

    @property
    def node_geometry(self) -> NodeGeometry:
        if self.exports.node is not None:
            return self.exports.node
        members = {
            name: MemberGeometry(
                a.bounds if isinstance(a, PathGeometry) else a,
                visible=name not in self.exports.hidden_anchors,
                obstacle=False,
            )
            for name, a in self.exports.anchors.items()
        }
        return NodeGeometry(self.bounds, self.bounds, self.anchor_bounds, members)

    def forwarding(self, primary: Placement) -> LayoutPlan:
        exports = self.exports.forwarding(primary, self.bounds)
        return self if exports is self.exports else replace(self, exports=exports)

    def vertical_guide(
        self, alignment: VerticalAlignmentName | VerticalAlignment
    ) -> Length:
        guide = resolve_vertical_alignment(alignment)
        if guide in self.exports.vertical_guides:
            return self.exports.vertical_guides[guide]
        value = guide.default_value(self)
        require_length(value)
        return value


def checked(plan: LayoutPlan, identity: str | None) -> LayoutPlan:
    for value in (plan.width, plan.height):
        require_length(value)
    if not all(v >= pt(0) for v in (plan.width, plan.height)):
        raise ValueError(
            f"Invalid layout size at {identity}: {(plan.width, plan.height)}"
        )
    return plan
