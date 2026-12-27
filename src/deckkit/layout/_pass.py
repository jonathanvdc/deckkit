"""One pass over expanded occurrences, with isolated measurement caches."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import partial
from typing import TYPE_CHECKING

from ..identity import RootSegment
from .declarations import dependencies_of, preferences_of, relationships_of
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
from .plans import LayoutResult
from .proposals import ProposedSize

if TYPE_CHECKING:
    from ..expanded_views import ExpandedView
    from .evidence import MeasurementRequest, MeasurementResult


@dataclass(frozen=True)
class _Computation:
    result: LayoutResult
    evidence: MeasurementResult | None = None


@dataclass(frozen=True, eq=False)
class _Entry:
    node: ExpandedView
    occurrence: LayoutOccurrence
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
    def dependencies(self) -> LayoutDependencies:
        return self.layout_pass.resolver.resolved[self.occurrence].dependencies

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


@dataclass(frozen=True)
class _ChildInfo:
    occurrence: LayoutOccurrence
    dependencies: LayoutDependencies

    @property
    def traits(self) -> LayoutTraits:
        return self.occurrence.traits


class DependencyResolver:
    """Register relationships first, then evaluate dependencies once in dependency order."""

    def __init__(self) -> None:
        self.resolved: dict[LayoutOccurrence, _ChildInfo] = {}
        self.members: dict[SharedWidthGroup, list[_Child]] = {}
        self.groups: dict[SharedWidthGroup, LayoutDependencies] = {}
        self.reads: dict[LayoutOccurrence, tuple[SharedWidthGroup, ...]] = {}
        self._active: set[_Child] = set()

    def resolve(self, root: _Child) -> None:
        self._register(root)
        self._resolve(root)

    def _register(self, child: _Child) -> None:
        policy = child.entry.node.layout
        links = relationships_of(
            policy, tuple(c.occurrence for c in child.entry.children)
        )
        if links:
            children = {c.occurrence: c for c in child.entry.children}
            declared = dict.fromkeys(links)
            self.reads[child.occurrence] = tuple(
                dict.fromkeys(link.group for link in declared)
            )
            for link in declared:
                if link.participant is None:
                    continue
                member = children.get(link.participant)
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
        declared = dependencies_of(
            policy, tuple(self.resolved[c.occurrence] for c in child.entry.children)
        )
        for group in self.reads.get(child.occurrence, ()):
            declared = declared.including_width(self._group_inputs(group))
        self.resolved[child.occurrence] = _ChildInfo(child.occurrence, declared)
        self._active.remove(child)


class MeasurementCache:
    """One cache entry per occurrence, offer and relevant environment."""

    def __init__(self) -> None:
        self.results: dict[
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
        self.context = replace(context, tracing=trace, _shared_width=None)
        self._cache: MeasurementCache | None = None
        self.resolver = DependencyResolver()
        self._active: set[SharedWidthGroup] = set()
        self.views: dict[LayoutOccurrence, ExpandedView] = {}

    @property
    def cache(self) -> MeasurementCache:
        if self._cache is None:
            raise RuntimeError("Measurement requires an active layout pass")
        return self._cache

    def _build(self, node: ExpandedView) -> _Child:
        meta = node.metadata
        segment = node.view_identity.segments[-1]
        assert not isinstance(segment, RootSegment)
        children = tuple(self._build(c) for c in node.layout_children)
        # The absence of a declaration is not a promise of no guide exports.
        declared = getattr(node.layout, "guide_exports", None)
        guides = set(declared) if declared is not None else None
        keyed = []
        for child in children:
            if child.traits.guide_overrides is None:
                guides = None
            elif guides is not None:
                guides.update(child.traits.guide_overrides)
            # Keys are scoped, so a keyed descendant need not have its
            # structural parent's identity as a prefix.
            if child.occurrence.scope == meta.key_scope:
                if child.occurrence.key is not None:
                    keyed.append(child.view_identity)
                keyed.extend(child.occurrence.keyed_descendants)
        preferences = preferences_of(node.layout, tuple(c.occurrence for c in children))
        for modifier in node.modifiers:
            if modifier[0] == "layout_preference":
                preferences = preferences.merging(modifier[1])
            elif modifier[0] == "alignment_guide" and guides is not None:
                guides.add(modifier[1][0])
        occurrence = LayoutOccurrence(
            node.view_identity,
            meta.key,
            meta.key_scope,
            segment.view_type,
            type(node.layout),
            meta.role,
            LayoutTraits(
                meta.hidden,
                frozenset(guides) if guides is not None else None,
                preferences,
            ),
            tuple(keyed),
        )

        self.views[occurrence] = node
        entry = _Entry(node, occurrence, children)
        return _Child(self, entry, self.context.environment)

    def run(self, node: ExpandedView, proposal: ProposedSize) -> Measurement:
        root = self._build(node.layout_source)
        try:
            self.resolver.resolve(root)
            self._cache = MeasurementCache()
            return root.measure(proposal)
        finally:
            self._cache = None
            self.resolver.members.clear()

    def shared_width(
        self,
        declared: tuple[SharedWidthGroup, ...],
        group: SharedWidthGroup,
        environment: MeasurementEnvironment,
    ) -> LayoutDimension:
        widths_cache = self.cache.widths
        if group not in declared:
            raise ValueError(
                "Declare this shared width in relationships() before reading it"
            )
        if group in self._active:
            raise ValueError("Circular shared width dependency")
        environment = environment.restricted(self.resolver.groups[group].inputs)
        key = group, environment
        if key not in widths_cache:
            self._active.add(group)
            try:
                widths = [
                    c.measure(ProposedSize(), environment=environment).allocation.width
                    for c in self.resolver.members[group]
                ]
                widths_cache[key] = LayoutDimension.maximum("width", widths)
            finally:
                self._active.remove(group)
        return widths_cache[key]

    def measure(
        self,
        child: _Child,
        proposal: ProposedSize,
        environment: MeasurementEnvironment,
        observe: Callable[[MeasurementRequest], None] | None,
    ) -> Measurement:
        cache = self.cache
        context = self.context
        declared = self.resolver.reads.get(child.occurrence)
        if declared or environment != context.environment:
            context = replace(
                context,
                environment=environment,
                _shared_width=partial(self.shared_width, declared)
                if declared
                else None,
            )
        recorder = self.recorder
        key = cache.key(child, proposal, environment)
        cached = cache.results.get(key)
        if recorder is None:
            if cached is None:
                try:
                    cached = _Computation(self._compute(child, proposal, context))
                except LayoutOverflow as error:
                    if error.owner is not None:
                        raise
                    raise error.propagated(child.view_identity, None) from error
                cache.results[key] = cached
            return Measurement(child, proposal, cached.result)
        pending = recorder.begin(proposal)
        result = None
        failure = None
        try:
            result = (
                cached.result
                if cached
                else self._compute(child, pending.local_proposal._local(), context)
            )
        except LayoutOverflow as exc:
            failure = exc
            raise exc.propagated(
                child.view_identity, pending.local_proposal.binding
            ) from exc
        finally:
            request = recorder.complete(
                pending,
                child,
                context,
                result,
                failure,
                cached.evidence if cached else None,
            )
            if observe is not None and (result is not None or failure is not None):
                observe(request)
        if cached is None:
            cache.results[key] = _Computation(result, request.result)
        return Measurement._recorded(child, result, request)

    def _compute(
        self, child: _Child, proposal: ProposedSize, context: LayoutContext
    ) -> LayoutResult:
        node = child.entry.node
        children = tuple(
            c
            if c.environment == context.environment
            else replace(c, environment=context.environment)
            for c in child.entry.children
        )
        plan = node.layout.measure(proposal, children, context)
        if plan.placements:
            handles = {c.occurrence: c for c in children}
            if any(
                handles.get(p.child.occurrence) is not p.child for p in plan.placements
            ):
                raise ValueError(
                    f"Layout at {child.identity} placed an unrelated child"
                )
        if plan.exports.vertical_guides and any(
            not child.traits.may_override(g) for g in plan.exports.vertical_guides
        ):
            raise ValueError(f"Layout at {child.identity} exported an undeclared guide")
        result = plan.resolve(child.view_identity, proposal=proposal)
        for modifier in node.modifiers:
            if modifier[0] == "alignment_guide":
                guide, compute = modifier[1]
                result = replace(
                    result,
                    local_exports=replace(
                        result.local_exports,
                        vertical_guides={
                            **result.local_exports.vertical_guides,
                            guide: compute(result),
                        },
                    ),
                )
        return result
