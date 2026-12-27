"""Schedule annotation dependencies independently of paint order."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from enum import IntEnum
from heapq import heapify, heappop, heappush

from ...._routing import GroupedRoute, group_paths
from ....drawables import Bounds
from ....identity import ViewIdentity
from ....units import pt
from ... import LayoutChild, LayoutExports, LayoutPlan, Measurement, Placement
from ._plans import ResolvedAnnotation, ResolvedConnector, ResolvedLabel
from ._scope import (
    AnchorScope,
    AnchorTarget,
    AnnotationContext,
    AttachmentState,
    owner_of,
)


class _Phase(IntEnum):
    FIXED = 0
    AUTOMATIC_LABEL = 1
    LABEL_AWARE_ROUTE = 2


@dataclass(frozen=True)
class _Task:
    """An annotation keeps its declaration slot while dependencies are resolved."""

    index: int
    annotation: ResolvedAnnotation
    child: LayoutChild

    @property
    def dependencies(self) -> tuple[AnchorTarget, ...]:
        plan = self.annotation
        if not plan.inherit_visibility:
            return plan.dependencies
        return tuple(dict.fromkeys((*plan.dependencies, *plan.visibility_dependencies)))

    @property
    def group_route(self) -> GroupedRoute | None:
        if isinstance(self.annotation, ResolvedConnector) and isinstance(
            self.annotation.route, GroupedRoute
        ):
            return self.annotation.route
        return None

    @property
    def phase(self) -> _Phase:
        if (
            isinstance(self.annotation, ResolvedConnector)
            and self.annotation.avoid_labels
        ):
            return _Phase.LABEL_AWARE_ROUTE
        if isinstance(self.annotation, ResolvedLabel) and self.annotation.automatic:
            return _Phase.AUTOMATIC_LABEL
        return _Phase.FIXED

    @property
    def owners(self) -> tuple[ViewIdentity, ...]:
        occurrence = self.child.occurrence
        return (occurrence.identity, *occurrence.keyed_descendants)

    def describe_dependency(self, target: AnchorTarget) -> str:
        policy = self.group_route
        prefix = f"route group {policy.group!r}, " if policy else ""
        name = self.child.occurrence.key or self.child.identity
        return f"{prefix}{name!r} requires {target}"

    def inherits_hidden(self, anchors: AnchorScope) -> bool:
        return self.annotation.inherit_visibility and any(
            anchors.state(target)
            in (AttachmentState.HIDDEN, AttachmentState.UNAVAILABLE)
            for target in self.annotation.visibility_dependencies
        )

    def suppress(self, anchors: AnchorScope) -> Placement | None:
        annotation, child = self.annotation, self.child
        # A missing waypoint alone cannot hide a visible connector.
        if not (child.traits.hidden or self.inherits_hidden(anchors)):
            # An unresolved endpoint may suppress the whole connector even
            # when a waypoint has already disappeared.
            if annotation.inherit_visibility and any(
                anchors.state(t) is AttachmentState.PENDING
                for t in annotation.visibility_dependencies
            ):
                return None
            raise ValueError(
                f"Visible annotation depends on an unavailable attachment at {child.identity}"
            )
        anchors.suppress(child.occurrence)
        empty = LayoutPlan.box(
            pt(0),
            pt(0),
            exports=LayoutExports(
                anchor_available=False,
                targets=annotation.targets
                if isinstance(annotation, ResolvedConnector)
                else None,
            ),
        )
        return Measurement(child, None, empty.resolve(child.view_identity)).place(
            hidden=True
        )

    def collect(self, placement: Placement, anchors: AnchorScope) -> Placement:
        if self.inherits_hidden(anchors):
            placement = replace(placement, hidden=True)
        anchors.collect(
            placement, annotation=True, label=isinstance(self.annotation, ResolvedLabel)
        )
        return placement


@dataclass
class _Batch:
    """A singleton annotation or a set of connectors routed atomically."""

    index: int
    policy: GroupedRoute | None
    phase: _Phase
    members: dict[int, _Task] = field(default_factory=dict)
    blocked: set[int] = field(default_factory=set)

    def place(self, context: AnnotationContext) -> tuple[Placement, ...]:
        if self.policy is None:
            (task,) = self.members.values()
            return (task.annotation.place(task.child, context),)
        connectors = []
        for task in self.members.values():
            assert isinstance(task.annotation, ResolvedConnector)
            connectors.append(task.annotation)
        paths = group_paths(
            self.policy, tuple(c.routing_context(context) for c in connectors)
        )
        return tuple(
            c.place_path(t.child, path)
            for c, t, path in zip(connectors, self.members.values(), paths)
        )


def _batches(tasks: Sequence[_Task]) -> list[_Batch]:
    """Map every declaration to a permanent batch, before suppressing members."""
    groups: dict[str, _Batch] = {}
    result = []
    for task in tasks:
        policy = task.group_route
        batch = _Batch(task.index, policy, task.phase)
        if policy is not None:
            batch = groups.setdefault(policy.group, batch)
            if policy != batch.policy or task.phase != batch.phase:
                raise ValueError(
                    f"Conflicting policies for route group {policy.group!r}"
                )
        batch.members[task.index] = task
        batch.blocked.add(task.index)
        result.append(batch)
    return result


@dataclass
class _Inputs:
    """Inputs settle individually. A missing one can suppress a still-blocked task."""

    pending: int = 0
    unavailable: bool = False

    def register(self, state: AttachmentState) -> None:
        if state is AttachmentState.UNAVAILABLE:
            self.unavailable = True
        elif state is AttachmentState.PENDING:
            self.pending += 1


class _Schedule:
    """One reverse dependency index for readiness, suppression and route demand."""

    def __init__(self, tasks: Sequence[_Task], anchors: AnchorScope):
        self.anchors = anchors
        self.batches = _batches(tasks)
        self.inputs = [_Inputs() for _ in tasks]
        self.outputs: list[list[tuple[_Task, AnchorTarget]]] = [[] for _ in tasks]
        self.ready: list[tuple[_Phase, int, int]] = []
        self.placements: dict[int, Placement] = {}
        self.ranked = False
        self.unplaceable: set[int] = set()
        self.has_labels = any(isinstance(t.annotation, ResolvedLabel) for t in tasks)
        producers = {owner: task.index for task in tasks for owner in task.owners}
        for task in tasks:
            for target in task.dependencies:
                state = anchors.state(target)
                self.inputs[task.index].register(state)
                if state is AttachmentState.PENDING:
                    owner = owner_of(target)
                    if owner not in producers:
                        raise ValueError(
                            f"Anchor target is outside this Annotated: {target}"
                        )
                    self.outputs[producers[owner]].append((task, target))
        self._settle(list(tasks))

    def _publish(self, task: _Task, placement: Placement, changed: list[_Task]) -> None:
        self.placements[task.index] = placement
        for consumer, target in self.outputs[task.index]:
            # Validate even a suppressed consumer's named attachments.
            state = self.anchors.state(target)
            if state is AttachmentState.PENDING:
                raise ValueError(f"Annotation did not publish its attachment: {target}")
            inputs = self.inputs[consumer.index]
            inputs.pending -= 1
            inputs.register(state)
            changed.append(consumer)

    def _settle(self, changed: list[_Task]) -> None:
        """Propagate suppression before selecting any further routes."""
        while changed:
            task = changed.pop()
            index = task.index
            batch = self.batches[index]
            if index not in batch.blocked:
                continue
            inputs = self.inputs[index]
            if inputs.unavailable:
                self._exclude_dependents(index)
                empty = task.suppress(self.anchors)
                if empty is None:
                    continue
                del batch.members[index]
                self._publish(task, empty, changed)
            elif inputs.pending:
                continue
            batch.blocked.remove(index)
            if batch.members and not batch.blocked:
                heappush(self.ready, self._priority(batch))

    def _exclude_dependents(self, index: int) -> None:
        """Exclude impossible paths from demand before paint visibility settles.

        A missing attachment makes every downstream label impossible, even
        one also reachable along a second, available path. Other members of
        the same routing group can still publish their own geometry.
        """
        pending = [index]
        while pending:
            current = pending.pop()
            if current in self.unplaceable:
                continue
            self.unplaceable.add(current)
            self.ranked = False
            pending.extend(task.index for task, _ in self.outputs[current])

    def _priority(self, batch: _Batch) -> tuple[_Phase, int, int]:
        priority = 0
        if batch.phase == _Phase.AUTOMATIC_LABEL:
            label = batch.members[batch.index].annotation
            assert isinstance(label, ResolvedLabel)
            priority = label.priority
        elif batch.phase == _Phase.LABEL_AWARE_ROUTE and self.ranked:
            priority = self._label_demand(batch)
        return batch.phase, -priority, batch.index

    def _label_demand(self, batch: _Batch) -> int:
        """Prefer routes unlocking more labels without introducing hard dependencies."""
        count = 0
        seen = set()
        stack = [batch]
        while stack:
            current = stack.pop()
            if current.index in seen:
                continue
            seen.add(current.index)
            for task in current.members.values():
                if task.index in self.unplaceable:
                    continue
                if isinstance(task.annotation, ResolvedLabel):
                    count += 1
                for child, _ in self.outputs[task.index]:
                    downstream = self.batches[child.index]
                    if child.index not in self.unplaceable:
                        stack.append(downstream)
        return count

    def run(self, context: AnnotationContext) -> None:
        while self.ready:
            # Ranking walks downstream dependencies. A sole candidate,
            # even in a long chain of label-aware routes, needs no ranking.
            if (
                self.has_labels
                and not self.ranked
                and len(self.ready) > 1
                and self.ready[0][0] == _Phase.LABEL_AWARE_ROUTE
            ):
                self.ranked = True
                self.ready = [self._priority(self.batches[i]) for _, _, i in self.ready]
                heapify(self.ready)
            _, _, index = heappop(self.ready)
            if not self.ready:
                self.ranked = False
            batch = self.batches[index]
            changed: list[_Task] = []
            for task, placement in zip(batch.members.values(), batch.place(context)):
                self._publish(task, task.collect(placement, self.anchors), changed)
            self._settle(changed)


def place_annotations(
    annotations: Sequence[ResolvedAnnotation],
    children: Sequence[LayoutChild],
    anchors: AnchorScope,
    container: Bounds,
) -> tuple[Placement, ...]:
    """Resolve forward references and let automatic labels see all ready obstacles."""
    tasks = [_Task(i, a, c) for i, (a, c) in enumerate(zip(annotations, children))]
    schedule = _Schedule(tasks, anchors)
    schedule.run(anchors.context(container))
    if len(schedule.placements) != len(tasks):
        unresolved = sorted(
            {
                task.describe_dependency(target)
                for task in tasks
                if task.index not in schedule.placements
                for target in task.dependencies
                if anchors.state(target) is AttachmentState.PENDING
            }
        )
        raise ValueError(
            "Annotation dependencies could not be resolved; "
            "there may be a cycle involving: " + ", ".join(unresolved)
        )
    return tuple(schedule.placements[task.index] for task in tasks)
