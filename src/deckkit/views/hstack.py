from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from ..layout import Layout
from ..units import Length, pt
from .stack import Stack
from .view import View


@dataclass(frozen=True, init=False)
class HStack(Stack):
    alignment: Literal["top", "center", "bottom"]

    def __init__(
        self,
        *children: View | None,
        spacing: Length = pt(16),
        alignment: Literal["top", "center", "bottom"] = "top",
    ) -> None:
        if alignment not in ("top", "center", "bottom"):
            raise ValueError("HStack alignment must be top, center, or bottom")
        object.__setattr__(self, "alignment", alignment)
        super().__init__(*children, spacing=spacing)

    def _make_layout(self) -> Layout:
        from ..layouts import StackLayout

        alignment = {"top": 0.0, "center": 0.5, "bottom": 1.0}[self.alignment]
        return StackLayout("horizontal", self.spacing, alignment)
