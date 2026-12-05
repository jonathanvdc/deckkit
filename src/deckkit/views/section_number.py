from dataclasses import dataclass

from ..context import Context
from ..expanded_views import ExpandedMetadata, ExpandedPrimitive
from .primitive_view import PrimitiveView


@dataclass(frozen=True)
class SectionNumber(PrimitiveView):
    """Display the active section number, with an optional format specifier."""

    format: str = ""

    def expand(self, context: Context, metadata: ExpandedMetadata) -> ExpandedPrimitive:
        from ..variables import _deferred_text, _format, section_count

        return _deferred_text(
            context,
            metadata,
            lambda values: _format(values.value(section_count), self.format),
        )
