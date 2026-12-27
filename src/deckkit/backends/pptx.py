"""Export a compiled deck as editable PowerPoint slides with native builds."""

from __future__ import annotations

from collections.abc import Sequence
from itertools import chain
from os import PathLike
from typing import Any

from ..compiler import CompiledDeck
from ..effects import ShadowFallback
from ..fonts import EmbeddedFont
from ..structure import SlideLink
from ._pptx_fonts import collect_embedded_fonts, embed_font_parts
from ._pptx_names import ShapeNameMode
from ._pptx_native import lower_native_graphics
from ._pptx_sections import write_sections
from ._pptx_shadows import prepare as prepare_shadows
from ._pptx_slide import render_slide


def _new_presentation(width: float, height: float) -> Any:
    from pptx import Presentation
    from pptx.util import Pt

    prs = Presentation()
    prs.slide_width, prs.slide_height = Pt(width), Pt(height)
    return prs


def render(
    deck: CompiledDeck,
    path: str | PathLike[str],
    *,
    shape_names: ShapeNameMode = "readable",
    embed_fonts: bool = False,
    embedded_fonts: Sequence[EmbeddedFont] = (),
    shadow_fallback: ShadowFallback = ShadowFallback.ERROR,
) -> None:
    """Render logical slides, optionally embedding all resolved text faces."""
    if shape_names not in ("readable", "identity"):
        raise ValueError("Choose readable or identity shape names")
    if not isinstance(shadow_fallback, ShadowFallback):
        raise TypeError("shadow_fallback must be a ShadowFallback")
    if not deck.slides:
        raise ValueError("At least one slide is required")
    first = deck.slides[0].initial.drawable
    prs = _new_presentation(first.bounds.width.points, first.bounds.height.points)
    locations = deck.outline.locations
    # Allocate targets first so forward and backward jumps use the same path.
    slides = tuple(prs.slides.add_slide(prs.slide_layouts[6]) for _ in locations)

    def resolve(link: SlideLink) -> Any:
        target = link.resolve(deck.outline)
        return slides[target.number - 1] if target else None

    for location, compiled_slide in zip(locations, deck.slides):
        with location.context():
            layout = compiled_slide.initial.drawable
            if (layout.bounds.width, layout.bounds.height) != (
                first.bounds.width,
                first.bounds.height,
            ):
                raise ValueError("PPTX slides must share a canvas size")
            lowered = lower_native_graphics(compiled_slide, location)
            render_slide(
                slides[location.number - 1],
                prepare_shadows(lowered, shadow_fallback, location),
                resolve,
                shape_names,
            )
    write_sections(prs, deck.outline)
    endpoints = (
        (location, step, state.drawable)
        for location, slide in zip(locations, deck.slides)
        for step, state in enumerate(slide.states)
    )
    intermediate = (
        (location, step, effect.after.drawable)
        for location, slide in zip(locations, deck.slides)
        for step, build in enumerate(slide.animation.builds, start=1)
        for effect in build.effects
        if effect.local_slot is not None and effect.after is not None
    )
    fonts, uses = collect_embedded_fonts(
        chain(endpoints, intermediate), embedded_fonts, include_custom=embed_fonts
    )
    embed_font_parts(prs, fonts, uses)
    prs.save(str(path))
