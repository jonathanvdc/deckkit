"""Tables with typed columns, custom cell views, and shared layout."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from decimal import Decimal
from numbers import Real
from typing import Generic, Literal, Protocol, TypeVar, overload

from typing_extensions import Self, TypeAlias

from ...canvas import Stroke
from ...context import Context
from ...drawables.table import TableCellGeometry, TableRowGeometry
from ...geometry import RelativePoint
from ...identity import ViewIdentity
from ...layout import Layout
from ...layout.policies.table import CellLayout, TableLayout, TableRowLayout
from ...layout.policies.tracks import ColumnSpec, ColumnWidth, ResolvedTracks
from ...layout.specifications import EdgeInsets, padding_insets
from ...theme import (
    AccentColor,
    CaptionTextStyle,
    Color,
    ColorStyle,
    MutedColor,
    PrimaryColor,
    SpacingUnit,
    SurfaceColor,
    Typography,
)
from ...tokens import DesignToken, TokenResolver
from ...units import FractionalWidth, Length, pt, require_length
from ..composite_view import CompositeView
from ..layout_view import LayoutView
from ..text import Text
from ..view import View
from ._table_presentation import TablePresentation
from .semantic_view import StyledSemanticView

__all__ = ["CellStyle", "ColumnWidth", "RowStyle", "Table", "TableColumn"]

RowT = TypeVar("RowT")
ValueT = TypeVar("ValueT")
_Pptx: TypeAlias = Literal["shapes", "native"]


@dataclass(frozen=True)
class CellStyle:
    """Optional overrides for a cell's content and its surrounding area."""

    background: ColorStyle | None = None
    foreground: ColorStyle | None = None
    font: DesignToken[Typography] | Typography | None = None
    padding: Length | EdgeInsets | None = None
    alignment: RelativePoint | None = None

    def __post_init__(self) -> None:
        if self.padding is not None:
            padding_insets(self.padding, None)
        if self.alignment is not None and (
            not 0 <= self.alignment.x <= 1 or not 0 <= self.alignment.y <= 1
        ):
            raise ValueError("Table cell alignment must be within the cell")


@dataclass(frozen=True)
class RowStyle:
    """Appearance and vertical padding for a complete table row."""

    background: ColorStyle | None = None
    foreground: ColorStyle | None = None
    font: DesignToken[Typography] | Typography | None = None
    vertical_padding: Length | None = None
    rule_above: Stroke | None = None
    rule_below: Stroke | None = None

    def __post_init__(self) -> None:
        if self.vertical_padding is not None:
            require_length(self.vertical_padding)
            if self.vertical_padding < pt(0):
                raise ValueError("Table row padding must be nonnegative")


@dataclass(frozen=True)
class _PreparedCell:
    content: View
    style: CellStyle
    layout: CellLayout


_CellFactory: TypeAlias = Callable[[int, RowStyle], _PreparedCell]


_Row_contra = TypeVar("_Row_contra", contravariant=True)


class _Column(Protocol[_Row_contra]):
    """Table operations keep the row type. Value callbacks stay inside each column."""

    @property
    def title(self) -> str | View: ...
    @property
    def key(self) -> str | int | None: ...
    @property
    def width(self) -> ColumnSpec: ...
    @property
    def separator(self) -> Stroke | None: ...
    @property
    def style(self) -> CellStyle: ...
    @property
    def header_style(self) -> CellStyle: ...
    @property
    def _uses_custom_views(self) -> bool: ...
    def _prepare(
        self, rows: tuple[_Row_contra, ...], default: CellStyle
    ) -> _CellFactory: ...


@dataclass(frozen=True)
class TableColumn(Generic[RowT, ValueT]):
    """Select and display one typed value per row."""

    title: str | View
    value: Callable[[RowT], ValueT]
    format: Callable[[ValueT], str] | None = None
    cell: Callable[[ValueT], View] | None = None
    width: ColumnSpec = field(default_factory=ColumnWidth)
    style: CellStyle = CellStyle()
    header_style: CellStyle = CellStyle()
    style_cell: Callable[[ValueT, CellStyle], CellStyle] | None = None
    separator: Stroke | None = None
    key: str | int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.title, (str, View)):
            raise TypeError("TableColumn.title must be a string or a View")
        if self.cell is not None and self.format is not None:
            raise ValueError("TableColumn accepts a formatter or a cell view factory")
        for callback in (self.format, self.cell, self.style_cell):
            if callback is not None and not callable(callback):
                raise TypeError("Table column callbacks must be callable")
        if not callable(self.value):
            raise TypeError("TableColumn.value must be callable")
        if not isinstance(self.width, (ColumnWidth, FractionalWidth)):
            require_length(self.width)
            if self.width <= pt(0):
                raise ValueError("A fixed table column width must be positive")

    @property
    def _uses_custom_views(self) -> bool:
        return self.cell is not None or isinstance(self.title, View)

    def _prepare(self, rows: tuple[RowT, ...], default: CellStyle) -> _CellFactory:
        values = tuple(self.value(row) for row in rows)
        numeric = _numeric(values)
        alignment = RelativePoint.right if numeric else RelativePoint.left

        def resolve(index: int, row: RowStyle) -> _PreparedCell:
            header = index == 0
            style = _cell_style(
                default,
                row,
                self.header_style if header else self.style,
                alignment,
                self.style.alignment,
            )
            if header:
                view = Text(self.title) if isinstance(self.title, str) else self.title
                plain = isinstance(self.title, str)
            else:
                value = values[index - 1]
                view = self._content(value)
                plain = self.cell is None
                if self.style_cell is not None:
                    style = self.style_cell(value, style)
                    if not isinstance(style, CellStyle):
                        raise TypeError(
                            "TableColumn.style_cell must return a CellStyle"
                        )
            padding = padding_insets(
                style.padding if style.padding is not None else pt(0), None
            )
            layout = CellLayout(
                padding,
                style.alignment or alignment,
                plain,
                keep_together=plain and not header and numeric,
            )
            return _PreparedCell(view, style, layout)

        return resolve

    def _content(self, value: ValueT) -> View:
        if self.cell is not None:
            result = self.cell(value)
            if not isinstance(result, View):
                raise TypeError("TableColumn.cell must return a View")
            return result
        label = (
            self.format(value)
            if self.format is not None
            else ("" if value is None else str(value))
        )
        if not isinstance(label, str):
            raise TypeError("TableColumn.format must return a string")
        return Text(label)


def _color(style: ColorStyle | None, context: Context) -> str | None:
    if style is None:
        return None
    return (style if isinstance(style, Color) else context.environment[style]).hex


def _stroke(stroke: Stroke | None, context: Context) -> Stroke | None:
    if stroke is not None and isinstance(stroke.style, DesignToken):
        return replace(stroke, style=context.environment[stroke.style])
    return stroke


def _numeric(values: tuple[object, ...]) -> bool:
    present = [value for value in values if value is not None]
    return bool(present) and all(
        isinstance(value, (Real, Decimal)) and not isinstance(value, bool)
        for value in present
    )


@dataclass(frozen=True)
class _Cell(CompositeView):
    content: View
    style: CellStyle

    def body(self, context: Context) -> View:
        return self.content


@dataclass(frozen=True, init=False)
class _Row(LayoutView):
    _scope_children = True
    policy: TableRowLayout

    def __init__(self, policy: TableRowLayout, cells: tuple[View, ...]) -> None:
        object.__setattr__(self, "policy", policy)
        super().__init__(*cells)

    def resolve_layout(self, lookup: Callable[[str], ViewIdentity]) -> Layout:
        return self.policy


@dataclass(frozen=True, init=False)
class _TableGrid(LayoutView):
    policy: TableLayout
    presentation: TablePresentation

    def __init__(
        self,
        policy: TableLayout,
        presentation: TablePresentation,
        rows: tuple[View, ...],
    ) -> None:
        object.__setattr__(self, "policy", policy)
        object.__setattr__(self, "presentation", presentation)
        super().__init__(*rows)

    def resolve_presentation(self) -> TablePresentation:
        return self.presentation

    def resolve_layout(self, lookup: Callable[[str], ViewIdentity]) -> Layout:
        return self.policy


@dataclass(frozen=True, init=False)
class Table(StyledSemanticView["Table.Style"], Generic[RowT]):
    """Arrange typed rows in a shared grid with editable shape export by default."""

    forwarded_layout_values = (ResolvedTracks,)

    @dataclass(frozen=True)
    class Style:
        header: RowStyle
        body: RowStyle
        alternate_row: RowStyle | None = None
        cell: CellStyle = CellStyle()
        row_separator: Stroke | None = None

    @staticmethod
    def _default_style(values: TokenResolver) -> Style:
        unit = values[SpacingUnit]
        return Table.Style(
            header=RowStyle(
                foreground=MutedColor,
                font=CaptionTextStyle,
                rule_below=Stroke(AccentColor, unit / 3),
            ),
            body=RowStyle(foreground=PrimaryColor),
            cell=CellStyle(
                padding=EdgeInsets(
                    top=unit * 2, leading=unit * 3, bottom=unit * 2, trailing=unit * 3
                )
            ),
            row_separator=Stroke(
                values[MutedColor].mix(values[SurfaceColor], 0.76), unit / 6
            ),
        )

    style_token = DesignToken[Style](
        "component.table", lambda values: Table._default_style(values), value_type=Style
    )

    rows: tuple[RowT, ...]
    columns: tuple[_Column[RowT], ...]
    row_key: Callable[[RowT], str | int] | None
    row_style: Callable[[RowT, int, RowStyle], RowStyle] | None
    pptx: _Pptx

    def __init__(
        self,
        rows: Iterable[RowT],
        *,
        columns: Iterable[_Column[RowT]],
        row_key: Callable[[RowT], str | int] | None = None,
        row_style: Callable[[RowT, int, RowStyle], RowStyle] | None = None,
        pptx: _Pptx = "shapes",
    ) -> None:
        column_tuple = tuple(columns)
        if not column_tuple:
            raise ValueError("Table requires at least one column")
        if not all(isinstance(column, TableColumn) for column in column_tuple):
            raise TypeError("Table columns must be TableColumn instances")
        if pptx not in ("shapes", "native"):
            raise ValueError("Table.pptx must be 'shapes' or 'native'")
        for callback in (row_key, row_style):
            if callback is not None and not callable(callback):
                raise TypeError("Table row callbacks must be callable")
        object.__setattr__(self, "rows", tuple(rows))
        object.__setattr__(self, "columns", column_tuple)
        object.__setattr__(self, "row_key", row_key)
        object.__setattr__(self, "row_style", row_style)
        object.__setattr__(self, "pptx", pptx)

    # The base method accepts fields from any style dataclass.
    @overload  # type: ignore[override]
    def style(self, style: Table.Style, /) -> Self: ...

    @overload
    def style(
        self,
        *,
        header: RowStyle = ...,
        body: RowStyle = ...,
        alternate_row: RowStyle | None = ...,
        cell: CellStyle = ...,
        row_separator: Stroke | None = ...,
    ) -> Self: ...

    def style(self, *styles: Table.Style, **changes: object) -> Self:
        """Replace the table style or override specific fields."""
        return super().style(*styles, **changes)

    def body(self, context: Context) -> View:
        style = context.environment[self.style_token]
        column_keys = tuple(
            str(column.key if column.key is not None else index)
            for index, column in enumerate(self.columns)
        )
        if len(set(column_keys)) != len(column_keys):
            raise ValueError("Table column keys must be unique")
        row_keys = tuple(
            str(self.row_key(row) if self.row_key is not None else index)
            for index, row in enumerate(self.rows)
        )
        if len(set(row_keys)) != len(row_keys):
            raise ValueError("Table row keys must be unique")

        factories = tuple(
            column._prepare(self.rows, style.cell) for column in self.columns
        )
        widths = tuple(column.width for column in self.columns)
        row_styles = [style.header]
        alternate = (
            _alternate_style(style.body, style.alternate_row)
            if style.alternate_row is not None
            else style.body
        )
        for index, row in enumerate(self.rows):
            row_base = alternate if index % 2 else style.body
            result = (
                self.row_style(row, index, row_base) if self.row_style else row_base
            )
            if not isinstance(result, RowStyle):
                raise TypeError("Table.row_style must return a RowStyle")
            row_styles.append(result)

        geometry = []
        views: list[View] = []
        for index, row_style in enumerate(row_styles):
            is_header = index == 0
            cells, cell_views, layouts = [], [], []
            for key, factory in zip(column_keys, factories):
                cell = factory(index, row_style)
                layouts.append(cell.layout)
                cells.append(
                    TableCellGeometry(
                        cell.layout.padding,
                        cell.layout.alignment,
                        _color(cell.style.background, context),
                    )
                )
                content = _Cell(cell.content, cell.style).key(key)
                cell_views.append(
                    content.defaults(
                        font=cell.style.font, foreground=cell.style.foreground
                    )
                )
            measured_row = TableRowGeometry(
                tuple(cells), _color(row_style.background, context)
            )
            geometry.append(measured_row)
            key = "header" if is_header else f"row:{row_keys[index - 1]}"
            views.append(
                _Row(TableRowLayout(tuple(layouts), widths), tuple(cell_views)).key(key)
            )

        horizontal = [row_styles[0].rule_above]
        for index, (above, below) in enumerate(zip(row_styles, row_styles[1:])):
            interior = style.row_separator if index > 0 else None
            horizontal.append(below.rule_above or above.rule_below or interior)
        horizontal.append(row_styles[-1].rule_below)
        native_error = None
        if self.pptx == "native":
            for column in self.columns:
                if column._uses_custom_views:
                    native_error = f"column {column.key if column.key is not None else column.title!r} uses a custom view"
                    break
        return _TableGrid(
            TableLayout(widths),
            TablePresentation(
                tuple(geometry),
                tuple(_stroke(rule, context) for rule in horizontal),
                tuple(_stroke(column.separator, context) for column in self.columns),
                self.pptx == "native",
                native_error,
            ),
            tuple(views),
        )


def _cell_style(
    default: CellStyle,
    row: RowStyle,
    column: CellStyle,
    alignment: RelativePoint,
    column_alignment: RelativePoint | None,
) -> CellStyle:
    padding = padding_insets(
        default.padding if default.padding is not None else pt(0), None
    )
    if row.vertical_padding is not None:
        padding = replace(
            padding, top=row.vertical_padding, bottom=row.vertical_padding
        )
    return CellStyle(
        background=column.background
        if column.background is not None
        else default.background,
        foreground=column.foreground or row.foreground or default.foreground,
        font=column.font or row.font or default.font,
        padding=column.padding if column.padding is not None else padding,
        alignment=column.alignment
        or column_alignment
        or default.alignment
        or alignment,
    )


def _alternate_style(body: RowStyle, alternate: RowStyle) -> RowStyle:
    return RowStyle(
        background=alternate.background or body.background,
        foreground=alternate.foreground or body.foreground,
        font=alternate.font or body.font,
        vertical_padding=(
            alternate.vertical_padding
            if alternate.vertical_padding is not None
            else body.vertical_padding
        ),
        rule_above=alternate.rule_above or body.rule_above,
        rule_below=alternate.rule_below or body.rule_below,
    )
