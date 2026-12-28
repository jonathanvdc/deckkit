"""Keep text around embedded views editable without painting object markers."""

from __future__ import annotations

from dataclasses import dataclass, replace
from itertools import groupby
from typing import TYPE_CHECKING

from ..geometry import Bounds
from ..measurement import MeasuredRichText
from ..paint import ResolvedLinearGradient
from ..units import pt
from .drawable import Drawable, DrawableMetadata
from .group import DrawableGroup
from .rectangle import DrawableRectangle
from .rich_text import measured_text_drawable

if TYPE_CHECKING:
    from ..layout import Placement


@dataclass(frozen=True)
class _ParagraphParts(DrawableGroup):
    # Each slot records how many pieces of text or background precede it.
    slots: tuple[int, ...] = ()

    def compose(self, objects: tuple[Drawable, ...]) -> DrawableGroup:
        if len(objects) != len(self.slots):
            raise ValueError("Inline objects do not match the paragraph's slots")
        layers: list[Drawable] = []
        start = 0
        for stop, obj in zip(self.slots, objects):
            layers.extend(self.children[start:stop])
            layers.append(obj)
            start = stop
        layers.extend(self.children[start:])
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
        if not isinstance(paragraph, _ParagraphParts):
            raise TypeError("Expected a measured paragraph with inline objects")
        body = paragraph.compose(children[1:])
        return DrawableGroup(placement.child.identity, bounds, metadata, (body,))


def inline_text_drawable(
    identity: str,
    bounds: Bounds,
    metadata: DrawableMetadata,
    measured: MeasuredRichText,
    gradient: ResolvedLinearGradient | None,
) -> DrawableGroup:
    # Keep one source for selections and font inspection. Each uninterrupted
    # stretch of text gets a textbox at its original baseline.
    parts: list[Drawable] = []
    slots: list[int] = []
    y = bounds.y
    for i, line in enumerate(measured.lines):
        for j, (slot, group) in enumerate(
            groupby(line.runs, lambda run: run.inline_index)
        ):
            name = f"{identity}/line:{i}/part:{j}"
            runs = tuple(group)
            if slot is not None:
                (run,) = runs
                if run.background is not None:
                    region = line.run_bounds(run).translated(bounds.x, y)
                    parts.append(
                        DrawableRectangle(
                            name,
                            region,
                            replace(metadata.for_part(), link=None),
                            region,
                            run.background,
                        )
                    )
                slots.append(len(parts))
                continue
            extent = (
                Bounds(pt(0), pt(0), line.width, line.height)
                if len(runs) == len(line.runs)
                else Bounds.union(tuple(line.run_bounds(run) for run in runs))
            )
            box = extent.translated(bounds.x, y)
            row = replace(
                line,
                runs=tuple(replace(r, x=r.x - extent.x) for r in runs),
                baseline=line.baseline - extent.y,
                width=box.width,
                height=box.height,
                wrap_space=None,
            )
            parts.append(
                measured_text_drawable(
                    name,
                    box,
                    metadata.for_part(),
                    box,
                    "".join(run.text for run in runs),
                    MeasuredRichText((row,), box.width, box.height),
                    box.width,
                    gradient=gradient,
                    place_rows=True,
                )
            )
        y += line.height
    return _ParagraphParts(identity, bounds, metadata, tuple(parts), tuple(slots))
