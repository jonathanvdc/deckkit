"""Theme-overridable margins around slide content."""

from __future__ import annotations

from dataclasses import dataclass

from ...context import Context
from ...theme import SpacingUnit
from ...tokens import DesignToken
from ...units import Length
from ..semantic.semantic_view import SemanticView
from ..view import View, _as_view

SlideMargin = DesignToken[Length](
    "component.slide-margin",
    lambda values: values[SpacingUnit] * 10,
    value_type=Length,
)


@dataclass(frozen=True, init=False)
class SlideMargins(SemanticView):
    """Content placed within slide margins."""

    content: View

    def __init__(self, content: str | View) -> None:
        object.__setattr__(self, "content", _as_view(content, "SlideMargins.content"))

    def body(self, context: Context) -> View:
        return self.content.padding(context.environment[SlideMargin])
