"""Shared slide and build indexing for inspection and export."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TypeVar

_T = TypeVar("_T")


def slide_at(slides: Sequence[_T], number: int) -> _T:
    if isinstance(number, bool) or not isinstance(number, int):
        raise TypeError("Slide number must be an integer")
    if not 1 <= number <= len(slides):
        raise IndexError(
            f"Slide {number} is out of range for a {len(slides)}-slide deck"
        )
    return slides[number - 1]


def state_at(states: Sequence[_T], number: int, step: int) -> _T:
    if isinstance(step, bool) or not isinstance(step, int):
        raise TypeError("Build step must be an integer")
    if not 0 <= step < len(states):
        raise IndexError(f"Build step {step} is out of range for slide {number}")
    return states[step]
