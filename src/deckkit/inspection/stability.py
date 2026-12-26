"""Opt-in stability rules that follow one baseline placement across a slide."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Literal, TypeVar

from typing_extensions import Unpack

from ..drawables import DrawableText
from ..geometry import Bounds, Point
from ..units import Length
from .checks import DiagnosticCode, SlideCheck
from .comparison import (
    DEFAULT_TOLERANCE,
    anchor_changed,
    bounds_changed,
    differs,
    path_changed,
    validate_tolerance,
)
from .diagnostics import Diagnostic, Severity
from .queries import _LayoutFilters
from .snapshot import LayoutNode

if TYPE_CHECKING:
    from .report import SceneInspection, SlideInspection

_T = TypeVar("_T")


@dataclass(frozen=True)
class StabilityDetails:
    baseline_step: int
    before: object
    after: object
    tolerance: Length


def _stable(
    code: str,
    name: str,
    read: Callable[[SceneInspection, LayoutNode], _T | None],
    changed: Callable[[_T, _T, Length], bool],
    tolerance: Length,
    filters: _LayoutFilters,
) -> SlideCheck:
    validate_tolerance(tolerance)

    def check(slide: SlideInspection) -> Iterator[Diagnostic]:
        baseline = slide.state()
        target = baseline.layout.find(**filters)
        before = read(baseline, target)
        if before is None:
            raise LookupError(f"No {name} on {target.identity} at step {baseline.step}")
        for state in slide.states[1:]:
            node = state.layout._index.nodes.get(target.identity)
            after = read(state, node) if node else None
            if after is not None and not changed(before, after, tolerance):
                continue
            status = "changed" if after is not None else "missing"
            yield Diagnostic(
                code,
                Severity.WARNING,
                replace(baseline.at(target), step=state.step),
                f"{name} {status} relative to step {baseline.step}",
                StabilityDetails(baseline.step, before, after, tolerance),
                group_key=(name, before, after, tolerance),
            )

    return SlideCheck(check)


def _point_changed(a: Point, b: Point, tolerance: Length) -> bool:
    return differs(a.x, b.x, tolerance) or differs(a.y, b.y, tolerance)


def stable_position(
    *, tolerance: Length = DEFAULT_TOLERANCE, **filters: Unpack[_LayoutFilters]
) -> SlideCheck:
    """Keep the top-left corner of the allocated box fixed in slide space."""
    return _stable(
        DiagnosticCode.UNSTABLE_POSITION,
        "Position",
        lambda _, node: Point(node.bounds.x, node.bounds.y),
        _point_changed,
        tolerance,
        filters,
    )


def stable_bounds(
    *,
    kind: Literal["allocation", "visible", "fitting"] = "allocation",
    tolerance: Length = DEFAULT_TOLERANCE,
    **filters: Unpack[_LayoutFilters],
) -> SlideCheck:
    """Keep position and size fixed, including space reserved while hidden."""
    if kind not in ("allocation", "visible", "fitting"):
        raise ValueError(f"Unknown bounds kind {kind!r}")

    def read(_: SceneInspection, node: LayoutNode) -> Bounds | None:
        if kind == "visible":
            return node.visible_bounds
        if kind == "fitting":
            return node.fitting_bounds
        return node.bounds

    return _stable(
        DiagnosticCode.UNSTABLE_BOUNDS,
        f"{kind.capitalize()} bounds",
        read,
        bounds_changed,
        tolerance,
        filters,
    )


def stable_path(
    *, tolerance: Length = DEFAULT_TOLERANCE, **filters: Unpack[_LayoutFilters]
) -> SlideCheck:
    """Check every vertex of a routed path in slide space."""
    return _stable(
        DiagnosticCode.UNSTABLE_PATH,
        "Path",
        lambda _, node: node.path,
        path_changed,
        tolerance,
        filters,
    )


def stable_anchor(
    name: str,
    *,
    tolerance: Length = DEFAULT_TOLERANCE,
    **filters: Unpack[_LayoutFilters],
) -> SlideCheck:
    """Keep an exported anchor's geometry and availability stable."""
    return _stable(
        DiagnosticCode.UNSTABLE_ANCHOR,
        f"Anchor {name!r}",
        lambda _, node: node.anchor(name),
        anchor_changed,
        tolerance,
        filters,
    )


def _sizes(scene: SceneInspection, node: LayoutNode) -> tuple[Length, ...] | None:
    if node.decisions.font_size is not None:
        return (node.decisions.font_size,)
    sizes = {
        d.font_size
        for d in scene.drawing.find_all(within=node)
        if isinstance(d, DrawableText) and d.metadata.opacity and d.text.strip()
    }
    return tuple(sorted(sizes)) or None


def _sizes_changed(
    a: tuple[Length, ...], b: tuple[Length, ...], tolerance: Length
) -> bool:
    return len(a) != len(b) or any(differs(x, y, tolerance) for x, y in zip(a, b))


def stable_font_size(
    *, tolerance: Length = DEFAULT_TOLERANCE, **filters: Unpack[_LayoutFilters]
) -> SlideCheck:
    """Check the fitted size or, for ordinary content, distinct visible run sizes."""
    return _stable(
        DiagnosticCode.UNSTABLE_FONT_SIZE,
        "Font size",
        _sizes,
        _sizes_changed,
        tolerance,
        filters,
    )
