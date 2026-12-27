"""Human-readable summaries of placement and measurement evidence."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

from ..fitting import FitCandidate, FontFitDecision, LargestFitDecision
from ..identity import KeySegment, RootSegment, ViewIdentity
from ..layout import AxisSet, ConstraintFailure
from ..sizing import SizeContribution
from ..units import Length, pt

if TYPE_CHECKING:
    from .snapshot import LayoutNode


def _name(identity: ViewIdentity) -> str:
    segment = identity.segments[-1]
    if isinstance(segment, RootSegment):
        return segment.name
    if isinstance(segment, KeySegment):
        return f"{segment.view_type.__name__} {segment.key!r}"
    return f"{segment.view_type.__name__} [{segment.slot}]"


def _value(key: object) -> str:
    return repr(key.value if isinstance(key, Enum) else key)


def _size(value: Length | None) -> str:
    return f"{value.points:g} pt" if value is not None else "unconstrained"


def describe_variants(values: tuple[object, ...]) -> str:
    return " / ".join(f"variant {_value(v)}" for v in values)


def describe_size(item: SizeContribution) -> str:
    if item.variants:
        return describe_variants(item.variants)
    if item.operation == "forward" and item.request is not None:
        if (
            item.inputs
            and not item.request.key
            and item.inputs[0].operation in ("maximum", "sum")
        ):
            return describe_size(item.inputs[0])
        return _name(item.request.identity)
    if item.operation == "maximum":
        names = ", ".join(describe_size(c) for c in item.controlling)
        return f"{_size(item.extent)} from {names}"
    if item.operation == "sum":
        return " + ".join(describe_size(c) for c in item.inputs)
    return f"{_size(item.extent)} {item.label or item.operation}"


def _trial(candidate: FitCandidate[object]) -> str:
    if isinstance(candidate.value, Length):
        return _size(candidate.value)
    if not isinstance(candidate.value, ViewIdentity):
        return _value(candidate.value)
    return f"{_name(candidate.outcome.request.identity)} ({candidate.outcome.phase})"


@dataclass(frozen=True)
class ConstraintDescription:
    """Present a current failure or a limit observed at a different choice."""

    failure: ConstraintFailure
    trial: FitCandidate[object] | None = None

    @property
    def edges(self) -> tuple[tuple[str, Length, Length], ...]:
        c = self.failure
        if c.kind != "containment":
            return ()
        start, end = ("left", "right") if c.axis == "width" else ("top", "bottom")
        far = c.offset + c.required
        return tuple(
            (edge, coordinate, excess)
            for edge, coordinate, excess in (
                (start, c.offset, -1 * c.offset),
                (end, far, far - c.available),
            )
            if excess > pt(0)
        )

    @property
    def source(self) -> str:
        c = self.failure
        if c.variants:
            return describe_variants(c.variants)
        return _name(c.source)

    @property
    def caption(self) -> str:
        c = self.failure
        parts = []
        if self.trial:
            parts.append(
                _size(self.trial.value)
                if isinstance(self.trial.value, Length)
                else self.trial.outcome.phase
            )
        if self.edges:
            parts.extend(
                f"{edge} edge +{_size(excess)}" for edge, _, excess in self.edges
            )
        else:
            parts.append(f"{c.axis} {c.required.points:g} / {c.available.points:g} pt")
        if c.variants:
            parts.append(self.source)
        return " · ".join(parts)

    @property
    def text(self) -> str:
        c = self.failure
        prefix = f"At {_trial(self.trial)}, " if self.trial else "Current placement — "
        if self.edges:
            edges = ", ".join(
                f"{edge} edge at {_size(position)} exceeds the frame by {_size(excess)}"
                for edge, position, excess in self.edges
            )
            return f"{prefix}{self.source} {edges}."
        owner = f" in {_name(c.owner)}" if c.owner != c.source else ""
        if any(step.operation == "sum" for step in c.path):
            return f"{prefix}{_name(c.owner)} needs {_size(c.required)} of {c.axis} including {describe_size(c.path[0])}, {_size(c.available)} available."
        return f"{prefix}{self.source} needs {_size(c.required)} of {c.axis}, {_size(c.available)} available{owner}."


def descriptions(node: LayoutNode) -> Iterator[ConstraintDescription]:
    for cause in node.constraints:
        yield ConstraintDescription(cause)
    fit = node.fit
    if fit:
        limit = fit.limiting_candidate
        if limit and limit is not fit.selected:
            for cause in limit.constraints:
                yield ConstraintDescription(cause, limit)


def explain(node: LayoutNode) -> str:
    box = node.geometry.bounds
    required = node.geometry.fitting_bounds
    lines = [_name(node.identity)]
    if node.proposal:
        lines.append(
            f"Available {_size(node.proposal.width)} × {_size(node.proposal.height)}"
        )
    lines.append(
        f"Allocated {_size(box.width)} × {_size(box.height)}, required {_size(required.width)} × {_size(required.height)}"
    )
    decisions = node.decisions
    if decisions.has_variant:
        lines.append(f"Selected variant {_value(decisions.variant)}")
    fit = node.fit
    if fit:
        mask = AxisSet.of(fit.axes)
        axes = (
            "both axes"
            if mask.width and mask.height
            else "width"
            if mask.width
            else "height"
        )
        policy = f"first-fit on {axes}"
        if isinstance(fit, LargestFitDecision):
            policy = f"{fit.strategy} on {axes}"
        if isinstance(fit, FontFitDecision):
            policy = f"{fit.strategy} on {axes} from {_size(fit.sizes[0])} to {_size(fit.sizes[-1])}"
        lines.append(f"Selected {_trial(fit.selected)} using {policy}")
        trials = []
        for c in fit.candidates:
            status = "fits" if c.fits else "rejected"
            if c is fit.selected:
                status = "selected" if c.fits else "selected with overflow"
            trials.append(f"{_trial(c)} {status}")
        lines.append("Tried " + ", ".join(trials))
    else:
        if decisions.font_size is not None:
            lines.append(f"Font size {_size(decisions.font_size)}")
        for alternative in decisions.alternatives:
            lines.append(f"Selected {_name(alternative)}")
    if node.measurement is None:
        lines.append(
            "No measurement was requested."
            if node.proposal is None
            else "Use inspect(trace=True) for measurement history."
        )
    elif node.measurement.result.sizing:
        sizing = node.measurement.result.sizing
        for dimension in (sizing.width, sizing.height):
            lines.append(
                f"{dimension.axis.capitalize()} set by {describe_size(dimension)}"
            )

    lines.extend(d.text for d in descriptions(node))
    return "\n".join(lines)
