"""Numbered procedures with replaceable marker and row views."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import overload

from typing_extensions import Self

from ...context import Context
from ...geometry import RelativePoint
from ...identity import ViewIdentity
from ...layout import Layout, _SharedWidthGroup, _SharedWidthLayout
from ...theme import AccentColor, SpacingUnit
from ...tokens import DesignToken, TokenResolver
from ...units import Length, pt, require_length
from ..hstack import HStack
from ..layout_view import LayoutView
from ..modifier_views import unbounded
from ..text import Text
from ..view import View
from ..vstack import VStack
from .semantic_view import SemanticView, StyledSemanticView


def _number_marker(number: int) -> View:
    return Text(f"{number}.", flow="verbatim").foreground_style(AccentColor)


@dataclass(frozen=True)
class _StepPosition:
    number: int
    column: _SharedWidthGroup


_POSITION: DesignToken[_StepPosition | None] = DesignToken(
    "internal.step-position", lambda values: None
)


@dataclass(frozen=True, init=False)
class _MarkerColumn(LayoutView):
    column: _SharedWidthGroup

    def __init__(self, marker: View, column: _SharedWidthGroup) -> None:
        object.__setattr__(self, "column", column)
        super().__init__(marker)

    def resolve_layout(self, lookup: Callable[[str], ViewIdentity]) -> Layout:
        return _SharedWidthLayout(self.column)


@dataclass(frozen=True)
class Step(SemanticView):
    """One step in a procedure, with text or an arbitrary content view."""

    content: str | View

    def __post_init__(self) -> None:
        if not isinstance(self.content, (str, View)):
            raise TypeError("Step.content must be a string or a View")

    def body(self, context: Context) -> View:
        content = Text(self.content) if isinstance(self.content, str) else self.content
        position = context.environment[_POSITION]
        if position is None:
            return content

        style = context.environment[StepList.style_token]
        marker = style.marker(position.number)
        if not isinstance(marker, View):
            raise TypeError("StepList.Style.marker must return a View")
        row = HStack(
            _MarkerColumn(marker, position.column),
            content.flex(),
            alignment="cap_center",
            spacing=style.marker_gap,
        ).frame(max_width=unbounded, alignment=RelativePoint.left)
        if style.row is not None:
            row = style.row(row)
            if not isinstance(row, View):
                raise TypeError("StepList.Style.row must return a View")
        return row.with_token(_POSITION, _POSITION.set(None))


@dataclass(frozen=True, init=False)
class StepList(StyledSemanticView["StepList.Style"]):
    """Lay out steps in order with one-based markers in a shared column."""

    @dataclass(frozen=True)
    class Style:
        """Control spacing and supply views for the marker and row wrapper."""

        spacing: Length
        marker_gap: Length
        marker: Callable[[int], View] = _number_marker
        row: Callable[[View], View] | None = None

        def __post_init__(self) -> None:
            for length in (self.spacing, self.marker_gap):
                require_length(length)
                if length < pt(0):
                    raise ValueError("StepList style lengths must be nonnegative")
            if not callable(self.marker):
                raise TypeError("StepList.Style.marker must be callable")
            if self.row is not None and not callable(self.row):
                raise TypeError("StepList.Style.row must be callable or None")

    @staticmethod
    def _default_style(values: TokenResolver) -> Style:
        unit = values[SpacingUnit]
        return StepList.Style(spacing=unit * 3, marker_gap=unit * 3)

    style_token = DesignToken[Style](
        "component.step-list",
        lambda values: StepList._default_style(values),
        value_type=Style,
    )

    steps: tuple[Step, ...]

    # The base method accepts fields from any style dataclass.
    @overload  # type: ignore[override]
    def style(self, style: StepList.Style, /) -> Self: ...

    @overload
    def style(
        self,
        *,
        spacing: Length = ...,
        marker_gap: Length = ...,
        marker: Callable[[int], View] = ...,
        row: Callable[[View], View] | None = ...,
    ) -> Self: ...

    def style(self, *styles: StepList.Style, **changes: object) -> Self:
        """Replace the whole style or override specific list fields."""
        return super().style(*styles, **changes)

    def __init__(self, *steps: Step) -> None:
        if not all(isinstance(step, Step) for step in steps):
            raise TypeError("StepList children must be Step instances")
        object.__setattr__(self, "steps", tuple(steps))

    def body(self, context: Context) -> View:
        style = context.environment[self.style_token]
        column = _SharedWidthGroup()
        return VStack(
            *(
                step.with_token(_POSITION, _POSITION.set(_StepPosition(number, column)))
                for number, step in enumerate(self.steps, start=1)
            ),
            spacing=style.spacing,
        )
