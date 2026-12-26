"""Slide selection and file naming shared by the image exporters."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

from .._diagnostics import SlideLocation
from .._selection import slide_at, state_at

if TYPE_CHECKING:
    from ..compiler import CompiledDeck, CompiledSlide, CompiledView


def select_slide(deck: CompiledDeck, number: int) -> CompiledSlide:
    return slide_at(deck.slides, number)


def select_state(slide: CompiledSlide, number: int, step: int) -> CompiledView:
    return state_at(slide.states, number, step)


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
