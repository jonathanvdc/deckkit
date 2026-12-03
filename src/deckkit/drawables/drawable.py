from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from ..animation import Animation, Transition
from ..effects import ResolvedShadow
from .bounds import Bounds


@dataclass(frozen=True)
class DrawableMetadata:
    animation: Animation | None = None
    transition: Transition | None = None
    animation_boundary: bool = False
    opacity: float = 1.0
    shadow: ResolvedShadow | None = None
    grouped: bool = False
    group_name: str | None = None
    shadow_clip: Bounds | None = None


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
