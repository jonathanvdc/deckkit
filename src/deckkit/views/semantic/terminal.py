"""A themed terminal transcript for a presentation."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from copy import copy
from dataclasses import dataclass, field
from math import isfinite
from typing import Literal

from typing_extensions import Self

from ...animation import (
    _DEFAULT_TYPING,
    AfterPrevious,
    BuildChange,
    Endpoint,
    LocalAnimation,
    LocalStep,
    SetSlot,
    Typing,
)
from ...canvas import Stroke
from ...context import Context
from ...geometry import RelativePoint
from ...identity import ViewIdentity
from ...layout import (
    Layout,
    LayoutChild,
    LayoutContext,
    LayoutPlan,
    Placement,
    ProposedSize,
)
from ...theme import CodeTextStyle, Color, ColorStyle, SpacingUnit, Typography
from ...tokens import DesignToken, TokenResolver
from ...units import Length, pt, require_length
from .._typing import typing_steps
from ..build_animation import BuildAnimatedView, BuildSlot
from ..code import Code, CodeMarkRegion, CodeMarkRegionStyle
from ..ellipse import Ellipse
from ..hstack import HStack
from ..layout_view import LayoutView
from ..modifier_views import EdgeInsets, FrameMaximum, unbounded
from ..rectangle import Rectangle
from ..text import Text, TextLine, TextSpan
from ..view import View
from .semantic_view import StyledSemanticView

TerminalRole = Literal["output", "muted", "warning", "error", "success"]
TerminalChrome = Literal["dots", "title", "none"]


def _lines(value: str) -> list[str]:
    return value.replace("\r\n", "\n").replace("\r", "\n").split("\n")


@dataclass(frozen=True)
class TerminalCommand:
    """A command with an optional prompt override and build identity."""

    text: str
    prompt: str | None = None
    key: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.text, str):
            raise TypeError("Terminal command text must be a string")
        if self.prompt is not None:
            _validate_prompt(self.prompt)


def _validate_prompt(prompt: str) -> None:
    if not isinstance(prompt, str):
        raise TypeError("Terminal prompt must be a string")
    if len(_lines(prompt)) != 1:
        raise ValueError("Terminal prompt must be a single line")


@dataclass(frozen=True, init=False)
class TerminalOutput:
    """Verbatim output with an optional role and one-based line highlights."""

    lines: tuple[TextLine, ...]
    role: TerminalRole
    highlight_lines: frozenset[int]
    key: str | None

    def __init__(
        self,
        content: str | TextLine,
        *lines: TextLine,
        role: TerminalRole = "output",
        highlight_lines: tuple[int, ...] = (),
        key: str | None = None,
    ) -> None:
        if isinstance(content, str) and not lines:
            structured = tuple(TextLine(line) for line in _lines(content))
        elif isinstance(content, TextLine) and all(
            isinstance(line, TextLine) for line in lines
        ):
            structured = (content, *lines)
        else:
            raise TypeError("TerminalOutput requires a string or TextLine values")
        if role not in ("output", "muted", "warning", "error", "success"):
            raise ValueError(f"Unknown terminal output role: {role!r}")
        highlights = frozenset(highlight_lines)
        for line in highlight_lines:
            if type(line) is not int or not 1 <= line <= len(structured):
                raise ValueError(
                    "Terminal highlight lines must be one-based output line indices"
                )
        object.__setattr__(self, "lines", structured)
        object.__setattr__(self, "role", role)
        object.__setattr__(self, "highlight_lines", highlights)
        object.__setattr__(self, "key", key)


@dataclass(frozen=True, init=False)
class Terminal(StyledSemanticView["Terminal.Style"], BuildAnimatedView[frozenset[str]]):
    """Display a plain or structured transcript on a themed terminal surface."""

    @dataclass(frozen=True)
    class Style:
        typography: Typography
        background: ColorStyle = field(default_factory=lambda: Color("#141922"))
        foreground: ColorStyle = field(default_factory=lambda: Color("#E6EDF6"))
        prompt_color: ColorStyle = field(default_factory=lambda: Color("#91A4BF"))
        command_color: ColorStyle = field(default_factory=lambda: Color("#F5F8FC"))
        muted_color: ColorStyle = field(default_factory=lambda: Color("#A7B4C8"))
        warning_color: ColorStyle = field(default_factory=lambda: Color("#F4CC80"))
        error_color: ColorStyle = field(default_factory=lambda: Color("#FF9D96"))
        success_color: ColorStyle = field(default_factory=lambda: Color("#8DDCB0"))
        highlight: ColorStyle = field(default_factory=lambda: Color("#4C3C2D"))
        chrome: TerminalChrome = "dots"
        title_color: ColorStyle = field(default_factory=lambda: Color("#A7B4C8"))
        dots: tuple[ColorStyle, ...] = (
            Color("#FF6259"),
            Color("#FFBE49"),
            Color("#35CA80"),
        )
        padding: Length = pt(16)
        entry_spacing: Length = pt(5)
        header_spacing: Length = pt(10)
        dot_size: Length = pt(9)
        dot_spacing: Length = pt(5)
        corner_radius: Length = pt(9)
        stroke: Stroke | None = None
        header_top_padding: Length = pt(10)
        title_spacing: Length = pt(9)

        def __post_init__(self) -> None:
            if self.chrome not in ("dots", "title", "none"):
                raise ValueError("Terminal chrome must be 'dots', 'title', or 'none'")
            for value in (
                self.padding,
                self.entry_spacing,
                self.header_spacing,
                self.header_top_padding,
                self.dot_size,
                self.dot_spacing,
                self.title_spacing,
                self.corner_radius,
            ):
                require_length(value)
                if value < pt(0):
                    raise ValueError("Terminal style lengths must be nonnegative")

    @staticmethod
    def _default_style(values: TokenResolver) -> Style:
        spacing = values[SpacingUnit]
        return Terminal.Style(
            values[CodeTextStyle],
            padding=spacing * 4,
            entry_spacing=spacing,
            header_spacing=spacing * 2.5,
            header_top_padding=spacing * 2.5,
        )

    style_token = DesignToken[Style](
        "component.terminal",
        lambda values: Terminal._default_style(values),
        value_type=Style,
    )

    entries: tuple[TerminalCommand | TerminalOutput | Code, ...]
    title: str | None
    prompt: str
    width: FrameMaximum | None
    height: FrameMaximum | None
    visible_entries: int
    _typing: Typing | None
    _output_delay: float

    def __init__(
        self,
        *entries: str | TerminalCommand | TerminalOutput | Code,
        title: str | None = None,
        prompt: str = "$ ",
        width: FrameMaximum | None = None,
        height: FrameMaximum | None = None,
        visible_entries: int | None = None,
    ) -> None:
        _validate_prompt(prompt)
        if title is not None and (
            not isinstance(title, str) or len(_lines(title)) != 1
        ):
            raise ValueError("Terminal title must be a single line")
        for name, dimension in (("width", width), ("height", height)):
            if dimension is None or dimension is unbounded:
                continue
            if not isinstance(dimension, Length):
                raise TypeError(f"Terminal {name} must be a Length or unbounded")
            if dimension <= pt(0):
                raise ValueError(f"Terminal {name} must be positive")
        normalized = tuple(
            TerminalOutput(entry) if isinstance(entry, str) else entry
            for entry in entries
        )
        if not all(
            isinstance(entry, (TerminalCommand, TerminalOutput, Code))
            for entry in normalized
        ):
            raise TypeError(
                "Terminal entries must be strings, TerminalCommand, TerminalOutput, or Code"
            )
        object.__setattr__(self, "entries", normalized)
        object.__setattr__(self, "title", title)
        object.__setattr__(self, "prompt", prompt)
        object.__setattr__(self, "width", width)
        object.__setattr__(self, "height", height)
        if visible_entries is None:
            visible_entries = len(normalized)
        if type(visible_entries) is not int or not 0 <= visible_entries <= len(
            normalized
        ):
            raise ValueError(
                "Terminal visible_entries must count entries in the transcript"
            )
        object.__setattr__(self, "visible_entries", visible_entries)
        object.__setattr__(self, "_typing", None)
        object.__setattr__(self, "_output_delay", 0.2)

    def replay(
        self, *, typing: Typing = _DEFAULT_TYPING, output_delay: float = 0.2
    ) -> Self:
        """Type newly visible commands and pause before showing their output."""
        if not isinstance(typing, Typing):
            raise TypeError("replay requires a Typing value")
        if not isfinite(output_delay) or output_delay < 0:
            raise ValueError("Terminal output_delay must be finite and nonnegative")
        result = copy(self)
        object.__setattr__(result, "_typing", typing)
        object.__setattr__(result, "_output_delay", output_delay)
        return result

    def _slot_name(self, index: int) -> str:
        entry = self.entries[index]
        key = (
            dict(entry._modifiers).get("key") if isinstance(entry, Code) else entry.key
        )
        return f"entry:{key}" if key is not None else f"index:{index}"

    def build_state(self, context: Context) -> frozenset[str]:
        return frozenset(
            self._slot_name(index) for index in range(self.visible_entries)
        )

    def animate_build(
        self, change: BuildChange[frozenset[str]], context: Context
    ) -> LocalAnimation | None:
        typing = self._typing
        if typing is None or not change.after:
            return None
        revealed = change.after - (change.before or frozenset())
        steps: list[LocalStep] = []
        commands = [
            index
            for index, entry in enumerate(self.entries[: self.visible_entries])
            if isinstance(entry, TerminalCommand)
        ]
        for index, end in zip(commands, (*commands[1:], self.visible_entries)):
            slot = self._slot_name(index)
            if slot not in revealed:
                continue
            entry = self.entries[index]
            assert isinstance(entry, TerminalCommand)
            prompt = self.prompt if entry.prompt is None else entry.prompt
            steps.extend(
                typing_steps(
                    slot,
                    "\n".join(_lines(entry.text)),
                    typing,
                    flow="verbatim",
                    leading=prompt,
                )
            )
            output = tuple(
                SetSlot(name, Endpoint.AFTER, _play_descendants=True)
                for i in range(index + 1, end)
                if (name := self._slot_name(i)) in revealed
            )
            if output:
                steps.append(LocalStep(output, AfterPrevious(self._output_delay)))
        return LocalAnimation(tuple(steps)) if steps else None

    def _command_view(self, entry: TerminalCommand, style: Style) -> View:
        prompt = self.prompt if entry.prompt is None else entry.prompt
        first, *rest = _lines(entry.text)
        return Text(
            TextLine(TextSpan(prompt, foreground_style=style.prompt_color), first),
            *(TextLine(line) for line in rest),
            flow="verbatim",
        ).foreground_style(style.command_color)

    def _entry_view(
        self, entry: TerminalCommand | TerminalOutput | Code, style: Style
    ) -> View:
        if isinstance(entry, Code):
            return entry
        if isinstance(entry, TerminalCommand):
            view = self._command_view(entry, style)
        else:
            lines = tuple(
                TextLine(*line.spans, background_style=style.highlight)
                if index in entry.highlight_lines and line.background_style is None
                else line
                for index, line in enumerate(entry.lines, start=1)
            )
            foreground = {
                "output": style.foreground,
                "muted": style.muted_color,
                "warning": style.warning_color,
                "error": style.error_color,
                "success": style.success_color,
            }[entry.role]
            view = Text(lines[0], *lines[1:], flow="verbatim").foreground_style(
                foreground
            )
        return view.key(entry.key) if entry.key is not None else view

    def body(self, context: Context) -> View:
        style = context.environment[self.style_token]
        header_items: list[View] = []
        if style.chrome == "dots" and style.dots:
            dots = (
                Ellipse(fill=color).frame(width=style.dot_size, height=style.dot_size)
                for color in style.dots
            )
            header_items.append(HStack(*dots, spacing=style.dot_spacing))
        if style.chrome != "none" and self.title:
            header_items.append(
                Text(self.title, flow="verbatim").foreground_style(style.title_color)
            )
        header = (
            HStack(*header_items, spacing=style.title_spacing, alignment="center")
            if header_items
            else None
        )
        layout = _TerminalContentLayout(
            has_header=header is not None,
            header_spacing=style.header_spacing,
            entry_spacing=style.entry_spacing,
            fills_width=self.width is not None,
            code_entries=tuple(isinstance(entry, Code) for entry in self.entries),
        )
        entries = []
        for index, entry in enumerate(self.entries):
            view = self._entry_view(entry, style)
            if self._typing is not None:
                view = BuildSlot(self._slot_name(index), view)
            entries.append(view.hidden(when=index >= self.visible_entries))
        panel: View = (
            _TerminalContent(layout, header, *entries)
            .font(style.typography)
            .foreground_style(style.foreground)
            .with_tokens(
                {
                    CodeTextStyle: CodeTextStyle.set(style.typography),
                    CodeMarkRegionStyle: CodeMarkRegionStyle.set(
                        CodeMarkRegion(style.padding, style.padding, fill_width=True)
                    ),
                }
            )
        )
        panel = panel.padding(
            EdgeInsets(
                top=style.header_top_padding if header is not None else style.padding,
                leading=style.padding,
                bottom=style.padding,
                trailing=style.padding,
            )
        )
        if self.width is not None or self.height is not None:
            panel = panel.frame(
                width=self.width if isinstance(self.width, Length) else None,
                height=self.height if isinstance(self.height, Length) else None,
                max_width=unbounded if self.width is unbounded else None,
                max_height=unbounded if self.height is unbounded else None,
                alignment=RelativePoint.top_left,
            )
        return panel.background(
            Rectangle(
                fill=style.background,
                stroke=style.stroke,
                corner_radius=style.corner_radius,
            )
        )


class _TerminalContent(LayoutView):
    def __init__(self, layout: _TerminalContentLayout, *children: View | None) -> None:
        super().__init__(*children)
        object.__setattr__(self, "_layout", layout)

    _layout: _TerminalContentLayout

    def resolve_layout(self, lookup: Callable[[str], ViewIdentity]) -> Layout:
        return self._layout


@dataclass(frozen=True)
class _TerminalContentLayout:
    has_header: bool
    header_spacing: Length
    entry_spacing: Length
    fills_width: bool
    code_entries: tuple[bool, ...]

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        is_code = (False, *self.code_entries) if self.has_header else self.code_entries
        offered = ProposedSize(proposal.width, stack_axis="vertical")
        intrinsic = ProposedSize(stack_axis="vertical")
        plans = [
            child.measure(intrinsic if code and not self.fills_width else offered)
            for child, code in zip(children, is_code)
        ]
        width = (
            proposal.width
            if self.fills_width and proposal.width is not None
            else max((plan.width for plan in plans), default=pt(0))
        )
        # The header and all entries contribute to an intrinsic panel's width.
        # Give code that resolved width so its marks can reach both edges.
        resolved = ProposedSize(width, stack_axis="vertical")
        placements = []
        y = pt(0)
        for index, (child, plan, code) in enumerate(zip(children, plans, is_code)):
            if code:
                plan = child.measure(resolved)
            placements.append(Placement(child, plan, y=y))
            y += plan.height
            if index == 0 and self.has_header:
                y += self.header_spacing
            elif index + 1 < len(children):
                y += self.entry_spacing
        return LayoutPlan(width, y, tuple(placements))
