from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field, fields
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..structure import SlideLink

from ..animation import Animation, Transition
from ..effects import ResolvedShadow
from ..fonts import Font, ResolvedFont
from ..geometry import Point
from ..identity import ViewIdentity
from ..measurement import MeasuredRichText
from ..selection import SourceIndex
from ..text_geometry import TextGeometry
from ..units import Length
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
class FontUsage:
    """One emitted text component, including reduced-size mathematical glyphs."""

    requested: Font
    resolved: ResolvedFont
    size: Length
    text: str
    role: str | None = None
    glyph_sizes: tuple[Length, ...] = ()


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

    @property
    def accessible_text(self) -> str | None:
        """A plain-text equivalent of this primitive, excluding its children."""
        return None

    def font_usage(self) -> tuple[FontUsage, ...]:
        """Fonts painted by this primitive. Descendants report their own runs."""
        return ()

    def editable_fonts(self) -> Iterator[ResolvedFont]:
        """Faces used by the editable representation, including unpainted labels."""
        for usage in self.font_usage():
            yield usage.resolved

    def _local_point(self, point: Point) -> tuple[Length, Length]:
        return point.x - self.bounds.x, point.y - self.bounds.y

    def local_appearance(self) -> dict[str, object]:
        """Return paint properties independent of position, ownership and actions.

        Geometry with scene-space coordinates must be rebased by the primitive.
        Fallback children are compared separately when they are animated.
        """
        excluded = {
            "identity",
            "bounds",
            "content_bounds",
            "metadata",
            "children",
            "_children",
        }
        return {
            item.name: getattr(self, item.name)
            for item in fields(self)
            if item.compare and item.name not in excluded
        }

    def walk(self) -> Iterator[Drawable]:
        yield self
        for child in self.children:
            yield from child.walk()
