from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from types import MappingProxyType
from typing import Any, ClassVar

from .._bundled_fonts import SOURCE_CODE, SOURCE_SANS
from ..fonts import Font
from ..theme import (
    AccentColor,
    BaseFont,
    BaseFontSize,
    BodyTextStyle,
    CaptionTextStyle,
    ChartDataLabelTextStyle,
    ChartGridColor,
    ChartTickTextStyle,
    CodeFont,
    CodeTokenStyle,
    Color,
    LineSpacing,
    MutedColor,
    OnAccentColor,
    PrimaryColor,
    RadiusScale,
    SpacingUnit,
    SurfaceColor,
    Theme,
    TypeScale,
)
from ..tokens import DesignToken, TokenAssignment
from ..units import pt
from ..views.semantic import BeforeAfter, Pipeline
from ..views.slides.slide_margins import SlideMargin


class ClarityTheme(Theme):
    """An editorial theme with quiet surfaces, dark ink and a teal accent."""

    code_styles: ClassVar[Mapping[str, CodeTokenStyle]] = MappingProxyType(
        {
            "comment": CodeTokenStyle(foreground_style=MutedColor),
            "keyword": CodeTokenStyle(foreground_style=AccentColor),
            "literal.string": CodeTokenStyle(foreground_style=Color("#745137")),
            "literal.number": CodeTokenStyle(foreground_style=Color("#745137")),
        }
    )

    def __init__(
        self,
        overrides: Mapping[DesignToken[Any], TokenAssignment[Any]] | None = None,
        *,
        font: Font | None = None,
        code_font: Font | None = None,
        accent: Color | str | None = None,
    ) -> None:
        values: dict[DesignToken[Any], TokenAssignment[Any]] = {
            BaseFont: BaseFont.set(SOURCE_SANS),
            CodeFont: CodeFont.set(SOURCE_CODE),
            BaseFontSize: BaseFontSize.set(pt(22)),
            TypeScale: TypeScale.set(1.1),
            LineSpacing: LineSpacing.set(1.1),
            SpacingUnit: SpacingUnit.set(pt(4)),
            RadiusScale: RadiusScale.set(0.55),
            SlideMargin: SlideMargin.transform(lambda tokens: tokens[SpacingUnit] * 12),
            PrimaryColor: PrimaryColor.set(Color("#132722")),
            MutedColor: MutedColor.set(Color("#4D6059")),
            SurfaceColor: SurfaceColor.set(Color("#E8EEEA")),
            AccentColor: AccentColor.set(Color("#00675B")),
            OnAccentColor: OnAccentColor.set(Color("#FFFFFF")),
            ChartTickTextStyle: ChartTickTextStyle.alias(CaptionTextStyle),
            ChartDataLabelTextStyle: ChartDataLabelTextStyle.alias(BodyTextStyle),
            ChartGridColor: ChartGridColor.transform(
                lambda tokens: tokens[MutedColor].mix(tokens[SurfaceColor], 0.82)
            ),
            BeforeAfter.style_token: BeforeAfter.style_token.transform(
                lambda tokens: replace(
                    tokens.inherited(BeforeAfter.style_token),
                    label_width=tokens[SpacingUnit] * 26,
                    label_height=tokens[SpacingUnit] * 10,
                    before_foreground=tokens[MutedColor],
                    after_background=tokens[SurfaceColor].mix(
                        tokens[AccentColor], 0.09
                    ),
                    after_foreground=tokens[PrimaryColor],
                )
            ),
            Pipeline.style_token: Pipeline.style_token.transform(
                lambda tokens: replace(
                    tokens.inherited(Pipeline.style_token),
                    connector=tokens[MutedColor],
                )
            ),
        }
        values.update(overrides or {})
        if font is not None:
            values[BaseFont] = BaseFont.set(font)
        if code_font is not None:
            values[CodeFont] = CodeFont.set(code_font)
        if accent is not None:
            color = accent if isinstance(accent, Color) else Color(accent)
            values[AccentColor] = AccentColor.set(color)
        super().__init__(values)
