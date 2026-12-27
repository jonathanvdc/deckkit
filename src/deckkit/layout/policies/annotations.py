from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from functools import cached_property
from heapq import heapify, heappop, heappush
from itertools import chain
from typing import Union

from ..._label_placement import Beside, LabelPosition, Obstacles
from ..._path_labels import (
    InlinePath,
    PathPlacement,
    automatic,
    path_position,
)
from ..._routing import (
    ConnectorRoute,
    Endpoint,
    GroupedRoute,
    LabelAwareRoute,
    RoutingContext,
    Straight,
    group_paths,
)
from ...drawables import Bounds
from ...geometry import (
    OrientedBounds,
    PathGeometry,
    PathSample,
    Point,
    RelativePoint,
    SegmentSelector,
    rotated_size,
)
from ...identity import ViewIdentity
from ...units import Length, pt
from .. import (
    AnchorGeometry,
    Arrangement,
    ConnectorTargets,
    ExportedAnchor,
    LayoutChild,
    LayoutContext,
    LayoutDependencies,
    LayoutExports,
    LayoutOccurrence,
    LayoutPlan,
    LayoutResult,
    LayoutValueKey,
    LayoutValues,
    LocalAnchor,
    Measurement,
    PathCutouts,
    Placement,
    PlacementDecoration,
    PlacementLayer,
    ProposedSize,
    ResolvedPlacement,
)

AnchorTarget = Union[ViewIdentity, ExportedAnchor]


@dataclass(frozen=True)
class ResolvedPathAnchor:
    target: AnchorTarget
    at: float | Length
    segment: SegmentSelector | None

    def sample(self, geometry: AnchorGeometry) -> PathSample:
        if geometry.path is None:
            raise ValueError(f"PathAnchor requires path geometry from {self.target}")
        return geometry.path.sample(self.at, segment=self.segment)

    def endpoint(self, geometry: AnchorGeometry) -> Endpoint:
        point = self.sample(geometry).point
        return Endpoint(
            point, Bounds(point.x, point.y, pt(0), pt(0)), RelativePoint.center
        )


@dataclass(frozen=True)
class ResolvedAnchor:
    target: AnchorTarget
    position: RelativePoint | None
    offset_x: Length
    offset_y: Length

    @property
    def on_boundary(self) -> bool:
        if self.offset_x.points or self.offset_y.points:
            return False
        p = self.position
        return p is None or (
            (p.x in (0, 1) and 0 <= p.y <= 1) or (p.y in (0, 1) and 0 <= p.x <= 1)
        )

    def endpoint(self, geometry: AnchorGeometry) -> Endpoint:
        box = geometry.bounds
        position = self.position or RelativePoint.center
        point = Point(
            box.x + box.width * position.x + self.offset_x,
            box.y + box.height * position.y + self.offset_y,
        )
        return Endpoint(point, geometry.region, self.position)


class ResolvedAnnotation(ABC):
    inherit_visibility: bool = False

    @property
    def visibility_dependencies(self) -> tuple[AnchorTarget, ...]:
        """Attachments that control paint when visibility is inherited."""
        return self.dependencies

    @property
    @abstractmethod
    def dependencies(self) -> tuple[AnchorTarget, ...]:
        raise NotImplementedError

    @abstractmethod
    def place(
        self,
        child: LayoutChild,
        bounds: Mapping[AnchorTarget, AnchorGeometry],
        container: Bounds,
    ) -> Placement:
        raise NotImplementedError


@dataclass(frozen=True)
class ResolvedConnector(ResolvedAnnotation):
    start: ResolvedAnchor | ResolvedPathAnchor
    end: ResolvedAnchor | ResolvedPathAnchor
    route: ConnectorRoute
    gap: Length
    waypoints: tuple[Point | ResolvedAnchor | ResolvedPathAnchor, ...]
    inherit_visibility: bool = True

    @cached_property
    def avoid_labels(self) -> bool:
        if not isinstance(self.route, LabelAwareRoute):
            return False
        value = self.route.avoid_labels
        if not isinstance(value, bool):
            raise TypeError("Route avoid_labels must be a boolean")
        return value

    @property
    def targets(self) -> ConnectorTargets:
        def boundary(anchor: ResolvedAnchor | ResolvedPathAnchor) -> bool:
            return (
                not self.gap.points
                and isinstance(anchor, ResolvedAnchor)
                and anchor.on_boundary
            )

        return ConnectorTargets(
            self.start.target,
            self.end.target,
            start_boundary=boundary(self.start),
            end_boundary=boundary(self.end),
        )

    @property
    def visibility_dependencies(self) -> tuple[AnchorTarget, ...]:
        # A waypoint guides the route even when its owner is hidden.
        return self.start.target, self.end.target

    @property
    def dependencies(self) -> tuple[AnchorTarget, ...]:
        return (
            *self.visibility_dependencies,
            *(p.target for p in self.waypoints if not isinstance(p, Point)),
        )

    def place(
        self,
        child: LayoutChild,
        bounds: Mapping[AnchorTarget, AnchorGeometry],
        container: Bounds,
    ) -> Placement:
        context = self.routing_context(bounds, container)
        return self.place_path(child, self.route.route(context))

    def routing_context(
        self,
        bounds: Mapping[AnchorTarget, AnchorGeometry],
        container: Bounds,
        obstacles: tuple[OrientedBounds, ...] = (),
    ) -> RoutingContext:
        return RoutingContext(
            self.start.endpoint(bounds[self.start.target]),
            self.end.endpoint(bounds[self.end.target]),
            self.gap,
            container,
            tuple(
                p if isinstance(p, Point) else p.endpoint(bounds[p.target]).point
                for p in self.waypoints
            ),
            obstacles,
        )

    def place_path(self, child: LayoutChild, route: PathGeometry) -> Placement:
        if not isinstance(route, PathGeometry):
            raise TypeError("Connector routes must return PathGeometry")
        path = route.trimmed(self.gap, self.gap)
        box = path.bounds
        measurement = child.measure(ProposedSize(box.width, box.height))
        anchors = {}
        for name, p in (("start", route.points[0]), ("end", route.points[-1])):
            anchors[name] = LocalAnchor(Bounds(p.x - box.x, p.y - box.y, pt(0), pt(0)))
        return measurement.place(box.x, box.y).decorated(
            PlacementDecoration(
                targets=self.targets,
                path=path.translated(-box.x, -box.y),
                anchors=anchors,
            )
        )


@dataclass(frozen=True)
class ResolvedLabel(ResolvedAnnotation):
    anchor: ResolvedAnchor | ResolvedPathAnchor
    alignment: RelativePoint
    placement: Beside | PathPlacement | None
    rotate: bool
    inherit_visibility: bool = True
    priority: int = 0
    contributes_to_fit: bool = False
    leader: bool = False

    @property
    def leader_origin(self) -> ResolvedAnchor | ResolvedPathAnchor:
        start = self.anchor
        if isinstance(start, ResolvedAnchor) and start.position in (
            None,
            RelativePoint.center,
        ):
            start = ResolvedAnchor(start.target, None, pt(0), pt(0))
        return start

    def leader_to(self, identity: ViewIdentity) -> ResolvedConnector:
        end = ResolvedAnchor(identity, None, pt(0), pt(0))
        return ResolvedConnector(self.leader_origin, end, Straight(), pt(0), ())

    @property
    def automatic(self) -> bool:
        return isinstance(self.placement, Beside) or automatic(self.placement)

    @property
    def dependencies(self) -> tuple[AnchorTarget, ...]:
        return (self.anchor.target,)

    def place(
        self,
        child: LayoutChild,
        bounds: Mapping[AnchorTarget, AnchorGeometry],
        container: Bounds,
        *,
        reserved: tuple[OrientedBounds, ...] = (),
    ) -> Placement:
        plan = child.measure(
            ProposedSize()
            if isinstance(self.placement, Beside)
            else ProposedSize(container.width, container.height)
        )
        obstacles = (
            _obstacles(
                bounds,
                bounds[self.anchor.target],
                isinstance(self.placement, Beside),
                self.leader_origin.endpoint(bounds[self.leader_origin.target])
                if self.leader
                else None,
                reserved,
            )
            if self.automatic
            else None
        )
        if isinstance(self.placement, Beside):
            assert obstacles is not None
            assert isinstance(self.anchor, ResolvedAnchor)
            target_box = bounds[self.anchor.target].bounds.translated(
                self.anchor.offset_x, self.anchor.offset_y
            )
            selected = self.placement.place(
                target_box,
                self.anchor.endpoint(bounds[self.anchor.target]).point,
                plan.width,
                plan.height,
                obstacles,
            )
        elif isinstance(self.anchor, ResolvedPathAnchor):
            geometry = bounds[self.anchor.target]
            sample = self.anchor.sample(geometry)
            assert geometry.path is not None
            selected = path_position(
                self.placement,
                self.rotate,
                sample,
                geometry.path,
                self.anchor.segment,
                plan.width,
                plan.height,
                obstacles,
            )
        else:
            selected = LabelPosition(
                self.anchor.endpoint(bounds[self.anchor.target]).point
            )
        target, angle = selected.center, selected.angle
        width, height = rotated_size(plan.width, plan.height, angle)
        x = target.x - width * self.alignment.x + (width - plan.width) / 2
        y = target.y - height * self.alignment.y + (height - plan.height) / 2
        return replace(
            plan.place(x, y, rotation=angle), interference=selected.interference
        )


def _obstacles(
    bounds: Mapping[AnchorTarget, AnchorGeometry],
    target: AnchorGeometry,
    include_target_box: bool,
    leader: Endpoint | None,
    reserved: tuple[OrientedBounds, ...],
) -> Obstacles:
    # Only the owner contributes geometry. A forwarded attachment still
    # needs its own route, even when other labels may cross that route.
    source = bounds.get(target.origin, target) if target.origin else target
    return Obstacles.collect(
        chain(
            reserved,
            (
                g.region
                for g in bounds.values()
                if (include_target_box and g is source)
                or (g.origin is None and g.obstacle and g.path is None)
            ),
        ),
        # A wrapper re-exports its child's route. Score only the
        # original so adding a wrapper cannot change its weight.
        (
            g.path
            for g in bounds.values()
            if g.origin is None and g.path is not None and (g.obstacle or g is source)
        ),
        leader=leader,
    )


@dataclass(frozen=True)
class _Labels:
    children: frozenset[ViewIdentity]


_LABELS = LayoutValueKey("annotations.labels", _Labels)


class _Anchors:
    """Distinguish missing geometry from hidden, measured attachments."""

    def __init__(self) -> None:
        self.bounds: dict[AnchorTarget, AnchorGeometry] = {}
        self.unavailable: set[AnchorTarget] = set()
        self.hosts: set[ViewIdentity] = set()
        self.labels: list[tuple[LayoutOccurrence, OrientedBounds]] = []

    def for_annotation(
        self, annotation: ResolvedAnnotation
    ) -> Mapping[AnchorTarget, AnchorGeometry]:
        """A label on a canvas item can occupy the canvas, including nested ones."""
        if isinstance(annotation, ResolvedLabel) and annotation.automatic:
            target = annotation.anchor.target
            if isinstance(target, ExportedAnchor):
                original = self.bounds[target].origin or target
                owner = original.owner
                if owner in self.hosts:
                    return {
                        **self.bounds,
                        owner: replace(self.bounds[owner], obstacle=False),
                    }
        return self.bounds

    def label_obstacles(
        self, excluding: tuple[AnchorTarget, ...] = ()
    ) -> tuple[OrientedBounds, ...]:
        """An endpoint on a label, including a descendant, can reach that label."""
        owners = {_owner(t) for t in excluding}
        return tuple(
            box
            for occurrence, box in self.labels
            if occurrence.identity not in owners
            and owners.isdisjoint(occurrence.keyed_descendants)
        )

    def is_unavailable(self, target: AnchorTarget) -> bool:
        return target in self.unavailable or (
            isinstance(target, ExportedAnchor) and target.owner in self.unavailable
        )

    def is_pending(self, target: AnchorTarget) -> bool:
        if target in self.bounds or self.is_unavailable(target):
            return False
        if isinstance(target, ExportedAnchor) and target.owner in self.bounds:
            raise ValueError(f"Unknown attachment {target.name!r} on {target.owner}")
        return True

    def suppress(self, occurrence: LayoutOccurrence) -> None:
        self.unavailable.add(occurrence.identity)
        self.unavailable.update(occurrence.keyed_descendants)

    def collect(
        self,
        item: Placement,
        *,
        annotation: bool = False,
        label: bool = False,
    ) -> None:
        content = item.resolve(annotation=annotation)
        labels = {item.child.view_identity} if label else set()
        forwarded = {
            a.origin.owner for a in content.exports.anchors.values() if a.origin
        }
        for resolved in content.walk():
            if resolved.exports.hosts_labels:
                self.hosts.add(resolved.occurrence.identity)
            full_size = resolved.bounds == content.bounds
            backdrop = (
                (full_size or resolved.occurrence.identity in forwarded)
                if resolved.exports.hosts_labels
                else (full_size and not resolved.exports.anchors)
            )
            self._register(resolved, backdrop=not annotation and backdrop)
            # Nested scopes publish their label identities, so their final
            # transforms, reserved visibility and placement are respected.
            nested = resolved.placement.result.values.get(_LABELS)
            if nested:
                labels.update(nested.children)
            if resolved.anchors_available and resolved.occurrence.identity in labels:
                self.labels.append(
                    (
                        resolved.occurrence,
                        OrientedBounds.from_local(
                            resolved.placement.result.bounds, resolved.transform
                        ),
                    )
                )

    def _register(self, resolved: ResolvedPlacement, *, backdrop: bool) -> None:
        identity = resolved.occurrence.identity
        root = resolved.anchor()
        if root is None:
            self.suppress(resolved.occurrence)
        else:
            # A full-size backdrop (for example a Canvas containing paths)
            # can host labels. Authored labels of any size reserve their box.
            self.bounds[identity] = (
                replace(root, obstacle=False) if root.obstacle and backdrop else root
            )
            for name, local in resolved.exports.anchors.items():
                if local.shape is None:
                    self.unavailable.add(ExportedAnchor(identity, name))
            for name, anchor in resolved.anchors.items():
                self.bounds[ExportedAnchor(identity, name)] = anchor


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

    def inherits_hidden(self, anchors: _Anchors) -> bool:
        return self.annotation.inherit_visibility and any(
            anchors.is_unavailable(target)
            or (target in anchors.bounds and not anchors.bounds[target].visible)
            for target in self.annotation.visibility_dependencies
        )

    def suppress_if_unavailable(self, anchors: _Anchors) -> Placement | None:
        annotation, child = self.annotation, self.child
        if not anchors.unavailable or not any(
            anchors.is_unavailable(target) for target in annotation.dependencies
        ):
            return None
        # A missing waypoint alone cannot hide a visible connector.
        if not (child.traits.hidden or self.inherits_hidden(anchors)):
            # An unresolved endpoint may suppress the whole connector even
            # when a waypoint has already disappeared.
            if annotation.inherit_visibility and any(
                anchors.is_pending(t) for t in annotation.visibility_dependencies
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

    def publish(self, placement: Placement, anchors: _Anchors) -> Placement:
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
    anchors: _Anchors,
    container: Bounds,
) -> tuple[Placement, ...]:
    policy = batch[0].group_route
    if policy is None and not batch[0].after_labels:
        (task,) = batch
        bounds = anchors.for_annotation(task.annotation)
        if isinstance(task.annotation, ResolvedLabel) and task.annotation.automatic:
            return (
                task.annotation.place(
                    task.child, bounds, container, reserved=anchors.label_obstacles()
                ),
            )
        return (task.annotation.place(task.child, bounds, container),)
    connectors = []
    for task in batch:
        assert isinstance(task.annotation, ResolvedConnector)
        connectors.append(task.annotation)
    requests = tuple(
        c.routing_context(
            anchors.bounds,
            container,
            anchors.label_obstacles(c.dependencies) if c.avoid_labels else (),
        )
        for c in connectors
    )
    paths = (
        group_paths(policy, requests)
        if policy is not None
        else (connectors[0].route.route(requests[0]),)
    )
    return tuple(
        c.place_path(t.child, path) for c, t, path in zip(connectors, batch, paths)
    )


def _owner(target: AnchorTarget) -> ViewIdentity:
    return target.owner if isinstance(target, ExportedAnchor) else target


def _available_tasks(
    tasks: Sequence[_Task],
    anchors: _Anchors,
    placements: dict[int, Placement],
) -> list[_Task]:
    """Drop suppressed annotations and propagate the loss to their dependents."""
    if not anchors.unavailable:
        return list(tasks)
    subscribers: dict[ViewIdentity, list[_Task]] = {}
    pending = []
    for task in tasks:
        for target in task.annotation.dependencies:
            subscribers.setdefault(_owner(target), []).append(task)
        if any(anchors.is_unavailable(t) for t in task.annotation.dependencies):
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
                subscribers.setdefault(_owner(target), []).append(i)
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

    def take(self, anchors: _Anchors, placements: dict[int, Placement]) -> list[_Task]:
        # Fixed and automatic labels may themselves reveal missing anchors.
        # Set route priorities only once all ready labels have settled.
        if (
            self._unavailable != len(anchors.unavailable)
            and self.pending[self.ready[0][1]][0].after_labels
        ):
            tasks = [task for batch in self.pending.values() for task in batch]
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
            _owner(target)
            for task in active
            for target in task.annotation.dependencies
            if anchors.is_pending(target)
        }
        if not waiting:
            return active
        self.pending[index] = active
        for owner in waiting:
            self.waiting.setdefault(owner, set()).add(index)
        return []

    def check_complete(self, anchors: _Anchors) -> None:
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


def _place_annotations(
    annotations: Sequence[ResolvedAnnotation],
    children: Sequence[LayoutChild],
    anchors: _Anchors,
    container: Bounds,
) -> dict[int, Placement]:
    """Resolve forward references and let automatic labels see all ready obstacles."""
    tasks = [_Task(i, a, c) for i, (a, c) in enumerate(zip(annotations, children))]
    placements: dict[int, Placement] = {}
    schedule = _Schedule(tasks)
    while schedule.ready:
        batch = schedule.take(anchors, placements)
        if batch:
            for task, placement in zip(batch, _place_ready(batch, anchors, container)):
                placements[task.index] = task.publish(placement, anchors)
                schedule.completed(task)
    schedule.check_complete(anchors)
    return placements


@dataclass(frozen=True)
class AnnotatedLayout:
    dependencies = staticmethod(LayoutDependencies.combining)

    annotations: tuple[ResolvedAnnotation, ...]
    background_indices: frozenset[int] = frozenset()

    def _annotations_for(
        self, main: LayoutResult, bounds: Mapping[AnchorTarget, AnchorGeometry]
    ) -> tuple[ResolvedAnnotation, ...]:
        """Allow layouts to supply geometry after measuring the content."""
        return self.annotations

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        content_child, *annotation_children = children
        main = content_child.measure(proposal)
        anchors = _Anchors()
        content = main.place()
        anchors.collect(content)
        bounds = anchors.bounds
        declared = self._annotations_for(main.result, bounds)
        # Extra leader children follow the authored ones so they never shift
        # a label's slot or need a synthetic authored key.
        leaders = tuple(
            a.leader_to(c.view_identity)
            for a, c in zip(declared, annotation_children)
            if isinstance(a, ResolvedLabel) and a.leader
        )
        annotations = (*declared, *leaders)
        if len(annotation_children) != len(annotations):
            raise ValueError("Annotated child and annotation counts differ")
        container = Bounds(pt(0), pt(0), main.width, main.height)
        annotation_placements = _place_annotations(
            annotations, annotation_children, anchors, container
        )
        # Resolve dependencies in any order, then paint in declaration order
        # within each layer. The content keeps its original view identity.
        background: list[Placement] = []
        foreground: list[Placement] = []
        for index, annotation in enumerate(annotations):
            layer = (
                background
                if index >= len(declared) or index in self.background_indices
                else foreground
            )
            include = (
                isinstance(annotation, ResolvedLabel) and annotation.contributes_to_fit
            )
            layer.append(
                replace(annotation_placements[index], contributes_to_fit=include)
            )
        placements = [*background, content, *foreground]
        # Clip paint only after all dependents have sampled the complete route.
        cutouts: dict[ViewIdentity, dict[str | None, list[OrientedBounds]]] = {}
        for index, label in enumerate(annotations):
            if not isinstance(label, ResolvedLabel) or not isinstance(
                label.placement, InlinePath
            ):
                continue
            item = annotation_placements[index]
            if item.is_hidden:
                continue
            assert isinstance(label.anchor, ResolvedPathAnchor)
            target = label.anchor.target
            # The keyed wrapper is the sampling target. Apply the cutout in
            # the original painting occurrence's local frame.
            key = bounds[target].origin or target
            local = item.transform.then(bounds[target].transform.inverse())
            box = item.result.bounds.expanded(label.placement.padding)
            owner, name = (
                (key.owner, key.name)
                if isinstance(key, ExportedAnchor)
                else (key, None)
            )
            cutouts.setdefault(owner, {}).setdefault(name, []).append(
                OrientedBounds.from_local(box, local)
            )
        if cutouts:
            decorations = PlacementLayer(
                {
                    identity: PathCutouts(
                        {key: tuple(items) for key, items in holes.items()}
                    )
                    for identity, holes in cutouts.items()
                }
            )
            placements = [p.decorating_subtree(decorations) for p in placements]
        arrangement = Arrangement.normalized(placements)
        labels = _Labels(
            frozenset(
                child.view_identity
                for annotation, child in zip(declared, annotation_children)
                if isinstance(annotation, ResolvedLabel)
            )
        )
        return LayoutPlan(
            arrangement.geometry,
            arrangement.placements,
            values=LayoutValues().with_value(_LABELS, labels),
        )


@dataclass(frozen=True)
class ConnectorLayout:
    dependencies = staticmethod(LayoutDependencies.combining)

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        return LayoutPlan.box(proposal.width or pt(0), proposal.height or pt(0))
