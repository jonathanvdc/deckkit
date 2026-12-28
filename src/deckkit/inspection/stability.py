"""Opt-in rules that compare measurements against a fixed build baseline."""

from __future__ import annotations

import reprlib
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from enum import Enum
from typing import TYPE_CHECKING, Generic, NamedTuple, TypeVar, Union, overload

from typing_extensions import Unpack

from ..animation import StepEnum
from ..geometry import Bounds, PathGeometry, Point, RelativePoint
from ..identity import ViewIdentity
from ..layout import AnchorGeometry, ConnectorTargets
from ..units import Length
from ._explanation import describe_target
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
from .queries import LayoutSelector, optional_selector_for
from .snapshot import BoundsKind, FontSample, FontSizeSample, LayoutNode, Space

if TYPE_CHECKING:
    from .report import SceneInspection, SlideInspection

_T_co = TypeVar("_T_co", covariant=True)
_Metric = Union[
    Length,
    Point,
    Bounds,
    PathGeometry,
    AnchorGeometry,
    ConnectorTargets,
    FontSizeSample,
    tuple["_Metric", ...],
    None,
]
_M = TypeVar("_M", bound=_Metric)


class PortContacts(NamedTuple):
    """Connector targets and untrimmed contact points in slide coordinates."""

    targets: ConnectorTargets
    source: Point
    target: Point


class StabilityFailure(str, Enum):
    MISSING_PLACEMENT = "missing-placement"
    MISSING_MEASUREMENT = "missing-measurement"
    CHANGED_PARENT = "changed-parent"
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

    def message(self, name: str) -> str:
        baseline = f"step {self.baseline_step}"
        if self.reason is StabilityFailure.CHANGED_PARENT:
            return f"{name} is relative to a different parent than at {baseline}"
        if self.reason is StabilityFailure.CHANGED_IDENTITY:
            return f"{name} cannot be compared because the placement from {baseline} was replaced"
        if self.reason is StabilityFailure.MISSING_PLACEMENT:
            return f"The placement measured for {name} at {baseline} is missing"
        if self.reason is StabilityFailure.MISSING_MEASUREMENT:
            return f"{name} was available at {baseline} and is now unavailable"
        change = _describe(self.before, self.after, self.tolerance)
        result = f"{name} {change} relative to {baseline}."
        if self.tolerance is not None:
            result += f" Allowed deviation is {self.tolerance.points:g} pt."
        return result

    def grouping(self, name: str) -> tuple[str, object]:
        try:
            hash(self)
        except TypeError:
            # User measurements may be arbitrary, unhashable objects.
            return (name, repr(self))
        return (name, self)


def _describe(a: object, b: object, tolerance: Length | None) -> str:
    if a is None or b is None:
        return "became unavailable" if b is None else "became available"
    if isinstance(a, PortContacts) and isinstance(b, PortContacts):
        changes = []
        for end, previous, current, start, finish in (
            ("source", a.targets.start, b.targets.start, a.source, b.source),
            ("target", a.targets.end, b.targets.end, a.target, b.target),
        ):
            if previous != current:
                changes.append(
                    f"{end} changed from {describe_target(previous)} to {describe_target(current)}"
                )
            elif _changed(start, finish, tolerance):
                changes.append(f"{end} " + _describe(start, finish, tolerance))
        return " and ".join(changes)
    if isinstance(a, Point) and isinstance(b, Point):
        distances = []
        for d, positive, negative in (
            (b.x - a.x, "right", "left"),
            (b.y - a.y, "down", "up"),
        ):
            if abs(d.points) > (tolerance.points if tolerance else 0):
                distances.append(
                    f"{abs(d.points):g} pt {positive if d.points > 0 else negative}"
                )
        return "moved " + " and ".join(distances)
    if isinstance(a, Length) and isinstance(b, Length):
        return f"changed from {a.points:g} pt to {b.points:g} pt"
    if isinstance(a, Bounds) and isinstance(b, Bounds):

        def box(value: Bounds) -> str:
            return f"{value.width.points:g} × {value.height.points:g} pt at ({value.x.points:g}, {value.y.points:g})"

        return f"changed from {box(a)} to {box(b)}"
    if isinstance(a, AnchorGeometry) and isinstance(b, AnchorGeometry):
        if a.visible != b.visible:
            return "became visible" if b.visible else "became hidden"
        if a.path and b.path:
            return _describe(a.path, b.path, tolerance)
        if a.bounds != b.bounds:
            return _describe(a.bounds, b.bounds, tolerance)
    if isinstance(a, PathGeometry) and isinstance(b, PathGeometry):
        if len(a.points) != len(b.points):
            return f"changed from {len(a.points)} to {len(b.points)} vertices"
        for i, (old, new) in enumerate(zip(a.points, b.points), 1):
            if _changed(old, new, tolerance):
                return f"vertex {i} " + _describe(old, new, tolerance)
    if isinstance(a, FontSizeSample) and isinstance(b, FontSizeSample):
        if a.identity != b.identity:
            return "has a different set of text runs"
        if _changed(a.size, b.size, tolerance):
            return _describe(a.size, b.size, tolerance)
        if isinstance(a, FontSample) and isinstance(b, FontSample):
            if a.resolved != b.resolved:
                before, after = a.resolved, b.resolved
                if before.preferred_family != after.preferred_family:
                    return f"changed from {before.preferred_family} to {after.preferred_family}"
                if before.style != after.style:
                    return f"changed from {before.style} to {after.style}"
                return "uses a different resolved font"
            if a.requested != b.requested:
                return "requests a different font"
            if a.text != b.text:
                return _describe(a.text, b.text, None)
    if isinstance(a, tuple) and isinstance(b, tuple):
        if len(a) != len(b):
            if all(isinstance(s, FontSizeSample) for s in (*a, *b)):
                return "has a different set of text runs"
            return f"changed from {len(a)} to {len(b)} items"
        for old, new in zip(a, b):
            if _changed(old, new, tolerance):
                return _describe(old, new, tolerance)
    return f"changed from {reprlib.repr(a)} to {reprlib.repr(b)}"


def _changed(a: object, b: object, tolerance: Length | None) -> bool:
    if tolerance is None:
        return a != b
    if a is None or b is None:
        return a is not b
    if isinstance(a, Length) and isinstance(b, Length):
        return differs(a, b, tolerance)
    if isinstance(a, Point) and isinstance(b, Point):
        return differs(a.x, b.x, tolerance) or differs(a.y, b.y, tolerance)
    if isinstance(a, Bounds) and isinstance(b, Bounds):
        return bounds_changed(a, b, tolerance)
    if isinstance(a, PathGeometry) and isinstance(b, PathGeometry):
        return path_changed(a, b, tolerance)
    if isinstance(a, ConnectorTargets) and isinstance(b, ConnectorTargets):
        return a != b
    if isinstance(a, AnchorGeometry) and isinstance(b, AnchorGeometry):
        return anchor_changed(a, b, tolerance)
    if isinstance(a, tuple) and isinstance(b, tuple):
        return len(a) != len(b) or any(_changed(x, y, tolerance) for x, y in zip(a, b))
    if isinstance(a, FontSizeSample) and isinstance(b, FontSizeSample):
        # Full font samples carry additional exact evidence beyond the size.
        return differs(a.size, b.size, tolerance) or replace(a, size=b.size) != b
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
    parent_relative: bool = False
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
                elif self.parent_relative and baseline.layout.parent_identity(
                    target
                ) != state.layout.parent_identity(node):
                    reason = StabilityFailure.CHANGED_PARENT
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
                    details.message(self.name),
                    details,
                    group_key=details.grouping(self.name),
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
        if not seen and not self.many:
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
    parent_relative: bool = False,
    **filters: Unpack[_LayoutFilters],
) -> StabilityCheck[_T_co]:
    if tolerance is not None:
        validate_tolerance(tolerance)
    if when not in ("always", "present", "visible"):
        raise ValueError(f"Invalid stability presence policy {when!r}")
    resolved = optional_selector_for(selector, filters)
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
        parent_relative=parent_relative,
    )


@overload
def stable(
    selector: LayoutSelector | None = None,
    *,
    measure: Callable[[LayoutNode], _M],
    name: str = "Measurement",
    tolerance: Length | None,
    **options: Unpack[_Window],
) -> StabilityCheck[_M]: ...


@overload
def stable(
    selector: LayoutSelector | None = None,
    *,
    measure: Callable[[LayoutNode], _T_co],
    name: str = "Measurement",
    tolerance: None = None,
    **options: Unpack[_Window],
) -> StabilityCheck[_T_co]: ...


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
        parent_relative=space == "parent",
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
        parent_relative=space == "parent",
        **options,
    )


def stable_ports(
    selector: LayoutSelector | None = None, **options: Unpack[_Options]
) -> StabilityCheck[PortContacts | None]:
    """Compare endpoint identities and untrimmed contacts, allowing the route to change."""

    def contacts(node: LayoutNode) -> PortContacts | None:
        targets = node.exports.targets
        start, end = node.anchor("start"), node.anchor("end")
        if targets is None or start is None or end is None:
            return None
        return PortContacts(targets, start.bounds.center, end.bounds.center)

    return _rule(
        selector, DiagnosticCode.UNSTABLE_PORTS, "Connector", contacts, **options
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


def _fonts(node: LayoutNode) -> tuple[FontSizeSample, ...] | None:
    # Emission order can change without changing which sizes each component uses.
    return (
        tuple(
            sorted(
                (FontSizeSample(f.identity, f.size) for f in node.font_samples()),
                key=lambda s: s.identity.component,
            )
        )
        or None
    )


def stable_font_size(
    selector: LayoutSelector | None = None, **options: Unpack[_Options]
) -> StabilityCheck[tuple[FontSizeSample, ...] | None]:
    return _rule(
        selector,
        DiagnosticCode.UNSTABLE_FONT_SIZE,
        "Rendered font size",
        _fonts,
        **options,
    )
