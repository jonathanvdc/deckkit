"""One pass over expanded occurrences, with isolated measurement caches."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Protocol, runtime_checkable

from ..identity import RootSegment, ViewIdentity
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
    SharedWidth,
    SharedWidthGroup,
)
from .plans import LayoutPlan, checked
from .proposals import ProposedSize

if TYPE_CHECKING:
    from ..expanded_views import ExpandedView
    from .evidence import MeasurementRequest, MeasurementResult


@dataclass(frozen=True)
class _Computation:
    plan: LayoutPlan
    evidence: MeasurementResult | None = None


@runtime_checkable
class _DeclaresDependencies(Protocol):
    def dependencies(self, children: Sequence[LayoutChild]) -> LayoutDependencies: ...


@runtime_checkable
class _DeclaresRelationships(Protocol):
    def relationships(
        self, children: Sequence[LayoutOccurrence]
    ) -> Sequence[SharedWidth]: ...


@dataclass(frozen=True, eq=False)
class _Entry:
    node: ExpandedView
    occurrence: LayoutOccurrence
    traits: LayoutTraits
    children: tuple[_Child, ...]


@dataclass(frozen=True, eq=False)
class _Child(LayoutChild):
    layout_pass: LayoutPass
    entry: _Entry
    environment: MeasurementEnvironment

    @property
    def occurrence(self) -> LayoutOccurrence:
        return self.entry.occurrence

    @property
    def traits(self) -> LayoutTraits:
        return self.entry.traits

    @property
    def dependencies(self) -> LayoutDependencies:
        return self.layout_pass.resolver.resolved[self.occurrence]

    def measure(
        self,
        proposal: ProposedSize,
        *,
        environment: MeasurementEnvironment | None = None,
        observe: Callable[[MeasurementRequest], None] | None = None,
    ) -> Measurement:
        return self.layout_pass.measure(
            self, proposal, environment or self.environment, observe
        )


class DependencyResolver:
    """Register relationships first, then evaluate dependencies once in dependency order."""

    def __init__(self) -> None:
        self.resolved: dict[LayoutOccurrence, LayoutDependencies] = {}
        self.members: dict[SharedWidthGroup, list[_Child]] = {}
        self.groups: dict[SharedWidthGroup, LayoutDependencies] = {}
        self._reads: dict[_Child, tuple[SharedWidthGroup, ...]] = {}
        self._active: set[_Child] = set()

    def resolve(self, root: _Child) -> None:
        self._register(root)
        self._resolve(root)
        self._reads.clear()

    def _register(self, child: _Child) -> None:
        policy = child.entry.node.layout
        if isinstance(policy, _DeclaresRelationships):
            declared = tuple(
                policy.relationships(tuple(c.occurrence for c in child.entry.children))
            )
            self._reads[child] = tuple(link.group for link in declared)
            for link in declared:
                if link.participant is None:
                    continue
                member = next(
                    (
                        c
                        for c in child.entry.children
                        if c.occurrence is link.participant
                    ),
                    None,
                )
                if member is None:
                    raise ValueError("Shared widths require direct children")
                self.members.setdefault(link.group, []).append(member)
        for c in child.entry.children:
            self._register(c)

    def _group_inputs(self, group: SharedWidthGroup) -> LayoutDependencies:
        if group not in self.groups:
            if group not in self.members:
                raise ValueError("No participants registered for shared width")
            for child in self.members[group]:
                self._resolve(child)
            self.groups[group] = LayoutDependencies.combining(self.members[group])
        return self.groups[group]

    def _resolve(self, child: _Child) -> None:
        if child.occurrence in self.resolved:
            return
        if child in self._active:
            raise ValueError(f"Circular shared width dependency at {child.identity}")
        self._active.add(child)
        for c in child.entry.children:
            self._resolve(c)
        policy = child.entry.node.layout
        declared = (
            policy.dependencies(child.entry.children)
            if isinstance(policy, _DeclaresDependencies)
            else LayoutDependencies()
        )
        for group in self._reads.get(child, ()):
            declared = declared.including_width(self._group_inputs(group))
        self.resolved[child.occurrence] = declared
        self._active.remove(child)


class MeasurementCache:
    """One cache entry per occurrence, offer and relevant environment."""

    def __init__(self) -> None:
        self.plans: dict[
            tuple[_Entry, ProposedSize, MeasurementEnvironment], _Computation
        ] = {}
        self.widths: dict[
            tuple[SharedWidthGroup, MeasurementEnvironment], LayoutDimension
        ] = {}

    def key(
        self, child: _Child, offer: ProposedSize, environment: MeasurementEnvironment
    ) -> tuple[_Entry, ProposedSize, MeasurementEnvironment]:
        return child.entry, offer, environment.restricted(child.dependencies.inputs)


class LayoutPass:
    def __init__(self, context: LayoutContext, *, trace: bool = False):
        from ._recording import TraceRecorder

        self.recorder = TraceRecorder() if trace else None
        self.context = replace(context, tracing=trace, _shared_width=self.shared_width)
        self.cache = MeasurementCache()
        self.resolver = DependencyResolver()
        self._active: set[SharedWidthGroup] = set()
        self.views: dict[LayoutOccurrence, ExpandedView] = {}

    def _build(self, node: ExpandedView) -> _Child:
        meta = node.metadata
        segment = node.view_identity.segments[-1]
        assert not isinstance(segment, RootSegment)
        occurrence = LayoutOccurrence(
            node.view_identity,
            meta.key,
            meta.key_scope,
            segment.view_type,
            type(node.layout),
            meta.role,
        )
        traits = LayoutTraits(
            meta.hidden, meta.flex, meta.flex_minimum, meta.stretches_cross_axis
        )

        self.views[occurrence] = node
        entry = _Entry(
            node,
            occurrence,
            traits,
            tuple(self._build(c) for c in node.layout_children),
        )
        return _Child(self, entry, self.context.environment)

    def run(self, node: ExpandedView, proposal: ProposedSize) -> Measurement:
        root = self._build(node)
        try:
            self.resolver.resolve(root)
            return root.measure(proposal)
        finally:
            self.cache.plans.clear()
            self.cache.widths.clear()
            self.resolver.members.clear()
            self.context = replace(self.context, _shared_width=None)

    def shared_width(
        self, group: SharedWidthGroup, environment: MeasurementEnvironment
    ) -> LayoutDimension:
        if group not in self.resolver.groups:
            raise ValueError("No participants registered for shared width")
        if group in self._active:
            raise ValueError("Circular shared width dependency")
        environment = environment.restricted(self.resolver.groups[group].inputs)
        key = group, environment
        if key not in self.cache.widths:
            self._active.add(group)
            try:
                widths = [
                    c.measure(ProposedSize(), environment=environment).allocation.width
                    for c in self.resolver.members[group]
                ]
                self.cache.widths[key] = LayoutDimension.maximum("width", widths)
            finally:
                self._active.remove(group)
        return self.cache.widths[key]

    def measure(
        self,
        child: _Child,
        proposal: ProposedSize,
        environment: MeasurementEnvironment,
        observe: Callable[[MeasurementRequest], None] | None,
    ) -> Measurement:
        context = self.context
        if environment != context.environment:
            context = replace(context, environment=environment)
        recorder = self.recorder
        key = self.cache.key(child, proposal, environment)
        cached = self.cache.plans.get(key)
        if recorder is None:
            if cached is None:
                try:
                    cached = _Computation(self._compute(child, proposal, context))
                except LayoutOverflow as error:
                    if error.owner is not None:
                        raise
                    raise error.propagated(child.view_identity, None) from error
                self.cache.plans[key] = cached
            return Measurement(child, proposal, cached.plan)
        reference = recorder.begin(proposal)
        plan = None
        failure = None
        try:
            plan = (
                cached.plan
                if cached
                else self._compute(child, proposal._local(), context)
            )
        except LayoutOverflow as exc:
            failure = exc
            raise exc.propagated(child.view_identity, proposal.binding) from exc
        finally:
            request = recorder.complete(
                reference,
                child,
                context,
                plan,
                failure,
                cached.evidence if cached else None,
            )
            if observe is not None and (plan is not None or failure is not None):
                observe(request)
        if cached is None:
            self.cache.plans[key] = _Computation(plan, request.result)
        return Measurement._recorded(child, plan, request)

    def _compute(
        self, child: _Child, proposal: ProposedSize, context: LayoutContext
    ) -> LayoutPlan:
        node = child.entry.node
        children = tuple(
            c
            if c.environment == context.environment
            else replace(c, environment=context.environment)
            for c in child.entry.children
        )
        plan = node.layout.measure(proposal, children, context)
        plan = checked(plan, child.identity)
        for modifier in node.modifiers:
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
                raise ValueError(
                    f"Layout at {child.identity} placed an unrelated child"
                )
            identity = placement.child.view_identity
            if identity in placed:
                raise ValueError(
                    f"Layout at {child.identity} placed child {identity} more than once"
                )
            placed.add(identity)
        return plan
