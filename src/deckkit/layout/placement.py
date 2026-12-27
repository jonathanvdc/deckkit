"""Placement transforms, exported anchors and resolved geometry."""

from __future__ import annotations

from collections.abc import Callable, Hashable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import Enum, auto
from functools import cached_property
from types import MappingProxyType
from typing import TYPE_CHECKING, Literal, TypeVar

from ..geometry import Bounds, Cutout, PathGeometry, Point, Transform
from ..identity import ViewIdentity
from ..units import Length, pt, require_length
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
    _decorations: tuple[Mapping[ViewIdentity, PlacementDecoration], ...] = field(
        default=(), repr=False
    )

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

    def decorated(self, decoration: PlacementDecoration) -> Placement:
        return self.decorating_subtree({self.child.view_identity: decoration})

    def decorating_subtree(
        self, decorations: Mapping[ViewIdentity, PlacementDecoration]
    ) -> Placement:
        """Apply keyed changes lazily as the placed tree is traversed."""
        layer = MappingProxyType(dict(decorations))
        return replace(self, _decorations=(*self._decorations, layer))

    @cached_property
    def exports(self) -> LayoutExports:
        exports = self.result.exports
        for layer in self._decorations:
            decoration = layer.get(self.child.view_identity)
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


@dataclass(frozen=True)
class ExportedAnchor:
    """The identity of named geometry exported by a layout node."""

    owner: ViewIdentity
    name: str

    def __post_init__(self) -> None:
        if not self.name:
            raise ValueError("Exported anchor names must not be empty")


@dataclass(frozen=True)
class MemberGeometry:
    """One named attachment rectangle in the node's local coordinates."""

    bounds: Bounds | None
    visible: bool = True
    obstacle: bool = True


@dataclass(frozen=True)
class NodeGeometry:
    """Space for placement, visible content and the boundary for attachments."""

    reserved: Bounds
    visible: Bounds | None
    enclosure: Bounds
    members: Mapping[str, MemberGeometry] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "members", MappingProxyType(dict(self.members)))


class _Unset(Enum):
    VARIANT = auto()


@dataclass(frozen=True)
class LayoutDecisions:
    """Final choices of a layout policy, excluding measurement-only candidates."""

    variant: Hashable = _Unset.VARIANT
    alternatives: tuple[ViewIdentity, ...] = ()
    font_size: Length | None = None

    @property
    def has_variant(self) -> bool:
        return self.variant is not _Unset.VARIANT


@dataclass(frozen=True)
class ConnectorTargets:
    start: ViewIdentity | ExportedAnchor
    end: ViewIdentity | ExportedAnchor


@dataclass(frozen=True)
class LayoutExports:
    """Geometry made available to ancestors, annotations and graph edges."""

    # None denotes a known name with no usable attachment in this layout.
    anchors: Mapping[str, Bounds | PathGeometry | None] = field(default_factory=dict)
    vertical_guides: Mapping[VerticalAlignment, Length] = field(default_factory=dict)
    path: PathGeometry | None = None
    cutouts: Mapping[str | None, tuple[Cutout, ...]] = field(default_factory=dict)

    node: NodeGeometry | None = None
    hidden_anchors: frozenset[str] = frozenset()
    anchor_available: bool = True
    targets: ConnectorTargets | None = None
    # Forwarding transforms the sample geometry, but ownership of the paint
    # stays with the original named path.
    path_origins: Mapping[str, ExportedAnchor] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if any(not name for name in self.anchors):
            raise ValueError("Layout anchor names must not be empty")
        if not all(
            value is None or isinstance(value, (Bounds, PathGeometry))
            for value in self.anchors.values()
        ):
            raise TypeError("Layout anchors must map names to Bounds or PathGeometry")
        anchors = dict(self.anchors)
        hidden = set(self.hidden_anchors)
        if self.node is not None:
            for name, member in self.node.members.items():
                if not name:
                    raise ValueError("Member names must not be empty")
                anchors.setdefault(name, member.bounds)
                if member.bounds is not None and not member.visible:
                    hidden.add(name)
        if not hidden.issubset(anchors):
            raise ValueError("Hidden anchors must refer to exported geometry")
        object.__setattr__(self, "hidden_anchors", frozenset(hidden))
        object.__setattr__(self, "anchors", MappingProxyType(anchors))
        if any(
            not isinstance(anchors.get(name), PathGeometry)
            for name in self.path_origins
        ):
            raise ValueError("Path origins require a named path")
        object.__setattr__(
            self, "path_origins", MappingProxyType(dict(self.path_origins))
        )
        object.__setattr__(self, "cutouts", MappingProxyType(dict(self.cutouts)))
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

    def forwarding(self, primary: Placement, bounds: Bounds) -> LayoutExports:
        """Export a wrapped child's named geometry in this result's coordinates."""
        child = primary.exports
        geometry = child.node
        if geometry is None and not child.anchors:
            return self
        transform = primary.transform
        anchors = {
            name: None
            if a is None or not child.anchor_available
            else (
                transform.path(a)
                if isinstance(a, PathGeometry)
                else transform.bounds(a)
            )
            for name, a in child.anchors.items()
        }
        if geometry is not None:
            geometry = NodeGeometry(
                bounds,
                transform.bounds(geometry.visible)
                if geometry.visible is not None and not primary.is_hidden
                else None,
                transform.bounds(geometry.enclosure),
                {
                    k: replace(
                        m,
                        bounds=transform.bounds(m.bounds)
                        if child.anchor_available
                        else None,
                        visible=child.anchor_available
                        and m.visible
                        and not primary.is_hidden,
                    )
                    if m.bounds is not None
                    else m
                    for k, m in geometry.members.items()
                },
            )
        hidden = frozenset(anchors) if primary.is_hidden else child.hidden_anchors
        origins = dict(self.path_origins)
        for name, path in anchors.items():
            if isinstance(path, PathGeometry) and name not in self.anchors:
                origins[name] = child.path_origins.get(name) or ExportedAnchor(
                    primary.child.view_identity, name
                )
        return replace(
            self,
            anchors={**anchors, **self.anchors},
            path_origins=origins,
            node=geometry,
            hidden_anchors=self.hidden_anchors | hidden.difference(self.anchors),
        )


@dataclass(frozen=True)
class PlacementDecoration:
    """Geometry and paint supplied after measurement, in the target's local space."""

    anchors: Mapping[str, Bounds | PathGeometry] = field(default_factory=dict)
    path: PathGeometry | None = None
    targets: ConnectorTargets | None = None
    cutouts: Mapping[str | None, tuple[Cutout, ...]] = field(default_factory=dict)
    anchor_available: bool | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "anchors", MappingProxyType(dict(self.anchors)))
        object.__setattr__(
            self,
            "cutouts",
            MappingProxyType({k: tuple(v) for k, v in self.cutouts.items()}),
        )

    def apply(self, exports: LayoutExports) -> LayoutExports:
        holes = dict(exports.cutouts)
        for name, additions in self.cutouts.items():
            holes[name] = (*holes.get(name, ()), *additions)
        return replace(
            exports,
            anchors={**exports.anchors, **self.anchors},
            hidden_anchors=exports.hidden_anchors.difference(self.anchors),
            path_origins={
                k: v for k, v in exports.path_origins.items() if k not in self.anchors
            },
            path=self.path if self.path is not None else exports.path,
            targets=self.targets if self.targets is not None else exports.targets,
            cutouts=holes,
            anchor_available=exports.anchor_available
            if self.anchor_available is None
            else self.anchor_available,
        )


@dataclass(frozen=True)
class AnchorGeometry:
    bounds: Bounds
    path: PathGeometry | None
    obstacle: bool
    transform: Transform
    visible: bool
    path_origin: ExportedAnchor | None = None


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
        node = self.exports.node
        box = node.visible if node else self.geometry.bounds
        return self.transform.bounds(box) if box is not None else None

    @property
    def path(self) -> PathGeometry | None:
        return self.transform.path(self.exports.path) if self.exports.path else None

    def anchor(self, name: str | None = None) -> AnchorGeometry | None:
        if not self.anchors_available:
            return None
        if name is None:
            node = self.exports.node
            box = node.enclosure if node else self.geometry.bounds
            return AnchorGeometry(
                self.transform.bounds(box),
                self.path,
                self.obstacle,
                self.transform,
                self.visible and (node is None or node.visible is not None),
            )
        local = self.exports.anchors.get(name)
        if local is None:
            return None
        if isinstance(local, PathGeometry):
            path = self.transform.path(local)
            bounds = path.bounds
        else:
            path = None
            bounds = self.transform.bounds(local)
        return AnchorGeometry(
            bounds,
            path,
            True,
            self.transform,
            self.visible and name not in self.exports.hidden_anchors,
            self.exports.path_origins.get(name),
        )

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
