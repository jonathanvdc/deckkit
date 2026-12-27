"""Stable slide addresses shared by authors, compilation, inspection and export."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import cached_property
from typing import TYPE_CHECKING

from ._selection import slide_at

if TYPE_CHECKING:
    from .views import Slide


@dataclass(frozen=True)
class SlideLocation:
    number: int
    label: str | None = None
    key: str | None = None

    @classmethod
    def for_slide(cls, slide: Slide, number: int) -> SlideLocation:
        return cls(number, slide._diagnostic_label(), slide.slide_key)

    @contextmanager
    def context(self, step: int | None = None) -> Iterator[None]:
        try:
            yield
        except Exception as error:
            # Export can call a helper that already knows the specific build.
            if not vars(error).get("_deckkit_slide_context"):
                message = f"Slide {self.number}"
                if self.key is not None:
                    message += f" [{self.key!r}]"
                if self.label:
                    message += f" ({self.label})"
                if step == 0:
                    message += ", opening state"
                elif step is not None:
                    message += f", build step {step}"

                vars(error)["_deckkit_slide_context"] = True
                if (
                    type(error).__str__ is BaseException.__str__
                    and len(error.args) == 1
                    and isinstance(error.args[0], str)
                ):
                    error.args = (f"{message}: {error.args[0]}",)
                elif callable(add_note := getattr(error, "add_note", None)):
                    add_note(message)
                else:
                    # Keep structured exceptions such as KeyError intact on Python 3.9.
                    context = _SlideContext(message)
                    context.__cause__ = error.__cause__ or error.__context__
                    raise error from context
            raise


class _SlideContext(Exception):
    """A traceback context for exceptions that need to retain their arguments."""


@dataclass(frozen=True)
class DeckOutline:
    """Presentation order and key lookup, independent of slide contents."""

    locations: tuple[SlideLocation, ...]

    def __post_init__(self) -> None:
        seen = set()
        for number, location in enumerate(self.locations, 1):
            if number != location.number:
                raise ValueError("Slide numbers must be consecutive starting at one")
            if location.key is not None:
                if not location.key.strip():
                    raise ValueError("Slide keys must be nonempty")
                if location.key in seen:
                    raise ValueError(f"Duplicate slide key {location.key!r}")
                seen.add(location.key)

    @cached_property
    def _by_key(self) -> dict[str, SlideLocation]:
        return {loc.key: loc for loc in self.locations if loc.key is not None}

    def slide(self, number: int | str) -> SlideLocation:
        """Resolve a one-based number or a stable slide key."""
        if isinstance(number, str):
            try:
                return self._by_key[number]
            except KeyError:
                raise KeyError(f"Unknown slide key {number!r}") from None
        return slide_at(self.locations, number)
