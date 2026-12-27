"""Schedule annotation dependencies independently of paint order."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from heapq import heapify, heappop, heappush

from ...._routing import (
    GroupedRoute,
    group_paths,
)
from ....drawables import Bounds
from ....identity import ViewIdentity
from ....units import pt
from ... import (
    LayoutChild,
    LayoutExports,
    LayoutPlan,
    Measurement,
    Placement,
)
from ._plans import ResolvedAnnotation, ResolvedConnector, ResolvedLabel
from ._scope import AnchorScope, AnchorTarget, AttachmentState, owner_of


@dataclass(frozen=True)
class _Task:
    """An annotation keeps its declaration slot while dependencies are resolved."""

    index: int
    annotation: ResolvedAnnotation
    child: LayoutChild

    @property
    def group_route(self) -> GroupedRoute | None:
        if isinstance(self.annotation, ResolvedConnector) and isinstance(
            self.annotation.route, GroupedRoute
        ):
            return self.annotation.route
        return None

    @property
    def after_labels(self) -> bool:
        return (
            isinstance(self.annotation, ResolvedConnector)
            and self.annotation.avoid_labels
        )

    @property
    def owners(self) -> tuple[ViewIdentity, ...]:
        occurrence = self.child.occurrence
        return (occurrence.identity, *occurrence.keyed_descendants)

    def priority(self, needed_by: int) -> tuple[int, int]:
        if self.after_labels:
            return (2, -needed_by)
        if isinstance(self.annotation, ResolvedLabel) and self.annotation.automatic:
            return (1, -self.annotation.priority)
        return (0, 0)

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

    def suppress_if_unavailable(self, anchors: AnchorScope) -> Placement | None:
        annotation, child = self.annotation, self.child
        if not anchors.unavailable or not any(
            anchors.state(target) is AttachmentState.UNAVAILABLE
            for target in annotation.dependencies
        ):
            return None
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

    def publish(self, placement: Placement, anchors: AnchorScope) -> Placement:
        if self.inherits_hidden(anchors):
            placement = replace(placement, hidden=True)
        anchors.collect(
            placement, annotation=True, label=isinstance(self.annotation, ResolvedLabel)
        )
        return placement


def _batches(tasks: Sequence[_Task]) -> list[list[_Task]]:
    groups: dict[str, list[_Task]] = {}
    pending: list[list[_Task]] = []
    for task in tasks:
        policy = task.group_route
        if policy is None:
            pending.append([task])
            continue
        if policy.group not in groups:
            groups[policy.group] = []
            pending.append(groups[policy.group])
        batch = groups[policy.group]
        if batch and policy != batch[0].group_route:
            raise ValueError(f"Conflicting policies for route group {policy.group!r}")
        batch.append(task)
    return pending


def _place_ready(
    batch: Sequence[_Task],
    anchors: AnchorScope,
    container: Bounds,
) -> tuple[Placement, ...]:
    context = anchors.context(container)
    policy = batch[0].group_route
    if policy is None:
        (task,) = batch
        return (task.annotation.place(task.child, context),)
    connectors = []
    for task in batch:
        assert isinstance(task.annotation, ResolvedConnector)
        connectors.append(task.annotation)
    requests = tuple(c.routing_context(context) for c in connectors)
    paths = group_paths(policy, requests)
    return tuple(
        c.place_path(t.child, path) for c, t, path in zip(connectors, batch, paths)
    )


def _available_tasks(
    tasks: Sequence[_Task],
    anchors: AnchorScope,
    placements: dict[int, Placement],
) -> list[_Task]:
    """Drop suppressed annotations and propagate the loss to their dependents."""
    if not anchors.unavailable:
        return list(tasks)
    subscribers: dict[ViewIdentity, list[_Task]] = {}
    pending = []
    for task in tasks:
        for target in task.annotation.dependencies:
            subscribers.setdefault(owner_of(target), []).append(task)
        if any(
            anchors.state(t) is AttachmentState.UNAVAILABLE
            for t in task.annotation.dependencies
        ):
            pending.append(task)
    while pending:
        task = pending.pop()
        if task.index in placements:
            continue
        empty = task.suppress_if_unavailable(anchors)
        if empty is not None:
            placements[task.index] = empty
            for owner in task.owners:
                pending.extend(subscribers.pop(owner, ()))
    return [t for t in tasks if t.index not in placements]


def _label_demand(batches: Sequence[Sequence[_Task]]) -> list[int]:
    """Prefer routes that unlock labels over routes that can avoid those labels."""
    demand = [0] * len(batches)
    if sum(batch[0].after_labels for batch in batches) < 2:
        return demand
    subscribers: dict[ViewIdentity, list[int]] = {}
    for i, batch in enumerate(batches):
        for task in batch:
            for target in task.annotation.dependencies:
                subscribers.setdefault(owner_of(target), []).append(i)
    # Preferences never create hard dependencies. If two routes need each
    # other's labels we still make progress, breaking ties by declaration.
    for index, batch in enumerate(batches):
        if not batch[0].after_labels:
            continue
        seen = set()
        stack = [index]
        while stack:
            item = stack.pop()
            if item in seen:
                continue
            seen.add(item)
            if isinstance(batches[item][0].annotation, ResolvedLabel):
                demand[index] += 1
            for task in batches[item]:
                for owner in task.owners:
                    stack.extend(subscribers.get(owner, ()))
    return demand


class _Dependencies:
    """Subscribe once per input, even if a different input may suppress the task."""

    def __init__(self, tasks: Sequence[_Task], anchors: AnchorScope):
        self.subscribers: dict[ViewIdentity, list[tuple[_Task, AnchorTarget]]] = {}
        producers = {owner for task in tasks for owner in task.owners}
        for task in tasks:
            for target in task.annotation.dependencies:
                if anchors.state(target) is not AttachmentState.PENDING:
                    continue
                owner = owner_of(target)
                if owner not in producers:
                    raise ValueError(
                        f"Anchor target is outside this Annotated: {target}"
                    )
                self.subscribers.setdefault(owner, []).append((task, target))

    def validate(self, task: _Task, anchors: AnchorScope) -> None:
        for owner in task.owners:
            for _, target in self.subscribers.get(owner, ()):
                if anchors.state(target) is AttachmentState.PENDING:
                    raise ValueError(
                        f"Annotation did not publish its attachment: {target}"
                    )


class _Schedule:
    """Wake deferred work only when one of its attachment owners finishes."""

    def __init__(self, tasks: Sequence[_Task]):
        # Validate the complete declarations even when some inputs are absent.
        batches = _batches(tasks)
        self._unavailable = -1
        self._queue(batches, [0] * len(batches))

    def _queue(self, batches: list[list[_Task]], demand: list[int]) -> None:
        self.pending = dict(enumerate(batches))
        self.priorities = [batch[0].priority(n) for batch, n in zip(batches, demand)]
        self.ready = [(p, i) for i, p in enumerate(self.priorities)]
        heapify(self.ready)
        self.queued = set(self.pending)
        self.waiting: dict[ViewIdentity, set[int]] = {}

    def completed(self, task: _Task) -> None:
        for owner in task.owners:
            for i in self.waiting.pop(owner, ()):
                if i in self.pending and i not in self.queued:
                    heappush(self.ready, (self.priorities[i], i))
                    self.queued.add(i)

    def take(
        self, anchors: AnchorScope, placements: dict[int, Placement]
    ) -> list[_Task]:
        # Fixed and automatic labels may themselves reveal missing anchors.
        # Set route priorities only once all ready labels have settled.
        if (
            self._unavailable != len(anchors.unavailable)
            and self.pending[self.ready[0][1]][0].after_labels
        ):
            tasks = [task for batch in self.pending.values() for task in batch]
            # A blocked batch may have left and re-entered pending. Its
            # original declaration slot still breaks ties on every rebuild.
            tasks.sort(key=lambda task: task.index)
            batches = _batches(_available_tasks(tasks, anchors, placements))
            self._queue(batches, _label_demand(batches))
            self._unavailable = len(anchors.unavailable)
            return []
        _, index = heappop(self.ready)
        self.queued.remove(index)
        batch = self.pending.pop(index)
        active = _available_tasks(batch, anchors, placements)
        for task in batch:
            if task.index in placements:
                self.completed(task)
        waiting = {
            owner_of(target)
            for task in active
            for target in task.annotation.dependencies
            if anchors.state(target) is AttachmentState.PENDING
        }
        if not waiting:
            return active
        self.pending[index] = active
        for owner in waiting:
            self.waiting.setdefault(owner, set()).add(index)
        return []

    def check_complete(self, anchors: AnchorScope) -> None:
        if self.pending:
            unresolved = sorted(
                {
                    task.describe_dependency(anchor)
                    for batch in self.pending.values()
                    for task in batch
                    for anchor in task.annotation.dependencies
                    if anchor not in anchors.bounds
                }
            )
            raise ValueError(
                "Annotation dependencies could not be resolved; "
                "there may be a cycle involving: " + ", ".join(unresolved)
            )


def place_annotations(
    annotations: Sequence[ResolvedAnnotation],
    children: Sequence[LayoutChild],
    anchors: AnchorScope,
    container: Bounds,
) -> dict[int, Placement]:
    """Resolve forward references and let automatic labels see all ready obstacles."""
    tasks = [_Task(i, a, c) for i, (a, c) in enumerate(zip(annotations, children))]
    placements: dict[int, Placement] = {}
    schedule = _Schedule(tasks)
    dependencies = _Dependencies(tasks, anchors)
    while schedule.ready:
        batch = schedule.take(anchors, placements)
        if batch:
            for task, placement in zip(batch, _place_ready(batch, anchors, container)):
                placements[task.index] = task.publish(placement, anchors)
                dependencies.validate(task, anchors)
                schedule.completed(task)
    schedule.check_complete(anchors)
    return placements
