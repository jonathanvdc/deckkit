from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..structure import SlideLink

from ..animation import Animation, Transition
from ..effects import ResolvedShadow
from ..identity import ViewIdentity
from ..measurement import MeasuredRichText
from ..selection import SourceIndex
from ..text_geometry import TextGeometry
from .bounds import Bounds


@dataclass(frozen=True)
class TextSource:
    """Source-indexed roles and original measurements, plus positioned geometry.

    Positioning can turn a measured indentation into a translation. Typing
    needs the translated geometry, while font inspection includes those spaces.
    """

    index: SourceIndex
    geometry: TextGeometry
    roles: tuple[str | None, ...]
    measured: MeasuredRichText


@dataclass(frozen=True)
class DrawableMetadata:
    animation: Animation | None = None
    transition: Transition | None = None
    animation_boundary: bool = False
    opacity: float = 1.0
    shadow: ResolvedShadow | None = None
    grouped: bool = False
    name: str | None = None
    group_rotation: float = 0.0
    shadow_clip: Bounds | None = None
    link: SlideLink | None = None
    owner: ViewIdentity | None = field(default=None, compare=False, repr=False)
    text_source: TextSource | None = field(default=None, compare=False, repr=False)

    def for_part(self) -> DrawableMetadata:
        """Carry inherited paint and navigation to a leaf of one logical shape."""
        return DrawableMetadata(opacity=self.opacity, link=self.link, owner=self.owner)


@dataclass(frozen=True)
class Drawable:
    """Shared geometry and source identity; concrete subclasses define rendering."""

    identity: str
    bounds: Bounds
    metadata: DrawableMetadata

    @property
    def children(self) -> tuple[Drawable, ...]:
        return ()

    def walk(self) -> Iterator[Drawable]:
        yield self
        for child in self.children:
            yield from child.walk()
