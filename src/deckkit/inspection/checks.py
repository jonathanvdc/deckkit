"""Independently composable checks over a final scene."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..drawables import DrawableText
from ..drawables.geometry import drawing_elements
from ..geometry import Bounds, Transform
from ..layout import AxisSet, LayoutViolation
from ..layout.policies import PositionDecisions
from ..spatial import Interference
from ..units import Length, exceeds, require_length
from .diagnostics import Diagnostic, Severity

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
    OVERLAP = "overlap"
    POSITION_PREFERENCE = "position-preference"
    PLACEMENT_CONFLICT = "placement-conflict"
    CLEARANCE = "clearance"
    CROSSING = "crossing"
    UNSTABLE_VALUE = "unstable-value"
    UNSTABLE_FITTED_FONT_SIZE = "unstable-fitted-font-size"
    UNSTABLE_POSITION = "unstable-position"
    UNSTABLE_BOUNDS = "unstable-bounds"
    UNSTABLE_FONT_SIZE = "unstable-font-size"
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


def minimum_font_size(minimum: Length) -> SceneCheck:
    """Check the resolved sizes of visible text runs, including generated labels."""
    require_length(minimum)
    if minimum.points <= 0:
        raise ValueError("Minimum font size must be positive")

    def check(scene: SceneInspection) -> Iterator[Diagnostic]:
        for item in scene.drawing.walk():
            if (
                isinstance(item, DrawableText)
                and item.metadata.opacity
                and item.text.strip()
                and item.font_size < minimum
            ):
                details = FontSizeDetails(minimum, item.font_size)
                yield Diagnostic(
                    DiagnosticCode.SMALL_FONT,
                    Severity.WARNING,
                    scene.at(item),
                    f"Text is {item.font_size.points:g} pt, below {minimum.points:g} pt",
                    details,
                    group_key=details,
                )

    return SceneCheck(check)
