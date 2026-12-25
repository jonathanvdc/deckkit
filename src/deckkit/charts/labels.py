"""Measure and place data labels across all marks in one chart."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Generic, Literal, TypeVar, Union

from ..canvas import (
    CanvasText,
)
from ..drawables import Bounds
from ..theme import ColorStyle

Datum = TypeVar("Datum")


@dataclass(frozen=True)
class DataLabel(Generic[Datum]):
    """Use a mark's default text and color unless overridden."""

    text: Callable[[Datum], str | None] | None = None
    position: Literal["inside", "outside", "end"] | None = None
    color: ColorStyle | Callable[[Datum], ColorStyle] | Literal["series"] | None = None

    def __post_init__(self) -> None:
        if self.text is not None and not callable(self.text):
            raise TypeError("DataLabel text must be callable")
        if self.position not in (None, "inside", "outside", "end"):
            raise ValueError("Invalid label position")

    def paint(self, row: Datum, series: ColorStyle, default: ColorStyle) -> ColorStyle:
        if self.color is None:
            return default
        if self.color == "series":
            return series
        return self.color(row) if callable(self.color) else self.color


LabelSpec = Union[bool, Callable[[Datum], Union[str, None]], DataLabel[Datum]]


def resolve_label(
    spec: LabelSpec[Datum] | None, *, bar: bool = False
) -> DataLabel[Datum] | None:
    if spec is None or spec is False:
        return None
    if spec is True:
        return DataLabel()
    if isinstance(spec, DataLabel):
        if spec.position is not None and spec.position not in (
            ("inside", "outside") if bar else ("end",)
        ):
            raise ValueError("Unsupported label position for this mark")
        return spec
    if callable(spec):
        return DataLabel(text=spec)
    raise TypeError("Expected a boolean, callable or DataLabel for label")


@dataclass(frozen=True)
class LabelRequest:
    """A preferred text anchor and the bounds of its owning mark."""

    text: CanvasText
    mark: Bounds
    kind: Literal["point", "outside", "inside"] = "point"
    visible: bool = True
