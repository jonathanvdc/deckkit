"""Independently composable checks over a final scene."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING

from typing_extensions import Unpack

from ..drawables.geometry import drawing_elements
from ..geometry import Bounds, Transform
from ..layout import AxisSet, LayoutViolation
from ..layout.policies import PositionDecisions
from ..spatial import Interference
from ..theme import _validate_text_role
from ..units import Length, exceeds, require_length
from ._filters import _LayoutFilters
from .diagnostics import Diagnostic, Severity
from .queries import LayoutSelector, optional_selector_for

if TYPE_CHECKING:
    from .report import SceneInspection, SlideInspection

SceneRule = Callable[["SceneInspection"], Iterable[Diagnostic]]


class Check(ABC):
    """A rule evaluated independently on each logical slide."""

    @abstractmethod
    def run(self, slide: SlideInspection) -> Iterable[Diagnostic]: ...


@dataclass(frozen=True)
class SceneCheck(Check):
    evaluate: SceneRule

    def __call__(self, scene: SceneInspection) -> Iterable[Diagnostic]:
        return self.evaluate(scene)

    def run(self, slide: SlideInspection) -> Iterator[Diagnostic]:
        for scene in slide.states:
            yield from self.evaluate(scene)


@dataclass(frozen=True)
class SlideCheck(Check):
    evaluate: Callable[[SlideInspection], Iterable[Diagnostic]]

    def run(self, slide: SlideInspection) -> Iterable[Diagnostic]:
        return self.evaluate(slide)


class DiagnosticCode:
    """Built-in codes. Custom checks can use any descriptive string."""

    LAYOUT_OVERFLOW = "layout-overflow"
    OUT_OF_BOUNDS = "out-of-bounds"
    SMALL_FONT = "small-font"
    UNEXPECTED_FONT = "unexpected-font"
    OVERLAP = "overlap"
    POSITION_PREFERENCE = "position-preference"
    PLACEMENT_CONFLICT = "placement-conflict"
    CLEARANCE = "clearance"
    CROSSING = "crossing"
    INVALID_ATTACHMENT = "invalid-attachment"
    EDGE_CLEARANCE = "edge-clearance"
    UNSTABLE_VALUE = "unstable-value"
    UNSTABLE_FITTED_FONT_SIZE = "unstable-fitted-font-size"
    UNSTABLE_POSITION = "unstable-position"
    UNSTABLE_BOUNDS = "unstable-bounds"
    UNSTABLE_FONT_SIZE = "unstable-font-size"
    UNSTABLE_PORTS = "unstable-ports"
    UNSTABLE_PATH = "unstable-path"
    UNSTABLE_ANCHOR = "unstable-anchor"


@dataclass(frozen=True)
class OverflowDetails:
    violation: LayoutViolation
    transform: Transform


@dataclass(frozen=True)
class BoundaryDetails:
    canvas: Bounds
    bounds: Bounds
    axes: AxisSet


@dataclass(frozen=True)
class FontSizeDetails:
    minimum: Length
    actual: Length


def _size(box: Bounds) -> str:
    return f"{box.width.points:g} × {box.height.points:g} pt at ({box.x.points:g}, {box.y.points:g})"


@SceneCheck
def check_layout(scene: SceneInspection) -> Iterator[Diagnostic]:
    """Report local constraints in the coordinate system in which they failed."""
    for node in scene.layout.walk():
        if node.hidden:
            continue
        for violation in node.violations:
            axes = violation.contributing_axes
            if not axes:
                continue
            axis = (
                "width and height"
                if axes.width and axes.height
                else "width"
                if axes.width
                else "height"
            )
            message = f"{axis} overflow. Required {_size(violation.required)}, available {_size(violation.available)}"
            if violation.source is not None:
                message += f" from {violation.source}"
            details = OverflowDetails(
                violation, violation.transform.then(node.transform)
            )
            yield Diagnostic(
                DiagnosticCode.LAYOUT_OVERFLOW,
                Severity.WARNING,
                scene.at(node),
                message,
                details,
                group_key=details,
            )


@dataclass(frozen=True)
class PlacementConflict:
    bounds: Bounds
    interference: Interference


@SceneCheck
def check_positions(scene: SceneInspection) -> Iterator[Diagnostic]:
    """Report preferred relationships relaxed in the final layout."""
    for node in scene.layout.walk():
        if node.hidden or not isinstance(node.decisions, PositionDecisions):
            continue
        # Constraints on a composite's unkeyed layout refer to keys in
        # its own scope. Report the authored component when it is named.
        owner = scene.layout.get(node.scope.owner) if node.key is None else None
        location = scene.at(
            owner if owner is not None and owner.key is not None else node
        )
        for issue in node.decisions.unmet:
            rel = issue.relation
            items = rel.label or ", ".join(
                dict.fromkeys(repr(t.key) for t in rel.terms)
            )
            yield Diagnostic(
                DiagnosticCode.POSITION_PREFERENCE,
                Severity.WARNING,
                location,
                f"{rel.strength.capitalize()} {rel.axis} preference for {items} missed by {issue.error.points:g} pt",
                issue,
                group_key=issue,
            )


@SceneCheck
def check_placements(scene: SceneInspection) -> Iterator[Diagnostic]:
    """Report visible labels forced to overlap an obstacle or a hidden reservation."""
    for node in scene.layout.walk():
        cost = node.interference
        if cost is None or node.hidden:
            continue
        details = PlacementConflict(node.bounds, cost)
        yield Diagnostic(
            DiagnosticCode.PLACEMENT_CONFLICT,
            Severity.WARNING,
            scene.at(node),
            f"No clear label position. Overlap {cost.area:g} pt², route crossings {cost.crossings}, vertex buffer overlap {cost.vertex_area:g} pt²",
            details,
            group_key=details,
        )


@SceneCheck
def check_boundaries(scene: SceneInspection) -> Iterator[Diagnostic]:
    canvas = scene.layout.canvas
    for element in drawing_elements(scene.drawing.root):
        bounds = element.painted_bounds
        if bounds is None:
            continue
        axes = AxisSet(
            exceeds(canvas.x, bounds.x)
            or exceeds(bounds.x + bounds.width, canvas.x + canvas.width),
            exceeds(canvas.y, bounds.y)
            or exceeds(bounds.y + bounds.height, canvas.y + canvas.height),
        )
        if axes:
            details = BoundaryDetails(canvas, bounds, axes)
            yield Diagnostic(
                DiagnosticCode.OUT_OF_BOUNDS,
                Severity.WARNING,
                scene.at(element.drawable),
                f"Drawing of {_size(bounds)} extends beyond {_size(canvas)}",
                details,
                group_key=details,
            )


def minimum_font_size(
    minimum: Length,
    selector: LayoutSelector | None = None,
    *,
    text_role: str | None = None,
    **filters: Unpack[_LayoutFilters],
) -> SceneCheck:
    """Check final sizes of visible text within the selected subtrees."""
    _validate_text_role(text_role)
    require_length(minimum)
    label = f"Text with role {text_role!r}" if text_role is not None else "Text"
    if minimum.points <= 0:
        raise ValueError("Minimum font size must be positive")
    selected = optional_selector_for(selector, filters)

    def check(scene: SceneInspection) -> Iterator[Diagnostic]:
        for sample in scene.layout.font_samples(selected, text_role=text_role):
            smallest = min(sample.glyph_sizes)
            if smallest < minimum:
                details = FontSizeDetails(minimum, smallest)
                yield Diagnostic(
                    DiagnosticCode.SMALL_FONT,
                    Severity.WARNING,
                    scene.at(sample),
                    f"{label} is {smallest.points:g} pt, below {minimum.points:g} pt",
                    details,
                    group_key=(details, text_role),
                )

    return SceneCheck(check)


def require_font(
    selector: LayoutSelector | None = None,
    *,
    family: str | None = None,
    fixed_pitch: bool | None = None,
    text_role: str | None = None,
    **filters: Unpack[_LayoutFilters],
) -> SceneCheck:
    """Check the family or fixed pitch of every visible face after fallback."""
    _validate_text_role(text_role)
    scope = f" for text role {text_role!r}" if text_role is not None else ""
    if family is None and fixed_pitch is None:
        raise ValueError("Specify a family or fixed_pitch")
    if family is not None and (not isinstance(family, str) or not family.strip()):
        raise ValueError("Font family must be a nonempty string")
    if fixed_pitch is not None and not isinstance(fixed_pitch, bool):
        raise TypeError("fixed_pitch must be a bool")
    selected = optional_selector_for(selector, filters)

    def check(scene: SceneInspection) -> Iterator[Diagnostic]:
        for sample in scene.layout.font_samples(selected, text_role=text_role):
            face = sample.resolved
            name = face.preferred_family
            issues = []
            if family is not None and family.casefold() != name.casefold():
                issues.append(f"expected family {family!r}")
            if fixed_pitch is not None and face.fixed_pitch is not fixed_pitch:
                issues.append(
                    "expected fixed pitch"
                    if fixed_pitch
                    else "expected proportional spacing"
                )
                if face.fixed_pitch is None:
                    issues.append("pitch unknown")
            if issues:
                yield Diagnostic(
                    DiagnosticCode.UNEXPECTED_FONT,
                    Severity.WARNING,
                    scene.at(sample),
                    f"Measured {name!r} {face.style}{scope}, " + ", ".join(issues),
                    sample,
                    group_key=(face, family, fixed_pitch, text_role),
                )

    return SceneCheck(check)
