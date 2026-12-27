from __future__ import annotations

from dataclasses import dataclass

from ..layout import (
    Layout,
    VerticalAlignment,
    VerticalAlignmentName,
    resolve_vertical_alignment,
)
from ..units import Length, pt
from .stack import Stack
from .view import View


@dataclass(frozen=True, init=False)
class HStack(Stack):
    alignment: VerticalAlignmentName | VerticalAlignment

    def __init__(
        self,
        *children: str | View | None,
        spacing: Length = pt(16),
        alignment: VerticalAlignmentName | VerticalAlignment = "top",
    ) -> None:
        resolve_vertical_alignment(alignment)
        object.__setattr__(self, "alignment", alignment)
        super().__init__(*children, spacing=spacing)

    def _make_layout(self) -> Layout:
        from ..layout.policies import StackLayout

        box_alignment = (
            {"center": 0.5, "bottom": 1.0}.get(self.alignment, 0.0)
            if isinstance(self.alignment, str)
            else 0.0
        )
        return StackLayout(
            "horizontal",
            self.spacing,
            box_alignment,
            vertical_alignment=resolve_vertical_alignment(self.alignment),
        )
