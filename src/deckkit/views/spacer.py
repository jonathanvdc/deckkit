"""Adaptive or fixed empty space in a layout."""

from __future__ import annotations

from dataclasses import dataclass

from ..layout import Layout
from ..units import Length, pt, require_length
from .layout_view import LayoutView


@dataclass(frozen=True, init=False)
class Spacer(LayoutView):
    """Fill available space or reserve a fixed length on the stack's axis."""

    length: Length | None
    min_length: Length

    def __init__(
        self, length: Length | None = None, *, min_length: Length = pt(0)
    ) -> None:
        require_length(min_length)
        if length is not None:
            require_length(length)
        if min_length < pt(0) or (length is not None and length < pt(0)):
            raise ValueError("Spacer lengths must be nonnegative")
        if length is not None and min_length > length:
            raise ValueError("Spacer length cannot be smaller than its minimum")
        object.__setattr__(self, "length", length)
        object.__setattr__(self, "min_length", min_length)
        super().__init__()

    @property
    def _layout_flex(self) -> float:
        return super()._layout_flex or (1.0 if self.length is None else 0.0)

    @property
    def _layout_flex_minimum(self) -> tuple[Length, Length]:
        minimum = self.length if self.length is not None else self.min_length
        return minimum, minimum

    def resolve_layout(self, lookup: object) -> Layout:
        from ..layout.policies.primitives import SpacerLayout

        return SpacerLayout(self.length, self.min_length)
