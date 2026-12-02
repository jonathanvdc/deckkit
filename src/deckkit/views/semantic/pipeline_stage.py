"""A semantic view representing one stage in a pipeline."""

from __future__ import annotations

from dataclasses import dataclass

from ...canvas import Stroke
from ...context import Context
from ...theme import Color, PrimaryColor, SpacingUnit, SurfaceColor
from ...tokens import DesignToken, TokenResolver
from ...units import Length
from ..rectangle import Rectangle
from ..view import View
from ..zstack import ZStack
from .semantic_view import StyledSemanticView


@dataclass(frozen=True)
class PipelineStage(StyledSemanticView["PipelineStage.Style"]):
    """Display a labeled stage suitable for use in a :class:`Pipeline`.

    Args:
        label: Arbitrary view content shown inside the stage.
    """

    @dataclass(frozen=True)
    class Style:
        background: Color
        foreground: Color
        padding: Length
        stroke: Stroke | None = None

    @staticmethod
    def _default_style(values: TokenResolver) -> Style:
        return PipelineStage.Style(
            values[SurfaceColor], values[PrimaryColor], values[SpacingUnit] * 5
        )

    style_token = DesignToken[Style](
        "component.pipeline-stage",
        lambda values: PipelineStage._default_style(values),
        value_type=Style,
    )

    label: View

    def __post_init__(self) -> None:
        if not isinstance(self.label, View):
            raise TypeError(
                "PipelineStage.label must be a View; wrap text in Text(...)"
            )

    def body(self, context: Context) -> View:
        """Place the padded label over a themed surface rectangle."""
        style = context.environment[self.style_token]
        return ZStack(
            Rectangle(fill=style.background, stroke=style.stroke),
            self.label.foreground_style(style.foreground).padding(style.padding),
        )
