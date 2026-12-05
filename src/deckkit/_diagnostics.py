"""Attach slide and build context without changing exception types."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass


@dataclass(frozen=True)
class SlideLocation:
    number: int
    label: str | None = None

    @contextmanager
    def context(self, step: int | None = None) -> Iterator[None]:
        try:
            yield
        except Exception as error:
            # Export can call a helper that already knows the specific build.
            if not getattr(error, "_deckkit_slide_context", False):
                message = f"Slide {self.number}"
                if self.label:
                    message += f" ({self.label})"
                if step == 0:
                    message += ", opening state"
                elif step is not None:
                    message += f", build step {step}"

                setattr(error, "_deckkit_slide_context", True)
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
