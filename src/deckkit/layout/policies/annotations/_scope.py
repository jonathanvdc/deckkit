"""Collect measured geometry and expose read-only placement queries."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, replace
from enum import Enum, auto
from itertools import chain
from types import MappingProxyType
from typing import Union

from ...._label_placement import Obstacles
from ...._routing import Endpoint
from ....drawables import Bounds
from ....geometry import OrientedBounds
from ....identity import ViewIdentity
from ... import (
    AnchorGeometry,
    ExportedAnchor,
    LayoutOccurrence,
    LayoutValueKey,
    Placement,
    ResolvedPlacement,
)

AnchorTarget = Union[ViewIdentity, ExportedAnchor]


def owner_of(target: AnchorTarget) -> ViewIdentity:
    return target.owner if isinstance(target, ExportedAnchor) else target


@dataclass(frozen=True)
class AnnotationContext:
    """Read-only geometry available for the duration of one placement.

    All positions are relative to the measured content. Dependencies
    have settled, while independent annotations may still be pending.
    """

    container: Bounds
    bounds: Mapping[AnchorTarget, AnchorGeometry]
    _hosts: AbstractSet[ViewIdentity]
    _labels: Sequence[tuple[LayoutOccurrence, OrientedBounds]]

    def label_obstacles(
        self, excluding: tuple[AnchorTarget, ...] = ()
    ) -> tuple[OrientedBounds, ...]:
        """An endpoint on a label, including a descendant, can reach that label."""
        owners = {owner_of(t) for t in excluding}
        return tuple(
            box
            for occurrence, box in self._labels
            if occurrence.identity not in owners
            and owners.isdisjoint(occurrence.keyed_descendants)
        )

    def obstacles(
        self,
        target: AnchorTarget,
        *,
        include_target_box: bool = False,
        leader: Endpoint | None = None,
    ) -> Obstacles:
        """Score each original obstacle once, allowing a label inside its host."""
        anchor = self.bounds[target]
        original = anchor.origin or target
        source = self.bounds.get(original, anchor)
        # Canvas items passed through wrappers still belong to the canvas.
        hosts: tuple[AnchorTarget, ...] = ()
        if isinstance(original, ExportedAnchor) and original.owner in self._hosts:
            # The root of a label may itself be the canvas or the wrapper
            # forwarding its item. Exclude both frames, keeping other labels.
            hosts = (target, original)
        owners = {owner_of(t) for t in hosts}
        boxes = (
            g.region
            for key, g in self.bounds.items()
            if key not in owners
            and (
                (include_target_box and g is source)
                or (g.origin is None and g.obstacle and g.path is None)
            )
        )
        paths = (
            g.path
            for g in self.bounds.values()
            if g.origin is None and g.path is not None and (g.obstacle or g is source)
        )
        return Obstacles.collect(
            chain(self.label_obstacles(hosts), boxes), paths, leader=leader
        )


@dataclass(frozen=True)
class LabelFrames:
    children: frozenset[ViewIdentity]


LABELS = LayoutValueKey("annotations.labels", LabelFrames)


class AttachmentState(Enum):
    PENDING = auto()
    UNAVAILABLE = auto()
    HIDDEN = auto()
    VISIBLE = auto()


class AnchorScope:
    """Distinguish missing geometry from hidden, measured attachments."""

    def __init__(self) -> None:
        self.bounds: dict[AnchorTarget, AnchorGeometry] = {}
        self.unavailable: set[AnchorTarget] = set()
        self.hosts: set[ViewIdentity] = set()
        self.labels: list[tuple[LayoutOccurrence, OrientedBounds]] = []

    def context(self, container: Bounds) -> AnnotationContext:
        return AnnotationContext(
            container, MappingProxyType(self.bounds), self.hosts, self.labels
        )

    def state(self, target: AnchorTarget) -> AttachmentState:
        geometry = self.bounds.get(target)
        if geometry is not None:
            return (
                AttachmentState.VISIBLE if geometry.visible else AttachmentState.HIDDEN
            )
        if target in self.unavailable or owner_of(target) in self.unavailable:
            return AttachmentState.UNAVAILABLE
        if isinstance(target, ExportedAnchor) and target.owner in self.bounds:
            raise ValueError(f"Unknown attachment {target.name!r} on {target.owner}")
        return AttachmentState.PENDING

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
            # Nested scopes publish their label identities, so their final
            # transforms, reserved visibility and placement are respected.
            nested = resolved.placement.result.values.get(LABELS)
            if nested:
                labels.update(nested.children)
            is_label = resolved.occurrence.identity in labels
            # The frame is already registered separately, where both route
            # and label queries can exempt a targeted child and its ancestors.
            self._register(resolved, backdrop=is_label or (not annotation and backdrop))
            if resolved.anchors_available and is_label:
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
            self.bounds[identity] = (
                replace(root, obstacle=False) if root.obstacle and backdrop else root
            )
            for name, local in resolved.exports.anchors.items():
                if local.shape is None:
                    self.unavailable.add(ExportedAnchor(identity, name))
            for name, anchor in resolved.anchors.items():
                self.bounds[ExportedAnchor(identity, name)] = anchor
