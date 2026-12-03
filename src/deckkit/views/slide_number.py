from dataclasses import dataclass, replace

from ..context import Context
from ..expanded_views import ExpandedMetadata, ExpandedText
from ..layouts.primitives import TextLayout
from .primitive_view import PrimitiveView
from .text import Text


@dataclass(frozen=True)
class SlideNumber(PrimitiveView):
    """Display the current slide number as a live field in PowerPoint."""

    def expand(self, context: Context, metadata: ExpandedMetadata) -> ExpandedText:
        text = Text(str(context.slide_number), flow="verbatim").expand(
            context, metadata
        )
        return replace(
            text,
            layout=TextLayout(text.styled_lines, text.flow, font_sample="0123456789"),
            is_slide_number=True,
        )
