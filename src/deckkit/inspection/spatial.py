"""Opt-in proximity queries and rules over measured slide geometry."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING, Union

from ..geometry import OrientedBounds
from ..identity import ViewIdentity
from ..spatial import Proximity, Region, proximity
from ..units import Length, exceeds, pt, require_length
from .checks import DiagnosticCode, SceneCheck
from .diagnostics import Diagnostic, Severity
from .queries import LayoutRoot, LayoutSelector, root_selector
from .snapshot import LayoutNode, LayoutSnapshot

if TYPE_CHECKING:
    from .report import SceneInspection

Selection = Union[str, int, LayoutSelector, ViewIdentity]
Exclusion = Callable[[LayoutNode, LayoutNode], bool]


@dataclass(frozen=True)
class SpatialPair:
    """Two distinct placements and their closest features in slide coordinates."""

    first: LayoutNode
    second: LayoutNode
    proximity: Proximity


@dataclass(frozen=True)
class SpatialConflict:
    other: ViewIdentity
    proximity: Proximity
    minimum: Length


def _region(node: LayoutNode, include_hidden: bool) -> Region | None:
    if node.hidden and not include_hidden:
        return None
    if node.path is not None:
        return node.path
    attachment = node.exports.attachment
    if attachment is None:
        return OrientedBounds.from_local(node.geometry.bounds, node.transform)
    if include_hidden:
        return attachment.region_in(node.transform)
    if attachment.visible is None:
        return None
    return OrientedBounds.from_local(
        attachment.visible, attachment.transform.then(node.transform)
    )


def _distance(length: Length) -> None:
    require_length(length)
    if length < pt(0):
        raise ValueError("Clearance must be nonnegative")


def spatial_pairs(
    layout: LayoutSnapshot,
    first: Selection,
    second: Selection | None = None,
    *,
    maximum: Length | None = None,
    within: LayoutRoot | None = None,
    exclude: Exclusion | None = None,
    include_hidden: bool = False,
) -> Iterator[SpatialPair]:
    """Yield unordered pairs once, optionally limiting the gap between them."""
    if maximum is not None:
        _distance(maximum)
    root = layout.root if within is None else layout.subtree(within)

    def select(query: Selection) -> list[tuple[LayoutNode, Region]]:
        return [
            (n, r)
            for n in root.find_all(root_selector(query))
            if (r := _region(n, include_hidden)) is not None
        ]

    left = select(first)
    right = left if second is None else select(second)
    seen: set[ViewIdentity] = set()
    right_ids = {n.identity for n, _ in right}
    for a, shape in left:
        seen.add(a.identity)
        limit = shape.bounds.expanded(maximum) if maximum is not None else None
        for b, other in right:
            if a is b or (b.identity in seen and a.identity in right_ids):
                continue
            if limit is not None:
                bounds = other.bounds
                if (
                    exceeds(bounds.x, limit.x + limit.width)
                    or exceeds(limit.x, bounds.x + bounds.width)
                    or exceeds(bounds.y, limit.y + limit.height)
                    or exceeds(limit.y, bounds.y + bounds.height)
                ):
                    continue
            if exclude is not None and exclude(a, b):
                continue
            result = proximity(shape, other)
            if maximum is None or not exceeds(result.distance, maximum):
                yield SpatialPair(a, b, result)


def _rule(
    code: str,
    first: Selection,
    second: Selection | None,
    minimum: Length,
    within: LayoutRoot | None,
    exclude: Exclusion | None,
    include_hidden: bool,
) -> SceneCheck:
    _distance(minimum)

    def check(scene: SceneInspection) -> Iterator[Diagnostic]:
        for pair in spatial_pairs(
            scene.layout,
            first,
            second,
            maximum=minimum,
            within=within,
            exclude=exclude,
            include_hidden=include_hidden,
        ):
            a, b, hit = pair.first, pair.second, pair.proximity
            if code == DiagnosticCode.CROSSING and a.path is None and b.path is None:
                continue
            if not hit.overlaps and not exceeds(minimum, hit.distance):
                continue
            target = scene.at(b).source
            action = "Crosses" if code == DiagnosticCode.CROSSING else "Overlaps"
            message = (
                f"{action} {target}"
                if hit.overlaps
                else f"Only {hit.distance.points:g} pt from {target}"
            )
            if minimum.points:
                message += f". Required clearance is {minimum.points:g} pt"
            details = SpatialConflict(b.identity, hit, minimum)
            yield Diagnostic(
                code, Severity.WARNING, scene.at(a), message, details, group_key=details
            )

    return SceneCheck(check)


def no_overlap(
    first: Selection,
    second: Selection | None = None,
    *,
    within: LayoutRoot | None = None,
    exclude: Exclusion | None = None,
    include_hidden: bool = False,
) -> SceneCheck:
    """Report overlapping selected rectangles or centerlines, allowing tangency."""
    return _rule(
        DiagnosticCode.OVERLAP, first, second, pt(0), within, exclude, include_hidden
    )


def minimum_clearance(
    first: Selection,
    second: Selection | None,
    minimum: Length,
    *,
    within: LayoutRoot | None = None,
    exclude: Exclusion | None = None,
    include_hidden: bool = False,
) -> SceneCheck:
    """Check the Euclidean gap. Use None for pairs within one selection."""
    return _rule(
        DiagnosticCode.CLEARANCE,
        first,
        second,
        minimum,
        within,
        exclude,
        include_hidden,
    )


def no_crossings(
    first: Selection,
    second: Selection | None = None,
    *,
    within: LayoutRoot | None = None,
    exclude: Exclusion | None = None,
    include_hidden: bool = False,
) -> SceneCheck:
    """Check pairs involving at least one path. Shared endpoints are allowed."""
    return _rule(
        DiagnosticCode.CROSSING, first, second, pt(0), within, exclude, include_hidden
    )
