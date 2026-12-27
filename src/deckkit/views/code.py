"""Syntax-aware, whitespace-preserving code text."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from copy import copy
from dataclasses import dataclass, replace
from hashlib import blake2b

from typing_extensions import Self

from .._line_breaks import NO_BREAKS, Breaks
from ..animation import (
    AfterPrevious,
    BuildChange,
    LocalAnimation,
    LocalStep,
    TypeSlot,
    Typing,
)
from ..animation.slots import _DEFAULT_TYPING
from ..canvas import Stroke
from ..context import Context
from ..drawables import Bounds
from ..geometry import Point
from ..identity import ViewIdentity
from ..layout import (
    FIRST_BASELINE,
    Layout,
    LayoutChild,
    LayoutContext,
    LayoutDependencies,
    LayoutExports,
    LayoutPlan,
    LocalAnchor,
    Placement,
    ProposedSize,
)
from ..measurement import tab_width
from ..selection import Selection, SourceIndex, TextSelection
from ..theme import AccentColor, CodeTextStyle, Color
from ..tokens import DesignToken
from ..units import Length, pt, require_length
from ._code_breaks import resolve_breaks
from ._ranges import _TextRanges
from .build_animation import BuildAnimatedView, BuildSlot
from .code_document import CodeDocument, CodeHighlighter, CodeLine, CodeMark, indent_end
from .composite_view import CompositeView
from .decorations import DecoratedText, LineBand
from .layout_view import LayoutView
from .modifier_views import ReservedSize, SizeReservationSpec
from .rectangle import Rectangle
from .text import Text, TextLine, TextSpan, _styled_lines
from .view import View


@dataclass(frozen=True)
class CodeMarkRun:
    """A contiguous mark, addressed by zero-based line and role ordinal."""

    role: str
    ordinal: int
    first_line: int
    line_count: int


CodeMarkView = Callable[[CodeMarkRun], View]
CodeMarks = DesignToken[Mapping[str, CodeMarkView]](
    "code.marks",
    lambda _: {
        "highlight": lambda run: Rectangle(fill=AccentColor).opacity(0.18),
        "added": lambda run: Rectangle(fill=Color("#24A36A")).opacity(0.22),
        "edited": lambda run: Rectangle(fill=Color("#D79528")).opacity(0.24),
        "focus": lambda run: Rectangle(
            fill_opacity=0, stroke=Stroke(AccentColor, pt(1.5))
        ),
    },
)


@dataclass(frozen=True)
class CodeMarkRegion:
    """The horizontal space used by code marks.

    With `fill_width`, use the proposed listing width when available.
    Otherwise, use the measured text width. Add both side extensions.
    """

    leading: Length = pt(0)
    trailing: Length = pt(0)
    fill_width: bool = False

    def __post_init__(self) -> None:
        for extent in (self.leading, self.trailing):
            require_length(extent)
            if extent < pt(0):
                raise ValueError("Code mark extensions must be nonnegative")


CodeMarkRegionStyle = DesignToken[CodeMarkRegion](
    "code.mark_region", lambda _: CodeMarkRegion(), value_type=CodeMarkRegion
)


def _resolve_code_line(
    line: CodeLine, language: str | None, context: Context
) -> TextLine:
    theme = context.environment.theme
    spans = []
    for span in line.spans:
        style = theme.code_style(language, span.token)
        spans.append(TextSpan(span.text, style.overlay(span.style)))
    return TextLine(*spans, background_style=line.background_style)


@dataclass(frozen=True, init=False)
class Code(_TextRanges, CompositeView, BuildAnimatedView[tuple[str, ...]]):
    """Syntax-aware code text without block-level decoration."""

    _highlight_whole_lines = True
    document: CodeDocument
    animate_lines: bool
    _typing: Typing | None
    _breaks: Breaks = NO_BREAKS
    _reservation: SizeReservationSpec | None = None

    def __init__(
        self,
        content: str | CodeLine | CodeDocument,
        *lines: CodeLine,
        language: str | None = None,
        animate_lines: bool = False,
    ) -> None:
        if isinstance(content, CodeLine):
            document = CodeDocument((content, *lines), language)
        elif lines:
            raise TypeError("Additional CodeLine values require a CodeLine first")
        elif isinstance(content, CodeDocument):
            if language is not None:
                raise ValueError("Set the language on the document")
            document = content
        elif isinstance(content, str):
            document = CodeDocument.from_text(content, language=language)
        else:
            raise TypeError("Expected source text, CodeLine or CodeDocument")
        object.__setattr__(self, "document", document)
        object.__setattr__(self, "animate_lines", animate_lines)
        object.__setattr__(self, "_typing", None)

    @property
    def lines(self) -> tuple[CodeLine, ...]:
        return self.document.lines

    @property
    def language(self) -> str | None:
        return self.document.language

    @property
    def text(self) -> str:
        return self.document.text

    @property
    def source(self) -> SourceIndex:
        return self.document.source

    @classmethod
    def from_source(
        cls,
        source: str,
        *,
        language: str,
        highlighter: CodeHighlighter | None = None,
        animate_lines: bool = False,
    ) -> Code:
        return cls(
            CodeDocument.from_text(source, language=language, highlighter=highlighter),
            animate_lines=animate_lines,
        )

    def soft_breaks(
        self,
        *before: Selection,
        indent: int | None = None,
        align_after: Selection | None = None,
        grouped: bool = False,
    ) -> Self:
        """Allow wrapping before selected tokens, retaining all source offsets.

        Indent relative to the original line (four spaces by default) or
        align with the caret after a delimiter. A grouped set breaks together.
        """
        points = resolve_breaks(self.source, before, indent, align_after, grouped)
        result = copy(self)
        object.__setattr__(result, "_breaks", Breaks((*self._breaks.points, *points)))
        return result

    def _reserving(self, spec: SizeReservationSpec) -> Self:
        # Apply the reservation inside the Code scope so text modifiers,
        # typing slots and keyed line identities stay on the original listing.
        result = copy(self)
        object.__setattr__(result, "_reservation", spec)
        return result

    def type_in(self, typing: Typing = _DEFAULT_TYPING) -> Self:
        """Type this listing when it first becomes visible during a build."""
        if not isinstance(typing, Typing):
            raise TypeError("type_in requires a Typing value")
        result = copy(self)
        object.__setattr__(result, "_typing", typing)
        return result

    def _text_names(self) -> tuple[str, ...]:
        if not self.animate_lines:
            return ("listing",)
        counts: dict[str, int] = {}
        names = []
        for line in self.lines:
            if line.key is None:
                source = line.body
                digest = blake2b(source.encode("utf-8"), digest_size=16).hexdigest()
                ordinal = counts.get(digest, 0)
                counts[digest] = ordinal + 1
                names.append(f"line:auto:{digest}:{ordinal}")
            else:
                names.append(f"line:explicit:{line.key}")
        return tuple(names)

    def build_state(self, context: Context) -> tuple[str, ...]:
        return self._text_names() if self._typing is not None else ()

    def animate_build(
        self, change: BuildChange[tuple[str, ...]], context: Context
    ) -> LocalAnimation | None:
        if self._typing is None or not change.after or change.before is not None:
            return None
        return LocalAnimation(
            tuple(
                LocalStep((TypeSlot(name, self._typing),), AfterPrevious())
                for name in change.after
            )
        )

    def body(self, context: Context) -> View:
        listing = self
        for run, key, mark in self._marks(context):
            listing = listing.decorate(
                TextSelection.lines(
                    run.first_line + 1, run.first_line + run.line_count
                ),
                LineBand(content=mark),
                key=key,
            )
        content = listing._listing(context)
        if self._reservation is not None:
            content = ReservedSize(content, self._reservation)
        # Place marks against the final listing, including space reserved
        # for longer versions. Keep the text slot stable as marks come and go.
        region = context.environment[CodeMarkRegionStyle]
        return _DecoratedCode(
            content,
            listing._decorations,
            leading=region.leading,
            trailing=region.trailing,
            fill_width=region.fill_width,
        )

    def _listing(self, context: Context) -> View:
        lines = tuple(
            _resolve_code_line(line, self.language, context) for line in self.lines
        )
        lines = _styled_lines(lines, self._range_styles)
        names = self._text_names()
        if self.animate_lines:
            texts, indents = self._animated_text(lines, names)
        else:
            text = Text(lines[0], *lines[1:], flow="verbatim").font(CodeTextStyle)
            text = text._with_breaks(self._breaks)
            for name, selected in self._range_anchors:
                text = text._with_anchor(f"range:{name}", selected)
            texts, indents = [text], {}
        content: Sequence[View] = (
            [BuildSlot(name, text) for name, text in zip(names, texts)]
            if self._typing is not None
            else texts
        )
        layout = _CodeLayout(
            tuple(indents),
            tuple(
                i
                for i in indents
                if any(
                    any(
                        (
                            span.style.background,
                            span.style.underline,
                            span.style.strikethrough,
                        )
                    )
                    for span in indents[i].lines[0].spans
                )
            ),
        )
        return _CodeListing(layout, *content, *indents.values())

    def _animated_text(
        self, lines: Sequence[TextLine], names: Sequence[str]
    ) -> tuple[list[Text], dict[int, Text]]:
        texts: list[Text] = []
        indents: dict[int, Text] = {}
        for i, (line, name) in enumerate(zip(lines, names)):
            start = self.source.starts[i]
            end = start + len(self.lines[i].text)
            prefix, main = _split_indent(line)
            # Keep an explicit alignment target inside leading whitespace
            # with its row. Other indents can move as a separate placement.
            if prefix and self._breaks:
                body_start = start + sum(len(span.text) for span in prefix)
                if any(b.align < body_start for b in self._breaks.within(start, end)):
                    prefix, main = (), line
            column = 0
            if prefix:
                indent = Text(TextLine(*prefix), flow="verbatim").font(CodeTextStyle)
                indents[i] = indent._row_slice(i + 1, start, 0, self._range_anchors)
                for char in indent.text:
                    column += tab_width(column) if char == "\t" else 1
                start += len(indent.text)
            texts.append(
                Text(main, flow="verbatim")
                .font(CodeTextStyle)
                ._row_slice(i + 1, start, column, self._range_anchors)
                .preserve_row_positions()
                ._with_breaks(self._breaks.project(start, end))
                .key(name)
            )
        return texts, indents

    def _marks(self, context: Context) -> list[tuple[CodeMarkRun, str, View]]:
        marks: list[tuple[CodeMarkRun, str, View]] = []
        ordinals: dict[str, int] = {}
        layers: dict[CodeMark, list[int]] = {}
        for index, line in enumerate(self.lines):
            for mark in line.marks:
                layers.setdefault(mark, []).append(index)
        for mark, indices in layers.items():
            first = indices[0]
            if any(index != first + offset for offset, index in enumerate(indices)):
                raise ValueError(
                    f"Code mark {mark.key!r} for role {mark.role!r} must cover contiguous lines once"
                )
            ordinal = ordinals.get(mark.role, 0)
            ordinals[mark.role] = ordinal + 1
            run = CodeMarkRun(mark.role, ordinal, first, len(indices))
            factory = context.environment[CodeMarks].get(mark.role)
            if factory is None:
                raise ValueError(f"CodeMarks has no view for role {mark.role!r}")
            marks.append(
                (run, repr(("mark", mark.role, mark.key)), _CodeMark(factory(run)))
            )
        return marks


def _split_indent(line: TextLine) -> tuple[tuple[TextSpan, ...], TextLine]:
    # Keep legacy backgrounds attached to their original text geometry.
    if line.background_style is not None:
        return (), line
    offset = indent_end("".join(span.text for span in line.spans))
    if not offset:
        return (), line
    prefix = []
    for index, span in enumerate(line.spans):
        if offset:
            prefix.append(replace(span, text=span.text[:offset]))
        if offset < len(span.text):
            remaining = (
                replace(span, text=span.text[offset:]),
                *line.spans[index + 1 :],
            )
            return tuple(prefix), TextLine(*remaining)
        offset -= len(span.text)
    return (), line


@dataclass(frozen=True)
class _CodeMark(CompositeView):
    view: View

    def body(self, context: Context) -> View:
        return self.view


class _DecoratedCode(DecoratedText):
    # Code already owns a scope. Its keyed lines and typing slots belong there.
    _scope_children = False


class _CodeListing(LayoutView):
    def __init__(self, layout: _CodeLayout, *children: View) -> None:
        super().__init__(*children)
        object.__setattr__(self, "_layout", layout)

    _layout: _CodeLayout

    def resolve_layout(self, lookup: Callable[[str], ViewIdentity]) -> Layout:
        return self._layout


@dataclass(frozen=True)
class _CodeLayout:
    dependencies = staticmethod(LayoutDependencies.boxes)

    indented_lines: tuple[int, ...]
    painted_indents: tuple[int, ...]

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        text_count = len(children) - len(self.indented_lines)
        indents = dict(zip(self.indented_lines, children[text_count:]))
        text_placements = []
        indent_placements = []
        corners: dict[str, list[Point]] = {}

        def add_ranges(placed: Placement) -> None:
            for name, anchor in placed.result.exports.anchors.items():
                box = anchor.bounds
                if name.startswith("range:") and box is not None:
                    points = corners.setdefault(name.removeprefix("range:"), [])
                    x, y = placed.x + box.x, placed.y + box.y
                    points.extend((Point(x, y), Point(x + box.width, y + box.height)))

        width = height = pt(0)
        for index, child in enumerate(children[:text_count]):
            indent = indents[index].measure(proposal) if index in indents else None
            offer = (
                proposal.remaining(width=indent.allocation.width, label="indentation")
                if indent
                else proposal
            )
            text = child.measure(offer)
            x = pt(0)
            y = height
            if indent is not None:
                baseline = text.result.vertical_guide(FIRST_BASELINE)
                leading = indent.result.vertical_guide(FIRST_BASELINE)
                placed = indent.place(pt(0), height + max(pt(0), baseline - leading))
                # Unpainted whitespace still exports selection geometry.
                add_ranges(placed)
                if index in self.painted_indents:
                    indent_placements.append(placed)
                x = indent.width
                y = height + max(pt(0), leading - baseline)
                height = placed.y + indent.height
            body = text.place(x, y)
            text_placements.append(body)
            add_ranges(body)
            width = max(width, x + text.width)
            height = max(height, y + text.height)

        anchors = {
            k: LocalAnchor(Bounds.enclosing(tuple(points)))
            for k, points in corners.items()
        }
        return LayoutPlan.box(
            width,
            height,
            (*indent_placements, *text_placements),
            exports=LayoutExports(anchors=anchors),
        )
