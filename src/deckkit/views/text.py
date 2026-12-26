from __future__ import annotations

from copy import copy
from dataclasses import dataclass

from typing_extensions import Self

from ..animation import (
    _DEFAULT_TYPING,
    BuildChange,
    LocalAnimation,
    LocalStep,
    TypeSlot,
    Typing,
)
from ..context import Context
from ..expanded_views import ExpandedMetadata, ExpandedText
from ..layouts import TextLayout
from ..measurement import StyledTextLine, StyledTextSpan, TextFlow
from ..paint import LinearGradient
from ..theme import Color, ColorStyle, ForegroundColor, TextStyle, Typography
from ..tokens import DesignToken
from ._ranges import _RangeStyle, _TextRanges
from .build_animation import BuildAnimatedView, BuildSlot
from .composite_view import CompositeView
from .primitive_view import PrimitiveView
from .view import View


@dataclass(frozen=True)
class TextSpan:
    text: str
    font_style: Typography | DesignToken[Typography] | None = None
    foreground_style: ColorStyle | None = None
    background_style: ColorStyle | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.text, str):
            raise TypeError("TextSpan.text must be a string")
        if "\n" in self.text:
            raise ValueError(
                "TextSpan cannot contain newlines; use separate TextLine values"
            )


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


def _styled_lines(
    lines: tuple[TextLine, ...], styles: tuple[_RangeStyle, ...]
) -> tuple[TextLine, ...]:
    """Overlay ranges on resolved span styles without changing the authored lines."""
    if not styles:
        return lines
    result = []
    offset = 0
    for line in lines:
        spans = []
        for span in line.spans:
            end = offset + len(span.text)
            overlaps = [
                style
                for style in styles
                if style.selection.start < end and style.selection.end > offset
            ]
            if not overlaps or not span.text:
                spans.append(span)
            else:
                cuts = {offset, end}
                for style in overlaps:
                    cuts.add(max(offset, style.selection.start))
                    cuts.add(min(end, style.selection.end))
                left = offset
                for right in sorted(cuts)[1:]:
                    font, fg, bg = (
                        span.font_style,
                        span.foreground_style,
                        span.background_style,
                    )
                    for style in overlaps:
                        if style.selection.start <= left < style.selection.end:
                            font = style.font or font
                            fg = style.foreground or fg
                            bg = style.background or bg
                    spans.append(
                        TextSpan(
                            span.text[left - offset : right - offset], font, fg, bg
                        )
                    )
                    left = right
            offset = end
        result.append(TextLine(*spans, background_style=line.background_style))
        offset += 1
    return tuple(result)


@dataclass(frozen=True, init=False)
class Text(_TextRanges, PrimitiveView):
    lines: tuple[TextLine, ...]
    flow: TextFlow = "wrapped"
    fill: LinearGradient | None = None
    _line_anchors: tuple[tuple[str, int, int], ...] = ()
    _preserve_rows: bool = False

    def __init__(
        self,
        content: str | TextLine,
        *lines: TextLine,
        flow: TextFlow = "wrapped",
        fill: LinearGradient | None = None,
    ) -> None:
        if flow not in ("wrapped", "verbatim"):
            raise ValueError("Text flow must be 'wrapped' or 'verbatim'")
        if isinstance(content, str):
            if lines:
                raise TypeError("Additional TextLine values require a TextLine first")
            structured = tuple(TextLine(line) for line in content.split("\n"))
        elif isinstance(content, TextLine):
            structured = (content, *lines)
        else:
            raise TypeError("Text content must be a string or TextLine")
        object.__setattr__(self, "lines", structured)
        object.__setattr__(self, "flow", flow)
        if fill is not None and not isinstance(fill, LinearGradient):
            raise TypeError("Text fill must be a LinearGradient")
        object.__setattr__(self, "fill", fill)
        names = [name for line in structured for name, _ in line.boundaries]
        if len(names) != len(set(names)):
            raise ValueError("Text boundary names must be unique")

    @property
    def text(self) -> str:
        return "\n".join(
            "".join(span.text for span in line.spans) for line in self.lines
        )

    def type_in(self, typing: Typing = _DEFAULT_TYPING) -> View:
        """Type this text when it first becomes visible during a build."""
        if not isinstance(typing, Typing):
            raise TypeError("type_in requires a Typing value")
        content = copy(self)
        object.__setattr__(content, "_modifiers", ())
        animated = _TypedText(content, typing)
        object.__setattr__(animated, "_modifiers", self._modifiers)
        return animated

    def _anchor_names(self) -> set[str]:
        return super()._anchor_names() | {name for name, _, _ in self._line_anchors}

    def line_anchor(self, name: str, *, first_line: int, line_count: int = 1) -> Self:
        """Export bounds for a range of one-based authored lines, including wraps."""
        if not isinstance(name, str) or not name:
            raise ValueError("A line anchor must have a nonempty name")
        if name in self._anchor_names():
            raise ValueError(f"Duplicate text line anchor {name!r}")
        if (
            type(first_line) is not int
            or type(line_count) is not int
            or first_line < 1
            or line_count < 1
            or first_line + line_count - 1 > len(self.lines)
        ):
            raise ValueError("Text line anchor range must be within the authored lines")
        result = copy(self)
        object.__setattr__(
            result,
            "_line_anchors",
            (*self._line_anchors, (name, first_line, line_count)),
        )
        return result

    def preserve_row_positions(self) -> Self:
        """Keep the measured positions of individual text rows during export."""
        result = copy(self)
        object.__setattr__(result, "_preserve_rows", True)
        return result

    def _resolved_lines(self, context: Context) -> tuple[StyledTextLine, ...]:
        environment = context.environment

        def color(style: ColorStyle) -> str:
            return (style if isinstance(style, Color) else environment[style]).hex

        base_typography = environment[TextStyle]
        base_foreground = environment[ForegroundColor]
        result = []
        for line in _styled_lines(self.lines, self._range_styles):
            spans = []
            for span in line.spans:
                font = span.font_style
                typography = (
                    environment[font]
                    if isinstance(font, DesignToken)
                    else (font or base_typography)
                )
                foreground = span.foreground_style or base_foreground
                spans.append(
                    StyledTextSpan(
                        span.text,
                        typography.font,
                        typography.size,
                        typography.line_spacing,
                        color(foreground),
                        color(span.background_style)
                        if span.background_style is not None
                        else None,
                        line_height=typography.line_height,
                        fallback_fonts=typography.fallback_fonts,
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
        resolved_lines = self._resolved_lines(context)
        boundaries: list[tuple[str, int]] = []
        offset = 0
        for line in self.lines:
            boundaries.extend(
                (name, offset + position) for name, position in line.boundaries
            )
            offset += sum(len(span.text) for span in line.spans) + 1
        return ExpandedText(
            metadata,
            TextLayout(
                resolved_lines,
                self.flow,
                line_anchors=self._line_anchors,
                range_anchors=tuple(
                    (name, r.start, r.end) for name, r in self._range_anchors
                ),
            ),
            self.flow,
            resolved_lines,
            self.fill.resolve(context.environment) if self.fill is not None else None,
            boundaries=tuple(boundaries),
            preserve_rows=self._preserve_rows
            or bool(self._line_anchors or self._range_anchors),
        )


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
