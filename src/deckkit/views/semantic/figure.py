"""A theme-overridable figure with an optional caption and number."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from ...context import Context
from ...theme import CaptionTextStyle, SpacingUnit
from ..hstack import HStack
from ..view import View, _as_view
from ..vstack import VStack
from .semantic_view import SemanticView

if TYPE_CHECKING:
    from ...variables import Occurrence


@dataclass(frozen=True, init=False)
class Figure(SemanticView):
    """A figure whose number can be displayed here and referenced elsewhere."""

    content: View
    caption: View | None = None
    number: Occurrence[int | None] | None = None

    def __init__(
        self,
        content: str | View,
        caption: str | View | None = None,
        number: Occurrence[int | None] | None = None,
    ) -> None:
        object.__setattr__(self, "content", _as_view(content, "Figure.content"))
        object.__setattr__(
            self,
            "caption",
            None if caption is None else _as_view(caption, "Figure.caption"),
        )
        object.__setattr__(self, "number", number)
        if number is not None:
            from ...variables import Occurrence

            if not isinstance(number, Occurrence):
                raise TypeError("Figure.number must be an Occurrence")
            object.__setattr__(self, "_modifiers", (("variable_occurrence", number),))

    def body(self, context: Context) -> View:
        spacing = context.environment[SpacingUnit]
        label = (
            self.number.label(format=lambda number: f"Figure {number}")
            if self.number is not None
            else None
        )
        caption = (
            HStack(
                label, self.caption, spacing=spacing, alignment="first_baseline"
            ).font(CaptionTextStyle)
            if label is not None or self.caption is not None
            else None
        )
        return VStack(self.content, caption, spacing=spacing)
