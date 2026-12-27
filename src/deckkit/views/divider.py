from __future__ import annotations

from dataclasses import dataclass, field

from ..canvas import Stroke
from ..context import Context
from ..expanded_views import ExpandedDivider, ExpandedMetadata
from ..layout import StackAxis
from ..layout.policies.primitives import DividerLayout
from ._drawing import resolve_stroke
from .primitive_view import PrimitiveView


@dataclass(frozen=True)
class Divider(PrimitiveView):
    """A rule that spans the cross axis of a stack by default."""

    stroke: Stroke = field(default_factory=Stroke)
    orientation: StackAxis | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.stroke, Stroke):
            raise TypeError("Divider stroke must be a Stroke")
        if self.orientation not in (None, "horizontal", "vertical"):
            raise ValueError("Divider orientation must be horizontal or vertical")

    @property
    def _layout_stretches_cross_axis(self) -> bool:
        return True

    def expand(self, context: Context, metadata: ExpandedMetadata) -> ExpandedDivider:
        stroke = resolve_stroke(self.stroke, context.environment)
        return ExpandedDivider(
            metadata,
            DividerLayout(context.environment, stroke.width, self.orientation),
            stroke,
            self.orientation,
        )
