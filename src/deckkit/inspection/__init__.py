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
    MeasurementRequest,
    MeasurementResult,
    OpaqueValue,
)
from ..layout.provenance import SizeDerivation, SizeExpression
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
from .queries import DrawingQuery, LayoutRoot, LayoutSelector
from .report import DeckInspection, SceneInspection, SlideInspection
from .snapshot import FontSample, LayoutNode, LayoutSnapshot, distinct_font_sizes
from .spatial import (
    SpatialConflict,
    SpatialPair,
    minimum_clearance,
    no_crossings,
    no_overlap,
    spatial_pairs,
)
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
    "LayoutRoot",
    "LayoutSelector",
    "LayoutSnapshot",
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
    "SizeDerivation",
    "SizeExpression",
    "SlideCheck",
    "SlideInspection",
    "SpatialConflict",
    "SpatialPair",
    "StabilityCheck",
    "StabilityDetails",
    "StabilityFailure",
    "check_boundaries",
    "check_layout",
    "distinct_font_sizes",
    "for_each",
    "minimum_clearance",
    "minimum_font_size",
    "no_crossings",
    "no_overlap",
    "spatial_pairs",
    "stable",
    "stable_anchor",
    "stable_bounds",
    "stable_fitted_font_size",
    "stable_font_size",
    "stable_path",
    "stable_position",
]
