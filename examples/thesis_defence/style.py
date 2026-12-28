"""Shared typography, layouts and editable diagram primitives."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Generic, TypeVar

from deckkit.animation import SlideTimeline, StepEnum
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

RED = Color("#D9163B")
INK = Color("#102039")
GRAY = Color("#465972")
TEAL = Color("#007969")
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
        ChartLegendTextStyle: Typography(Font(SANS.family, 700), pt(16)),
        ChartTickTextStyle: Typography(SANS, pt(14)),
        ChartDataLabelTextStyle: Typography(Font(SANS.family, 700), pt(15)),
        ChartAxisTitleTextStyle: Typography(SANS, pt(15)),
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


def block(s, w, h=54, fill=INK, size=19, *, literal=False):
    color = INK if fill in (MIST, ROSE, MINT, PAPER) else PAPER
    return (
        (symbol if literal else text)(s, size, color, True)
        .frame(width=pt(w), height=pt(h))
        .background(Rectangle(fill=fill))
    )


def panel(heading, body, width, color=RED):
    return column(label(heading, color), box(width, 2, color), body, gap=14).frame(
        width=pt(width), alignment=RelativePoint.left
    )


def comparison(*items: tuple[str, View, Color], gap: float = 27) -> Grid:
    """Keep headings intact while listings and prose share the available width."""
    return Grid(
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
    caption: str | SelectableText = ""

    @property
    def clicks(self):
        return self.timeline().advance_count

    def timeline(self) -> SlideTimeline:
        return (
            self.steps.timeline() if self.steps is not None else SlideTimeline.static()
        )

    def body(self, context):
        if callable(self.draw):
            if self.steps is None:
                raise ValueError("A drawing function needs steps")
            view = self.draw(self.steps.current(context.state))
        else:
            view = self.draw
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
            at(box(8, 39, RED), 0, 54, RelativePoint.left),
            at(
                text(self.title, 38, INK, True).named("Slide title"),
                49,
                52,
                RelativePoint.left,
            ),
            at(view.frame(width=pt(860), height=pt(400)), 480, 293),
            at(
                text(self.caption, 16, GRAY).named("Figure note"),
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
