"""An alternate theme for the same authored slide content."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from deckkit.canvas import Stroke
from deckkit.fonts import Font
from deckkit.geometry import RelativePoint
from deckkit.themes import (
    AccentColor,
    BaseFont,
    BaseFontSize,
    CaptionTextStyle,
    ChartAxisColor,
    ChartGridColor,
    ClarityTheme,
    Color,
    DesignToken,
    LineSpacing,
    MetricTextStyle,
    MutedColor,
    OnAccentColor,
    PrimaryColor,
    SurfaceColor,
    TitleTextStyle,
    TokenAssignment,
    TypeScale,
    Typography,
    semantic_renderer,
)
from deckkit.units import pt
from deckkit.views import (
    Context,
    Divider,
    HStack,
    Rectangle,
    Text,
    View,
    VStack,
    ZStack,
)
from deckkit.views.semantic import BeforeAfter, Card, Metric
from deckkit.views.slides import SlideMargins, TitleAndContent

EDITORIAL_PAPER = Color("#F8F0E4")


class EditorialTheme(ClarityTheme):
    """Warm paper, copper accents, and a ruled layout."""

    def __init__(
        self,
        overrides: Mapping[DesignToken[Any], TokenAssignment[Any]] | None = None,
        *,
        font: Font | None = None,
        code_font: Font | None = None,
        accent: Color | str | None = None,
    ) -> None:
        values: dict[DesignToken[Any], TokenAssignment[Any]] = {
            PrimaryColor: PrimaryColor.set(Color("#30231F")),
            MutedColor: MutedColor.set(Color("#655349")),
            AccentColor: AccentColor.set(Color("#974630")),
            OnAccentColor: OnAccentColor.set(EDITORIAL_PAPER),
            SurfaceColor: SurfaceColor.set(Color("#EFDFCA")),
            BaseFontSize: BaseFontSize.set(pt(20)),
            ChartAxisColor: ChartAxisColor.alias(MutedColor),
            ChartGridColor: ChartGridColor.set(Color("#DCCABA")),
            TitleTextStyle: TitleTextStyle.transform(
                lambda v: Typography(
                    v[BaseFont], v[BaseFontSize] * (2.2 * v[TypeScale]), v[LineSpacing]
                )
            ),
            MetricTextStyle: MetricTextStyle.transform(
                lambda v: Typography(
                    v[BaseFont], v[BaseFontSize] * (3.2 * v[TypeScale]), v[LineSpacing]
                )
            ),
            TitleAndContent.style_token: TitleAndContent.style_token.transform(
                lambda v: TitleAndContent.Style(v[TitleTextStyle], pt(24))
            ),
            Metric.style_token: Metric.style_token.transform(
                lambda v: Metric.Style(
                    v[MetricTextStyle], v[AccentColor], v[CaptionTextStyle], pt(4)
                )
            ),
            Card.style_token: Card.style_token.transform(
                lambda v: Card.Style(
                    v[SurfaceColor],
                    v[PrimaryColor],
                    pt(20),
                    pt(0),
                    stroke=Stroke(v[ChartGridColor], pt(1)),
                )
            ),
        }
        values.update(overrides or {})
        super().__init__(values, font=font, code_font=code_font, accent=accent)

    @semantic_renderer(SlideMargins)
    def render_slide_margins(self, component: SlideMargins, context: Context) -> View:
        return component.content.padding(pt(54))

    @semantic_renderer(TitleAndContent)
    def render_title_and_content(
        self, component: TitleAndContent, context: Context
    ) -> View:
        style = context.environment[TitleAndContent.style_token]
        heading = VStack(
            component.title.font(style.title_font),
            Divider(Stroke(AccentColor, pt(2))),
            spacing=pt(12),
        )
        return VStack(heading, component.content, spacing=style.spacing)

    @semantic_renderer(BeforeAfter)
    def render_before_after(self, component: BeforeAfter, context: Context) -> View:
        def row(label: str, content: View) -> View:
            return HStack(
                Text(label)
                .font(CaptionTextStyle)
                .foreground_style(MutedColor)
                .frame(width=pt(74), alignment=RelativePoint.left),
                content.flex(),
                alignment="center",
                spacing=pt(16),
            )

        return ZStack(
            Rectangle(fill=SurfaceColor),
            VStack(
                row("Before", component.before),
                Divider(Stroke(ChartGridColor, pt(1))),
                row("After", component.after.foreground_style(AccentColor)),
                spacing=pt(14),
            ).padding(pt(20)),
            alignment=RelativePoint.top_left,
        )
