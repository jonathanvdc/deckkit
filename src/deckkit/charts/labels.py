"""Measure and place data labels across all marks in one chart."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from ..canvas import (
    CanvasText,
)
from ..drawables import Bounds


@dataclass(frozen=True)
class LabelRequest:
    """A preferred text anchor and the bounds of its owning mark."""

    text: CanvasText
    mark: Bounds
    kind: Literal["point", "outside", "inside"] = "point"
    visible: bool = True
