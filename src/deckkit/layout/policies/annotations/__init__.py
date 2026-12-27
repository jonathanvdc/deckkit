"""Measure annotation layers against content and publish their final geometry."""

from ._layout import AnnotatedLayout, ConnectorLayout
from ._plans import (
    ResolvedAnchor,
    ResolvedAnnotation,
    ResolvedConnector,
    ResolvedLabel,
    ResolvedPathAnchor,
)
from ._scope import AnnotationContext

__all__ = [
    "AnnotatedLayout",
    "AnnotationContext",
    "ConnectorLayout",
    "ResolvedAnchor",
    "ResolvedAnnotation",
    "ResolvedConnector",
    "ResolvedLabel",
    "ResolvedPathAnchor",
]
