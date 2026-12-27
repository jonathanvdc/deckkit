"""Translate intrinsically measured path labels into edge spacing requests."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from math import hypot

from .._path_labels import InlinePath
from ..identity import ViewIdentity
from ..layout import (
    ExportedAnchor,
    LayoutChild,
    Measurement,
    MeasurementKey,
    ProposedSize,
)
from ..layout.policies.annotations import (
    AnchorTarget,
    ResolvedAnnotation,
    ResolvedLabel,
    ResolvedPathAnchor,
)
from ..units import Length, pt
from .layout import LabelSpace, LayoutEdge, NodeGeometry


@dataclass(frozen=True)
class EdgeSpaces:
    entries: tuple[tuple[str, LabelSpace, frozenset[AnchorTarget]], ...]

    def apply(
        self, edges: tuple[LayoutEdge, ...], nodes: Mapping[ViewIdentity, NodeGeometry]
    ) -> tuple[LayoutEdge, ...]:
        """Omit an edge's reservation when a node input has no geometry."""

        def available(target: AnchorTarget) -> bool:
            owner = target.owner if isinstance(target, ExportedAnchor) else target
            node = nodes.get(owner)
            if node is None:
                return True
            if not node.available:
                return False
            if isinstance(target, ExportedAnchor):
                member = node.members.get(target.name)
                return member is not None and member.shape is not None
            return True

        spaces = {
            key: space
            for key, space, targets in self.entries
            if all(map(available, targets))
        }
        return tuple(
            replace(edge, label_space=spaces[edge.key]) if edge.key in spaces else edge
            for edge in edges
        )


SPACES = MeasurementKey("graph.edge-label-spaces", EdgeSpaces)


@dataclass(frozen=True)
class Reservation:
    child: int
    edge: str
    margin: Length
    rotate: bool

    def measure(self, child: LayoutChild) -> LabelSpace | None:
        label = child.probe(ProposedSize())
        if not isinstance(label, Measurement):
            # Routing may suppress this label entirely. A live label will
            # require the same intrinsic measurement during placement.
            return None
        width, height = label.width, label.height
        if self.rotate:
            # The tangent is unknown until the nodes are placed. Reserve
            # the largest projection across all rotations.
            width = height = pt(hypot(width.points, height.points))
        return LabelSpace(width + self.margin * 2, height + self.margin * 2)


def reservations(
    annotations: tuple[ResolvedAnnotation, ...],
    margins: Mapping[AnchorTarget, tuple[str, Length]],
) -> tuple[tuple[ResolvedAnnotation, ...], tuple[Reservation, ...]]:
    """Use the same intrinsic proposal before and after routing."""
    plans = list(annotations)
    requests = []
    for i, plan in enumerate(plans):
        if not isinstance(plan, ResolvedLabel) or not isinstance(
            plan.anchor, ResolvedPathAnchor
        ):
            continue
        settings = margins.get(plan.anchor.target)
        if settings is None:
            continue
        key, margin = settings
        if isinstance(plan.placement, InlinePath):
            margin += plan.placement.padding
        requests.append(Reservation(i, key, margin, plan.rotate))
        plans[i] = replace(plan, intrinsic=True)
    return tuple(plans), tuple(requests)


def measure_spaces(
    requests: tuple[Reservation, ...],
    children: Sequence[LayoutChild],
    plans: tuple[ResolvedAnnotation, ...],
) -> EdgeSpaces:
    producers = {
        key: plan
        for child, plan in zip(children, plans)
        for key in child.occurrence.anchor_owners
    }
    inputs: dict[str, frozenset[AnchorTarget]] = {}
    spaces: dict[str, LabelSpace] = {}
    for request in requests:
        label = request.measure(children[request.child])
        if label is None:
            continue
        if request.edge not in inputs:
            inputs[request.edge] = _node_inputs(plans[request.child], producers)
        previous = spaces.get(request.edge)
        if previous:
            label = LabelSpace(
                max(previous.width, label.width), max(previous.height, label.height)
            )
        spaces[request.edge] = label
    return EdgeSpaces(tuple((key, value, inputs[key]) for key, value in spaces.items()))


def _node_inputs(
    label: ResolvedAnnotation, producers: Mapping[ViewIdentity, ResolvedAnnotation]
) -> frozenset[AnchorTarget]:
    """Trace through other connectors and labels to the underlying nodes."""
    targets = set()
    stack = list(label.inputs)
    visited = set()
    while stack:
        target = stack.pop()
        owner = target.owner if isinstance(target, ExportedAnchor) else target
        producer = producers.get(owner)
        if producer is None:
            targets.add(target)
        elif owner not in visited:
            visited.add(owner)
            stack.extend(producer.inputs)
    return frozenset(targets)
