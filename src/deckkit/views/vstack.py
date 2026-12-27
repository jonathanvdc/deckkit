from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from ..layout import Layout
from ..units import Length, pt
from .stack import Stack
from .view import View


@dataclass(frozen=True, init=False)
class VStack(Stack):
    alignment: Literal["leading", "center", "trailing"]

    def __init__(
        self,
        *children: str | View | None,
        spacing: Length = pt(16),
        alignment: Literal["leading", "center", "trailing"] = "leading",
    ) -> None:
        if alignment not in ("leading", "center", "trailing"):
            raise ValueError("VStack alignment must be leading, center, or trailing")
        object.__setattr__(self, "alignment", alignment)
        super().__init__(*children, spacing=spacing)

    def _make_layout(self) -> Layout:
        from ..layout.policies import StackLayout

        alignment = {"leading": 0.0, "center": 0.5, "trailing": 1.0}[self.alignment]
        return StackLayout("vertical", self.spacing, alignment)
