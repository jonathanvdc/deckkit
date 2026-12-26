from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Union

from .._path_labels import (
    InlinePath,
    PathPlacement,
    automatic,
    label_center,
)
from .._routing import ConnectorRoute, Endpoint, RoutingContext, attachment_point
from ..drawables import Bounds
from ..geometry import (
    Cutout,
    PathGeometry,
    PathSample,
    Point,
    RelativePoint,
    SegmentSelector,
    Transform,
    rotated_size,
)
from ..identity import ViewIdentity
from ..layout import (
    ExportedAnchor,
    LayoutCapabilities,
    LayoutChild,
    LayoutContext,
    LayoutExports,
    LayoutPlan,
    Measurement,
    Placement,
    ProposedSize,
)
from ..units import Length, pt

AnchorTarget = Union[ViewIdentity, ExportedAnchor]


@dataclass(frozen=True)
class AnchorGeometry:
    bounds: Bounds
    path: PathGeometry | None = None
    obstacle: bool = True
    transform: Transform = field(default_factory=Transform)
    visible: bool = True


@dataclass(frozen=True)
class ResolvedPathAnchor:
    target: AnchorTarget
    at: float | Length
    segment: SegmentSelector | None

    def sample(self, geometry: AnchorGeometry) -> PathSample:
        if geometry.path is None:
            raise ValueError(f"PathAnchor requires path geometry from {self.target}")
        return geometry.path.sample(self.at, segment=self.segment)


@dataclass(frozen=True)
class ResolvedAnchor:
    target: AnchorTarget
    position: RelativePoint | None
    offset_x: Length
    offset_y: Length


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
        context = RoutingContext(
            _endpoint(self.start, bounds),
            _endpoint(self.end, bounds),
            self.gap,
            container,
            tuple(
                p if isinstance(p, Point) else _endpoint(p, bounds).point
                for p in self.waypoints
            ),
        )
        path = self.route.route(context)
        if not isinstance(path, PathGeometry):
            raise TypeError("Connector routes must return PathGeometry")
        box = path.bounds
        measurement = child.measure(ProposedSize(box.width, box.height))
        plan = measurement.plan
        anchors = {}
        for name, endpoint in (("start", context.start), ("end", context.end)):
            p = attachment_point(endpoint, path, start=name == "start")
            anchors[name] = Bounds(p.x - box.x, p.y - box.y, pt(0), pt(0))
        plan = replace(
            plan,
            exports=replace(
                plan.exports, path=path.translated(-box.x, -box.y), anchors=anchors
            ),
        )
        return Placement(child, replace(measurement, plan=plan), box.x, box.y)


@dataclass(frozen=True)
class ResolvedLabel(ResolvedAnnotation):
    anchor: ResolvedAnchor | ResolvedPathAnchor
    alignment: RelativePoint
    placement: PathPlacement | None
    rotate: bool
    inherit_visibility: bool = True

    @property
    def dependencies(self) -> tuple[AnchorTarget, ...]:
        return (self.anchor.target,)

    def place(
        self,
        child: LayoutChild,
        bounds: Mapping[AnchorTarget, AnchorGeometry],
        container: Bounds,
    ) -> Placement:
        plan = child.measure(ProposedSize(container.width, container.height))
        if isinstance(self.anchor, ResolvedPathAnchor):
            geometry = bounds[self.anchor.target]
            sample = self.anchor.sample(geometry)
            assert geometry.path is not None
            target, angle = label_center(
                self.placement,
                self.rotate,
                sample,
                geometry.path,
                self.anchor.segment,
                plan.width,
                plan.height,
                (
                    g.bounds
                    for g in bounds.values()
                    if g.obstacle and g.path is None and g.bounds != container
                ),
                (g.path for g in bounds.values() if g.path is not None),
            )
        else:
            target = _endpoint(self.anchor, bounds).point
            angle = 0
        width, height = rotated_size(plan.width, plan.height, angle)
        x = target.x - width * self.alignment.x + (width - plan.width) / 2
        y = target.y - height * self.alignment.y + (height - plan.height) / 2
        return Placement(child, plan, x, y, rotation=angle)


class _Anchors:
    """Distinguish missing geometry from hidden, measured attachments."""

    def __init__(self) -> None:
        self.bounds: dict[AnchorTarget, AnchorGeometry] = {}
        self.unavailable: set[AnchorTarget] = set()

    def is_unavailable(self, target: AnchorTarget) -> bool:
        return target in self.unavailable or (
            isinstance(target, ExportedAnchor) and target.owner in self.unavailable
        )

    def collect(
        self,
        item: Placement,
        *,
        parent: Transform | None = None,
        parent_visible: bool = True,
        annotation: bool = False,
    ) -> None:
        child, plan = item.child, item.plan
        if not plan.exports.anchor_available:
            self.unavailable.add(child.view_identity)
            return
        transform = item.transform if parent is None else item.transform.then(parent)
        visible = parent_visible and not item.is_hidden
        self.bounds[child.view_identity] = AnchorGeometry(
            transform.bounds(plan.anchor_bounds),
            transform.path(plan.exports.path)
            if plan.exports.path is not None
            else None,
            transform=transform,
            obstacle=annotation or not plan.placements,
            visible=visible
            and (plan.exports.node is None or plan.exports.node.visible is not None),
        )
        if plan.exports.node is not None:
            for name, member in plan.exports.node.members.items():
                if member.bounds is None:
                    self.unavailable.add(ExportedAnchor(child.view_identity, name))
        for name, anchor in plan.exports.anchors.items():
            if isinstance(anchor, PathGeometry):
                path = transform.path(anchor)
                box = path.bounds
            else:
                path = None
                box = transform.bounds(anchor)
            self.bounds[ExportedAnchor(child.view_identity, name)] = AnchorGeometry(
                box,
                path,
                transform=transform,
                visible=visible and name not in plan.exports.hidden_anchors,
            )
        for placement in plan.placements:
            self.collect(placement, parent=transform, parent_visible=visible)


def _endpoint(
    anchor: ResolvedAnchor | ResolvedPathAnchor,
    bounds: Mapping[AnchorTarget, AnchorGeometry],
) -> Endpoint:
    try:
        target = bounds[anchor.target].bounds
    except KeyError:
        raise ValueError(
            f"Anchor target is outside this Annotated: {anchor.target}"
        ) from None
    if isinstance(anchor, ResolvedPathAnchor):
        point = anchor.sample(bounds[anchor.target]).point
        return Endpoint(
            point, Bounds(point.x, point.y, pt(0), pt(0)), RelativePoint.center
        )
    position = anchor.position or RelativePoint.center
    point = Point(
        target.x + target.width * position.x + anchor.offset_x,
        target.y + target.height * position.y + anchor.offset_y,
    )
    return Endpoint(point, target, anchor.position)


def _apply_cutouts(
    placement: Placement, cutouts: Mapping[ViewIdentity, dict[str | None, list[Cutout]]]
) -> Placement:
    """Copy only affected plans. Paths and their cutouts both use local coordinates."""
    plan = placement.plan
    holes = cutouts.get(placement.child.view_identity)
    if holes:
        merged = dict(plan.exports.cutouts)
        for name, additions in holes.items():
            merged[name] = (*merged.get(name, ()), *additions)
        plan = replace(plan, exports=replace(plan.exports, cutouts=merged))
    if plan.placements:
        children = tuple(_apply_cutouts(p, cutouts) for p in plan.placements)
        if any(a is not b for a, b in zip(children, plan.placements)):
            plan = replace(plan, placements=children)
    return placement if plan is placement.plan else placement.with_plan(plan)


@dataclass(frozen=True)
class AnnotatedLayout:
    capabilities = staticmethod(LayoutCapabilities.combining)

    annotations: tuple[ResolvedAnnotation, ...]
    background_indices: frozenset[int] = frozenset()

    def _annotations_for(
        self, main: LayoutPlan, bounds: Mapping[AnchorTarget, AnchorGeometry]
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
        content = Placement(content_child, main)
        anchors.collect(content)
        bounds = anchors.bounds
        annotations = self._annotations_for(main.plan, bounds)
        if len(annotation_children) != len(annotations):
            raise ValueError("Annotated child and annotation counts differ")
        container = Bounds(pt(0), pt(0), main.width, main.height)
        pending = list(enumerate(zip(annotations, annotation_children)))

        # Give automatic labels all available fixed geometry before choosing a side.
        def is_auto(item: ResolvedAnnotation) -> bool:
            return isinstance(item, ResolvedLabel) and automatic(item.placement)

        pending.sort(key=lambda item: is_auto(item[1][0]))
        annotation_placements: dict[int, Placement] = {}
        while pending:
            deferred: list[tuple[int, tuple[ResolvedAnnotation, LayoutChild]]] = []
            for position, (index, (annotation, child)) in enumerate(pending):
                if is_auto(annotation) and deferred and len(deferred) < position:
                    # Retry forward references unlocked by this pass first.
                    deferred.extend(pending[position:])
                    break
                if anchors.unavailable and any(
                    anchors.is_unavailable(target) for target in annotation.dependencies
                ):
                    # A missing waypoint alone cannot hide a visible connector.
                    suppressed = annotation.inherit_visibility and any(
                        anchors.is_unavailable(target)
                        for target in annotation.visibility_dependencies
                    )
                    if not (child.hidden or suppressed):
                        raise ValueError(
                            f"Visible annotation depends on an unavailable attachment at {child.identity}"
                        )
                    anchors.unavailable.add(child.view_identity)
                    annotation_placements[index] = Placement(
                        child,
                        Measurement(
                            None,
                            LayoutPlan.box(
                                pt(0),
                                pt(0),
                                exports=LayoutExports(anchor_available=False),
                            ),
                        ),
                        hidden=True,
                    )
                    continue
                if any(target not in bounds for target in annotation.dependencies):
                    deferred.append((index, (annotation, child)))
                    continue
                placement = annotation.place(child, bounds, container)
                if annotation.inherit_visibility and any(
                    not bounds[target].visible
                    for target in annotation.visibility_dependencies
                ):
                    placement = replace(placement, hidden=True)
                annotation_placements[index] = placement
                anchors.collect(placement, annotation=True)
            if len(deferred) == len(pending):
                unresolved = sorted(
                    {
                        str(anchor)
                        for _, (annotation, _) in deferred
                        for anchor in annotation.dependencies
                        if anchor not in bounds
                    }
                )
                raise ValueError(
                    "Annotation dependencies could not be resolved; "
                    "there may be a cycle involving: " + ", ".join(unresolved)
                )
            pending = deferred
        # Resolve dependencies in any order, then paint in declaration order
        # within each layer. The content keeps its original view identity.
        background: list[Placement] = []
        foreground: list[Placement] = []
        for index in range(len(annotations)):
            layer = background if index in self.background_indices else foreground
            layer.append(
                replace(annotation_placements[index], contributes_to_fit=False)
            )
        placements = [*background, content, *foreground]
        # Clip paint only after all dependents have sampled the complete route.
        cutouts: dict[ViewIdentity, dict[str | None, list[Cutout]]] = {}
        for index, label in enumerate(annotations):
            if not isinstance(label, ResolvedLabel) or not isinstance(
                label.placement, InlinePath
            ):
                continue
            item = annotation_placements[index]
            if item.is_hidden:
                continue
            assert isinstance(label.anchor, ResolvedPathAnchor)
            key = label.anchor.target
            # Map the oriented label into the original route's local frame.
            local = item.transform.then(bounds[key].transform.inverse())
            center = local.point(item.plan.bounds.center)
            pad = label.placement.padding
            width, height = item.plan.width + pad * 2, item.plan.height + pad * 2
            box = Bounds(center.x - width / 2, center.y - height / 2, width, height)
            owner, name = (
                (key.owner, key.name)
                if isinstance(key, ExportedAnchor)
                else (key, None)
            )
            cutouts.setdefault(owner, {}).setdefault(name, []).append(
                Cutout(box, local.angle)
            )
        if cutouts:
            placements = [_apply_cutouts(p, cutouts) for p in placements]
        frames = [p.bounds for p in placements]
        min_x = min(b.x for b in frames)
        min_y = min(b.y for b in frames)
        max_x = max(b.x + b.width for b in frames)
        max_y = max(b.y + b.height for b in frames)
        shifted = tuple(
            replace(
                placement,
                x=placement.x - min_x,
                y=placement.y - min_y,
            )
            for placement in placements
        )
        return LayoutPlan.box(
            max_x - min_x,
            max_y - min_y,
            shifted,
            fitting_bounds=main.geometry.fitting_bounds.translated(-min_x, -min_y),
        )


@dataclass(frozen=True)
class ConnectorLayout:
    capabilities = staticmethod(LayoutCapabilities.combining)

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        return LayoutPlan.box(proposal.width or pt(0), proposal.height or pt(0))
