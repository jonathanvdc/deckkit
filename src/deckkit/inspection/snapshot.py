"""Detached, immutable geometry for the placements of one compiled state."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, replace
from functools import cached_property
from typing import TYPE_CHECKING, Literal, cast

from .._matching import TreeIndex
from ..drawables import Drawable, DrawableText
from ..drawables.geometry import drawing_elements
from ..fitting import FitDecision
from ..geometry import Bounds, Point, RelativePoint, Transform
from ..identity import DrawableIdentity, KeyScope, RootSegment, ViewIdentity
from ..layout import (
    AxisSet,
    ChildRole,
    ConstraintFailure,
    Layout,
    LayoutDecisions,
    LayoutViolation,
    Measurement,
    Placement,
    ProposedSize,
    ResolvedGeometry,
)
from ..sizing import SizeDerivation
from ..units import Length
from ._explanation import explain
from .queries import LayoutQuery
from .trace import MeasurementRequest, MeasurementTrace

if TYPE_CHECKING:
    from ..layout import _Child
    from ..views import View


Space = Literal["slide", "parent", "local"]
BoundsKind = Literal["allocation", "visible", "fitting"]


@dataclass(frozen=True)
class FontSample:
    identity: DrawableIdentity
    size: Length


@dataclass(frozen=True)
class LayoutNode(ResolvedGeometry, LayoutQuery):
    """One placement. Geometry and exports are local, derived bounds are on the slide."""

    identity: ViewIdentity
    key: str | None
    scope: KeyScope
    view_type: type[View]
    layout_type: type[Layout]
    role: ChildRole
    proposal: ProposedSize | None
    local_transform: Transform
    measurement: MeasurementRequest | None
    decisions: LayoutDecisions
    fonts: tuple[FontSample, ...]
    violations: tuple[LayoutViolation, ...]
    overflow: AxisSet
    local_overflow: AxisSet
    contributes_to_fit: bool
    children: tuple[LayoutNode, ...]

    @cached_property
    def fit(self) -> FitDecision[object] | None:
        fit = self.measurement.result.fit if self.measurement else None
        return fit.bound(self.proposal) if fit and self.proposal else fit

    @property
    def constraints(self) -> tuple[ConstraintFailure, ...]:
        """Failures in this placement against its actual proposal."""
        return (
            self.measurement._assess(self.proposal, self.proposal, "both").constraints
            if self.measurement and self.proposal
            else ()
        )

    @property
    def sizing(self) -> SizeDerivation | None:
        return self.geometry.sizing

    def explain(self) -> str:
        """Describe local geometry and any recorded sizing and fitting decisions."""
        return explain(self)

    def transform_in(self, space: Space) -> Transform:
        if space == "slide":
            return self.transform
        if space == "parent":
            return self.local_transform
        if space == "local":
            return Transform()
        raise ValueError(f"Unknown coordinate space {space!r}")

    def bounds_in(
        self, space: Space = "slide", *, kind: BoundsKind = "allocation"
    ) -> Bounds | None:
        transform = self.transform_in(space)
        if kind == "allocation":
            return transform.bounds(self.geometry.bounds)
        if kind == "fitting":
            return transform.bounds(self.geometry.fitting_bounds)
        if kind == "visible":
            if self.hidden:
                return None
            box = (
                self.exports.node.visible if self.exports.node else self.geometry.bounds
            )
            return transform.bounds(box) if box is not None else None
        raise ValueError(f"Unknown bounds kind {kind!r}")

    def position(
        self, anchor: RelativePoint = RelativePoint.top_left, *, space: Space = "slide"
    ) -> Point:
        """The indicated point on the axis-aligned allocation in the given space."""
        return self.transform_in(space).bounds(self.geometry.bounds).point_at(anchor)

    def walk(self) -> Iterator[LayoutNode]:
        yield self
        for child in self.children:
            yield from child.walk()


@dataclass(frozen=True)
class LayoutSnapshot(LayoutQuery):
    canvas: Bounds
    root: LayoutNode
    trace: MeasurementTrace | None = None

    def walk(self) -> Iterator[LayoutNode]:
        return self.root.walk()

    @cached_property
    def _index(self) -> TreeIndex[ViewIdentity, LayoutNode]:
        return TreeIndex(self.root, lambda n: n.identity, lambda n: n.children)

    def get(self, identity: ViewIdentity) -> LayoutNode | None:
        return self._index.nodes.get(identity)

    def lookup(self, identity: ViewIdentity) -> LayoutNode:
        try:
            return self._index.nodes[identity]
        except KeyError:
            raise LookupError(f"No placement for {identity}") from None

    def parent_identity(self, node: LayoutNode) -> ViewIdentity | None:
        self.require_member(node)
        return self._index.parents[node.identity]

    def parent(self, node: LayoutNode) -> LayoutNode | None:
        """The actual enclosing placement, including when a key bypasses a wrapper."""
        identity = self.parent_identity(node)
        return self.lookup(identity) if identity is not None else None

    def require_member(self, node: LayoutNode) -> None:
        if self._index.nodes.get(node.identity) is not node:
            raise ValueError("Layout node must belong to the selected scene")


def capture(
    child: _Child,
    measurement: Measurement,
    canvas: Drawable,
    trace: MeasurementTrace | None = None,
) -> LayoutSnapshot:
    """Only visit placed children. Never store plans, handles or policy payloads."""

    fonts: dict[ViewIdentity, list[FontSample]] = {}
    for element in drawing_elements(canvas):
        d = element.drawable
        if (
            element.visible
            and element.owner is not None
            and isinstance(d, DrawableText)
            and d.text.strip()
        ):
            fonts.setdefault(element.owner, []).append(
                FontSample(element.identity, d.font_size)
            )

    def visit(
        placement: Placement,
        parent: ResolvedGeometry | None = None,
        parent_offer: ProposedSize | None = None,
    ) -> LayoutNode:
        item = cast("_Child", placement.child)
        measured = placement.measurement
        offer = measured.proposal
        geometry = measured.plan.geometry
        violations = measured.plan.violations
        if trace and offer is not None:
            offer = offer._bound(parent_offer)
            if geometry.sizing:
                geometry = replace(
                    geometry, sizing=offer.binding.sizing(geometry.sizing)
                )
            violations = tuple(v.bound(offer) for v in violations)
        resolved = placement.resolve(parent)
        meta = item.node.metadata
        segment = item.view_identity.segments[-1]
        assert not isinstance(segment, RootSegment)
        return LayoutNode(
            identity=item.view_identity,
            key=meta.key,
            scope=meta.key_scope,
            view_type=segment.view_type,
            layout_type=type(item.node.layout),
            role=item.role,
            proposal=offer,
            measurement=measured._request if trace else None,
            local_transform=placement.transform,
            decisions=measured.plan.decisions,
            fonts=tuple(fonts.get(item.view_identity, ())),
            geometry=geometry,
            violations=violations,
            overflow=measured.plan.overflow,
            local_overflow=measured.plan.local_overflow,
            transform=resolved.transform,
            anchors_available=resolved.anchors_available,
            obstacle=resolved.obstacle,
            exports=measured.plan.exports,
            hidden=resolved.hidden,
            contributes_to_fit=placement.contributes_to_fit,
            children=tuple(visit(p, resolved, offer) for p in measured.plan.placements),
        )

    return LayoutSnapshot(canvas.bounds, visit(Placement(child, measurement)), trace)


def distinct_font_sizes(node: LayoutNode) -> tuple[Length, ...]:
    """An explicit aggregate, insensitive to which run uses which size."""
    return tuple(sorted({font.size for n in node.walk() for font in n.fonts}))
