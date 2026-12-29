"""Shared typography, layouts and editable diagram primitives."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Generic, TypeVar

from deckkit.animation import SlideTimeline, StepEnum
from deckkit.canvas import Stroke
from deckkit.fonts import Font
from deckkit.geometry import RelativePoint
from deckkit.structure import CurrentSlide
from deckkit.themes import (
    ChartAxisTitleTextStyle,
    ChartDataLabelTextStyle,
    ChartLegendTextStyle,
    ChartTickTextStyle,
    ClarityTheme,
    CodeFont,
    Color,
    MutedColor,
    PrimaryColor,
    SpanStyle,
    Typography,
)
from deckkit.units import pt
from deckkit.views import (
    Code,
    CodeDocument,
    CodeFormat,
    CodeLine,
    ColumnWidth,
    Grid,
    GridCell,
    GridRow,
    HStack,
    Inline,
    InlineField,
    Rectangle,
    SelectableText,
    Slide,
    SlideNumber,
    Text,
    TextSpan,
    View,
    VStack,
    ZStack,
)

RED = Color("#CF1036")
INK = Color("#102039")
GRAY = Color("#465972")
TEAL = Color("#006F61")
BLUE = Color("#2254AB")
PAPER = Color("#FFFFFF")
MIST = Color("#E6EFFB")
ROSE = Color("#FFE1E5")
MINT = Color("#C9F1E6")
SANS = Font("Source Sans 3")
MONO = Font("Source Code Pro")

THEME = ClarityTheme(
    {
        PrimaryColor: INK,
        MutedColor: GRAY,
        ChartLegendTextStyle: Typography(Font(SANS.family, 700), pt(18)),
        ChartTickTextStyle: Typography(SANS, pt(16)),
        ChartDataLabelTextStyle: Typography(Font(SANS.family, 700), pt(17)),
        ChartAxisTitleTextStyle: Typography(SANS, pt(17)),
    },
    font=SANS,
    code_font=MONO,
    accent=RED,
)


def text(
    s: str | SelectableText, size: float = 21, color: Color = INK, bold: bool = False
) -> SelectableText:
    return (
        (Text(s) if isinstance(s, str) else s)
        .font(
            size=pt(size),
            weight="bold" if bold else "regular",
            line_height=pt(size * 1.22),
        )
        .foreground_style(color)
    )


def symbol(
    s: str | SelectableText, size: float = 18, color: Color = INK, bold: bool = True
) -> SelectableText:
    content = Text(s, text_role="code") if isinstance(s, str) else s
    return text(content.font(face=CodeFont), size, color, bold)


def emphasis(ink: Color, fill: Color | None = None) -> SpanStyle:
    """Keep the cue visible when a projector washes out the tint."""
    return SpanStyle(foreground=ink, background=fill, weight="bold")


def inline_link(
    title: TextSpan | InlineField, target: str, *, tooltip: str | None = None
) -> Inline:
    # Link a baseline-aligned text box so PowerPoint keeps the surrounding
    # type and color instead of applying its default hyperlink treatment.
    return Inline(Text.compose(title).link_to(target, optional=True, tooltip=tooltip))


def identifier(name: str) -> TextSpan:
    """Use the bold code face for identifiers in headings and callouts."""
    return TextSpan.code(name, SpanStyle(weight="bold"))


def code(
    s: str | Code | CodeLine | CodeDocument | CodeFormat,
    size: float = 18,
    color: Color = INK,
    *,
    leading: float = 1.35,
) -> Code:
    return (
        (s if isinstance(s, Code) else Code(s))
        .font(size=pt(size), line_height=pt(size * leading))
        .foreground_style(color)
    )


def row(*views, gap=16, align="center"):
    return HStack(*views, spacing=pt(gap), alignment=align)


def column(*views, gap=12, align="leading"):
    return VStack(*views, spacing=pt(gap), alignment=align)


def box(w, h, fill):
    return Rectangle(fill=fill).frame(width=pt(w), height=pt(h))


def label(s, color=RED):
    return text(s.upper(), 15, color, True)


def ink_on(fill: Color) -> Color:
    return INK if fill in (MIST, ROSE, MINT, PAPER) else PAPER


def node_frame(content: View, w, h, fill, *, outlined=False):
    """Reserve rounded, outlined nodes for the members of e-classes."""
    background = (
        Rectangle(fill=fill, corner_radius=pt(5), stroke=Stroke(INK, pt(1)))
        if outlined
        else Rectangle(fill=fill)
    )
    return content.frame(width=pt(w), height=pt(h)).background(background)


def block(s, w, h=54, fill=INK, size=19, *, literal=False):
    title = (symbol if literal else text)(s, size, ink_on(fill), True)
    return node_frame(title, w, h, fill)


def panel(heading, body, width, color=RED):
    return column(label(heading, color), box(width, 2, color), body, gap=14).frame(
        width=pt(width), alignment=RelativePoint.left
    )


def comparison_rows(*items: tuple[str, View, Color]) -> tuple[GridRow, ...]:
    """Keep headings intact and make the rules follow the width of the code."""
    return (
        GridRow(
            *(
                GridCell(label(name, color), keep_together=True)
                for name, _, color in items
            )
        ),
        GridRow(
            *(
                GridCell(
                    Rectangle(fill=color).frame(height=pt(2)), contributes_width=False
                )
                for _, _, color in items
            )
        ),
        GridRow(*(body.key(name) for name, body, _ in items)),
    )


def comparison(*items: tuple[str, View, Color], gap: float = 27) -> Grid:
    return Grid(
        *comparison_rows(*items),
        columns=(ColumnWidth(weight=1),) * len(items),
        horizontal_spacing=pt(gap),
        vertical_spacing=pt(14),
        reflow=True,
    ).key("comparison-columns")


def reveal(view, visible):
    return view.hidden(when=not visible)


def at(view, x, y, anchor=RelativePoint.center):
    return view.position(x=pt(x), y=pt(y), anchor=anchor)


def stage(*views, w=860, h=350):
    return ZStack(*views, alignment=RelativePoint.top_left).frame(
        width=pt(w), height=pt(h)
    )


T = TypeVar("T", bound=StepEnum)


@dataclass(frozen=True)
class Page(Slide, Generic[T]):
    """Keep the frame fixed while the contents advance on each click."""

    title: str | SelectableText
    draw: View | Callable[[T], View]
    steps: type[T] | None = None
    caption: str | SelectableText | Callable[[T], SelectableText] = ""
    emblem: View | Callable[[T], View] | None = None

    @property
    def clicks(self):
        return self.timeline().advance_count

    def timeline(self) -> SlideTimeline:
        return (
            self.steps.timeline() if self.steps is not None else SlideTimeline.static()
        )

    def body(self, context):
        def resolve(content):
            if not callable(content):
                return content
            if self.steps is None:
                raise ValueError("A drawing function needs steps")
            return content(self.steps.current(context.state))

        view = resolve(self.draw)
        if not self.title:  # Full-bleed cover and chapter openers
            return view
        here = context.environment[CurrentSlide]
        section = here.section
        section_name = section.title if section else ""
        header = text(section_name, 15, GRAY, True).named("Section navigation")
        if section:
            target = {
                "background": "equality",
                "figures": "foresight",
                "additional": "liar" if here.key == "ingredients" else "skeleshare",
            }.get(section.key, "agenda")
            header = header.link_to(
                target,
                optional=True,
                tooltip="Return to the talk"
                if target != "agenda"
                else "Return to the title slide",
            )
        return stage(
            at(box(8, 34, RED), 0, 52, RelativePoint.left),
            at(
                text(self.title, 35, INK, True).named("Slide title"),
                49,
                52,
                RelativePoint.left,
            ),
            at(resolve(self.emblem), 908, 51, RelativePoint.right)
            if self.emblem is not None
            else None,
            at(view.frame(width=pt(860), height=pt(400)), 480, 293),
            at(
                text(resolve(self.caption), 16, GRAY).named("Figure note"),
                50,
                514,
                RelativePoint.left,
            )
            if self.caption
            else None,
            at(header, 860, 514, RelativePoint.right),
            at(
                SlideNumber().font(size=pt(16), weight="bold").foreground_style(RED),
                910,
                514,
                RelativePoint.right,
            ),
            w=960,
            h=540,
        )
