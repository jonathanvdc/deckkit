"""Resolve anchor positions, label candidates and connector paths."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, replace
from functools import cached_property

from ...._label_placement import Beside, LabelPosition
from ...._path_labels import PathPlacement, automatic, path_position
from ...._routing import (
    ConnectorRoute,
    Endpoint,
    LabelAwareRoute,
    RoutingContext,
    Straight,
)
from ....drawables import Bounds
from ....geometry import (
    PathGeometry,
    PathSample,
    Point,
    RelativePoint,
    SegmentSelector,
    rotated_size,
)
from ....identity import ViewIdentity
from ....units import Length, pt
from ... import (
    AnchorGeometry,
    AnchorTarget,
    ConnectorTargets,
    LayoutChild,
    LocalAnchor,
    Placement,
    PlacementDecoration,
    ProposedSize,
)
from ._scope import AnnotationContext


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
    def inputs(self) -> tuple[AnchorTarget, ...]:
        """All attachment dependencies, including inherited visibility."""
        if not self.inherit_visibility:
            return self.dependencies
        return tuple(dict.fromkeys((*self.dependencies, *self.visibility_dependencies)))

    @property
    def visibility_dependencies(self) -> tuple[AnchorTarget, ...]:
        """Additional ordering inputs when visibility is inherited.

        A hidden target keeps measured geometry. An unavailable one
        suppresses the entire annotation, including its attachments.
        """
        return self.dependencies

    @property
    @abstractmethod
    def dependencies(self) -> tuple[AnchorTarget, ...]:
        """Targets that must have geometry before placement."""
        raise NotImplementedError

    @abstractmethod
    def place(
        self,
        child: LayoutChild,
        context: AnnotationContext,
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
        context: AnnotationContext,
    ) -> Placement:
        return self.place_path(child, self.route.route(self.routing_context(context)))

    def routing_context(
        self,
        context: AnnotationContext,
    ) -> RoutingContext:
        bounds = context.bounds
        return RoutingContext(
            self.start.endpoint(bounds[self.start.target]),
            self.end.endpoint(bounds[self.end.target]),
            self.gap,
            context.container,
            tuple(
                p if isinstance(p, Point) else p.endpoint(bounds[p.target]).point
                for p in self.waypoints
            ),
            context.label_obstacles(self.dependencies) if self.avoid_labels else (),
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
    intrinsic: bool = False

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
        context: AnnotationContext,
    ) -> Placement:
        bounds, container = context.bounds, context.container
        plan = child.measure(
            ProposedSize()
            if self.intrinsic or isinstance(self.placement, Beside)
            else ProposedSize(container.width, container.height)
        )
        obstacles = (
            context.obstacles(
                self.anchor.target,
                include_target_box=isinstance(self.placement, Beside),
                leader=self.leader_origin.endpoint(bounds[self.anchor.target])
                if self.leader
                else None,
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
