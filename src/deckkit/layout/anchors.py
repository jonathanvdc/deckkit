"""Local attachment geometry and its projection into a containing space."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, TypeVar, Union

from ..geometry import Bounds, OrientedBounds, PathGeometry, Transform
from ..identity import ViewIdentity

if TYPE_CHECKING:
    from .measurement import LayoutOccurrence

_T = TypeVar("_T")
_IDENTITY = Transform()


@dataclass(frozen=True)
class ExportedAnchor:
    """The identity of named geometry exported by a layout node."""

    owner: ViewIdentity
    name: str

    def __post_init__(self) -> None:
        if not self.name:
            raise ValueError("Exported anchor names must not be empty")


AnchorTarget = Union[ViewIdentity, ExportedAnchor]


def anchor_owner(target: AnchorTarget) -> ViewIdentity:
    return target.owner if isinstance(target, ExportedAnchor) else target


def index_by_anchor_owner(
    entries: Iterable[tuple[LayoutOccurrence, _T]],
) -> dict[ViewIdentity, _T]:
    """Associate each addressable descendant with the enclosing child's value."""
    return {
        owner: value
        for occurrence, value in entries
        for owner in occurrence.anchor_owners
    }


@dataclass(frozen=True)
class AnchorGeometry:
    region: OrientedBounds
    path: PathGeometry | None
    obstacle: bool
    transform: Transform
    visible: bool
    origin: ExportedAnchor | None = None

    @property
    def bounds(self) -> Bounds:
        return self.region.bounds


@dataclass(frozen=True)
class LocalAnchor:
    """A named attachment in the coordinates where it was first declared.

    A missing shape marks a known, unavailable attachment. Hidden shapes
    still reserve geometry and can participate in routing.
    """

    shape: Bounds | PathGeometry | None
    visible: bool = True
    obstacle: bool = True
    transform: Transform = _IDENTITY
    origin: ExportedAnchor | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.visible, bool) or not isinstance(self.obstacle, bool):
            raise TypeError("Anchor visible and obstacle flags must be booleans")
        if self.shape is None:
            object.__setattr__(self, "visible", False)
            object.__setattr__(self, "obstacle", False)
        elif not isinstance(self.shape, (Bounds, PathGeometry)):
            raise TypeError("Anchor geometry must be Bounds, PathGeometry or None")

    def forwarded(
        self, through: Transform, source: ExportedAnchor, *, hidden: bool
    ) -> LocalAnchor:
        """Carry the original shape through wrappers without reboxing it."""
        return replace(
            self,
            transform=self.transform.then(through),
            origin=self.origin or source,
            visible=self.visible and not hidden,
        )

    def _project(self, transform: Transform) -> Bounds | PathGeometry | None:
        if self.shape is None or transform == _IDENTITY:
            return self.shape
        if isinstance(self.shape, Bounds):
            return transform.bounds(self.shape)
        return transform.path(self.shape)

    @property
    def geometry(self) -> Bounds | PathGeometry | None:
        """The attachment in its current container's coordinates."""
        return self._project(self.transform)

    @property
    def bounds(self) -> Bounds | None:
        shape = self.geometry
        return shape.bounds if isinstance(shape, PathGeometry) else shape

    def resolve(self, parent: Transform, *, hidden: bool) -> AnchorGeometry | None:
        transform = self.transform.then(parent)
        if self.shape is None:
            return None
        if isinstance(self.shape, PathGeometry):
            path = transform.path(self.shape) if transform != _IDENTITY else self.shape
            region = OrientedBounds(path.bounds)
        else:
            path = None
            region = OrientedBounds.from_local(self.shape, transform)
        return AnchorGeometry(
            region,
            path,
            self.obstacle,
            transform,
            self.visible and not hidden,
            self.origin,
        )


@dataclass(frozen=True)
class AttachmentBounds:
    """A view’s attachment rectangle and visible area, independent of allocation."""

    enclosure: Bounds
    visible: Bounds | None
    transform: Transform = _IDENTITY

    def forwarded(self, through: Transform, *, hidden: bool) -> AttachmentBounds:
        return replace(
            self,
            visible=None if hidden else self.visible,
            transform=self.transform.then(through),
        )

    def region_in(self, parent: Transform = _IDENTITY) -> OrientedBounds:
        return OrientedBounds.from_local(self.enclosure, self.transform.then(parent))

    def enclosure_in(self, parent: Transform = _IDENTITY) -> Bounds:
        return self.region_in(parent).bounds

    def visible_in(self, parent: Transform = _IDENTITY) -> Bounds | None:
        return (
            self.transform.then(parent).bounds(self.visible)
            if self.visible is not None
            else None
        )


AnchorValue = Union[Bounds, PathGeometry, LocalAnchor, None]
