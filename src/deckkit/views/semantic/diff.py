"""Present line changes from source snippets or hand-authored hunks."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from difflib import SequenceMatcher
from itertools import groupby, zip_longest
from typing import Literal

from ...context import Context, Environment
from ...identity import ViewIdentity
from ...layout import (
    FIRST_BASELINE,
    Layout,
    LayoutChild,
    LayoutContext,
    LayoutDependencies,
    LayoutDimension,
    LayoutOverflow,
    LayoutPlan,
    Measurement,
    Placement,
    ProposedSize,
)
from ...layout.specifications import FrameMaximum, unbounded
from ...theme import (
    CodeTextStyle,
    Color,
    ColorStyle,
    MutedColor,
    PrimaryColor,
    SpacingUnit,
    SurfaceColor,
    Typography,
)
from ...tokens import DesignToken, TokenAssignment, TokenResolver
from ...units import Length, exceeds, pt, require_length
from ..code import _listing_typography, _resolve_code_line
from ..code_document import CodeDocument, CodeHighlighter, CodeLine, _scope
from ..layout_view import LayoutView
from ..rectangle import Rectangle
from ..text import Text
from ..view import View
from .semantic_view import StyledSemanticView

DiffRole = Literal["context", "added", "removed"]
DiffLayout = Literal["unified", "split"]


@dataclass(frozen=True)
class _EnclosingCodeRole(TokenAssignment[Typography]):
    """Read the outer role lazily. Resolved text records any actual changes."""

    outer: Environment = field(compare=False, repr=False)

    def resolve(self, values: TokenResolver) -> Typography:
        return self.outer[CodeTextStyle]


def _single_line(value: str, name: str) -> None:
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    if "\n" in value or "\r" in value:
        raise ValueError(f"{name} must be a single line")


@dataclass(frozen=True)
class DiffLine:
    """One source line with optional one-based source numbers and a build key.

    For context lines, old_content can supply different syntax spans for the
    old side of a split diff. Both versions must have the same source text.
    """

    role: DiffRole
    content: str | CodeLine
    old_number: int | None = None
    new_number: int | None = None
    key: str | int | None = None
    old_content: CodeLine | None = None

    def __post_init__(self) -> None:
        if self.role not in ("context", "added", "removed"):
            raise ValueError(f"Unknown diff line role: {self.role!r}")
        _single_line(self.text, "DiffLine content")
        for number in (self.old_number, self.new_number):
            if number is not None and (type(number) is not int or number < 1):
                raise ValueError("Diff line numbers must be positive integers")
        if self.role == "added" and self.old_number is not None:
            raise ValueError("An added line cannot have an old number")
        if self.role == "removed" and self.new_number is not None:
            raise ValueError("A removed line cannot have a new number")
        if self.old_content is not None and (
            self.role != "context"
            or not isinstance(self.old_content, CodeLine)
            or self.old_content.text != self.text
        ):
            raise ValueError(
                "old_content requires a context CodeLine with matching text"
            )

    @property
    def text(self) -> str:
        """The source text shared by all renderings of the line."""
        return self.content.text if isinstance(self.content, CodeLine) else self.content


def _check_keys(keys: Sequence[str | int | None], name: str) -> None:
    explicit = [str(key) for key in keys if key is not None]
    if len(explicit) != len(set(explicit)):
        raise ValueError(f"{name} keys must be unique")


@dataclass(frozen=True, init=False)
class DiffHunk:
    """A contiguous excerpt with an optional header and build key."""

    lines: tuple[DiffLine, ...]
    header: str | None
    key: str | int | None

    def __init__(
        self,
        *lines: DiffLine,
        header: str | None = None,
        key: str | int | None = None,
    ) -> None:
        if not lines:
            raise ValueError("A diff hunk requires at least one line")
        if not all(isinstance(line, DiffLine) for line in lines):
            raise TypeError("DiffHunk accepts DiffLine values")
        if header is not None:
            _single_line(header, "DiffHunk header")
        _check_keys([line.key for line in lines], "Diff line")
        object.__setattr__(self, "lines", lines)
        object.__setattr__(self, "header", header)
        object.__setattr__(self, "key", key)


@dataclass(frozen=True, init=False)
class Diff(StyledSemanticView["Diff.Style"]):
    """Show source changes as one listing or two aligned columns."""

    default_font_role = CodeTextStyle

    @dataclass(frozen=True)
    class LineStyle:
        """Control a role's marker, text, fill, and leading rule independently."""

        marker: str = ""
        foreground: ColorStyle | None = None
        background: ColorStyle | None = None
        accent: ColorStyle | None = None
        marker_foreground: ColorStyle | None = None

        def __post_init__(self) -> None:
            _single_line(self.marker, "Diff marker")

    @dataclass(frozen=True)
    class Style:
        typography: Typography
        background: ColorStyle = SurfaceColor
        foreground: ColorStyle = PrimaryColor
        number_foreground: ColorStyle = MutedColor
        hunk_foreground: ColorStyle = MutedColor
        hunk_background: ColorStyle | None = None
        divider: ColorStyle | None = MutedColor
        context: Diff.LineStyle = field(default_factory=lambda: Diff.LineStyle())
        added: Diff.LineStyle = field(
            default_factory=lambda: Diff.LineStyle(marker="+")
        )
        removed: Diff.LineStyle = field(
            default_factory=lambda: Diff.LineStyle(marker="−")
        )
        show_line_numbers: bool = True
        show_hunk_headers: bool = True
        empty_message: str = "No changes"
        padding: Length = pt(12)
        row_padding: Length = pt(2)
        gutter_spacing: Length = pt(8)
        hunk_spacing: Length = pt(6)
        column_gap: Length = pt(8)
        accent_width: Length = pt(2)
        divider_width: Length = pt(1)

        def __post_init__(self) -> None:
            _single_line(self.empty_message, "Diff empty message")
            for value in (
                self.padding,
                self.row_padding,
                self.gutter_spacing,
                self.hunk_spacing,
                self.column_gap,
                self.accent_width,
                self.divider_width,
            ):
                require_length(value)
                if value < pt(0):
                    raise ValueError("Diff style lengths must be nonnegative")

    @staticmethod
    def _default_style(values: TokenResolver) -> Style:
        surface = values[SurfaceColor]
        muted = values[MutedColor]
        spacing = values[SpacingUnit]
        return Diff.Style(
            values[CodeTextStyle],
            added=Diff.LineStyle(
                marker="+", background=surface.mix(Color("#3CB878"), 0.18)
            ),
            removed=Diff.LineStyle(
                marker="−", background=surface.mix(Color("#DF6270"), 0.18)
            ),
            hunk_background=surface.mix(muted, 0.12),
            divider=surface.mix(muted, 0.45),
            padding=spacing * 3,
            row_padding=spacing / 2,
            gutter_spacing=spacing * 2,
            hunk_spacing=spacing * 1.5,
            column_gap=spacing * 2,
        )

    style_token = DesignToken[Style](
        "component.diff", lambda values: Diff._default_style(values), value_type=Style
    )

    hunks: tuple[DiffHunk, ...]
    language: str | None
    layout: DiffLayout
    width: FrameMaximum | None

    def __init__(
        self,
        *hunks: DiffHunk,
        language: str | None = None,
        layout: DiffLayout = "unified",
        width: FrameMaximum | None = None,
    ) -> None:
        if not all(isinstance(hunk, DiffHunk) for hunk in hunks):
            raise TypeError("Diff accepts DiffHunk values")
        _check_keys([hunk.key for hunk in hunks], "Diff hunk")
        _scope(language, "Diff.language")
        if layout not in ("unified", "split"):
            raise ValueError("Diff layout must be 'unified' or 'split'")
        if isinstance(width, Length):
            if width <= pt(0):
                raise ValueError("Diff width must be positive")
        elif width is not None and width is not unbounded:
            raise TypeError("Diff width must be a Length or unbounded")
        object.__setattr__(self, "hunks", hunks)
        object.__setattr__(self, "language", language)
        object.__setattr__(self, "layout", layout)
        object.__setattr__(self, "width", width)

    @classmethod
    def from_text(
        cls,
        before: str,
        after: str,
        *,
        language: str | None = None,
        highlighter: CodeHighlighter | None = None,
        context_lines: int | None = 3,
        layout: DiffLayout = "unified",
        width: FrameMaximum | None = None,
    ) -> Diff:
        """Compare snippets, with optional whole-source syntax highlighting.

        Use None for context_lines to keep all unchanged lines around changes.
        A final line terminator does not create an extra displayed line.
        """
        return cls.from_documents(
            CodeDocument.from_text(before, language=language, highlighter=highlighter),
            CodeDocument.from_text(after, language=language, highlighter=highlighter),
            context_lines=context_lines,
            layout=layout,
            width=width,
        )

    @classmethod
    def from_documents(
        cls,
        before: CodeDocument,
        after: CodeDocument,
        *,
        context_lines: int | None = 3,
        layout: DiffLayout = "unified",
        width: FrameMaximum | None = None,
    ) -> Diff:
        """Compare prepared sources without rerunning the lexer."""
        if context_lines is not None and (
            type(context_lines) is not int or context_lines < 0
        ):
            raise ValueError("context_lines must be a nonnegative integer or None")
        language = before.language
        if after.language != language:
            raise ValueError("Both documents must use the same language")

        def rows(doc: CodeDocument) -> tuple[CodeLine, ...]:
            # A final line terminator does not add a row to a diff.
            return doc.lines[:-1] if not doc.lines[-1].text else doc.lines

        old, new = rows(before), rows(after)
        old_text = tuple(line.text for line in old)
        new_text = tuple(line.text for line in new)
        matcher = SequenceMatcher(None, old_text, new_text, autojunk=False)
        context = max(len(old), len(new)) if context_lines is None else context_lines
        hunks = []
        for group in matcher.get_grouped_opcodes(context):
            lines = []
            for tag, i, j, k, m in group:
                if tag == "equal":
                    for a, b in zip(range(i, j), range(k, m)):
                        old_line = old[a]
                        lines.append(
                            DiffLine(
                                "context",
                                new[b],
                                old_number=a + 1,
                                new_number=b + 1,
                                old_content=old_line,
                            )
                        )
                    continue
                lines.extend(
                    DiffLine("removed", old[a], old_number=a + 1) for a in range(i, j)
                )
                lines.extend(
                    DiffLine("added", new[b], new_number=b + 1) for b in range(k, m)
                )
            old_range = _hunk_range(group[0][1], group[-1][2])
            new_range = _hunk_range(group[0][3], group[-1][4])
            hunks.append(DiffHunk(*lines, header=f"@@ -{old_range} +{new_range} @@"))
        return cls(*hunks, language=language, layout=layout, width=width)

    def body(self, context: Context) -> View:
        style = context.environment[self.style_token]
        split = self.layout == "split"
        children: list[View] = []
        rows: list[_Row] = []

        def add(view: View, key: str) -> int:
            index = len(children)
            children.append(view.key(key))
            return index

        def fill(color: ColorStyle | None, key: str) -> int | None:
            return add(Rectangle(fill=color), key) if color is not None else None

        def auxiliary(text: str, color: ColorStyle, key: str) -> int:
            return add(Text(text, flow="verbatim").foreground_style(color), key)

        def label(text: str, key: str, background: ColorStyle | None = None) -> _Row:
            return _Row(
                (
                    _Cell(
                        content=auxiliary(text, style.hunk_foreground, key),
                        fill=fill(background, f"{key}:fill"),
                    ),
                )
            )

        def cell(
            item: tuple[int, DiffLine],
            hunk_key: str,
            side: Literal["old", "new", "unified"],
        ) -> _Cell:
            line_index, line = item
            key = f"{hunk_key}:line:{_item_key(line.key, line_index)}:{side}"
            line_style = {
                "context": style.context,
                "added": style.added,
                "removed": style.removed,
            }[line.role]

            content = (
                line.old_content
                if side == "old" and line.old_content is not None
                else line.content
            )
            text = (
                _resolve_code_line(content, self.language, context)
                if isinstance(content, CodeLine)
                else content
            )
            source = Text(
                text,
                flow="verbatim",
                text_role="code" if isinstance(content, CodeLine) else None,
            ).foreground_style(line_style.foreground or style.foreground)
            gutters: list[_Gutter] = []
            if style.show_line_numbers:
                for column, (number, name) in enumerate(
                    ((line.old_number, "old"), (line.new_number, "new"))
                ):
                    if (name == "old" and side == "new") or (
                        name == "new" and side == "old"
                    ):
                        continue
                    index = (
                        auxiliary(
                            str(number), style.number_foreground, f"{key}:{name}-number"
                        )
                        if number is not None
                        else None
                    )
                    gutters.append(_Gutter(column, index))
            marker_color = (
                line_style.marker_foreground
                or line_style.accent
                or line_style.foreground
                or style.foreground
            )
            marker = (
                auxiliary(line_style.marker, marker_color, f"{key}:marker")
                if line_style.marker
                else None
            )
            gutters.append(_Gutter(2, marker))
            return _Cell(
                content=add(source, key),
                gutters=tuple(gutters),
                fill=fill(line_style.background, f"{key}:fill"),
                accent=fill(line_style.accent, f"{key}:accent")
                if style.accent_width > pt(0)
                else None,
            )

        for hunk_index, hunk in enumerate(self.hunks):
            hunk_key = f"hunk:{_item_key(hunk.key, hunk_index)}"
            first_row = len(rows)
            if style.show_hunk_headers and hunk.header is not None:
                rows.append(
                    label(hunk.header, f"{hunk_key}:header", style.hunk_background)
                )
            if split:
                for row_index, (left, right) in enumerate(_split_rows(hunk.lines)):
                    old = cell(left, hunk_key, "old") if left is not None else None
                    new = cell(right, hunk_key, "new") if right is not None else None
                    divider = (
                        fill(style.divider, f"{hunk_key}:divider:{row_index}")
                        if style.divider_width > pt(0)
                        else None
                    )
                    rows.append(_Row((old, new), divider))
            else:
                rows.extend(
                    _Row((cell(item, hunk_key, "unified"),))
                    for item in enumerate(hunk.lines)
                )
            if first_row:
                rows[first_row] = replace(
                    rows[first_row], space_before=style.hunk_spacing
                )
        if not rows:
            rows.append(label(style.empty_message, "empty"))

        policy = _DiffLayout(tuple(rows), style, self.width)
        # Only an explicit inline code role needs the enclosing typography.
        # A complete Diff.Style can stand alone on a minimal theme.
        return (
            _DiffListing(policy, children)
            .with_tokens(
                _listing_typography(
                    style.typography,
                    code_role=_EnclosingCodeRole(context.environment),
                )
            )
            .background(Rectangle(fill=style.background))
        )


def _hunk_range(start: int, end: int) -> str:
    count = end - start
    if count == 0:
        return f"{start},0"
    return str(start + 1) if count == 1 else f"{start + 1},{count}"


def _item_key(key: str | int | None, index: int) -> str:
    if key is None:
        return f"index:{index}"
    # Length-prefix the user key before adding descendant parts.
    value = str(key)
    return f"key:{len(value)}:{value}"


_IndexedLine = tuple[int, DiffLine]


def _split_rows(
    lines: tuple[DiffLine, ...],
) -> Iterator[tuple[_IndexedLine | None, _IndexedLine | None]]:
    for is_context, group in groupby(
        enumerate(lines), lambda item: item[1].role == "context"
    ):
        if is_context:
            yield from ((item, item) for item in group)
        else:
            removed: list[_IndexedLine] = []
            added: list[_IndexedLine] = []
            for item in group:
                (removed if item[1].role == "removed" else added).append(item)
            yield from zip_longest(removed, added)


@dataclass(frozen=True)
class _Gutter:
    column: int
    content: int | None


@dataclass(frozen=True)
class _Cell:
    content: int
    gutters: tuple[_Gutter, ...] = ()
    fill: int | None = None
    accent: int | None = None

    def text_indices(self) -> Iterator[int]:
        yield self.content
        yield from (
            gutter.content for gutter in self.gutters if gutter.content is not None
        )


@dataclass(frozen=True)
class _Row:
    cells: tuple[_Cell | None, ...]
    divider: int | None = None
    space_before: Length = pt(0)


class _DiffListing(LayoutView):
    def __init__(self, layout: _DiffLayout, children: Sequence[View]) -> None:
        super().__init__(*children)
        object.__setattr__(self, "_layout", layout)

    _layout: _DiffLayout

    def resolve_layout(self, lookup: Callable[[str], ViewIdentity]) -> Layout:
        return self._layout


@dataclass(frozen=True)
class _DiffLayout:
    dependencies = staticmethod(LayoutDependencies.combining)

    rows: tuple[_Row, ...]
    style: Diff.Style
    width: FrameMaximum | None

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        style = self.style
        cells = [cell for row in self.rows for cell in row.cells if cell is not None]
        gutter_widths = [pt(0)] * 3
        text_plans: dict[int, Measurement] = {}
        for cell in cells:
            text_plans[cell.content] = children[cell.content].measure(ProposedSize())
            for column, index in (
                (gutter.column, gutter.content) for gutter in cell.gutters
            ):
                if index is not None:
                    measured = children[index].measure(ProposedSize())
                    text_plans[index] = measured
                    gutter_widths[column] = max(gutter_widths[column], measured.width)
        gutter_advances = [
            width + style.gutter_spacing if width > pt(0) else pt(0)
            for width in gutter_widths
        ]

        inset = (
            max(style.padding, style.accent_width)
            if any(cell.accent is not None for cell in cells)
            else style.padding
        )
        gap = (
            max(style.column_gap, style.divider_width)
            if any(row.divider is not None for row in self.rows)
            else style.column_gap
        )
        row_widths = []
        for row in self.rows:
            for candidate in row.cells:
                if candidate is None:
                    continue
                gutter_extent = sum(
                    (gutter_advances[g.column] for g in candidate.gutters), pt(0)
                )
                content_width = text_plans[candidate.content].allocation.width
                cell_size = content_width.adding(inset * 2, "padding").adding(
                    gutter_extent, "gutters"
                )
                row_widths.append(
                    cell_size
                    if len(row.cells) == 1
                    else (cell_size * 2).adding(gap, "gap")
                )
        required = LayoutDimension.maximum("width", row_widths)
        if isinstance(self.width, Length):
            allocated = proposal.fixed("width", self.width, "diff width")
        elif self.width is unbounded and proposal.width is not None:
            allocated = proposal.width
        else:
            allocated = required
        width = allocated.value
        if exceeds(required.value, width):
            raise LayoutOverflow(allocated, required)

        placements = []
        y = style.padding

        def decoration(
            index: int, x: Length, width: Length, height: Length
        ) -> Placement:
            child = children[index]
            return child.measure(ProposedSize(width, height)).place(
                x, y, propagates_guides=False
            )

        for row in self.rows:
            y += row.space_before
            cell_width = width if len(row.cells) == 1 else (width - gap) / 2
            pairs = [
                (side, cell) for side, cell in enumerate(row.cells) if cell is not None
            ]
            plans = [
                text_plans[index] for _, cell in pairs for index in cell.text_indices()
            ]
            baseline = max(
                measured.result.vertical_guide(FIRST_BASELINE) for measured in plans
            )
            below_baseline = max(
                measured.height - measured.result.vertical_guide(FIRST_BASELINE)
                for measured in plans
            )
            height = baseline + below_baseline + style.row_padding * 2
            if row.divider is not None:
                x = cell_width + (gap - style.divider_width) / 2
                placements.append(
                    decoration(row.divider, x, style.divider_width, height)
                )
            for side, cell in pairs:
                x = side * (cell_width + gap)
                if cell.fill is not None:
                    placements.append(decoration(cell.fill, x, cell_width, height))
                if cell.accent is not None:
                    placements.append(
                        decoration(cell.accent, x, style.accent_width, height)
                    )

                x += inset
                for gutter in cell.gutters:
                    index = gutter.content
                    if index is not None:
                        measured = text_plans[index]
                        offset = gutter_widths[gutter.column] - measured.width
                        placements.append(
                            measured.place(
                                x + offset,
                                y
                                + style.row_padding
                                + baseline
                                - measured.result.vertical_guide(FIRST_BASELINE),
                            )
                        )
                    x += gutter_advances[gutter.column]
                measured = text_plans[cell.content]
                placements.append(
                    measured.place(
                        x,
                        y
                        + style.row_padding
                        + baseline
                        - measured.result.vertical_guide(FIRST_BASELINE),
                    )
                )
            y += height
        return LayoutPlan.box(allocated, y + style.padding, tuple(placements))
