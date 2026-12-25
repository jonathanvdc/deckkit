from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Union

from .._path_labels import (
    Cutout,
    InlinePath,
    PathPlacement,
    automatic,
    label_center,
)
from .._routing import Endpoint, Route, route_points
from ..drawables import Bounds
from ..geometry import (
    PathGeometry,
    PathSample,
    Point,
    RelativePoint,
    SegmentSelector,
    rotate_point,
    rotated_size,
)
from ..identity import KeySegment, ViewIdentity
from ..layout import (
    ExportedAnchor,
    LayoutChild,
    LayoutContext,
    LayoutPlan,
    Placement,
    ProposedSize,
)
from ..units import Length, pt
from ._content import content

AnchorTarget = Union[ViewIdentity, ExportedAnchor]


@dataclass(frozen=True)
class AnchorGeometry:
    bounds: Bounds
    path: PathGeometry | None = None
    obstacle: bool = True


@dataclass(frozen=True)
class ResolvedPathAnchor:
    target: ViewIdentity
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
    route: Route
    gap: Length

    @property
    def dependencies(self) -> tuple[AnchorTarget, ...]:
        return self.start.target, self.end.target

    def place(
        self,
        child: LayoutChild,
        bounds: Mapping[AnchorTarget, AnchorGeometry],
        container: Bounds,
    ) -> Placement:
        points = route_points(
            _endpoint(self.start, bounds),
            _endpoint(self.end, bounds),
            self.route,
            self.gap,
        )
        x = min(p.x for p in points)
        y = min(p.y for p in points)
        width = max(p.x for p in points) - x
        height = max(p.y for p in points) - y
        plan = child.measure(ProposedSize(width, height))
        local = tuple(Point(p.x - x, p.y - y) for p in points)
        plan = replace(plan, path=PathGeometry(local))
        return Placement(child, plan, x, y)


@dataclass(frozen=True)
class ResolvedLabel(ResolvedAnnotation):
    anchor: ResolvedAnchor | ResolvedPathAnchor
    alignment: RelativePoint
    placement: PathPlacement | None
    rotate: bool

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
            if angle:
                plan = LayoutPlan(
                    *rotated_size(plan.width, plan.height, angle),
                    properties={"rotated_content": (plan, angle)},
                )
        else:
            target = _endpoint(self.anchor, bounds).point
        x = target.x - plan.width * self.alignment.x
        y = target.y - plan.height * self.alignment.y
        return Placement(child, plan, x, y)


def collect_bounds(
    child: LayoutChild,
    plan: LayoutPlan,
    x: Length,
    y: Length,
    result: dict[AnchorTarget, AnchorGeometry],
    *,
    annotation: bool = False,
) -> None:
    rotated = plan.properties.get("rotated_content")
    if rotated is not None:
        original, angle = rotated
        center = Point(x + plan.width / 2, y + plan.height / 2)
        local: dict[AnchorTarget, AnchorGeometry] = {}
        collect_bounds(
            child,
            original,
            center.x - original.width / 2,
            center.y - original.height / 2,
            local,
            annotation=annotation,
        )
        for key, geometry in local.items():
            box = geometry.bounds
            midpoint = rotate_point(
                Point(box.x + box.width / 2, box.y + box.height / 2), center, angle
            )
            w, h = rotated_size(box.width, box.height, angle)
            path = geometry.path
            if path is not None:
                path = PathGeometry(
                    tuple(rotate_point(p, center, angle) for p in path.points)
                )
            result[key] = AnchorGeometry(
                Bounds(midpoint.x - w / 2, midpoint.y - h / 2, w, h),
                path,
                geometry.obstacle,
            )
        return
    result[child.view_identity] = AnchorGeometry(
        Bounds(x, y, plan.width, plan.height),
        plan.path.translated(x, y) if plan.path is not None else None,
        obstacle=annotation
        or not plan.placements
        or isinstance(child.view_identity.segments[-1], KeySegment),
    )
    for name, anchor in plan.anchors.items():
        result[ExportedAnchor(child.view_identity, name)] = AnchorGeometry(
            Bounds(x + anchor.x, y + anchor.y, anchor.width, anchor.height)
        )
    for placement in plan.placements:
        collect_bounds(
            placement.child,
            placement.plan,
            x + placement.x,
            y + placement.y,
            result,
        )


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
    placement: Placement, cutouts: Mapping[ViewIdentity, list[Cutout]]
) -> Placement:
    """Copy only affected plans. Paths and their cutouts both use local coordinates."""
    plan = placement.plan
    holes = cutouts.get(placement.child.view_identity)
    if holes:
        previous = plan.properties.get("path_cutouts", ())
        plan = replace(
            plan, properties=dict(plan.properties, path_cutouts=(*previous, *holes))
        )
    if plan.placements:
        children = tuple(_apply_cutouts(p, cutouts) for p in plan.placements)
        if any(a is not b for a, b in zip(children, plan.placements)):
            plan = replace(plan, placements=children)
    return placement if plan is placement.plan else replace(placement, plan=plan)


@dataclass(frozen=True)
class AnnotatedLayout:
    annotations: tuple[ResolvedAnnotation, ...]
    background_indices: frozenset[int] = frozenset()

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        content_child, *annotation_children = children
        if len(annotation_children) != len(self.annotations):
            raise ValueError("Annotated child and annotation counts differ")
        main = content_child.measure(proposal)
        bounds: dict[AnchorTarget, AnchorGeometry] = {}
        collect_bounds(content_child, main, pt(0), pt(0), bounds)
        container = Bounds(pt(0), pt(0), main.width, main.height)
        pending = list(enumerate(zip(self.annotations, annotation_children)))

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
                if any(target not in bounds for target in annotation.dependencies):
                    deferred.append((index, (annotation, child)))
                    continue
                placement = annotation.place(child, bounds, container)
                plan, x, y = placement.plan, placement.x, placement.y
                annotation_placements[index] = placement
                collect_bounds(child, plan, x, y, bounds, annotation=True)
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
        for index in range(len(self.annotations)):
            layer = background if index in self.background_indices else foreground
            layer.append(annotation_placements[index])
        placements = [*background, Placement(content_child, main), *foreground]
        # Clip paint only after all dependents have sampled the complete route.
        cutouts: dict[ViewIdentity, list[Cutout]] = {}
        for index, label in enumerate(self.annotations):
            if not isinstance(label, ResolvedLabel) or not isinstance(
                label.placement, InlinePath
            ):
                continue
            item = annotation_placements[index]
            if item.child.hidden:
                continue
            assert isinstance(label.anchor, ResolvedPathAnchor)
            key = label.anchor.target
            frame = bounds[key].bounds
            pad = label.placement.padding
            original, angle = item.plan.properties.get(
                "rotated_content", (item.plan, 0.0)
            )
            box = Bounds(
                item.x - frame.x + (item.plan.width - original.width) / 2 - pad,
                item.y - frame.y + (item.plan.height - original.height) / 2 - pad,
                original.width + pad * 2,
                original.height + pad * 2,
            )
            cutouts.setdefault(key, []).append(Cutout(box, angle))
        if cutouts:
            placements = [_apply_cutouts(p, cutouts) for p in placements]
        min_x = min((placement.x for placement in placements), default=pt(0))
        min_y = min((placement.y for placement in placements), default=pt(0))
        max_x = max(
            (placement.x + placement.plan.width for placement in placements),
            default=main.width,
        )
        max_y = max(
            (placement.y + placement.plan.height for placement in placements),
            default=main.height,
        )
        shifted = tuple(
            replace(
                placement,
                x=placement.x - min_x,
                y=placement.y - min_y,
            )
            for placement in placements
        )
        return content(max_x - min_x, max_y - min_y, shifted)


@dataclass(frozen=True)
class ConnectorLayout:
    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        return content(proposal.width or pt(0), proposal.height or pt(0))
