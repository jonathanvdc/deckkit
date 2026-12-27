"""Reusable plans and layout composition."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from functools import cached_property
from typing import TYPE_CHECKING, TypeVar

from ..drawables import Bounds
from ..geometry import PathGeometry, RelativePoint, Transform
from ..identity import ViewIdentity
from ..units import Length, pt, require_length
from .axes import Axes, AxisSet
from .constraints import (
    FitSummary,
    FitsWithin,
    LayoutConstraint,
    LayoutViolation,
)
from .dimensions import LayoutDimension, LayoutRect, LayoutSize
from .geometry import LayoutGeometry
from .measurement import ChildRole, Measurement
from .placement import (
    LayoutDecisions,
    LayoutExports,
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
    """A policy declaration. Constructing or editing it never evaluates constraints."""

    geometry: LayoutGeometry
    placements: tuple[Placement, ...] = ()
    payload: object = None
    exports: LayoutExports = field(default_factory=LayoutExports)
    violations: tuple[LayoutViolation, ...] = ()
    decisions: LayoutDecisions = field(default_factory=LayoutDecisions)
    fit: FitDecision[object] | None = field(default=None, compare=False, repr=False)

    constraints: tuple[LayoutConstraint, ...] = ()
    forward_from: ViewIdentity | None = None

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
            constraints=tuple(constraints),
        )

    @classmethod
    def container(
        cls,
        allocation: LayoutSize,
        placements: Sequence[Placement],
        *,
        payload: object = None,
    ) -> LayoutPlan:
        """Fit the contributing children, independent of unused allocation."""
        return cls(
            LayoutGeometry.container(allocation, placements), tuple(placements), payload
        )

    @classmethod
    def enclosing(
        cls,
        allocation: LayoutSize,
        placements: Sequence[Placement],
        *,
        payload: object = None,
    ) -> LayoutPlan:
        """Fit the allocation plus any protruding child requirements."""
        return cls(
            LayoutGeometry.enclosing(allocation, placements), tuple(placements), payload
        )

    @classmethod
    def rotating(cls, measurement: Measurement, degrees: float) -> LayoutPlan:
        allocation = measurement.geometry.allocation.rotated_size(degrees)
        width, height = allocation.width.value, allocation.height.value
        p = measurement.place(
            (width - measurement.width) / 2,
            (height - measurement.height) / 2,
            rotation=degrees,
        )
        geometry = LayoutGeometry(
            LayoutRect.box(allocation),
            p.projected,
        )
        return cls(geometry, (p,), forward_from=measurement.child.view_identity)

    @classmethod
    def framing(
        cls,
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
        p = measured.place(offset.x, offset.y)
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
            geometry = primary.measurement.resolved_geometry
        return cls(
            geometry,
            (replace(primary, forwards_shadow=True),),
            violations=violations,
            constraints=tuple(constraints),
            decisions=decisions or LayoutDecisions(),
            fit=fit,
            forward_from=primary.child.view_identity,
        )

    def placement_for(self, identity: ViewIdentity) -> Placement:
        for p in self.placements:
            if p.child.view_identity == identity:
                return p
        raise ValueError(f"Missing placement for {identity}")

    def projected(self, identity: ViewIdentity) -> LayoutRect:
        return self.placement_for(identity).projected

    def forwarding(self, primary: Placement) -> LayoutPlan:
        return replace(self, forward_from=primary.child.view_identity)

    def resolve(self, owner: ViewIdentity) -> LayoutResult:
        """Evaluate this declaration once for the occurrence that owns it."""
        bounds = self.geometry.bounds
        for value in (bounds.width, bounds.height):
            require_length(value)
            if value < pt(0):
                raise ValueError(f"Invalid layout size at {owner}: {bounds}")
        selected = []
        seen = set()
        for placement in self.placements:
            child = placement.child
            identity = child.view_identity
            if identity in seen:
                raise ValueError(
                    f"Layout at {owner} placed child {identity} more than once"
                )
            seen.add(identity)
            if child.occurrence.role is ChildRole.REFERENCE:
                raise ValueError("A measurement reference cannot be placed")
            if child.occurrence.role is ChildRole.ALTERNATIVE:
                selected.append(identity)
        decisions = self.decisions
        if decisions.alternatives != tuple(selected):
            decisions = replace(decisions, alternatives=tuple(selected))
        violations = self.violations + tuple(
            v
            for rule in self.constraints
            if (v := rule.evaluate(self.geometry.allocation, self.projected))
            is not None
        )
        local = AxisSet()
        for violation in violations:
            local |= violation.overflow
        combined = local
        for p in self.placements:
            if p.contributes_to_fit and p.result.overflow:
                combined |= p.result.overflow.rotated(p.rotation)
        exports = self.exports
        if self.forward_from is not None:
            exports = exports.forwarding(self.placement_for(self.forward_from), bounds)
        if exports.node is not None and exports.node.reserved != bounds:
            raise ValueError("Reserved geometry must match the layout size")
        return LayoutResult(
            owner=owner,
            geometry=self.geometry,
            placements=self.placements,
            exports=exports.inheriting(self.placements),
            decisions=decisions,
            violations=violations,
            local_overflow=local,
            overflow=combined,
            payload=self.payload,
            fit=self.fit,
            _has_selections=bool(selected)
            or any(p.hidden or p.result._has_selections for p in self.placements),
        )


@dataclass(frozen=True)
class LayoutResult:
    """A validated measurement with inherited exports and resolved decisions."""

    owner: ViewIdentity
    geometry: LayoutGeometry
    placements: tuple[Placement, ...]
    exports: LayoutExports
    decisions: LayoutDecisions
    violations: tuple[LayoutViolation, ...]
    local_overflow: AxisSet
    overflow: AxisSet
    payload: object
    fit: FitDecision[object] | None = field(compare=False, repr=False)
    _has_selections: bool = field(repr=False)

    @property
    def sizing(self) -> SizeDerivation | None:
        return self.geometry.sizing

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
            if placement.contributes_to_fit and placement.result.overflow:
                nested = placement.result.reference_violations(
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
        return tuple(
            projected.bound(offer.binding) if offer and offer._traced else projected
            for v in evidence
            if (projected := v.projected(source, transform, axes)) is not None
        )

    def require_payload(self, kind: type[_Payload]) -> _Payload:
        if not isinstance(self.payload, kind):
            raise TypeError(
                f"Layout requires a {kind.__name__} payload, got {type(self.payload).__name__}"
            )
        return self.payload

    @cached_property
    def summary(self) -> FitSummary:
        return FitSummary(
            self.owner,
            self.geometry,
            self.overflow,
            tuple(
                c
                for v in self.reference_violations(self.owner, Transform(), "both")
                for c in v.failures(self.owner)
            )
            if self.overflow
            else (),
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

    def vertical_guide(
        self, alignment: VerticalAlignmentName | VerticalAlignment
    ) -> Length:
        guide = resolve_vertical_alignment(alignment)
        if guide in self.exports.vertical_guides:
            return self.exports.vertical_guides[guide]
        value = guide.default_value(self)
        require_length(value)
        return value
