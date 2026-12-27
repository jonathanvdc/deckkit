"""Shared slide and build indexing for inspection and export."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TypeVar

from .animation import StepEnum

_T = TypeVar("_T")


def require_slide_number(number: int) -> None:
    if isinstance(number, bool) or not isinstance(number, int):
        raise TypeError("Slide number must be an integer")


def slide_at(slides: Sequence[_T], number: int) -> _T:
    require_slide_number(number)
    if not 1 <= number <= len(slides):
        raise IndexError(
            f"Slide {number} is out of range for a {len(slides)}-slide deck"
        )
    return slides[number - 1]


def step_index(step: int | StepEnum) -> int:
    if isinstance(step, StepEnum):
        return step.index
    if isinstance(step, bool) or not isinstance(step, int):
        raise TypeError("Build step must be an integer or StepEnum")
    return step


def state_at(states: Sequence[_T], number: int, step: int | StepEnum) -> _T:
    step = step_index(step)
    if not 0 <= step < len(states):
        raise IndexError(f"Build step {step} is out of range for slide {number}")
    return states[step]


def slide_address(number: int, key: str | None, label: str | None = None) -> str:
    """Consistent slide references in diagnostics, comparisons and errors."""
    address = f"Slide {number}"
    if key is not None:
        address += f" [{key!r}]"
    if label:
        address += f" ({label})"
    return address
