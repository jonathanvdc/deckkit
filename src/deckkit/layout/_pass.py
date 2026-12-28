"""One pass over expanded occurrences, with isolated measurement caches."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from functools import partial
from typing import TYPE_CHECKING

from ..identity import RootSegment, ViewIdentity
from ..units import Length, matches
from .declarations import dependencies_of, preferences_of, relationships_of
from .dimensions import LayoutDimension
from .measurement import (
    LayoutChild,
    LayoutContext,
    LayoutDependencies,
    LayoutOccurrence,
    LayoutOverflow,
    LayoutRejection,
    LayoutTraits,
    Measurement,
    MeasurementEnvironment,
    SharedWidth,
    SharedWidthGroup,
)
from .placement import resolve_vertical_alignment
from .plans import LayoutResult
from .proposals import ProposedSize

if TYPE_CHECKING:
    from ..expanded_views import ExpandedView
    from .evidence import MeasurementRequest, MeasurementResult


@dataclass(frozen=True)
class _Computation:
    result: LayoutResult | LayoutRejection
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

    def probe(
        self,
        proposal: ProposedSize,
        *,
        environment: MeasurementEnvironment | None = None,
        observe: Callable[[MeasurementRequest], None] | None = None,
    ) -> Measurement | LayoutRejection:
        return self.layout_pass.probe(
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

    def register(
        self,
        occurrence: LayoutOccurrence,
        children: Sequence[_Child],
        links: Sequence[SharedWidth],
    ) -> None:
        """Record static links as the occurrence tree is built."""
        if not links:
            return
        by_occurrence = {child.occurrence: child for child in children}
        declared = dict.fromkeys(links)
        self.reads[occurrence] = tuple(dict.fromkeys(link.group for link in declared))
        for link in declared:
            if link.participant is None:
                continue
            member = by_occurrence.get(link.participant)
            if member is None:
                raise ValueError("Shared widths require direct children")
            self.members.setdefault(link.group, []).append(member)

    def _group_inputs(self, group: SharedWidthGroup) -> LayoutDependencies:
        if group not in self.groups:
            if group not in self.members:
                raise ValueError("No participants registered for shared width")
            for child in self.members[group]:
                self.resolve(child)
            self.groups[group] = LayoutDependencies.combining(self.members[group])
        return self.groups[group]

    def resolve(self, child: _Child) -> None:
        if child.occurrence in self.resolved:
            return
        if child in self._active:
            raise ValueError(f"Circular shared width dependency at {child.identity}")
        self._active.add(child)
        for c in child.entry.children:
            self.resolve(c)
        policy = child.entry.node.layout
        declared = dependencies_of(
            policy, tuple(self.resolved[c.occurrence] for c in child.entry.children)
        )
        if declared.simple_box and any(
            m[0] == "alignment_guide" and m[1][0] == resolve_vertical_alignment("top")
            for m in child.entry.node.modifiers
        ):
            declared = replace(declared, simple_box=False)
        for group in self.reads.get(child.occurrence, ()):
            declared = declared.including_width(self._group_inputs(group))
        self.resolved[child.occurrence] = _ChildInfo(child.occurrence, declared)
        self._active.remove(child)


_SHARED_WIDTH_GUIDANCE = (
    "Use a common sizing scope. When fitting fonts, apply fit_font() "
    "before shared_width() on participating views."
)


class MeasurementCache:
    """One cache entry per occurrence, offer and relevant environment."""

    def __init__(self) -> None:
        self.results: dict[
            tuple[_Entry, ProposedSize, MeasurementEnvironment], _Computation
        ] = {}
        self.widths: dict[
            tuple[SharedWidthGroup, MeasurementEnvironment], LayoutDimension
        ] = {}

        # Results remain alive in this cache for the entire pass. Index by
        # identity since similar geometries can come from different probes.
        self.reads: dict[int, dict[SharedWidthGroup, Length]] = {}

    def validate_widths(self, result: LayoutResult) -> None:
        """Check only the chosen placements. Discarded probes may disagree."""
        if len(self.widths) <= 1:
            return
        chosen: dict[SharedWidthGroup, tuple[Length, ViewIdentity]] = {}
        pending = [result]
        while pending:
            current = pending.pop()
            for group, width in self.reads.get(id(current), {}).items():
                other, owner = chosen.setdefault(group, (width, current.owner))
                if not matches(width, other):
                    raise ValueError(
                        f"SharedWidthGroup resolved to {other} at {owner} "
                        f"and {width} at {current.owner}. {_SHARED_WIDTH_GUIDANCE}"
                    )
            pending.extend(p.result for p in current.placements)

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
        keyed = []
        for child in children:
            # Keys are scoped, so a keyed descendant need not have its
            # structural parent's identity as a prefix.
            if child.occurrence.scope == meta.key_scope:
                if child.occurrence.key is not None:
                    keyed.append(child.view_identity)
                keyed.extend(child.occurrence.keyed_descendants)
        occurrences = tuple(c.occurrence for c in children)
        preferences = preferences_of(node.layout, occurrences)
        for modifier in node.modifiers:
            if modifier[0] == "layout_preference":
                preferences = preferences.merging(modifier[1])
        occurrence = LayoutOccurrence(
            node.view_identity,
            meta.key,
            meta.key_scope,
            segment.view_type,
            type(node.layout),
            meta.role,
            LayoutTraits(meta.hidden, preferences),
            tuple(keyed),
            tags=meta.tags,
        )

        self.resolver.register(
            occurrence, children, relationships_of(node.layout, occurrences)
        )
        self.views[occurrence] = node
        entry = _Entry(node, occurrence, children)
        return _Child(self, entry, self.context.environment)

    def run(self, node: ExpandedView, proposal: ProposedSize) -> Measurement:
        try:
            root = self._build(node.layout_source)
            self.resolver.resolve(root)
            self._cache = MeasurementCache()
            measured = root.measure(proposal)
            self.cache.validate_widths(measured.result)
            return measured
        finally:
            self._cache = None
            self.resolver.members.clear()

    def shared_width(
        self,
        declared: tuple[SharedWidthGroup, ...],
        reads: dict[SharedWidthGroup, Length],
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
        inputs = self.resolver.groups[group]
        for required in inputs.required:
            if environment.get(required) is None:
                raise ValueError(
                    f"SharedWidthGroup needs {required.name!r} for all members. "
                    f"{_SHARED_WIDTH_GUIDANCE}"
                )
        environment = environment.restricted(inputs.inputs)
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
        reads[group] = widths_cache[key].value
        return widths_cache[key]

    def probe(
        self,
        child: _Child,
        proposal: ProposedSize,
        environment: MeasurementEnvironment,
        observe: Callable[[MeasurementRequest], None] | None,
    ) -> Measurement | LayoutRejection:
        cache = self.cache
        context = self.context
        if environment != context.environment:
            context = replace(context, environment=environment)
        recorder = self.recorder
        key = cache.key(child, proposal, environment)
        cached = cache.results.get(key)
        if recorder is None:
            if cached is None:
                cached = _Computation(self._attempt(child, proposal, context))
                cache.results[key] = cached
            if isinstance(cached.result, LayoutRejection):
                return cached.result._bound(child.view_identity)
            return Measurement(child, proposal, cached.result)
        pending = recorder.begin(proposal)
        outcome = None
        try:
            outcome = (
                cached.result
                if cached
                else self._attempt(child, pending.local_proposal._local(), context)
            )
        finally:
            request = recorder.complete(
                pending,
                child,
                context,
                outcome,
                cached.evidence if cached else None,
            )
        if cached is None:
            cache.results[key] = _Computation(outcome, request.result)
        if observe is not None:
            observe(request)
        if isinstance(outcome, LayoutRejection):
            return outcome._bound(child.view_identity, pending.local_proposal.binding)
        return Measurement._recorded(child, outcome, request)

    def _attempt(
        self, child: _Child, proposal: ProposedSize, context: LayoutContext
    ) -> LayoutResult | LayoutRejection:
        try:
            return self._compute(child, proposal, context)
        except LayoutOverflow as error:
            return error.rejection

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
        declared = self.resolver.reads.get(child.occurrence)
        if declared:
            reads: dict[SharedWidthGroup, Length] = {}
            context = replace(
                context,
                _shared_width=partial(self.shared_width, declared, reads),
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
        if child.dependencies.simple_box and (
            not plan.geometry.is_box
            or resolve_vertical_alignment("top") in plan.exports.vertical_guides
        ):
            raise ValueError(
                f"Layout at {child.identity} violated its simple box declaration"
            )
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
        if declared:
            self.cache.reads[id(result)] = reads
        return result
