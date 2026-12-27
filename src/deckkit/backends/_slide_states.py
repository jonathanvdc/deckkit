"""Slide selection and file naming shared by the image exporters."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

from ..structure import SlideLocation

if TYPE_CHECKING:
    from ..compiler import CompiledDeck, CompiledView


def state_filename(number: int, step: int, suffix: str) -> str:
    return f"slide-{number:02d}-state-{step:02d}.{suffix}"


def state_paths(
    deck: CompiledDeck, directory: Path, suffix: str, all_states: bool
) -> Iterator[tuple[SlideLocation, int, CompiledView, Path]]:
    directory.mkdir(parents=True, exist_ok=True)
    for number, slide in enumerate(deck.slides, start=1):
        location = slide.location
        states = slide.states if all_states else (slide.initial,)
        for step, state in enumerate(states):
            yield (
                location,
                step,
                state,
                directory / state_filename(number, step, suffix),
            )
