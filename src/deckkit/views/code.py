"""Syntax-aware, whitespace-preserving code text."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from copy import copy
from dataclasses import dataclass, replace
from functools import cached_property
from hashlib import blake2b
from itertools import groupby
from typing import Protocol

from typing_extensions import Self

from ..animation import (
    _DEFAULT_TYPING,
    AfterPrevious,
    BuildChange,
    LocalAnimation,
    LocalStep,
    TypeSlot,
    Typing,
)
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
    LayoutPlan,
    Placement,
    ProposedSize,
)
from ..selection import ResolvedSelection, SourceIndex, TextRange
from ..theme import AccentColor, CodeTextStyle, Color, ColorStyle, Typography
from ..tokens import DesignToken
from ..units import Length, pt, require_length
from ._ranges import _TextRanges
from .build_animation import BuildAnimatedView, BuildSlot
from .composite_view import CompositeView
from .layout_view import LayoutView
from .rectangle import Rectangle
from .text import Text, TextLine, TextSpan, _styled_lines
from .view import View


def _scope(value: str | None, name: str) -> None:
    if value is not None and (
        not value
        or value != value.strip()
        or any(not part for part in value.split("."))
    ):
        raise ValueError(f"{name} must be a dot-separated scope")


@dataclass(frozen=True)
class CodeSpan:
    """A source fragment classified by a language-defined token scope."""

    text: str
    token: str | None = None
    foreground_style: ColorStyle | None = None
    background_style: ColorStyle | None = None
    font_style: DesignToken[Typography] | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.text, str):
            raise TypeError("CodeSpan.text must be a string")
        if "\n" in self.text:
            raise ValueError(
                "CodeSpan cannot contain newlines; use separate CodeLine values"
            )
        _scope(self.token, "CodeSpan.token")


@dataclass(frozen=True, init=False)
class CodeMark:
    """A named band that retains its identity as it moves between code lines."""

    role: str
    key: str

    def __init__(self, role: str, key: str | int) -> None:
        if not isinstance(role, str) or not role.strip():
            raise ValueError("CodeMark.role must name a mark role")
        if not isinstance(key, (str, int)) or not str(key):
            raise ValueError("CodeMark.key must name a mark")
        object.__setattr__(self, "role", role)
        object.__setattr__(self, "key", str(key))


@dataclass(frozen=True, init=False)
class CodeLine:
    """One logical source line with optional styling and build identity."""

    spans: tuple[CodeSpan, ...]
    background_style: ColorStyle | None
    mark: str | None
    key: str | None
    mark_key: str | None
    marks: tuple[CodeMark, ...]

    def __init__(
        self,
        *spans: CodeSpan | str,
        background_style: ColorStyle | None = None,
        mark: str | None = None,
        key: str | int | None = None,
        mark_key: str | int | None = None,
        marks: Sequence[CodeMark] = (),
    ) -> None:
        if mark is not None and (not isinstance(mark, str) or not mark.strip()):
            raise ValueError("CodeLine.mark must name a mark role")
        if mark_key is not None and mark is None:
            raise ValueError("CodeLine.mark_key requires a mark role")
        bands = tuple(marks)
        if not all(isinstance(band, CodeMark) for band in bands):
            raise TypeError("CodeLine.marks must contain CodeMark values")
        normalized = []
        for span in spans:
            if isinstance(span, CodeSpan):
                normalized.append(span)
            elif isinstance(span, str):
                normalized.append(CodeSpan(span))
            else:
                raise TypeError("CodeLine values must be strings or CodeSpan values")
        object.__setattr__(self, "spans", tuple(normalized) or (CodeSpan(""),))
        object.__setattr__(self, "background_style", background_style)
        object.__setattr__(self, "mark", mark)
        object.__setattr__(self, "key", None if key is None else str(key))
        object.__setattr__(
            self, "mark_key", None if mark_key is None else str(mark_key)
        )
        object.__setattr__(self, "marks", bands)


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


class CodeHighlighter(Protocol):
    """Convert source text into Deckkit's code representation."""

    def highlight(self, source: str, language: str) -> tuple[CodeLine, ...]: ...


def _resolve_code_line(
    line: CodeLine, language: str | None, context: Context
) -> TextLine:
    theme = context.environment.theme
    spans = []
    for span in line.spans:
        style = theme.code_style(language, span.token)
        spans.append(
            TextSpan(
                span.text,
                span.font_style or style.font_style,
                span.foreground_style or style.foreground_style,
                span.background_style or style.background_style,
            )
        )
    return TextLine(*spans, background_style=line.background_style)


@dataclass(frozen=True, init=False)
class Code(_TextRanges, CompositeView, BuildAnimatedView[tuple[str, ...]]):
    """Syntax-aware code text without block-level decoration."""

    lines: tuple[CodeLine, ...]
    language: str | None
    animate_lines: bool
    _typing: Typing | None

    def __init__(
        self,
        content: str | CodeLine,
        *lines: CodeLine,
        language: str | None = None,
        animate_lines: bool = False,
    ) -> None:
        _scope(language, "Code.language")
        if isinstance(content, str):
            if lines:
                raise TypeError("Additional CodeLine values require a CodeLine first")
            structured = tuple(CodeLine(line) for line in content.split("\n"))
        elif isinstance(content, CodeLine) and all(
            isinstance(line, CodeLine) for line in lines
        ):
            structured = (content, *lines)
        else:
            raise TypeError("Code content must be a string or CodeLine")
        object.__setattr__(self, "lines", structured)
        object.__setattr__(self, "language", language)
        object.__setattr__(self, "animate_lines", animate_lines)
        object.__setattr__(self, "_typing", None)
        keys = [line.key for line in structured if line.key is not None]
        if animate_lines and len(keys) != len(set(keys)):
            raise ValueError(
                "CodeLine.key values must be unique in an animated listing"
            )

    @property
    def text(self) -> str:
        return "\n".join(
            "".join(span.text for span in line.spans) for line in self.lines
        )

    @cached_property
    def source(self) -> SourceIndex:
        tokens = []
        offset = 0
        for line in self.lines:
            for span in line.spans:
                end = offset + len(span.text)
                if span.token and end > offset:
                    tokens.append((span.token, TextRange(offset, end)))
                offset = end
            offset += 1
        return SourceIndex(
            self.text, keys=tuple(line.key for line in self.lines), tokens=tuple(tokens)
        )

    @classmethod
    def highlight(
        cls,
        source: str,
        *,
        language: str,
        highlighter: CodeHighlighter | None = None,
        animate_lines: bool = False,
    ) -> Code:
        """Tokenize source into semantic spans using a pluggable highlighter."""
        if not isinstance(source, str):
            raise TypeError("Code source must be a string")
        _scope(language, "Code.language")
        if highlighter is None:
            from .pygments_highlighter import PygmentsHighlighter

            highlighter = PygmentsHighlighter()
        lines = highlighter.highlight(source, language)
        if (
            not isinstance(lines, tuple)
            or not lines
            or not all(isinstance(line, CodeLine) for line in lines)
        ):
            raise TypeError(
                "Code highlighters must return a nonempty tuple of CodeLine"
            )
        return cls(lines[0], *lines[1:], language=language, animate_lines=animate_lines)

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
                source = "".join(span.text for span in line.spans).lstrip(" \t")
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
        lines = tuple(
            _resolve_code_line(line, self.language, context) for line in self.lines
        )
        lines = _styled_lines(lines, self._range_styles)
        runs, marks = self._marks(context)
        names = self._text_names()
        if self.animate_lines:
            texts, indents = self._animated_text(lines, names)
        else:
            text = Text(lines[0], *lines[1:], flow="verbatim").font(CodeTextStyle)
            for name, selected in self._range_anchors:
                text = text._with_anchor(f"range:{name}", selected)
            for index, run in enumerate(runs):
                text = text.line_anchor(
                    f"mark:{index}",
                    first_line=run.first_line + 1,
                    line_count=run.line_count,
                )
            texts, indents = [text], {}
        content: Sequence[View] = (
            [BuildSlot(name, text) for name, text in zip(names, texts)]
            if self._typing is not None
            else texts
        )
        layout = _CodeLayout(
            self.animate_lines,
            tuple(indents),
            runs,
            context.environment[CodeMarkRegionStyle],
        )
        # Keep text at the same child slots when the number of marks changes.
        return _CodeListing(layout, *content, *indents.values(), *marks)

    def _animated_text(
        self, lines: Sequence[TextLine], names: Sequence[str]
    ) -> tuple[list[Text], dict[int, View]]:
        texts: list[Text] = []
        indents: dict[int, View] = {}
        offset = 0
        for index, (line, name) in enumerate(zip(lines, names)):
            prefix, main = _split_indent(line)
            indent = (
                Text(TextLine(*prefix), flow="verbatim").font(CodeTextStyle)
                if prefix
                else None
            )
            text = (
                Text(main, flow="verbatim")
                .font(CodeTextStyle)
                .preserve_row_positions()
                .key(name)
            )
            if self._range_anchors:
                source = "".join(span.text for span in line.spans)
                split = len(indent.text) if indent is not None else 0
                for key, selected in self._range_anchors:
                    if selected.lines:
                        if selected.lines[0] <= index + 1 <= selected.lines[1]:
                            text = text.line_anchor(f"range:{key}", first_line=1)
                            if indent is not None:
                                indent = indent.line_anchor(
                                    f"range:{key}", first_line=1
                                )
                        continue
                    leading = []
                    body = []
                    for r in selected.ranges:
                        start = max(0, r.start - offset)
                        end = min(len(source), r.end - offset)
                        if start >= end:
                            continue
                        if start < split:
                            leading.append(TextRange(start, min(end, split)))
                        if end > split:
                            start = max(start, split)
                            if prefix:
                                column = len(source[:split].expandtabs(4))
                                start = len(source[:start].expandtabs(4)) - column
                                end = len(source[:end].expandtabs(4)) - column
                            body.append(TextRange(start, end))
                    if leading and indent is not None:
                        indent = indent._with_anchor(
                            f"range:{key}", ResolvedSelection(tuple(leading))
                        )
                    if body:
                        text = text._with_anchor(
                            f"range:{key}", ResolvedSelection(tuple(body))
                        )
                offset += len(source) + 1
            if indent is not None:
                indents[index] = indent
            texts.append(text)
        return texts, indents

    def _marks(self, context: Context) -> tuple[tuple[CodeMarkRun, ...], list[View]]:
        runs: list[CodeMarkRun] = []
        marks: list[View] = []
        ordinals: dict[str, int] = {}
        implicit_ordinals: dict[str, int] = {}
        keys: set[str] = set()

        def add(role: str, explicit: str | None, first: int, count: int) -> None:
            ordinal = ordinals.get(role, 0)
            ordinals[role] = ordinal + 1
            run = CodeMarkRun(role, ordinal, first, count)
            factory = context.environment[CodeMarks].get(role)
            if factory is None:
                raise ValueError(f"CodeMarks has no view for role {role!r}")
            identity: str | int
            if explicit is None:
                identity = implicit_ordinals.get(role, 0)
                implicit_ordinals[role] = identity + 1
            else:
                identity = explicit
            key = repr(("mark", role, identity))
            if key in keys:
                raise ValueError(
                    f"Code mark key {explicit!r} is repeated for role {role!r}"
                )
            keys.add(key)
            runs.append(run)
            marks.append(_CodeMark(factory(run)).key(key))

        for (role, explicit), group in groupby(
            enumerate(self.lines), key=lambda item: (item[1].mark, item[1].mark_key)
        ):
            if role is not None:
                members = tuple(group)
                add(role, explicit, members[0][0], len(members))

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
            add(mark.role, mark.key, first, len(indices))
        return tuple(runs), marks


def _split_indent(line: TextLine) -> tuple[tuple[TextSpan, ...], TextLine]:
    # Keep legacy backgrounds attached to their original text geometry.
    if line.background_style is not None:
        return (), line
    prefix = []
    for index, span in enumerate(line.spans):
        text = span.text.lstrip(" \t")
        if text != span.text:
            if span.background_style is not None:
                return (), line
            prefix.append(replace(span, text=span.text[: len(span.text) - len(text)]))
        if text:
            if not prefix:
                return (), line
            remaining = (replace(span, text=text), *line.spans[index + 1 :])
            # Expand tabs at their original columns, including tabs inside the line.
            column = len("".join(part.text for part in prefix).expandtabs(4))
            expanded = []
            for part in remaining:
                value = (" " * (column % 4) + part.text).expandtabs(4)[column % 4 :]
                column += len(value)
                expanded.append(replace(part, text=value))
            return tuple(prefix), TextLine(*expanded)
    return (), line


@dataclass(frozen=True)
class _CodeMark(CompositeView):
    view: View

    def body(self, context: Context) -> View:
        return self.view


class _CodeListing(LayoutView):
    def __init__(self, layout: _CodeLayout, *children: View) -> None:
        super().__init__(*children)
        object.__setattr__(self, "_layout", layout)

    _layout: _CodeLayout

    def resolve_layout(self, lookup: Callable[[str], ViewIdentity]) -> Layout:
        return self._layout


@dataclass(frozen=True)
class _CodeLayout:
    animated: bool
    indented_lines: tuple[int, ...]
    runs: tuple[CodeMarkRun, ...]
    region: CodeMarkRegion

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        text_count = len(children) - len(self.indented_lines) - len(self.runs)
        texts = children[:text_count]
        indent_children = children[text_count : text_count + len(self.indented_lines)]
        mark_children = children[text_count + len(self.indented_lines) :]
        plans = [text.measure(proposal) for text in texts]
        if self.animated:
            indents = {
                index: child.measure(proposal)
                for index, child in zip(self.indented_lines, indent_children)
            }
            width = max(
                (plan.width + indents[index].width if index in indents else plan.width)
                for index, plan in enumerate(plans)
            )
            text_placements = []
            edges = [pt(0)]
            for index, (child, plan) in enumerate(zip(texts, plans)):
                indent = indents.get(index)
                baseline = plan.vertical_guide(FIRST_BASELINE)
                offset = (
                    max(pt(0), indent.vertical_guide(FIRST_BASELINE) - baseline)
                    if indent is not None
                    else pt(0)
                )
                text_placements.append(
                    Placement(
                        child,
                        plan,
                        indent.width if indent is not None else pt(0),
                        edges[-1] + offset,
                    )
                )
                height = max(
                    plan.height + offset, indent.height if indent is not None else pt(0)
                )
                edges.append(edges[-1] + height)
        else:
            plan = plans[0]
            width = plan.width
            text_placements = [Placement(texts[0], plan)]
        # Indentation reserves space but is not painted. Include its geometry
        # when a selection starts in the leading whitespace of an animated row.
        corners: dict[str, list[Point]] = {}

        def add_ranges(row: LayoutPlan, x: Length, y: Length) -> None:
            for name, box in row.anchors.items():
                if name.startswith("range:") and isinstance(box, Bounds):
                    points = corners.setdefault(name.removeprefix("range:"), [])
                    points.extend(
                        (
                            Point(x + box.x, y + box.y),
                            Point(x + box.x + box.width, y + box.y + box.height),
                        )
                    )

        for index, placed in enumerate(text_placements):
            add_ranges(placed.plan, placed.x, placed.y)
            if self.animated and index in indents:
                add_ranges(indents[index], pt(0), edges[index])

        region_width = (
            (
                proposal.width
                if self.region.fill_width and proposal.width is not None
                else width
            )
            + self.region.leading
            + self.region.trailing
        )
        mark_placements = []
        for index, (child, run) in enumerate(zip(mark_children, self.runs)):
            if self.animated:
                top, bottom = (
                    edges[run.first_line],
                    edges[run.first_line + run.line_count],
                )
                height = bottom - top
            else:
                anchor = plans[0].anchors[f"mark:{index}"]
                assert isinstance(anchor, Bounds)
                top, height = anchor.y, anchor.height
            plan = child.measure(ProposedSize(region_width, height))
            mark_placements.append(
                Placement(
                    child, plan, -self.region.leading, top, propagates_guides=False
                )
            )
        return LayoutPlan(
            width,
            edges[-1] if self.animated else plans[0].height,
            (*mark_placements, *text_placements),
            anchors={
                k: Bounds.enclosing(tuple(points)) for k, points in corners.items()
            },
        )
