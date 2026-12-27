"""Per-scene measurement, caching and placement."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from copy import copy
from dataclasses import dataclass, replace
from functools import cache
from typing import TYPE_CHECKING, Protocol, cast, runtime_checkable

from ..drawables import Bounds, Drawable, DrawableGroup, DrawableMetadata
from ..effects import ResolvedShadow
from ..geometry import Transform
from ..identity import RootSegment, ViewIdentity
from ..units import Length, pt
from .dimensions import LayoutDimension
from .measurement import (
    LayoutChild,
    LayoutContext,
    LayoutDependencies,
    LayoutOccurrence,
    LayoutOverflow,
    LayoutTraits,
    Measurement,
    MeasurementEnvironment,
    SharedWidthGroup,
)
from .placement import Placement
from .plans import LayoutPlan, checked
from .proposals import ProposedSize

if TYPE_CHECKING:
    from ..expanded_views import ExpandedView
    from ..inspection import LayoutSnapshot
    from .evidence import MeasurementRequest, MeasurementResult


@dataclass(frozen=True)
class _Computation:
    plan: LayoutPlan
    evidence: MeasurementResult | None = None


@runtime_checkable
class _DeclaresDependencies(Protocol):
    def dependencies(self, children: Sequence[LayoutChild]) -> LayoutDependencies: ...


class _Child(LayoutChild):
    def __init__(
        self,
        node: ExpandedView,
        context: LayoutContext,
        shared_widths: dict[SharedWidthGroup, list[_Child]],
    ) -> None:
        self.node = node
        self.context = context
        meta = node.metadata
        segment = node.view_identity.segments[-1]
        assert not isinstance(segment, RootSegment)
        self._occurrence = LayoutOccurrence(
            node.view_identity,
            meta.key,
            meta.key_scope,
            segment.view_type,
            type(node.layout),
            meta.role,
        )
        self._traits = LayoutTraits(
            meta.hidden, meta.flex, meta.flex_minimum, meta.stretches_cross_axis
        )
        self.children = tuple(
            _Child(child, context, shared_widths) for child in node.layout_children
        )
        declared = self._declare()
        for group, member in declared.shared_widths:
            if not any(member is c for c in self.children):
                raise ValueError("Shared widths require direct children")
            shared_widths.setdefault(group, []).append(cast(_Child, member))
        # Width groups can read inputs outside this subtree. Until all members
        # are registered, conservatively depend on the full environment.
        self._pending: LayoutDependencies | None = (
            declared
            if declared.groups or any(c._pending is not None for c in self.children)
            else None
        )
        self._dependencies = LayoutDependencies() if declared.groups else declared
        self._cache: dict[
            tuple[ProposedSize, MeasurementEnvironment], _Computation
        ] = {}

    @property
    def occurrence(self) -> LayoutOccurrence:
        return self._occurrence

    @property
    def traits(self) -> LayoutTraits:
        return self._traits

    @property
    def dependencies(self) -> LayoutDependencies:
        return self._dependencies

    def _declare(self) -> LayoutDependencies:
        policy = self.node.layout
        if isinstance(policy, _DeclaresDependencies):
            return policy.dependencies(self.children)
        return LayoutDependencies()

    def _bound(self, context: LayoutContext) -> _Child:
        if self.context.environment == context.environment:
            return self
        # Bind only this handle. Descendants and the per-occurrence cache
        # are shared, and children inherit the environment on a cache miss.
        bound = copy(self)
        bound.context = context
        return bound

    def measure(
        self,
        proposal: ProposedSize,
        *,
        environment: MeasurementEnvironment | None = None,
        observe: Callable[[MeasurementRequest], None] | None = None,
    ) -> Measurement:
        context = self.context
        if environment is not None and environment != context.environment:
            context = replace(context, environment=environment)
        recorder = context._trace
        key = (proposal, context.environment.restricted(self.dependencies.inputs))
        cached = self._cache.get(key)
        if recorder is None:
            if cached is None:
                try:
                    cached = _Computation(self._compute(proposal, context))
                except LayoutOverflow as error:
                    if error.owner is not None:
                        raise
                    raise error.propagated(self.view_identity, None) from error
                self._cache[key] = cached
            return Measurement(self, proposal, cached.plan)
        reference = recorder.begin(proposal)
        plan = None
        failure = None
        try:
            plan = cached.plan if cached else self._compute(proposal._local(), context)
        except LayoutOverflow as exc:
            failure = exc
            raise exc.propagated(self.view_identity, proposal.binding) from exc
        finally:
            request = recorder.complete(
                reference,
                self,
                context,
                plan,
                failure,
                cached.evidence if cached else None,
            )
            if observe is not None and (plan is not None or failure is not None):
                observe(request)
        if cached is None:
            self._cache[key] = _Computation(plan, request.result)
        return Measurement._recorded(self, plan, request)

    def _compute(self, proposal: ProposedSize, context: LayoutContext) -> LayoutPlan:
        children = tuple(child._bound(context) for child in self.children)
        plan = self.node.layout.measure(proposal, children, context)
        plan = checked(plan, self.identity)
        for modifier in self.node.modifiers:
            if modifier[0] == "alignment_guide":
                guide, compute = modifier[1]
                plan = replace(
                    plan,
                    declared_exports=replace(
                        plan.declared_exports,
                        vertical_guides={
                            **plan.declared_exports.vertical_guides,
                            guide: compute(plan),
                        },
                    ),
                )
        placed: set[ViewIdentity] = set()
        for placement in plan.placements:
            if not any(placement.child is child for child in children):
                raise ValueError(f"Layout at {self.identity} placed an unrelated child")
            identity = placement.child.view_identity
            if identity in placed:
                raise ValueError(
                    f"Layout at {self.identity} placed child {identity} more than once"
                )
            placed.add(identity)
        return plan


def _draw(
    item: Placement,
    parent_x: Length = pt(0),
    parent_y: Length = pt(0),
    opacity: float = 1.0,
    shadow: ResolvedShadow | None = None,
) -> Drawable:
    child = cast(_Child, item.child)
    x, y = parent_x + item.x, parent_y + item.y
    bounds = Bounds(x, y, item.plan.width, item.plan.height)
    if item.rotation:
        transform = Transform.rotation(item.rotation, bounds.center)
        return DrawableGroup(
            f"{child.identity}/rotation",
            transform.bounds(bounds),
            DrawableMetadata(
                grouped=True, group_rotation=item.rotation, owner=child.view_identity
            ),
            (_draw(replace(item, rotation=0), parent_x, parent_y, opacity, shadow),),
        )
    opacity *= child.node.metadata.opacity
    metadata = DrawableMetadata(
        child.node.animation,
        child.node.transition,
        child.node.animation_boundary,
        opacity,
        owner=child.view_identity,
    )
    if item.is_hidden:
        return DrawableGroup(child.identity, bounds, metadata, ())
    shadow = shadow or child.node.metadata.shadow
    child_shadow = None
    if shadow is not None and len(item.children) == 1:
        placement = item.children[0]
        primary = cast(_Child, placement.child)
        if placement.forwards_shadow and primary.node.metadata.shadow is None:
            child_shadow, shadow = shadow, None
    children = tuple(
        _draw(placement, x, y, opacity, child_shadow) for placement in item.children
    )
    drawable = child.node.make_drawable(
        item,
        bounds,
        metadata,
        children,
    )
    if shadow is None and not child.node.metadata.grouped:
        return drawable
    return replace(
        drawable,
        metadata=replace(
            drawable.metadata,
            shadow=shadow,
            grouped=child.node.metadata.grouped,
            group_name=child.node.metadata.key if child.node.metadata.grouped else None,
        ),
    )


def _resolve_groups(
    root: _Child, members: dict[SharedWidthGroup, list[_Child]]
) -> dict[SharedWidthGroup, LayoutDependencies]:
    """Resolve nonlocal inputs before forming cache keys or choosing search strategies."""
    groups: dict[SharedWidthGroup, LayoutDependencies] = {}
    active: set[SharedWidthGroup] = set()

    def group_inputs(group: SharedWidthGroup) -> LayoutDependencies:
        if group in groups:
            return groups[group]
        if group in active:
            raise ValueError("Circular shared width dependency")
        if group not in members:
            raise ValueError("No participants registered for shared width")
        active.add(group)
        for child in members[group]:
            resolve(child)
        active.remove(group)
        groups[group] = LayoutDependencies.combining(members[group])
        return groups[group]

    def resolve(child: _Child) -> None:
        declared = child._pending
        if declared is None:
            return
        for c in child.children:
            resolve(c)
        # Ancestors can mask or remap inputs (e.g. a font sizing scope).
        if child.children:
            updated = child._declare()
            if (
                updated.shared_widths != declared.shared_widths
                or updated.groups != declared.groups
            ):
                raise ValueError(
                    "Shared width membership must be independent of measurement inputs"
                )
            declared = updated
        for group in declared.groups:
            group_deps = group_inputs(group)
            declared = declared.including_width(group_deps)
        child._dependencies = declared
        child._pending = None

    resolve(root)
    return groups


def _measure_tree(
    node: ExpandedView, proposal: ProposedSize, context: LayoutContext
) -> Measurement:
    """Keep measurement caches and shared widths local to a layout pass."""
    shared_widths: dict[SharedWidthGroup, list[_Child]] = {}

    active: set[SharedWidthGroup] = set()

    @cache
    def shared_width(
        group: SharedWidthGroup, environment: MeasurementEnvironment
    ) -> LayoutDimension:
        if group in active:
            raise ValueError("Circular shared width dependency")
        if group not in shared_widths:
            raise ValueError("No participants registered for shared width")
        active.add(group)
        try:
            widths = [
                child.measure(ProposedSize(), environment=environment).allocation.width
                for child in shared_widths[group]
            ]
            return LayoutDimension.maximum("width", widths)
        finally:
            active.remove(group)

    def lookup(
        group: SharedWidthGroup, environment: MeasurementEnvironment
    ) -> LayoutDimension:
        if group not in groups:
            raise ValueError("No participants registered for shared width")
        return shared_width(group, environment.restricted(groups[group].inputs))

    context = replace(context, _shared_width=lookup)
    child = _Child(node, context, shared_widths)
    groups = _resolve_groups(child, shared_widths)
    try:
        return child.measure(proposal)
    finally:
        shared_widths.clear()
        shared_width.cache_clear()


@dataclass(frozen=True)
class LayoutResult:
    expanded_tree: ExpandedView
    drawable: Drawable
    layout: LayoutSnapshot | None = None


class LayoutEngine:
    """Coordinate measurement, validate plans, then materialize the layout once."""

    def __init__(self, context: LayoutContext) -> None:
        self.context = context

    def measure(
        self,
        node: ExpandedView,
        proposal: ProposedSize,
        *,
        x: Length = pt(0),
        y: Length = pt(0),
        opacity: float = 1.0,
    ) -> Drawable:
        measured = _measure_tree(node, proposal, self.context)
        return _draw(measured.place(x, y), opacity=opacity)

    def layout_view(
        self, node: ExpandedView, width: Length = pt(960), height: Length = pt(540)
    ) -> Drawable:
        return self.layout_result(node, width, height).drawable

    def layout_result(
        self,
        node: ExpandedView,
        width: Length,
        height: Length,
        *,
        inspect: bool = False,
        trace: bool = False,
    ) -> LayoutResult:
        context = self.context
        recorder = None
        if trace:
            from ._recording import TraceRecorder

            recorder = TraceRecorder()
            context = replace(context, _trace=recorder)
        measurement = _measure_tree(node, ProposedSize(width, height), context)
        plan = measurement.plan
        selected = node.applying_selections(plan)
        canvas = DrawableGroup(
            "canvas",
            Bounds(pt(0), pt(0), width, height),
            DrawableMetadata(),
            (_draw(measurement.place()),),
        )
        snapshot = None
        if inspect or trace:
            from ..inspection.snapshot import capture
            from ..inspection.trace import MeasurementTrace

            snapshot = capture(
                measurement,
                canvas,
                MeasurementTrace(recorder.finish()) if recorder else None,
            )
        return LayoutResult(selected, canvas, snapshot)
