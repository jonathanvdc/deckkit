"""Placement transforms, exported anchors and resolved geometry."""

from __future__ import annotations

from collections.abc import Callable, Hashable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import Enum, auto
from functools import cached_property
from types import MappingProxyType
from typing import TYPE_CHECKING, Literal, TypeVar

from ..geometry import Bounds, OrientedBounds, PathGeometry, Point, Transform
from ..identity import ViewIdentity
from ..spatial import Interference
from ..units import Length, pt, require_length
from .anchors import (
    AnchorGeometry,
    AnchorTarget,
    AttachmentBounds,
    ExportedAnchor,
    LocalAnchor,
)
from .dimensions import LayoutRect
from .geometry import LayoutGeometry
from .measurement import LayoutChild, LayoutOccurrence, Measurement
from .proposals import ProposedSize

if TYPE_CHECKING:
    from .constraints import LayoutViolation
    from .evidence import MeasurementRequest
    from .plans import LayoutResult


_Data = TypeVar("_Data")

VerticalAlignmentName = Literal[
    "top", "center", "bottom", "first_baseline", "last_baseline", "cap_center"
]


def _mean(guides: Sequence[Length]) -> Length:
    return sum(guides, pt(0)) / len(guides)


@dataclass(frozen=True, eq=False)
class VerticalAlignment:
    """A vertical guide with a fallback and a rule for merging child guides."""

    default_value: Callable[[LayoutResult], Length]
    combine: Callable[[Sequence[Length]], Length] = _mean


_TOP = VerticalAlignment(lambda result: pt(0))
_CENTER = VerticalAlignment(lambda result: result.height / 2)
_BOTTOM = VerticalAlignment(lambda result: result.height)
FIRST_BASELINE = VerticalAlignment(_BOTTOM.default_value, min)
LAST_BASELINE = VerticalAlignment(_BOTTOM.default_value, max)
CAP_CENTER = VerticalAlignment(_CENTER.default_value, min)

_VERTICAL_ALIGNMENTS = {
    "top": _TOP,
    "center": _CENTER,
    "bottom": _BOTTOM,
    "first_baseline": FIRST_BASELINE,
    "last_baseline": LAST_BASELINE,
    "cap_center": CAP_CENTER,
}


def resolve_vertical_alignment(
    alignment: VerticalAlignmentName | VerticalAlignment,
) -> VerticalAlignment:
    if isinstance(alignment, VerticalAlignment):
        return alignment
    if not isinstance(alignment, str) or alignment not in _VERTICAL_ALIGNMENTS:
        raise ValueError(f"Unknown vertical alignment {alignment!r}")
    return _VERTICAL_ALIGNMENTS[alignment]


def guide_offsets(guides: Mapping[int, Length]) -> dict[int, Length]:
    """Translate siblings down until their specified guides coincide."""
    reference = max(guides.values(), default=pt(0))
    return {i: reference - height for i, height in guides.items()}


@dataclass(frozen=True)
class Placement:
    measurement: Measurement
    x: Length = pt(0)
    y: Length = pt(0)
    propagates_guides: bool = True
    rotation: float = 0
    contributes_to_fit: bool = True
    forwards_shadow: bool = False
    hidden: bool = False
    _decorations: tuple[PlacementLayer, ...] = field(default=(), repr=False)
    interference: Interference | None = None

    @property
    def child(self) -> LayoutChild:
        return self.measurement.child

    @property
    def result(self) -> LayoutResult:
        return self.measurement.result

    def presentation_data(self, kind: type[_Data]) -> _Data:
        if not isinstance(self.result.presentation_data, kind):
            raise TypeError(
                f"Presentation requires a {kind.__name__} value, got {type(self.result.presentation_data).__name__}"
            )
        return self.result.presentation_data

    def resolve(
        self, parent: ResolvedPlacement | None = None, *, annotation: bool = False
    ) -> ResolvedPlacement:
        """Bind this local placement to the enclosing coordinates and proposal."""
        proposal = self.measurement.proposal
        geometry = self.result.geometry
        if proposal is not None and proposal._traced:
            proposal = proposal._bound(parent.proposal if parent else None)
            geometry = geometry.bound(proposal.binding)
        return ResolvedPlacement(
            geometry,
            self.exports,
            self.transform if parent is None else self.transform.then(parent.transform),
            self.is_hidden or (parent is not None and parent.hidden),
            self.exports.anchor_available
            and (parent is None or parent.anchors_available),
            annotation or not self.result.placements,
            self,
            proposal,
        )

    @cached_property
    def projected(self) -> LayoutRect:
        return self.measurement.geometry.fitting.transformed(self.transform)

    def decorated(self, decoration: PlacementDecoration | PathCutouts) -> Placement:
        return self.decorating_subtree({self.child.view_identity: decoration})

    def decorating_subtree(
        self,
        decorations: Mapping[ViewIdentity, PlacementDecoration | PathCutouts]
        | PlacementLayer,
    ) -> Placement:
        """Apply keyed changes lazily as the placed tree is traversed."""
        layer = (
            decorations
            if isinstance(decorations, PlacementLayer)
            else PlacementLayer(decorations)
        )
        return replace(self, _decorations=(*self._decorations, layer))

    @cached_property
    def exports(self) -> LayoutExports:
        if not self._decorations:
            return self.result.exports
        exports = (
            self.result._exports_for(self.children)
            if any(layer.changes_geometry for layer in self._decorations)
            else self.result.exports
        )
        for layer in self._decorations:
            decoration = layer.edits.get(self.child.view_identity)
            if decoration is not None:
                exports = decoration.apply(exports)
        return exports

    @cached_property
    def children(self) -> tuple[Placement, ...]:
        if not self._decorations:
            return self.result.placements
        return tuple(
            replace(p, _decorations=(*p._decorations, *self._decorations))
            for p in self.result.placements
        )

    @property
    def is_hidden(self) -> bool:
        """A placement can suppress paint without changing the measured child."""
        return self.hidden or self.child.traits.hidden

    @property
    def transform(self) -> Transform:
        origin = Transform(self.x, self.y)
        if not self.rotation:
            return origin
        return Transform.rotation(self.rotation, self.result.bounds.center).then(origin)

    @property
    def bounds(self) -> Bounds:
        return self.transform.bounds(self.result.bounds)

    @property
    def fitting_bounds(self) -> Bounds:
        return self.transform.bounds(self.result.geometry.fitting_bounds)

    def __post_init__(self) -> None:
        require_length(self.x)
        require_length(self.y)


class _Unset(Enum):
    VARIANT = auto()


@dataclass(frozen=True)
class LayoutDecisions:
    """Final choices of a layout policy, excluding measurement-only candidates."""

    variant: Hashable = _Unset.VARIANT
    alternatives: tuple[ViewIdentity, ...] = ()
    font_size: Length | None = None

    def detached(self) -> LayoutDecisions:
        """Keep authored keys and standard choices independently of policy state."""
        if type(self) is LayoutDecisions:
            return self
        return LayoutDecisions(self.variant, self.alternatives, self.font_size)

    @property
    def has_variant(self) -> bool:
        return self.variant is not _Unset.VARIANT


@dataclass(frozen=True)
class ConnectorTargets:
    start: AnchorTarget
    end: AnchorTarget
    # Changes in attachment style are independent of target identity.
    start_boundary: bool = field(default=True, compare=False)
    end_boundary: bool = field(default=True, compare=False)


@dataclass(frozen=True)
class LayoutExports:
    """Geometry made available to ancestors, annotations and graph edges."""

    anchors: Mapping[str, LocalAnchor] = field(default_factory=dict)
    vertical_guides: Mapping[VerticalAlignment, Length] = field(default_factory=dict)
    path: PathGeometry | None = None
    cutouts: Mapping[str | None, tuple[OrientedBounds, ...]] = field(
        default_factory=dict
    )

    attachment: AttachmentBounds | None = None
    anchor_available: bool = True
    targets: ConnectorTargets | None = None
    # Automatic labels attached to named geometry can occupy the surrounding
    # allocation. Unrelated labels still need to avoid this view.
    hosts_labels: bool = False

    def __post_init__(self) -> None:
        anchors = dict(self.anchors)
        if any(not name for name in anchors):
            raise ValueError("Layout anchor names must not be empty")
        if any(not isinstance(a, LocalAnchor) for a in anchors.values()):
            raise TypeError("Layout anchors must map names to LocalAnchor values")
        object.__setattr__(self, "anchors", MappingProxyType(anchors))
        object.__setattr__(self, "cutouts", _freeze_cutouts(self.cutouts))
        for value in self.vertical_guides.values():
            require_length(value)
        object.__setattr__(
            self, "vertical_guides", MappingProxyType(dict(self.vertical_guides))
        )

    def inheriting(self, placements: tuple[Placement, ...]) -> LayoutExports:
        inherited: dict[VerticalAlignment, list[Length]] = {}
        for placement in placements:
            if placement.propagates_guides and not placement.rotation:
                for guide, value in placement.result.exports.vertical_guides.items():
                    inherited.setdefault(guide, []).append(placement.y + value)
        guides = {
            guide: guide.combine(values)
            for guide, values in inherited.items()
            if guide not in self.vertical_guides
        }
        guides.update(self.vertical_guides)
        return replace(self, vertical_guides=guides) if inherited else self

    def forwarding(self, primary: Placement) -> LayoutExports:
        """Export a wrapped child's named geometry in this result's coordinates."""
        child = primary.exports
        attachment = self.attachment
        if attachment is None and child.attachment is not None:
            attachment = child.attachment.forwarded(
                primary.transform, hidden=primary.is_hidden
            )
        if attachment is self.attachment and not child.anchors:
            return self
        transform = primary.transform
        anchors = {
            name: a.forwarded(
                transform,
                ExportedAnchor(primary.child.view_identity, name),
                hidden=primary.is_hidden,
            )
            if child.anchor_available
            else LocalAnchor(None)
            for name, a in child.anchors.items()
            if name not in self.anchors
        }
        return replace(self, anchors={**anchors, **self.anchors}, attachment=attachment)


@dataclass(frozen=True)
class PlacementDecoration:
    """Geometry supplied after measurement, in the target's local space."""

    anchors: Mapping[str, LocalAnchor] = field(default_factory=dict)
    path: PathGeometry | None = None
    targets: ConnectorTargets | None = None
    anchor_available: bool | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "anchors", MappingProxyType(dict(self.anchors)))

    def apply(self, exports: LayoutExports) -> LayoutExports:
        return replace(
            exports,
            anchors={**exports.anchors, **self.anchors},
            path=self.path if self.path is not None else exports.path,
            targets=self.targets if self.targets is not None else exports.targets,
            anchor_available=exports.anchor_available
            if self.anchor_available is None
            else self.anchor_available,
        )


def _freeze_cutouts(
    cutouts: Mapping[str | None, Sequence[OrientedBounds]],
) -> Mapping[str | None, tuple[OrientedBounds, ...]]:
    return MappingProxyType({k: tuple(v) for k, v in cutouts.items()})


@dataclass(frozen=True)
class PathCutouts:
    """Append gaps in the original path’s local space without altering its geometry."""

    cutouts: Mapping[str | None, tuple[OrientedBounds, ...]]

    def __post_init__(self) -> None:
        object.__setattr__(self, "cutouts", _freeze_cutouts(self.cutouts))

    def apply(self, exports: LayoutExports) -> LayoutExports:
        holes = dict(exports.cutouts)
        for name, additions in self.cutouts.items():
            holes[name] = (*holes.get(name, ()), *additions)
        return replace(exports, cutouts=holes)


@dataclass(frozen=True)
class PlacementLayer:
    """One immutable set of edits shared across any number of placed subtrees."""

    edits: Mapping[ViewIdentity, PlacementDecoration | PathCutouts]
    changes_geometry: bool = field(init=False)

    def __post_init__(self) -> None:
        edits = MappingProxyType(dict(self.edits))
        object.__setattr__(self, "edits", edits)
        object.__setattr__(
            self,
            "changes_geometry",
            any(isinstance(edit, PlacementDecoration) for edit in edits.values()),
        )


@dataclass(frozen=True)
class ResolvedGeometry:
    """Local placement data resolved in an enclosing coordinate system."""

    geometry: LayoutGeometry
    exports: LayoutExports
    transform: Transform
    hidden: bool
    anchors_available: bool
    obstacle: bool

    @property
    def bounds(self) -> Bounds:
        return self.transform.bounds(self.geometry.bounds)

    @property
    def fitting_bounds(self) -> Bounds:
        return self.transform.bounds(self.geometry.fitting_bounds)

    @property
    def visible(self) -> bool:
        return not self.hidden

    @property
    def visible_bounds(self) -> Bounds | None:
        if self.hidden:
            return None
        area = self.exports.attachment
        return area.visible_in(self.transform) if area is not None else self.bounds

    @property
    def path(self) -> PathGeometry | None:
        return self.transform.path(self.exports.path) if self.exports.path else None

    def anchor(self, name: str | None = None) -> AnchorGeometry | None:
        if not self.anchors_available:
            return None
        if name is None:
            area = self.exports.attachment
            return AnchorGeometry(
                area.region_in(self.transform)
                if area is not None
                else OrientedBounds.from_local(self.geometry.bounds, self.transform),
                self.path,
                self.obstacle,
                self.transform,
                self.visible and (area is None or area.visible is not None),
            )
        local = self.exports.anchors.get(name)
        return local.resolve(self.transform, hidden=self.hidden) if local else None

    @property
    def anchors(self) -> Mapping[str, AnchorGeometry]:
        return MappingProxyType(
            {
                name: a
                for name in self.exports.anchors
                if (a := self.anchor(name)) is not None
            }
        )

    def guide(self, guide: VerticalAlignment) -> tuple[Point, Point] | None:
        y = self.exports.vertical_guides.get(guide)
        if y is None:
            return None
        return self.transform.point(Point(pt(0), y)), self.transform.point(
            Point(self.geometry.bounds.width, y)
        )

    @property
    def guides(self) -> Mapping[VerticalAlignment, tuple[Point, Point]]:
        return MappingProxyType(
            {
                guide: line
                for guide in self.exports.vertical_guides
                if (line := self.guide(guide)) is not None
            }
        )


@dataclass(frozen=True)
class ResolvedPlacement(ResolvedGeometry):
    """A live placement in its enclosing space, shared by drawing and inspection."""

    placement: Placement
    proposal: ProposedSize | None

    @property
    def occurrence(self) -> LayoutOccurrence:
        return self.placement.child.occurrence

    @property
    def request(self) -> MeasurementRequest | None:
        return self.placement.measurement.request

    @cached_property
    def violations(self) -> tuple[LayoutViolation, ...]:
        local = self.placement.result.violations
        if self.proposal is None or not self.proposal._traced:
            return local
        return tuple(v.bound(self.proposal.binding) for v in local)

    @cached_property
    def children(self) -> tuple[ResolvedPlacement, ...]:
        return tuple(p.resolve(self) for p in self.placement.children)

    def walk(self) -> Iterator[ResolvedPlacement]:
        yield self
        for child in self.children:
            yield from child.walk()
