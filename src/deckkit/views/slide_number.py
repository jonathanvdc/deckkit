from dataclasses import dataclass

from ..context import Context
from ..expanded_views import ExpandedMetadata, ExpandedPrimitive
from .primitive_view import _TextPrimitive


@dataclass(frozen=True)
class SlideNumber(_TextPrimitive):
    """Display the current slide number as a live field in PowerPoint."""

    def expand(self, context: Context, metadata: ExpandedMetadata) -> ExpandedPrimitive:
        from ..variables import _deferred_text, slide_count

        return _deferred_text(
            context,
            metadata,
            lambda values: str(values.value(slide_count)),
            live_slide_number=True,
        )
