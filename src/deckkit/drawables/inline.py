"""Keep text around embedded views editable without painting object markers."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from ..geometry import Bounds
from ..paint import ResolvedLinearGradient
from ..text_geometry import PositionedObject
from .drawable import Drawable, DrawableMetadata
from .group import DrawableGroup
from .rectangle import DrawableRectangle
from .rich_text import measured_text_drawable

if TYPE_CHECKING:
    from ..layout import Placement


@dataclass(frozen=True)
class InlineBody(Drawable):
    """Defer painting until the embedded children are available."""

    gradient: ResolvedLinearGradient | None

    def compose(self, objects: tuple[Drawable, ...]) -> DrawableGroup:
        source = self.metadata.text_source
        assert source is not None
        paragraph = source.geometry.paragraph
        if len(objects) != len(paragraph.objects):
            raise ValueError("Inline objects do not match the paragraph's slots")
        layers: list[Drawable] = []
        for i, part in enumerate(paragraph.fragments):
            name = f"{self.identity}/fragment:{i}"
            box = part.bounds.translated(self.bounds.x, self.bounds.y)
            if isinstance(part, PositionedObject):
                if part.background is not None:
                    layers.append(
                        DrawableRectangle(
                            name,
                            box,
                            replace(self.metadata.for_part(), link=None),
                            box,
                            part.background,
                        )
                    )
                layers.append(objects[part.index])
            else:
                layers.append(
                    measured_text_drawable(
                        name,
                        box,
                        self.metadata.for_part(),
                        box,
                        part.text,
                        part.measured,
                        box.width,
                        gradient=self.gradient,
                        place_rows=True,
                    )
                )
        return DrawableGroup(self.identity, self.bounds, self.metadata, tuple(layers))


@dataclass(frozen=True)
class InlinePresentation:
    """Interleave the paragraph and its objects for paint and reading order."""

    def make_drawable(
        self,
        placement: Placement,
        bounds: Bounds,
        metadata: DrawableMetadata,
        children: tuple[Drawable, ...],
    ) -> Drawable:
        paragraph = children[0]
        if not isinstance(paragraph, InlineBody):
            raise TypeError("Expected a measured paragraph with inline objects")
        body = paragraph.compose(children[1:])
        return DrawableGroup(placement.child.identity, bounds, metadata, (body,))
