"""Measure annotation layers against content and publish their final geometry."""

from ._layout import AnnotatedLayout, ConnectorLayout
from ._plans import (
    ResolvedAnchor,
    ResolvedAnnotation,
    ResolvedConnector,
    ResolvedLabel,
    ResolvedPathAnchor,
)
from ._scope import AnchorTarget, AnnotationContext

__all__ = [
    "AnchorTarget",
    "AnnotatedLayout",
    "AnnotationContext",
    "ConnectorLayout",
    "ResolvedAnchor",
    "ResolvedAnnotation",
    "ResolvedConnector",
    "ResolvedLabel",
    "ResolvedPathAnchor",
]
