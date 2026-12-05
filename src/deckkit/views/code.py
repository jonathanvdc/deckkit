"""Syntax-aware, whitespace-preserving code text."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from copy import copy
from dataclasses import dataclass, replace
from hashlib import blake2b
from itertools import groupby
from typing import Protocol

from typing_extensions import Self

from ..animation import _DEFAULT_TYPING, BuildChange, LocalAnimation, Typing
from ..canvas import Stroke
from ..context import Context
from ..identity import ViewIdentity
from ..layout import (
    Layout,
    LayoutChild,
    LayoutContext,
    LayoutPlan,
    Placement,
    ProposedSize,
)
from ..measurement import MeasuredRichText, MeasuredTextLine
from ..theme import AccentColor, CodeTextStyle, Color, ColorStyle, Typography
from ..tokens import DesignToken
from ..units import Length, pt, require_length
from ._typing import typing_steps
from .build_animation import BuildAnimatedView, BuildSlot
from .composite_view import CompositeView
from .layout_view import LayoutView
from .rectangle import Rectangle
from .text import Text, TextLine, TextSpan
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
class Code(CompositeView, BuildAnimatedView[tuple[tuple[str, str], ...]]):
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

    @staticmethod
    def _typing_slot(text: Text) -> str:
        return str(dict(text._modifiers).get("key", "listing"))

    def build_state(self, context: Context) -> tuple[tuple[str, str], ...]:
        if self._typing is None:
            return ()
        texts, _ = self._text_views(context)
        return tuple((self._typing_slot(text), text.text) for text in texts)

    def animate_build(
        self, change: BuildChange[tuple[tuple[str, str], ...]], context: Context
    ) -> LocalAnimation | None:
        if self._typing is None or not change.after or change.before is not None:
            return None
        steps = tuple(
            step
            for name, source in change.after
            for step in typing_steps(name, source, self._typing, flow="verbatim")
        )
        return LocalAnimation(steps) if steps else None

    def _text_views(self, context: Context) -> tuple[list[Text], dict[int, View]]:
        lines = [
            _resolve_code_line(line, self.language, context) for line in self.lines
        ]
        if self.animate_lines:
            return self._animated_text(lines)
        return [Text(lines[0], *lines[1:], flow="verbatim").font(CodeTextStyle)], {}

    def body(self, context: Context) -> View:
        texts, indents = self._text_views(context)
        content: Sequence[View] = (
            [BuildSlot(self._typing_slot(text), text) for text in texts]
            if self._typing is not None
            else texts
        )
        runs, marks = self._marks(context)
        layout = _CodeLayout(
            self.animate_lines,
            tuple(indents),
            runs,
            context.environment[CodeMarkRegionStyle],
        )
        # Keep text at the same child slots when the number of marks changes.
        return _CodeListing(layout, *content, *indents.values(), *marks)

    def _animated_text(
        self, lines: Sequence[TextLine]
    ) -> tuple[list[Text], dict[int, View]]:
        texts: list[Text] = []
        indents: dict[int, View] = {}
        counts: dict[str, int] = {}
        for index, (line, text) in enumerate(zip(self.lines, lines)):
            prefix, main = _split_indent(text)
            if prefix:
                indents[index] = Text(TextLine(*prefix), flow="verbatim").font(
                    CodeTextStyle
                )
            if line.key is None:
                source = "".join(span.text for span in line.spans).lstrip(" \t")
                digest = blake2b(source.encode("utf-8"), digest_size=16).hexdigest()
                ordinal = counts.get(digest, 0)
                counts[digest] = ordinal + 1
                key = f"line:auto:{digest}:{ordinal}"
            else:
                key = f"line:explicit:{line.key}"
            texts.append(Text(main, flow="verbatim").font(CodeTextStyle).key(key))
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


def _measured_lines(plan: LayoutPlan) -> tuple[MeasuredTextLine, ...]:
    if "measured_text" not in plan.properties:
        (placement,) = plan.placements
        return _measured_lines(placement.plan)
    text = plan.properties["measured_text"]
    assert isinstance(text, MeasuredRichText)
    return text.lines


def _place_text_rows(plan: LayoutPlan) -> LayoutPlan:
    if "measured_text" in plan.properties:
        return replace(plan, properties={**plan.properties, "place_text_rows": True})
    (placement,) = plan.placements
    return replace(
        plan, placements=(replace(placement, plan=_place_text_rows(placement.plan)),)
    )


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
        if self.animated or self.runs:
            plans = [_place_text_rows(plan) for plan in plans]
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
                baseline = _measured_lines(plan)[0].baseline
                offset = (
                    max(pt(0), _measured_lines(indent)[0].baseline - baseline)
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
            edges = [pt(0)]
            for line in _measured_lines(plan):
                edges.append(edges[-1] + line.height)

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
        for child, run in zip(mark_children, self.runs):
            top, bottom = edges[run.first_line], edges[run.first_line + run.line_count]
            plan = child.measure(ProposedSize(region_width, bottom - top))
            mark_placements.append(
                Placement(
                    child, plan, -self.region.leading, top, propagates_guides=False
                )
            )
        return LayoutPlan(width, edges[-1], (*mark_placements, *text_placements))
