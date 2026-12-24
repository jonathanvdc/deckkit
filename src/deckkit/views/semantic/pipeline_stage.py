"""A semantic view representing one stage in a pipeline."""

from __future__ import annotations

from dataclasses import dataclass

from ...canvas import Stroke
from ...context import Context
from ...theme import Color, PrimaryColor, SpacingUnit, SurfaceColor
from ...tokens import DesignToken, TokenResolver
from ...units import Length
from ..rectangle import Rectangle
from ..view import View, _as_view
from ..zstack import ZStack
from .semantic_view import StyledSemanticView


@dataclass(frozen=True, init=False)
class PipelineStage(StyledSemanticView["PipelineStage.Style"]):
    """Display a labeled stage suitable for use in a :class:`Pipeline`.

    Args:
        label: String or view shown inside the stage.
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

    def __init__(self, label: str | View) -> None:
        object.__setattr__(self, "label", _as_view(label, "PipelineStage.label"))

    def body(self, context: Context) -> View:
        """Place the padded label over a themed surface rectangle."""
        style = context.environment[self.style_token]
        return ZStack(
            Rectangle(fill=style.background, stroke=style.stroke),
            self.label.defaults(foreground=style.foreground).padding(style.padding),
        )
