"""Ordered and unordered lists with replaceable marker and row views."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import overload

from typing_extensions import Self

from ...context import Context
from ...geometry import RelativePoint
from ...identity import ViewIdentity
from ...layout import Layout, _SharedWidthGroup, _SharedWidthLayout
from ...theme import ForegroundColor, SpacingUnit
from ...tokens import DesignToken, TokenResolver
from ...units import Length, pt, require_length
from ..ellipse import Ellipse
from ..hstack import HStack
from ..layout_view import LayoutView
from ..modifier_views import unbounded
from ..text import Text
from ..view import View
from ..vstack import VStack
from .semantic_view import SemanticView, StyledSemanticView


def _default_marker(ordinal: int | None) -> View:
    if ordinal is None:
        return Ellipse(fill=ForegroundColor).frame(width=pt(5), height=pt(5))
    return Text(f"{ordinal}.", flow="verbatim")


@dataclass(frozen=True)
class _ItemPosition:
    ordinal: int | None
    column: _SharedWidthGroup


_POSITION: DesignToken[_ItemPosition | None] = DesignToken(
    "internal.list-item-position", lambda values: None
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
class ListItem(SemanticView):
    """An explicit list item, useful as a keyed boundary for arbitrary content."""

    content: str | View

    def __post_init__(self) -> None:
        if not isinstance(self.content, (str, View)):
            raise TypeError("ListItem.content must be a string or a View")

    def body(self, context: Context) -> View:
        content = Text(self.content) if isinstance(self.content, str) else self.content
        position = context.environment[_POSITION]
        if position is None:
            return content

        style = context.environment[ItemList.style_token]
        marker = style.marker(position.ordinal)
        if not isinstance(marker, View):
            raise TypeError("ItemList.Style.marker must return a View")
        row = HStack(
            _MarkerColumn(marker, position.column),
            content.flex(),
            alignment="cap_center",
            spacing=style.marker_gap,
        ).frame(max_width=unbounded, alignment=RelativePoint.left)
        if style.row is not None:
            row = style.row(row)
            if not isinstance(row, View):
                raise TypeError("ItemList.Style.row must return a View")
        return row.with_token(_POSITION, _POSITION.set(None))


@dataclass(frozen=True, init=False)
class ItemList(StyledSemanticView["ItemList.Style"]):
    """Lay out items in a shared marker column, with optional one-based ordinals."""

    @dataclass(frozen=True)
    class Style:
        """Control spacing, the ordinal-aware marker, and the row wrapper."""

        spacing: Length
        marker_gap: Length
        marker: Callable[[int | None], View] = _default_marker
        row: Callable[[View], View] | None = None

        def __post_init__(self) -> None:
            for length in (self.spacing, self.marker_gap):
                require_length(length)
                if length < pt(0):
                    raise ValueError("ItemList style lengths must be nonnegative")
            if not callable(self.marker):
                raise TypeError("ItemList.Style.marker must be callable")
            if self.row is not None and not callable(self.row):
                raise TypeError("ItemList.Style.row must be callable or None")

    @staticmethod
    def _default_style(values: TokenResolver) -> Style:
        unit = values[SpacingUnit]
        return ItemList.Style(spacing=unit * 3, marker_gap=unit * 2.5)

    style_token = DesignToken[Style](
        "component.item-list",
        lambda values: ItemList._default_style(values),
        value_type=Style,
    )

    items: tuple[ListItem, ...]
    ordered: bool

    # The base method accepts fields from any style dataclass.
    @overload  # type: ignore[override]
    def style(self, style: ItemList.Style, /) -> Self: ...

    @overload
    def style(
        self,
        *,
        spacing: Length = ...,
        marker_gap: Length = ...,
        marker: Callable[[int | None], View] = ...,
        row: Callable[[View], View] | None = ...,
    ) -> Self: ...

    def style(self, *styles: ItemList.Style, **changes: object) -> Self:
        """Replace the whole style or override specific list fields."""
        return super().style(*styles, **changes)

    def __init__(self, *items: str | View, ordered: bool = False) -> None:
        if not isinstance(ordered, bool):
            raise TypeError("ItemList.ordered must be a bool")
        object.__setattr__(
            self,
            "items",
            tuple(
                item if isinstance(item, ListItem) else ListItem(item) for item in items
            ),
        )
        object.__setattr__(self, "ordered", ordered)

    def body(self, context: Context) -> View:
        style = context.environment[self.style_token]
        column = _SharedWidthGroup()
        return VStack(
            *(
                item.with_token(
                    _POSITION,
                    _POSITION.set(
                        _ItemPosition(ordinal if self.ordered else None, column)
                    ),
                )
                for ordinal, item in enumerate(self.items, start=1)
            ),
            spacing=style.spacing,
        )
