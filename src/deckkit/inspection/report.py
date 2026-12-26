"""Inspection of compiled presentation endpoints without reevaluating views."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .._diagnostics import SlideLocation
from .diagnostics import (
    Diagnostic,
    DiagnosticReport,
    boundary_findings,
    layout_findings,
)
from .queries import DrawingQuery, LayoutQuery
from .snapshot import LayoutNode, LayoutSnapshot

if TYPE_CHECKING:
    from ..compiler import CompiledDeck, CompiledView


@dataclass(frozen=True)
class SceneInspection(LayoutQuery, DiagnosticReport):
    location: SlideLocation
    step: int
    layout: LayoutSnapshot
    drawable: DrawingQuery

    def _findings(self) -> Iterator[Diagnostic]:
        yield from layout_findings(self.layout, self.location, self.step)
        yield from boundary_findings(
            self.layout, self.drawable.root, self.location, self.step
        )

    def walk(self) -> Iterator[LayoutNode]:
        return self.layout.walk()


@dataclass(frozen=True)
class SlideInspection(DiagnosticReport):
    location: SlideLocation
    states: tuple[SceneInspection, ...]

    def _findings(self) -> Iterator[Diagnostic]:
        for state in self.states:
            yield from state.diagnostics

    def state(self, step: int = 0) -> SceneInspection:
        if type(step) is not int:
            raise TypeError("Build step must be an integer")
        if not 0 <= step < len(self.states):
            raise IndexError(
                f"Build step {step} is out of range for slide {self.location.number}"
            )
        return self.states[step]


@dataclass(frozen=True)
class DeckInspection(DiagnosticReport):
    compiled: CompiledDeck
    slides: tuple[SlideInspection, ...]

    def _findings(self) -> Iterator[Diagnostic]:
        for slide in self.slides:
            yield from slide.diagnostics

    def slide(self, number: int) -> SlideInspection:
        if type(number) is not int:
            raise TypeError("Slide number must be an integer")
        if not 1 <= number <= len(self.slides):
            raise IndexError(
                f"Slide {number} is out of range for a {len(self.slides)}-slide deck"
            )
        return self.slides[number - 1]

    def scenes(self) -> Iterator[SceneInspection]:
        for slide in self.slides:
            yield from slide.states


def inspect_view(
    view: CompiledView, location: SlideLocation, step: int
) -> SceneInspection:
    if view.layout is None:
        raise ValueError("Layout inspection requires compiling with inspect=True")
    return SceneInspection(location, step, view.layout, DrawingQuery(view.drawable))


def inspect_deck(deck: CompiledDeck) -> DeckInspection:
    slides = []
    for number, slide in enumerate(deck.slides, 1):
        location = SlideLocation(number, slide.label)
        states = tuple(
            inspect_view(view, location, step) for step, view in enumerate(slide.states)
        )
        slides.append(SlideInspection(location, states))
    return DeckInspection(deck, tuple(slides))
