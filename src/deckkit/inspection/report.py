"""Inspection of compiled presentation endpoints without reevaluating views."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from os import PathLike
from pathlib import Path
from typing import TYPE_CHECKING

from .._diagnostics import SlideLocation
from .._selection import slide_at, state_at
from ..drawables import Drawable
from .diagnostics import (
    Diagnostic,
    DiagnosticReport,
    boundary_findings,
    layout_findings,
)
from .overlay import LayoutDebug, OverlayRoot, overlay
from .queries import DrawingQuery
from .snapshot import LayoutNode, LayoutSnapshot

if TYPE_CHECKING:
    from ..compiler import CompiledDeck, CompiledSlide, CompiledView

_DEFAULT_DEBUG = LayoutDebug()


@dataclass(frozen=True)
class SceneInspection(DiagnosticReport):
    location: SlideLocation
    step: int
    layout: LayoutSnapshot
    drawing: DrawingQuery

    def _findings(self) -> Iterator[Diagnostic]:
        yield from layout_findings(self.layout, self.location, self.step)
        yield from boundary_findings(
            self.layout, self.drawing.root, self.location, self.step
        )

    def owner(self, drawable: Drawable) -> LayoutNode | None:
        return self.drawing.owner(drawable)

    def render_svg(
        self,
        *,
        root: OverlayRoot | None = None,
        debug: LayoutDebug = _DEFAULT_DEBUG,
        embed_fonts: bool = False,
    ) -> str:
        """Render this state with a separate, optionally scoped layout overlay."""
        from ..backends import svg

        with self.location.context(self.step):
            return svg._render(
                self.drawing.root,
                self.layout.canvas,
                background=True,
                font_payloads={} if embed_fonts else None,
                overlay=overlay(self, root, debug),
            )

    def write_svg(
        self,
        path: str | PathLike[str],
        *,
        root: OverlayRoot | None = None,
        debug: LayoutDebug = _DEFAULT_DEBUG,
        embed_fonts: bool = False,
    ) -> Path:
        dest = Path(path)
        dest.write_text(
            self.render_svg(root=root, debug=debug, embed_fonts=embed_fonts),
            encoding="utf-8",
        )
        return dest


@dataclass(frozen=True)
class SlideInspection(DiagnosticReport):
    location: SlideLocation
    states: tuple[SceneInspection, ...]

    def _findings(self) -> Iterator[Diagnostic]:
        for state in self.states:
            yield from state.diagnostics

    def state(self, step: int = 0) -> SceneInspection:
        return state_at(self.states, self.location.number, step)


@dataclass(frozen=True)
class DeckInspection(DiagnosticReport):
    compiled: CompiledDeck
    slides: tuple[SlideInspection, ...]

    def _findings(self) -> Iterator[Diagnostic]:
        for slide in self.slides:
            yield from slide.diagnostics

    def slide(self, number: int) -> SlideInspection:
        return slide_at(self.slides, number)

    def write_svg(
        self,
        path: str | PathLike[str],
        *,
        slide: int = 1,
        step: int = 0,
        root: OverlayRoot | None = None,
        debug: LayoutDebug = _DEFAULT_DEBUG,
        embed_fonts: bool = False,
    ) -> Path:
        return (
            self.slide(slide)
            .state(step)
            .write_svg(path, root=root, debug=debug, embed_fonts=embed_fonts)
        )

    def scenes(self) -> Iterator[SceneInspection]:
        for slide in self.slides:
            yield from slide.states


def inspect_view(
    view: CompiledView, location: SlideLocation, step: int
) -> SceneInspection:
    if view.layout is None:
        raise ValueError("Layout inspection requires compiling with inspect=True")
    return SceneInspection(
        location, step, view.layout, DrawingQuery(view.drawable, view.layout)
    )


def inspect_slide(slide: CompiledSlide, number: int) -> SlideInspection:
    location = SlideLocation(number, slide.label)
    states = tuple(
        inspect_view(view, location, step) for step, view in enumerate(slide.states)
    )
    return SlideInspection(location, states)


def inspect_deck(deck: CompiledDeck) -> DeckInspection:
    return DeckInspection(
        deck,
        tuple(
            inspect_slide(slide, number) for number, slide in enumerate(deck.slides, 1)
        ),
    )
