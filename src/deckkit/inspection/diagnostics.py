"""Structured findings from final slide states. Fatal compilation errors still raise."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator
from dataclasses import dataclass, replace
from enum import Enum
from functools import cached_property

from .._diagnostics import SlideLocation
from ..drawables import Drawable
from ..drawables.geometry import drawing_elements
from ..geometry import Bounds
from ..identity import ViewIdentity
from ..layout import Overflow
from ..units import pt
from .snapshot import LayoutSnapshot


class DiagnosticCode(str, Enum):
    LAYOUT_OVERFLOW = "layout-overflow"
    OUT_OF_BOUNDS = "out-of-bounds"


class Severity(str, Enum):
    WARNING = "warning"
    ERROR = "error"


@dataclass(frozen=True)
class Diagnostic:
    """A single finding, with slide-space bounds and the axes of the failing constraint."""

    code: DiagnosticCode
    location: SlideLocation
    step: int
    identity: ViewIdentity
    key: str | None
    axes: Overflow
    available: Bounds
    required: Bounds | None
    severity: Severity = Severity.WARNING
    drawable_identity: str | None = None

    @property
    def slide(self) -> int:
        return self.location.number

    @property
    def message(self) -> str:
        axis = (
            "width and height"
            if self.axes.width and self.axes.height
            else ("width" if self.axes.width else "height")
        )
        text = f"{self.code.value} ({axis})"
        if self.required is not None:

            def size(b: Bounds) -> str:
                return f"{b.width.points:g} × {b.height.points:g} pt at ({b.x.points:g}, {b.y.points:g})"

            text += (
                f", required {size(self.required)}, available {size(self.available)}"
            )
        return text


@dataclass(frozen=True)
class DiagnosticGroup:
    first: Diagnostic
    steps: tuple[int, ...]

    def __str__(self) -> str:
        d = self.first
        steps = ", ".join(str(step) for step in self.steps)
        source = f"key {d.key!r}" if d.key is not None else str(d.identity)
        return (
            f"Slide {d.slide} (steps {steps}) {d.severity.value} {d.message} — {source}"
        )


class DiagnosticReport(ABC):
    @abstractmethod
    def _findings(self) -> Iterator[Diagnostic]:
        """Yield findings in presentation order."""

    @cached_property
    def diagnostics(self) -> tuple[Diagnostic, ...]:
        return tuple(self._findings())

    def filter(
        self,
        *,
        code: DiagnosticCode | None = None,
        severity: Severity | None = None,
        slide: int | None = None,
        step: int | None = None,
    ) -> tuple[Diagnostic, ...]:
        return tuple(
            d
            for d in self.diagnostics
            if (code is None or d.code == code)
            and (severity is None or d.severity == severity)
            and (slide is None or d.slide == slide)
            and (step is None or d.step == step)
        )

    @property
    def warnings(self) -> tuple[Diagnostic, ...]:
        return self.filter(severity=Severity.WARNING)

    @property
    def errors(self) -> tuple[Diagnostic, ...]:
        return self.filter(severity=Severity.ERROR)

    def grouped_diagnostics(self) -> tuple[DiagnosticGroup, ...]:
        """Group identical findings across steps, preserving the first occurrence."""
        groups: dict[Diagnostic, list[Diagnostic]] = {}
        for d in self.diagnostics:
            groups.setdefault(replace(d, step=0), []).append(d)
        return tuple(
            DiagnosticGroup(items[0], tuple(d.step for d in items))
            for items in groups.values()
        )

    def summary(self) -> str:
        groups = self.grouped_diagnostics()
        return "\n".join(map(str, groups)) if groups else "No layout diagnostics."


def layout_findings(
    snapshot: LayoutSnapshot, location: SlideLocation, step: int
) -> Iterator[Diagnostic]:
    for node in snapshot.walk():
        if node.hidden or not node.local_overflow:
            continue
        for violation in node.violations:
            transform = violation.transform.then(node.transform)
            yield Diagnostic(
                DiagnosticCode.LAYOUT_OVERFLOW,
                location,
                step,
                node.identity,
                node.key,
                violation.axes,
                transform.bounds(violation.available),
                transform.bounds(violation.required),
            )


def boundary_findings(
    snapshot: LayoutSnapshot, drawing: Drawable, location: SlideLocation, step: int
) -> Iterator[Diagnostic]:
    canvas = snapshot.canvas
    # Allow for floating point roundoff after nested transforms.
    epsilon = pt(1e-6)
    for element in drawing_elements(drawing):
        bounds = element.painted_bounds
        if bounds is None:
            continue
        axes = Overflow(
            bounds.x < canvas.x - epsilon
            or bounds.x + bounds.width > canvas.x + canvas.width + epsilon,
            bounds.y < canvas.y - epsilon
            or bounds.y + bounds.height > canvas.y + canvas.height + epsilon,
        )
        if axes:
            owner = snapshot.lookup(element.owner) if element.owner else snapshot.root
            yield Diagnostic(
                DiagnosticCode.OUT_OF_BOUNDS,
                location,
                step,
                owner.identity,
                owner.key,
                axes,
                canvas,
                bounds,
                drawable_identity=element.drawable.identity,
            )
