from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from functools import cached_property
from typing import TYPE_CHECKING, Any, overload

from typing_extensions import Self

from .._characters import span_ranges
from .._line_breaks import NO_BREAKS, Breaks
from ..animation import (
    BuildChange,
    LocalAnimation,
    LocalStep,
    TypeSlot,
    Typing,
)
from ..animation.slots import _DEFAULT_TYPING
from ..context import Context
from ..expanded_views import ExpandedDeferred, ExpandedMetadata, ExpandedText
from ..layout.policies import PassthroughLayout, TextLayout
from ..measurement import StyledTextLine, StyledTextSpan, TextFlow
from ..paint import LinearGradient
from ..selection import ResolvedSelection, SourceIndex, TextRange, normalize_newlines
from ..structure import SlideLink
from ..theme import (
    CodeFont,
    Color,
    ColorStyle,
    ForegroundColor,
    SpanStyle,
    TextStyle,
    _validate_text_role,
)
from ._links import Linkable
from ._ranges import SelectableText, _RangeEdit, _RangeStyle, _TextRanges
from .build_animation import BuildAnimatedView, BuildSlot
from .composite_view import CompositeView
from .decorations import DecoratedContent
from .inline import Inline, InlineContent, _InlineParagraph
from .primitive_view import _TextPrimitive
from .view import View

if TYPE_CHECKING:
    from ..variables import Occurrence


@dataclass(frozen=True)
class TextSpan(Linkable):
    text: str
    style: SpanStyle = field(default_factory=SpanStyle)
    key: str | None = None
    link: SlideLink | None = None

    def _with_link(self, link: SlideLink) -> Self:
        return replace(self, link=link)

    @classmethod
    def superscript(
        cls, text: str, style: SpanStyle | None = None, *, key: str | None = None
    ) -> Self:
        return cls._styled(text, SpanStyle(baseline_shift=0.30), style, key)

    @classmethod
    def subscript(
        cls, text: str, style: SpanStyle | None = None, *, key: str | None = None
    ) -> Self:
        return cls._styled(text, SpanStyle(baseline_shift=-0.25), style, key)

    @classmethod
    def code(
        cls, text: str, style: SpanStyle | None = None, *, key: str | None = None
    ) -> Self:
        """Use the theme's code face at the surrounding paragraph size."""
        base = SpanStyle(face=CodeFont, text_role="code")
        return cls._styled(text, base, style, key)

    @classmethod
    def _styled(
        cls, text: str, base: SpanStyle, style: SpanStyle | None, key: str | None
    ) -> Self:
        if style is not None and not isinstance(style, SpanStyle):
            raise TypeError("TextSpan style must be a SpanStyle")
        return cls(text, base.overlay(style) if style is not None else base, key=key)

    def __post_init__(self) -> None:
        if self.link is not None and not isinstance(self.link, SlideLink):
            raise TypeError("Expected a SlideLink")
        if not isinstance(self.style, SpanStyle):
            raise TypeError("TextSpan style must be a SpanStyle")
        if not isinstance(self.text, str):
            raise TypeError("TextSpan.text must be a string")
        if self.key is not None and (
            not isinstance(self.key, str) or not self.key or not self.text
        ):
            raise ValueError("A keyed span requires a nonempty key and text")
        if "\n" in self.text or "\r" in self.text:
            raise ValueError(
                "TextSpan cannot contain newlines; use separate TextLine values"
            )


@dataclass(frozen=True)
class _ObjectSpan(TextSpan):
    index: int = 0


@dataclass(frozen=True)
class InlineField(Linkable):
    """Resolve a fragment in the completed build, before paragraph measurement."""

    render: Callable[[Context], str]
    style: SpanStyle | None = None
    occurrence: Occurrence[Any] | None = None
    link: SlideLink | None = None

    def _with_link(self, link: SlideLink) -> Self:
        return replace(self, link=link)

    def __post_init__(self) -> None:
        if self.link is not None and not isinstance(self.link, SlideLink):
            raise TypeError("Expected a SlideLink")
        if not callable(self.render):
            raise TypeError("An inline field needs a render function")
        if self.style is not None and not isinstance(self.style, SpanStyle):
            raise TypeError("Expected a SpanStyle")
        if self.occurrence is not None:
            from ..variables import Occurrence

            if not isinstance(self.occurrence, Occurrence):
                raise TypeError("Expected a variable occurrence")

    def fragments(self, context: Context) -> Iterator[str | TextSpan]:
        value = self.render(context)
        if not isinstance(value, str):
            raise TypeError("An inline field must render a string")
        if self.style is None and self.link is None:
            yield value
            return
        # Preserve separators verbatim until composition can see both
        # halves of a CRLF split across a field and its neighbor.
        style = self.style or SpanStyle()
        for i, part in enumerate(re.split(r"(\r\n?|\n)", value)):
            if part:
                yield part if i % 2 else TextSpan(part, style, link=self.link)


@dataclass(frozen=True)
class TextBoundary:
    """A named position in the source text, without visible content."""

    name: str

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name:
            raise ValueError("A text boundary must have a nonempty name")


@dataclass(frozen=True, init=False)
class TextLine:
    spans: tuple[TextSpan, ...]
    background_style: ColorStyle | None
    boundaries: tuple[tuple[str, int], ...]

    def __init__(
        self,
        *spans: TextSpan | TextBoundary | str,
        background_style: ColorStyle | None = None,
    ) -> None:
        normalized = []
        boundaries: list[tuple[str, int]] = []
        offset = 0
        for span in spans:
            if isinstance(span, TextBoundary):
                boundaries.append((span.name, offset))
            elif isinstance(span, TextSpan):
                normalized.append(span)
                offset += len(span.text)
            elif isinstance(span, str):
                normalized.append(TextSpan(span))
                offset += len(span)
            else:
                raise TypeError(
                    "TextLine values must be strings, TextSpan, or TextBoundary values"
                )
        object.__setattr__(
            self,
            "spans",
            tuple(normalized) or (TextSpan(""),),
        )
        object.__setattr__(self, "background_style", background_style)
        object.__setattr__(self, "boundaries", tuple(boundaries))


def _compose_lines(
    parts: tuple[str | TextSpan | TextBoundary, ...],
) -> tuple[TextLine, ...]:
    lines = []
    row: list[str | TextSpan | TextBoundary] = []
    # Finish the row on CR. A boundary or empty span then belongs to
    # the next row and must not turn a following LF into a second break.
    previous_cr = False
    for part in parts:
        if not isinstance(part, str):
            row.append(part)
            if isinstance(part, TextSpan) and part.text:
                previous_cr = False
            continue
        if not part:
            continue
        value = part.removeprefix("\n") if previous_cr else part
        previous_cr = part.endswith("\r")
        for index, chunk in enumerate(normalize_newlines(value).split("\n")):
            if index:
                lines.append(TextLine(*row))
                row.clear()
            if chunk:
                row.append(chunk)
    return *lines, TextLine(*row)


def _styled_lines(
    lines: tuple[TextLine, ...], styles: tuple[_RangeStyle, ...]
) -> tuple[TextLine, ...]:
    """Overlay ranges on resolved span styles without changing the authored lines."""
    if not styles:
        return lines
    # Sweep once in source order. Declaration order governs precedence
    # even when a later style starts earlier in the source.
    events = sorted(
        (point, i, enter)
        for i, item in enumerate(styles)
        for point, enter in ((item.selection.start, True), (item.selection.end, False))
    )
    cursor = 0
    active: set[int] = set()
    result = []
    offset = 0
    for line in lines:
        spans = []
        for span in line.spans:
            end = offset + len(span.text)
            if not span.text:
                spans.append(span)
            left = offset
            while left < end:
                while cursor < len(events) and events[cursor][0] <= left:
                    _, index, enter = events[cursor]
                    if enter:
                        active.add(index)
                    else:
                        active.remove(index)
                    cursor += 1
                right = min(end, events[cursor][0]) if cursor < len(events) else end
                combined = span.style
                for index in sorted(active):
                    combined = combined.overlay(styles[index].style)
                spans.append(
                    replace(
                        span,
                        text=span.text[left - offset : right - offset],
                        style=combined,
                        key=None,
                    )
                )
                left = right
            offset = end
        result.append(TextLine(*spans, background_style=line.background_style))
        offset += 1
    return tuple(result)


def _validate_paragraph(
    flow: TextFlow, fill: LinearGradient | None, text_role: str | None
) -> None:
    _validate_text_role(text_role)
    if flow not in ("wrapped", "verbatim"):
        raise ValueError("Text flow must be 'wrapped' or 'verbatim'")
    if fill is not None and not isinstance(fill, LinearGradient):
        raise TypeError("Text fill must be a LinearGradient")


@dataclass(frozen=True, init=False)
class Text(_TextRanges, _TextPrimitive):
    lines: tuple[TextLine, ...]
    flow: TextFlow = "wrapped"
    fill: LinearGradient | None = None
    text_role: str | None = None
    _preserve_rows: bool = False
    _indent_end: int = 0
    _breaks: Breaks = NO_BREAKS

    def __init__(
        self,
        content: str | TextLine,
        *lines: TextLine,
        flow: TextFlow = "wrapped",
        fill: LinearGradient | None = None,
        text_role: str | None = None,
    ) -> None:
        _validate_paragraph(flow, fill, text_role)
        object.__setattr__(self, "text_role", text_role)
        if isinstance(content, str):
            if lines:
                raise TypeError("Additional TextLine values require a TextLine first")
            structured = tuple(
                TextLine(line) for line in normalize_newlines(content).split("\n")
            )
        elif isinstance(content, TextLine):
            structured = (content, *lines)
        else:
            raise TypeError("Text content must be a string or TextLine")
        object.__setattr__(self, "lines", structured)
        object.__setattr__(self, "flow", flow)
        object.__setattr__(self, "fill", fill)
        if self.source.spans:
            anchors = tuple(
                (key, self.source.resolve(value)) for key, value in self.source.spans
            )
            object.__setattr__(self, "_range_anchors", anchors)

    @classmethod
    @overload
    def compose(
        cls,
        *parts: str | TextSpan | TextBoundary,
        flow: TextFlow = "wrapped",
        fill: LinearGradient | None = None,
        text_role: str | None = None,
    ) -> Self: ...

    @classmethod
    @overload
    def compose(
        cls,
        *parts: str | TextSpan | TextBoundary | InlineField | InlineContent,
        flow: TextFlow = "wrapped",
        fill: LinearGradient | None = None,
        text_role: str | None = None,
    ) -> SelectableText: ...

    @classmethod
    def compose(
        cls,
        *parts: str | TextSpan | TextBoundary | InlineField | InlineContent,
        flow: TextFlow = "wrapped",
        fill: LinearGradient | None = None,
        text_role: str | None = None,
    ) -> SelectableText:
        """Compose literals and fragments. Dynamic fields resolve at build time."""
        return _Paragraph.compose(parts).build(cls, flow, fill, text_role)

    @classmethod
    def _paragraph(
        cls,
        parts: tuple[str | TextSpan | TextBoundary | InlineField, ...],
        flow: TextFlow,
        fill: LinearGradient | None,
        text_role: str | None,
    ) -> Text | _DynamicParagraph:
        static = tuple(p for p in parts if not isinstance(p, InlineField))
        if len(static) == len(parts):
            return cls(
                *_compose_lines(static),
                flow=flow,
                fill=fill,
                text_role=text_role,
            )
        _validate_paragraph(flow, fill, text_role)
        return _DynamicParagraph(cls, parts, flow, fill, text_role)

    @property
    def text(self) -> str:
        return self.source.text

    def _presentation(self) -> View:
        return self._present(None) if self._decorations else self

    def type_in(self, typing: Typing = _DEFAULT_TYPING) -> View:
        """Type this text when it first becomes visible during a build."""
        if not isinstance(typing, Typing):
            raise TypeError("type_in requires a Typing value")
        return self._present(typing)

    def _present(self, typing: Typing | None) -> View:
        # Keep block decorations outside the single-text typing slot.
        content = self._copy()
        object.__setattr__(content, "_decorations", ())
        object.__setattr__(content, "_modifiers", ())
        primary: View = _TypedText(content, typing) if typing is not None else content
        if self._decorations:
            primary = DecoratedContent(primary, self._decorations)
        object.__setattr__(primary, "_modifiers", self._modifiers)
        return primary

    @cached_property
    def source(self) -> SourceIndex:
        # Keep the original offsets even if later range styling splits a
        # fragment into several spans, lines or font runs.
        boundaries: dict[str, int] = {}
        spans: dict[str, TextRange] = {}
        links = []
        parts = []
        offset = 0
        for i, line in enumerate(self.lines):
            if i:
                parts.append("\n")
                offset += 1
            for name, pos in line.boundaries:
                if name in boundaries:
                    raise ValueError("Text boundary names must be unique")
                boundaries[name] = offset + pos
            for span in line.spans:
                end = offset + len(span.text)
                if span.key is not None:
                    if span.key in spans:
                        raise ValueError(f"Duplicate text anchor {span.key!r}")
                    spans[span.key] = TextRange(offset, end)
                if (
                    span.link is not None or isinstance(span, _ObjectSpan)
                ) and span.key is None:
                    if offset == end:
                        raise ValueError("A linked span requires nonempty text")
                    links.append(TextRange(offset, end))
                parts.append(span.text)
                offset = end
        source = SourceIndex(
            "".join(parts), tuple(boundaries.items()), spans=tuple(spans.items())
        )
        for link in links:
            source.resolve(link)
        return source

    def _row_slice(
        self,
        row: int,
        start: int,
        indent_end: int,
        anchors: tuple[tuple[str, ResolvedSelection], ...],
    ) -> Self:
        result = self._copy()
        object.__setattr__(result, "_indent_end", indent_end)
        object.__setattr__(
            result,
            "_range_anchors",
            tuple(
                (f"range:{name}", local)
                for name, selection in anchors
                if (local := selection.project(row, start, len(self.text))) is not None
            ),
        )
        return result

    def _with_breaks(self, breaks: Breaks) -> Self:
        if not breaks:
            return self
        result = self.preserve_row_positions()
        object.__setattr__(result, "_breaks", breaks)
        return result

    def preserve_row_positions(self) -> Self:
        """Keep the measured positions of individual text rows during export."""
        result = self._copy()
        object.__setattr__(result, "_preserve_rows", True)
        return result

    def _roles(self, lines: tuple[TextLine, ...]) -> tuple[str | None, ...]:
        """Source roles follow grapheme ownership, independently of shaping."""
        if self.text_role is None and not any(
            s.style.text_role for line in lines for s in line.spans
        ):
            return ()
        roles: list[str | None] = []
        for i, line in enumerate(lines):
            if i:
                roles.append(None)
            ranges = span_ranges(
                "".join(s.text for s in line.spans), (len(s.text) for s in line.spans)
            )
            for span, (start, end) in zip(line.spans, ranges):
                roles.extend(
                    [
                        None
                        if isinstance(span, _ObjectSpan)
                        else span.style.text_role or self.text_role
                    ]
                    * (end - start)
                )
        return tuple(roles)

    def _resolved_lines(
        self, context: Context, lines: tuple[TextLine, ...]
    ) -> tuple[StyledTextLine, ...]:
        environment = context.environment

        def color(style: ColorStyle) -> str:
            return (style if isinstance(style, Color) else environment[style]).hex

        base_typography = environment[TextStyle]
        base_foreground = environment[ForegroundColor]
        result = []
        for line in lines:
            spans = []
            for span in line.spans:
                typography = span.style.typography(base_typography, environment)
                foreground = span.style.foreground or base_foreground
                spans.append(
                    StyledTextSpan(
                        span.text,
                        typography.font,
                        typography.size,
                        typography.line_spacing,
                        color(foreground),
                        color(span.style.background)
                        if span.style.background is not None
                        else None,
                        line_height=None
                        if isinstance(span, _ObjectSpan)
                        else typography.line_height,
                        inline_index=span.index
                        if isinstance(span, _ObjectSpan)
                        else None,
                        link=span.link,
                        baseline_shift=0.0
                        if isinstance(span, _ObjectSpan)
                        else span.style.baseline_shift or 0.0,
                        fallback_fonts=typography.fallback_fonts,
                        underline=(
                            color(span.style.underline.color),
                            span.style.underline.width,
                        )
                        if span.style.underline
                        else None,
                        strikethrough=(
                            color(span.style.strikethrough.color),
                            span.style.strikethrough.width,
                        )
                        if span.style.strikethrough
                        else None,
                    )
                )
            result.append(
                StyledTextLine(
                    tuple(spans),
                    color(line.background_style)
                    if line.background_style is not None
                    else None,
                )
            )
        return tuple(result)

    def expand(self, context: Context, metadata: ExpandedMetadata) -> ExpandedText:
        lines = _styled_lines(self.lines, self._range_styles)
        resolved_lines = self._resolved_lines(context, lines)
        return ExpandedText(
            metadata,
            TextLayout(
                resolved_lines,
                self.flow,
                base_size=context.environment[TextStyle].size,
                range_anchors=self._range_anchors,
                breaks=self._breaks,
            ),
            self.source,
            self.flow,
            resolved_lines,
            self.fill.resolve(context.environment) if self.fill is not None else None,
            preserve_rows=self._preserve_rows or bool(self._range_anchors),
            indent_end=self._indent_end,
            text_roles=self._roles(lines),
        )


@dataclass(frozen=True)
class _Paragraph:
    """Normalized source in reading order, before introducing shaper markers."""

    fragments: tuple[str | TextSpan | TextBoundary | InlineField | Inline, ...]

    @classmethod
    def compose(
        cls,
        parts: tuple[str | TextSpan | TextBoundary | InlineField | InlineContent, ...],
    ) -> _Paragraph:
        fragments: list[str | TextSpan | TextBoundary | InlineField | Inline] = []
        for part in parts:
            if isinstance(part, (str, TextSpan, TextBoundary, InlineField)):
                fragments.append(part)
            elif isinstance(part, InlineContent):
                item = part.as_inline()
                if not isinstance(item, Inline):
                    raise TypeError("as_inline() must return Inline")
                fragments.append(item)
            else:
                raise TypeError(
                    "Use strings, TextSpan, TextBoundary, InlineField or Inline(view) in Text.compose, or build separate TextLine values"
                )
        return cls(tuple(fragments))

    def build(
        self,
        owner: type[Text],
        flow: TextFlow,
        fill: LinearGradient | None,
        text_role: str | None,
    ) -> SelectableText:
        runs: list[str | TextSpan | TextBoundary | InlineField] = []
        objects: list[Inline] = []
        pending: list[Occurrence[Any]] = []
        for part in self.fragments:
            if isinstance(part, Inline):
                # Register preceding fields before the object's own occurrences.
                child = part.view
                for occurrence in reversed(pending):
                    child = child._with(
                        ("variable_occurrence", occurrence), prepend=True
                    )
                pending.clear()
                runs.append(_ObjectSpan("\ufffc", key=part.key, index=len(objects)))
                objects.append(Inline(child, key=part.key))
            else:
                runs.append(part)
                if isinstance(part, InlineField) and part.occurrence is not None:
                    pending.append(part.occurrence)
        paragraph = owner._paragraph(tuple(runs), flow, fill, text_role)
        body: SelectableText = _ParagraphBody(paragraph) if objects else paragraph
        for occurrence in pending:
            body = occurrence.anchor(body)
        return _InlineParagraph(owner, body, tuple(objects)) if objects else body


@dataclass(frozen=True)
class _ParagraphBody(SelectableText, _TextPrimitive):
    """Shape the runs without creating a second authored Text occurrence."""

    content: Text | _DynamicParagraph

    def _edit(self, edit: _RangeEdit) -> Self:
        result = self._copy()
        object.__setattr__(result, "content", self.content._edit(edit))
        return result

    def expand(
        self, context: Context, metadata: ExpandedMetadata
    ) -> ExpandedText | ExpandedDeferred:
        return self.content.expand(context, metadata)


@dataclass(frozen=True)
class _DynamicParagraph(SelectableText, _TextPrimitive):
    paragraph_type: type[Text]
    parts: tuple[str | TextSpan | TextBoundary | InlineField, ...]
    flow: TextFlow
    fill: LinearGradient | None
    text_role: str | None
    edits: tuple[_RangeEdit, ...] = ()

    @property
    def _identity_type(self) -> type[Text]:
        return self.paragraph_type

    def _edit(self, edit: _RangeEdit) -> Self:
        result = self._copy()
        object.__setattr__(result, "edits", (*self.edits, edit))
        return result

    def expand(self, context: Context, metadata: ExpandedMetadata) -> ExpandedDeferred:
        def resolve(build: Context) -> ExpandedText:
            fragments: list[str | TextSpan | TextBoundary] = []
            for part in self.parts:
                if isinstance(part, InlineField):
                    fragments.extend(part.fragments(build))
                else:
                    fragments.append(part)
            text = self.paragraph_type.compose(
                *fragments, flow=self.flow, fill=self.fill, text_role=self.text_role
            )
            for edit in self.edits:
                text = text._edit(edit)
            return text.expand(build, metadata)

        return ExpandedDeferred(metadata, PassthroughLayout(), resolve, context)


@dataclass(frozen=True)
class _TypedText(CompositeView, BuildAnimatedView[bool]):
    content: Text
    typing: Typing

    def body(self, context: Context) -> View:
        return BuildSlot("text", self.content)

    def build_state(self, context: Context) -> bool:
        return True

    def animate_build(
        self, change: BuildChange[bool], context: Context
    ) -> LocalAnimation | None:
        if not change.after or change.before:
            return None
        return LocalAnimation((LocalStep((TypeSlot("text", self.typing),)),))
