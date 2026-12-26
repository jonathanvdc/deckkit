"""Inspect final layout decisions independently of the rendering backend."""

from .checks import (
    BoundaryDetails,
    Check,
    DiagnosticCode,
    FontSizeDetails,
    OverflowDetails,
    check_boundaries,
    check_layout,
    minimum_font_size,
)
from .comparison import BuildComparison, PlacementChange
from .diagnostics import (
    Diagnostic,
    DiagnosticError,
    DiagnosticGroup,
    DiagnosticLocation,
    Diagnostics,
    Severity,
)
from .overlay import LayoutOverlay, OverlayGroup, OverlayMark
from .queries import DrawingQuery
from .report import DeckInspection, SceneInspection, SlideInspection
from .snapshot import LayoutNode, LayoutSnapshot

__all__ = [
    "BoundaryDetails",
    "BuildComparison",
    "Check",
    "DeckInspection",
    "Diagnostic",
    "DiagnosticCode",
    "DiagnosticError",
    "DiagnosticGroup",
    "DiagnosticLocation",
    "Diagnostics",
    "DrawingQuery",
    "FontSizeDetails",
    "LayoutNode",
    "LayoutOverlay",
    "LayoutSnapshot",
    "OverflowDetails",
    "OverlayGroup",
    "OverlayMark",
    "PlacementChange",
    "SceneInspection",
    "Severity",
    "SlideInspection",
    "check_boundaries",
    "check_layout",
    "minimum_font_size",
]
