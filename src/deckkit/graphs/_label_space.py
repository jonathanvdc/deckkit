"""Translate intrinsically measured path labels into edge spacing requests."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from math import hypot

from .._path_labels import InlinePath
from ..layout import LayoutChild, Measurement, MeasurementKey, ProposedSize
from ..layout.policies.annotations import (
    AnchorTarget,
    ResolvedAnnotation,
    ResolvedLabel,
    ResolvedPathAnchor,
)
from ..units import Length, pt
from .layout import LabelSpace


@dataclass(frozen=True)
class EdgeSpaces:
    entries: tuple[tuple[str, LabelSpace], ...]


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
    requests: tuple[Reservation, ...], children: Sequence[LayoutChild]
) -> EdgeSpaces:
    spaces: dict[str, LabelSpace] = {}
    for request in requests:
        label = request.measure(children[request.child])
        if label is None:
            continue
        previous = spaces.get(request.edge)
        if previous:
            label = LabelSpace(
                max(previous.width, label.width), max(previous.height, label.height)
            )
        spaces[request.edge] = label
    return EdgeSpaces(tuple(spaces.items()))
