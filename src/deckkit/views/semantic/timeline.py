"""A vertical timeline for ordered milestones."""

from __future__ import annotations

from dataclasses import dataclass

from ...context import Context
from ...geometry import RelativePoint
from ...selection import normalize_newlines
from ...theme import (
    AccentColor,
    ColorStyle,
    MutedColor,
    SpacingUnit,
    SpanStyle,
    SurfaceColor,
    Typography,
)
from ...tokens import DesignToken, TokenResolver
from ...units import Length, pt, require_length
from ..ellipse import Ellipse
from ..hstack import HStack
from ..rectangle import Rectangle
from ..spacer import Spacer
from ..text import Text, TextLine, TextSpan
from ..view import View
from ..vstack import VStack
from .semantic_view import SemanticView, StyledSemanticView


@dataclass(frozen=True, init=False)
class Timeline(StyledSemanticView["Timeline.Style"]):
    """Display timeline events in the supplied order.

    With ``fill_height=True``, spare height is shared among the event gaps.
    A single event stays at the top. Event content and minimum gaps keep their
    natural heights when the proposed height is smaller.
    """

    @dataclass(frozen=True)
    class Style:
        spacing: Length
        marker_size: Length
        marker_gap: Length
        rail_width: Length
        rail_color: ColorStyle
        marker_color: ColorStyle = AccentColor
        label_color: ColorStyle = AccentColor
        label_font: DesignToken[Typography] | None = None

        def __post_init__(self) -> None:
            for length in (
                self.spacing,
                self.marker_size,
                self.marker_gap,
                self.rail_width,
            ):
                require_length(length)
                if length < pt(0):
                    raise ValueError("Timeline style lengths must be nonnegative")
            if self.marker_size == pt(0):
                raise ValueError("Timeline marker_size must be positive")

        @property
        def _gutter_width(self) -> Length:
            return max(self.marker_size, self.rail_width)

    @staticmethod
    def _default_style(values: TokenResolver) -> Style:
        unit = values[SpacingUnit]
        return Timeline.Style(
            spacing=unit * 4,
            marker_size=unit * 2,
            marker_gap=unit * 3,
            rail_width=unit / 2,
            rail_color=values[MutedColor].mix(values[SurfaceColor], 0.6),
        )

    style_token = DesignToken[Style](
        "component.timeline",
        lambda values: Timeline._default_style(values),
        value_type=Style,
    )

    events: tuple[TimelineEvent, ...]
    fill_height: bool

    def __init__(self, *events: TimelineEvent, fill_height: bool = False) -> None:
        if not all(isinstance(event, TimelineEvent) for event in events):
            raise TypeError("Timeline children must be TimelineEvent instances")
        if not isinstance(fill_height, bool):
            raise TypeError("Timeline fill_height must be a bool")
        object.__setattr__(self, "events", events)
        object.__setattr__(self, "fill_height", fill_height)

    def body(self, context: Context) -> View:
        style = context.environment[self.style_token]
        rows: list[View] = []
        for index, event in enumerate(self.events):
            if index:
                rows.append(
                    Spacer(min_length=style.spacing)
                    if self.fill_height
                    else Spacer(style.spacing)
                )
            rows.append(event)
        if self.fill_height and len(self.events) == 1:
            rows.append(Spacer())

        content = VStack(*rows, spacing=pt(0))
        if len(self.events) < 2 or style.rail_width == pt(0):
            return content
        rail = (
            Rectangle(fill=style.rail_color)
            .frame(width=style.rail_width)
            .frame(width=style._gutter_width)
        )
        return content.background(rail, alignment=RelativePoint.left)


@dataclass(frozen=True)
class TimelineEvent(SemanticView):
    """A labeled milestone, with inline text or a view below the label."""

    label: str
    content: str | View = ""

    def __post_init__(self) -> None:
        if not isinstance(self.label, str):
            raise TypeError("TimelineEvent.label must be a string")
        if not self.label.strip() or "\n" in self.label or "\r" in self.label:
            raise ValueError("TimelineEvent.label must be a nonempty single line")
        if not isinstance(self.content, (str, View)):
            raise TypeError("TimelineEvent.content must be a string or a View")

    def body(self, context: Context) -> View:
        style = context.environment[Timeline.style_token]
        label = TextSpan(
            self.label,
            style=SpanStyle(font=style.label_font, foreground=style.label_color),
        )
        copy: View
        if isinstance(self.content, str):
            first, *rest = normalize_newlines(self.content).split("\n")
            line = TextLine(label, f" {first}") if first else TextLine(label)
            copy = Text(line, *(TextLine(text) for text in rest))
        else:
            copy = VStack(
                Text(TextLine(label)), self.content, spacing=style.marker_gap / 2
            )

        marker = (
            Ellipse(fill=style.marker_color)
            .frame(width=style.marker_size, height=style.marker_size)
            .frame(width=style._gutter_width)
        )
        return HStack(
            marker, copy.flex(), alignment="cap_center", spacing=style.marker_gap
        )
