"""Opt-in rules that compare measurements against a fixed build baseline."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from enum import Enum
from typing import TYPE_CHECKING, Generic, TypeVar

from typing_extensions import Unpack

from ..animation import StepEnum
from ..geometry import Bounds, PathGeometry, Point, RelativePoint
from ..identity import ViewIdentity
from ..layout import AnchorGeometry
from ..units import Length
from ._filters import _LayoutFilters, _Options, _When, _Window
from .checks import Check, DiagnosticCode, SlideCheck
from .comparison import (
    DEFAULT_TOLERANCE,
    anchor_changed,
    bounds_changed,
    differs,
    path_changed,
    validate_tolerance,
)
from .diagnostics import Diagnostic, Severity
from .queries import LayoutSelector, selector_for
from .snapshot import BoundsKind, FontSample, LayoutNode, Space

if TYPE_CHECKING:
    from .report import SceneInspection, SlideInspection

_T_co = TypeVar("_T_co", covariant=True)


class StabilityFailure(str, Enum):
    MISSING_PLACEMENT = "missing-placement"
    MISSING_MEASUREMENT = "missing-measurement"
    CHANGED_IDENTITY = "changed-identity"
    CHANGED_VALUE = "changed-value"


@dataclass(frozen=True)
class StabilityDetails(Generic[_T_co]):
    baseline_step: int
    before: _T_co
    after: _T_co | None
    reason: StabilityFailure
    tolerance: Length | None
    replacement: ViewIdentity | None = None


def _changed(a: object, b: object, tolerance: Length | None) -> bool:
    if tolerance is None:
        return a != b
    if isinstance(a, Length) and isinstance(b, Length):
        return differs(a, b, tolerance)
    if isinstance(a, Point) and isinstance(b, Point):
        return differs(a.x, b.x, tolerance) or differs(a.y, b.y, tolerance)
    if isinstance(a, Bounds) and isinstance(b, Bounds):
        return bounds_changed(a, b, tolerance)
    if isinstance(a, PathGeometry) and isinstance(b, PathGeometry):
        return path_changed(a, b, tolerance)
    if isinstance(a, AnchorGeometry) and isinstance(b, AnchorGeometry):
        return anchor_changed(a, b, tolerance)
    if isinstance(a, tuple) and isinstance(b, tuple):
        return len(a) != len(b) or any(_changed(x, y, tolerance) for x, y in zip(a, b))
    if isinstance(a, FontSample) and isinstance(b, FontSample):
        return a.identity != b.identity or differs(a.size, b.size, tolerance)
    raise TypeError("A length tolerance requires length or geometry measurements")


@dataclass(frozen=True)
class StabilityCheck(Check, Generic[_T_co]):
    """A single measurement and its baseline selection."""

    code: str
    name: str
    measure: Callable[[LayoutNode], _T_co]
    selector: LayoutSelector | None
    from_step: int | StepEnum
    through_step: int | StepEnum | None
    when: _When
    tolerance: Length | None
    required: bool
    many: bool = False

    def run(self, slide: SlideInspection) -> Iterator[Diagnostic]:
        first = slide.state(self.from_step).step
        last = (
            slide.state(self.through_step).step
            if self.through_step is not None
            else len(slide.states) - 1
        )
        if last < first:
            raise ValueError("through_step must be at or after from_step")
        states = slide.states[first : last + 1]
        for baseline, target in self._baselines(states):
            before = self.measure(target)
            if before is None and self.required:
                raise LookupError(
                    f"No {self.name} on {target.identity} at step {baseline.step}"
                )
            for state in states[baseline.step - first + 1 :]:
                node = state.layout.get(target.identity)
                if node is None and self.when != "always":
                    continue
                if node is not None and self.when == "visible" and node.hidden:
                    continue
                replacement = None
                after = self.measure(node) if node is not None else None
                if node is None:
                    reason = StabilityFailure.MISSING_PLACEMENT
                    if target.key is not None:
                        matches = state.layout.find_all(
                            key=target.key, scope=target.scope
                        )
                        if len(matches) == 1:
                            replacement = matches[0].identity
                            reason = StabilityFailure.CHANGED_IDENTITY
                elif after is None and self.required:
                    reason = StabilityFailure.MISSING_MEASUREMENT
                elif _changed(before, after, self.tolerance):
                    reason = StabilityFailure.CHANGED_VALUE
                else:
                    continue
                details = StabilityDetails(
                    baseline.step, before, after, reason, self.tolerance, replacement
                )
                yield Diagnostic(
                    self.code,
                    Severity.WARNING,
                    replace(baseline.at(target), step=state.step),
                    f"{self.name} {reason.value} relative to step {baseline.step}",
                    details,
                    group_key=(self.name, repr(details)),
                )

    def _baselines(
        self, states: tuple[SceneInspection, ...]
    ) -> Iterator[tuple[SceneInspection, LayoutNode]]:
        seen: set[ViewIdentity] = set()
        selector = self.selector
        for state in states:
            nodes = (
                state.layout.find_all(selector)
                if selector is not None
                else (state.layout.root,)
            )
            if self.when == "visible":
                nodes = tuple(n for n in nodes if not n.hidden)
            if nodes and not self.many:
                yield state, state.layout._one(nodes, selector)
                return
            for node in nodes:
                if node.identity not in seen:
                    seen.add(node.identity)
                    yield state, node
            if self.when == "always":
                break
        if not seen:
            raise LookupError(f"Expected a baseline match for {selector!r}, found 0")


def _rule(
    selector: LayoutSelector | None,
    code: str,
    name: str,
    measure: Callable[[LayoutNode], _T_co],
    *,
    from_step: int | StepEnum = 0,
    through_step: int | StepEnum | None = None,
    when: _When = "always",
    tolerance: Length | None = DEFAULT_TOLERANCE,
    required: bool = True,
    **filters: Unpack[_LayoutFilters],
) -> StabilityCheck[_T_co]:
    if tolerance is not None:
        validate_tolerance(tolerance)
    if when not in ("always", "present", "visible"):
        raise ValueError(f"Invalid stability presence policy {when!r}")
    resolved = (
        selector_for(selector, filters) if selector is not None or filters else None
    )
    return StabilityCheck(
        code,
        name,
        measure,
        resolved,
        from_step,
        through_step,
        when,
        tolerance,
        required,
    )


def stable(
    selector: LayoutSelector | None = None,
    *,
    measure: Callable[[LayoutNode], _T_co],
    name: str = "Measurement",
    tolerance: Length | None = None,
    **options: Unpack[_Window],
) -> StabilityCheck[_T_co]:
    """Compare custom values exactly unless a length tolerance is supplied."""
    return _rule(
        selector,
        DiagnosticCode.UNSTABLE_VALUE,
        name,
        measure,
        required=False,
        tolerance=tolerance,
        **options,
    )


def for_each(selector: LayoutSelector, *rules: StabilityCheck[object]) -> SlideCheck:
    if not rules or any(rule.selector is not None for rule in rules):
        raise ValueError("for_each requires one or more unbound stability rules")
    bound = tuple(replace(rule, selector=selector, many=True) for rule in rules)

    def check(slide: SlideInspection) -> Iterator[Diagnostic]:
        for rule in bound:
            yield from rule.run(slide)

    return SlideCheck(check)


def stable_position(
    selector: LayoutSelector | None = None,
    *,
    anchor: RelativePoint = RelativePoint.top_left,
    space: Space = "slide",
    **options: Unpack[_Options],
) -> StabilityCheck[Point]:
    return _rule(
        selector,
        DiagnosticCode.UNSTABLE_POSITION,
        "Position",
        lambda n: n.position(anchor, space=space),
        **options,
    )


def stable_bounds(
    selector: LayoutSelector | None = None,
    *,
    kind: BoundsKind = "allocation",
    space: Space = "slide",
    **options: Unpack[_Options],
) -> StabilityCheck[Bounds | None]:
    return _rule(
        selector,
        DiagnosticCode.UNSTABLE_BOUNDS,
        f"{kind.capitalize()} bounds",
        lambda n: n.bounds_in(space, kind=kind),
        **options,
    )


def stable_path(
    selector: LayoutSelector | None = None, **options: Unpack[_Options]
) -> StabilityCheck[PathGeometry | None]:
    return _rule(
        selector, DiagnosticCode.UNSTABLE_PATH, "Path", lambda n: n.path, **options
    )


def stable_anchor(
    name: str, selector: LayoutSelector | None = None, **options: Unpack[_Options]
) -> StabilityCheck[AnchorGeometry | None]:
    return _rule(
        selector,
        DiagnosticCode.UNSTABLE_ANCHOR,
        f"Anchor {name!r}",
        lambda n: n.anchor(name),
        **options,
    )


def stable_fitted_font_size(
    selector: LayoutSelector | None = None, **options: Unpack[_Options]
) -> StabilityCheck[Length | None]:
    return _rule(
        selector,
        DiagnosticCode.UNSTABLE_FITTED_FONT_SIZE,
        "Fitted font size",
        lambda n: n.decisions.font_size,
        **options,
    )


def _fonts(node: LayoutNode) -> tuple[FontSample, ...] | None:
    # Emission order can change without changing which sizes each component uses.
    return (
        tuple(
            sorted(
                (sample for n in node.walk() for sample in n.fonts),
                key=lambda s: s.identity.component,
            )
        )
        or None
    )


def stable_font_size(
    selector: LayoutSelector | None = None, **options: Unpack[_Options]
) -> StabilityCheck[tuple[FontSample, ...] | None]:
    return _rule(
        selector,
        DiagnosticCode.UNSTABLE_FONT_SIZE,
        "Rendered font size",
        _fonts,
        **options,
    )
