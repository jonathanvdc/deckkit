"""Reusable plans and layout composition."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from functools import cached_property
from typing import TYPE_CHECKING

from ..geometry import Bounds, Point, RelativePoint
from ..identity import ViewIdentity
from ..units import Length, pt, require_length
from .axes import AxisSet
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
    Placement,
    VerticalAlignment,
    VerticalAlignmentName,
    resolve_vertical_alignment,
)
from .proposals import ProposedSize
from .provenance import SizeDerivation
from .values import LayoutValues

if TYPE_CHECKING:
    from ..fitting import FitDecision


_NO_VALUES = LayoutValues()


@dataclass(frozen=True)
class _EmbeddedConstraint:
    rule: LayoutConstraint
    allocation: LayoutRect
    padding: Length

    def evaluate(
        self, available: LayoutRect, projected: Callable[[ViewIdentity], LayoutRect], /
    ) -> LayoutViolation | None:
        pad = self.padding
        violation = self.rule.evaluate(
            self.allocation, lambda key: projected(key).translated(-pad, -pad)
        )
        return violation.translated(pad, pad) if violation else None


@dataclass(frozen=True)
class LayoutPlan:
    """A policy declaration. Constructing or editing it never evaluates constraints."""

    geometry: LayoutGeometry
    placements: tuple[Placement, ...] = ()
    presentation_data: object = None
    exports: LayoutExports = field(default_factory=LayoutExports)
    violations: tuple[LayoutViolation, ...] = ()
    decisions: LayoutDecisions = field(default_factory=LayoutDecisions)
    fit: FitDecision[object] | None = field(default=None, compare=False, repr=False)

    constraints: tuple[LayoutConstraint, ...] = ()
    forward_from: ViewIdentity | None = None
    values: LayoutValues = _NO_VALUES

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
        presentation_data: object = None,
        values: LayoutValues = _NO_VALUES,
        exports: LayoutExports | None = None,
        decisions: LayoutDecisions | None = None,
    ) -> LayoutPlan:
        geometry = LayoutGeometry.box(width, height, fitting_bounds=fitting_bounds)
        return cls(
            geometry,
            placements,
            presentation_data,
            exports or LayoutExports(),
            violations,
            decisions=decisions or LayoutDecisions(),
            constraints=tuple(constraints),
            values=values,
        )

    @classmethod
    def container(
        cls,
        allocation: LayoutSize,
        placements: Sequence[Placement],
        *,
        presentation_data: object = None,
        values: LayoutValues = _NO_VALUES,
    ) -> LayoutPlan:
        """Fit the contributing children, independent of unused allocation."""
        return cls(
            LayoutGeometry.container(allocation, placements),
            tuple(placements),
            presentation_data,
            values=values,
        )

    @classmethod
    def enclosing(
        cls,
        allocation: LayoutSize,
        placements: Sequence[Placement],
        *,
        presentation_data: object = None,
        values: LayoutValues = _NO_VALUES,
    ) -> LayoutPlan:
        """Fit the allocation plus any protruding child requirements."""
        return cls(
            LayoutGeometry.enclosing(allocation, placements),
            tuple(placements),
            presentation_data,
            values=values,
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
        offset: Point | None = None,
    ) -> LayoutPlan:
        """Align content and constrain its fitting extent within an allocation."""
        width, height = allocation.width.value, allocation.height.value
        size = required or allocation
        if offset is None:
            offset = measured.geometry.aligned(width, height, alignment)
        allocated = LayoutRect.box(allocation)
        fit = (
            allocated
            if required is None and measured.geometry.shares_allocation
            else measured.geometry.fitting.translated(offset.x, offset.y).aligned(
                size, alignment
            )
        )
        geometry = LayoutGeometry(allocated, fit)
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
        values: LayoutValues = _NO_VALUES,
    ) -> LayoutPlan:
        """Place one child, forwarding its exports and shadow in the wrapper's frame."""
        if geometry is None:
            geometry = primary.measurement.resolved_geometry
        return cls(
            geometry,
            (replace(primary, forwards_shadow=True),),
            violations=violations,
            constraints=tuple(constraints),
            values=values,
            decisions=decisions or LayoutDecisions(),
            fit=fit,
            forward_from=primary.child.view_identity,
        )

    def embedded(
        self, *, padding: Length, values: LayoutValues = _NO_VALUES
    ) -> LayoutPlan:
        """Translate an inner plan and open a new presentation and export boundary.

        Supply only values that make sense in the enclosing coordinates.
        Constraints see the inner allocation and placements relative to it.
        """
        require_length(padding)
        if padding < pt(0):
            raise ValueError("Embedded padding must be nonnegative")
        plan = replace(
            self,
            exports=LayoutExports(),
            forward_from=None,
            presentation_data=None,
            values=values,
        )
        if padding == pt(0):
            return plan
        return replace(
            plan,
            geometry=self.geometry.padded(2 * padding, 2 * padding),
            placements=tuple(
                replace(p, x=p.x + padding, y=p.y + padding) for p in self.placements
            ),
            violations=tuple(v.translated(padding, padding) for v in self.violations),
            constraints=tuple(
                _EmbeddedConstraint(rule, self.geometry.allocation, padding)
                for rule in self.constraints
            ),
        )

    def forwarding(self, primary: Placement) -> LayoutPlan:
        return replace(self, forward_from=primary.child.view_identity)

    def resolve(
        self, owner: ViewIdentity, *, proposal: ProposedSize | None = None
    ) -> LayoutResult:
        """Evaluate this declaration once for the occurrence that owns it."""
        bounds = self.geometry.bounds
        for value in (bounds.width, bounds.height):
            require_length(value)
            if value < pt(0):
                raise ValueError(f"Invalid layout size at {owner}: {bounds}")
        selected = []
        placed: dict[ViewIdentity, int] = {}
        for index, placement in enumerate(self.placements):
            child = placement.child
            identity = child.view_identity
            if identity in placed:
                raise ValueError(
                    f"Layout at {owner} placed child {identity} more than once"
                )
            placed[identity] = index
            if child.occurrence.role is ChildRole.REFERENCE:
                raise ValueError("A measurement reference cannot be placed")
            if child.occurrence.role is ChildRole.ALTERNATIVE:
                selected.append(identity)

        def index_for(key: ViewIdentity) -> int:
            try:
                return placed[key]
            except KeyError:
                raise ValueError(f"Missing placement for {key}") from None

        def projected(key: ViewIdentity) -> LayoutRect:
            return self.placements[index_for(key)].projected

        decisions = self.decisions
        if decisions.alternatives != tuple(selected):
            decisions = replace(decisions, alternatives=tuple(selected))
        violations = self.violations + tuple(
            v
            for rule in self.constraints
            if (v := rule.evaluate(self.geometry.allocation, projected)) is not None
        )
        local = AxisSet()
        for violation in violations:
            local |= violation.overflow
        evidence = list(violations)
        for placement in self.placements:
            if not placement.contributes_to_fit or not placement.result.overflow:
                continue
            nested = placement.measurement.projected_violations(placement.transform)
            if decisions.has_variant:
                nested = tuple(
                    replace(v, variants=(decisions.variant, *v.variants))
                    for v in nested
                )
            evidence.extend(nested)
        return LayoutResult(
            measured_at=proposal,
            summary=FitSummary(owner, self.geometry, tuple(evidence)),
            placements=self.placements,
            local_exports=self.exports.inheriting(self.placements),
            _forward_index=index_for(self.forward_from)
            if self.forward_from is not None
            else None,
            decisions=decisions,
            violations=violations,
            local_overflow=local,
            presentation_data=self.presentation_data,
            values=self.values,
            fit=self.fit,
            _has_selections=bool(selected)
            or any(p.hidden or p.result._has_selections for p in self.placements),
        )


@dataclass(frozen=True)
class LayoutResult:
    """A validated measurement with inherited exports and resolved decisions."""

    measured_at: ProposedSize | None = field(repr=False)
    summary: FitSummary
    placements: tuple[Placement, ...]
    local_exports: LayoutExports
    _forward_index: int | None = field(repr=False)
    decisions: LayoutDecisions
    violations: tuple[LayoutViolation, ...]
    local_overflow: AxisSet
    presentation_data: object
    values: LayoutValues
    fit: FitDecision[object] | None = field(compare=False, repr=False)
    _has_selections: bool = field(repr=False)

    def _exports_for(self, placements: tuple[Placement, ...]) -> LayoutExports:
        """Reapply forwarding to placed children after geometry edits."""
        if self._forward_index is None:
            return self.local_exports
        return self.local_exports.forwarding(placements[self._forward_index])

    @property
    def forwards_hidden_content(self) -> bool:
        """Whether a single-child wrapper forwards a hidden primary."""
        if self._forward_index is None or len(self.placements) != 1:
            return False
        primary = self.placements[self._forward_index]
        return primary.is_hidden or primary.result.forwards_hidden_content

    @cached_property
    def exports(self) -> LayoutExports:
        return self._exports_for(self.placements)

    @property
    def sizing(self) -> SizeDerivation | None:
        return self.geometry.sizing

    @property
    def width(self) -> Length:
        return self.geometry.bounds.width

    @property
    def height(self) -> Length:
        return self.geometry.bounds.height

    @property
    def geometry(self) -> LayoutGeometry:
        assert self.summary.geometry is not None
        return self.summary.geometry

    @property
    def owner(self) -> ViewIdentity:
        return self.summary.owner

    @property
    def overflow(self) -> AxisSet:
        return self.summary.overflow

    @property
    def bounds(self) -> Bounds:
        return self.geometry.bounds

    def vertical_guide(
        self, alignment: VerticalAlignmentName | VerticalAlignment
    ) -> Length:
        guide = resolve_vertical_alignment(alignment)
        if guide in self.exports.vertical_guides:
            return self.exports.vertical_guides[guide]
        value = guide.default_value(self)
        require_length(value)
        return value
