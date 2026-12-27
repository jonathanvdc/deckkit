"""Inspect final layout decisions independently of the rendering backend."""

from .._font_fitting import FontFitDecision
from ..fitting import (
    AlternativeFitDecision,
    FitCandidate,
    FitDecision,
    FitSearch,
    LargestFitDecision,
    MeasurementPhase,
    MeasurementProbe,
)
from ..layout import ConstraintFailure, FitAssessment
from ..layout.evidence import (
    EnvironmentOverride,
    MeasurementFailure,
    MeasurementRequest,
    MeasurementResult,
    OpaqueValue,
)
from ..layout.provenance import SizeContribution, SizeDerivation
from .changes import ChangeKind
from .checks import (
    BoundaryDetails,
    Check,
    DiagnosticCode,
    FontSizeDetails,
    OverflowDetails,
    SceneCheck,
    SlideCheck,
    check_boundaries,
    check_layout,
    minimum_font_size,
)
from .comparison import AnchorComparison, BuildComparison, PlacementComparison
from .diagnostics import (
    Diagnostic,
    DiagnosticError,
    DiagnosticGroup,
    DiagnosticLocation,
    Diagnostics,
    Severity,
)
from .overlay import ComparisonOverlay, LayoutOverlay, OverlayGroup, OverlayMark
from .queries import DrawingQuery, LayoutSelector
from .report import DeckInspection, SceneInspection, SlideInspection
from .snapshot import FontSample, LayoutNode, LayoutSnapshot, distinct_font_sizes
from .stability import (
    StabilityCheck,
    StabilityDetails,
    StabilityFailure,
    for_each,
    stable,
    stable_anchor,
    stable_bounds,
    stable_fitted_font_size,
    stable_font_size,
    stable_path,
    stable_position,
)
from .trace import MeasurementTrace

__all__ = [
    "AlternativeFitDecision",
    "AnchorComparison",
    "BoundaryDetails",
    "BuildComparison",
    "ChangeKind",
    "Check",
    "ComparisonOverlay",
    "ConstraintFailure",
    "DeckInspection",
    "Diagnostic",
    "DiagnosticCode",
    "DiagnosticError",
    "DiagnosticGroup",
    "DiagnosticLocation",
    "Diagnostics",
    "DrawingQuery",
    "EnvironmentOverride",
    "FitAssessment",
    "FitCandidate",
    "FitDecision",
    "FitSearch",
    "FontFitDecision",
    "FontSample",
    "FontSizeDetails",
    "LargestFitDecision",
    "LayoutNode",
    "LayoutOverlay",
    "LayoutSelector",
    "LayoutSnapshot",
    "MeasurementFailure",
    "MeasurementPhase",
    "MeasurementProbe",
    "MeasurementRequest",
    "MeasurementResult",
    "MeasurementTrace",
    "OpaqueValue",
    "OverflowDetails",
    "OverlayGroup",
    "OverlayMark",
    "PlacementComparison",
    "SceneCheck",
    "SceneInspection",
    "Severity",
    "SizeContribution",
    "SizeDerivation",
    "SlideCheck",
    "SlideInspection",
    "StabilityCheck",
    "StabilityDetails",
    "StabilityFailure",
    "check_boundaries",
    "check_layout",
    "distinct_font_sizes",
    "for_each",
    "minimum_font_size",
    "stable",
    "stable_anchor",
    "stable_bounds",
    "stable_fitted_font_size",
    "stable_font_size",
    "stable_path",
    "stable_position",
]
