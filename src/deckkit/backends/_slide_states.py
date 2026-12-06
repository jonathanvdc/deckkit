"""Slide selection and file naming shared by the image exporters."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

from .._diagnostics import SlideLocation

if TYPE_CHECKING:
    from ..compiler import CompiledDeck, CompiledSlide, CompiledView


def select_slide(deck: CompiledDeck, number: int) -> CompiledSlide:
    if isinstance(number, bool) or not isinstance(number, int):
        raise TypeError("Slide number must be an integer")
    if not 1 <= number <= len(deck.slides):
        raise IndexError(
            f"Slide {number} is out of range for a {len(deck.slides)}-slide deck"
        )
    return deck.slides[number - 1]


def select_state(slide: CompiledSlide, number: int, step: int) -> CompiledView:
    if isinstance(step, bool) or not isinstance(step, int):
        raise TypeError("Build step must be an integer")
    if not 0 <= step < len(slide.states):
        raise IndexError(f"Build step {step} is out of range for slide {number}")
    return slide.states[step]


def state_paths(
    deck: CompiledDeck, directory: Path, suffix: str, all_states: bool
) -> Iterator[tuple[SlideLocation, int, CompiledView, Path]]:
    directory.mkdir(parents=True, exist_ok=True)
    for number, slide in enumerate(deck.slides, start=1):
        location = SlideLocation(number, slide.label)
        states = slide.states if all_states else (slide.initial,)
        for step, state in enumerate(states):
            yield (
                location,
                step,
                state,
                directory / f"slide-{number:02d}-state-{step:02d}.{suffix}",
            )
