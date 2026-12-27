"""Human-readable summaries of placement and measurement evidence."""

from __future__ import annotations

from enum import Enum
from typing import TYPE_CHECKING

from ..fitting import FitCandidate, FontFitDecision
from ..identity import KeySegment, RootSegment, ViewIdentity
from ..layout import AxisSet
from ..sizing import SizeContribution
from ..units import Length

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
        return _name(item.request.identity)
    if item.operation == "maximum":
        return ", ".join(describe_size(c) for c in item.controlling)
    if item.operation == "sum":
        return " + ".join(describe_size(c) for c in item.inputs)
    return f"{_size(item.extent)} {item.label or item.operation}"


def _trial(candidate: FitCandidate[object]) -> str:
    if isinstance(candidate.value, Length):
        return _size(candidate.value)
    return f"{_name(candidate.outcome.request.identity)} ({candidate.outcome.phase})"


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
        lines.append("Use inspect(trace=True) for measurement history.")
    elif node.measurement.result.sizing:
        sizing = node.measurement.result.sizing
        for dimension in (sizing.width, sizing.height):
            lines.append(
                f"{dimension.axis.capitalize()} set by {describe_size(dimension)}"
            )

    limit = fit.limiting_candidate if fit else None
    trial_prefix = (
        f"At {_trial(limit)}, " if limit and isinstance(limit.value, Length) else ""
    )
    limits = fit.limiting_constraints if fit and limit is not fit.selected else ()
    for constraint in (*node.constraints, *limits):
        prefix = trial_prefix if any(constraint is c for c in limits) else ""
        source = (
            describe_variants(constraint.variants)
            if constraint.variants
            else _name(constraint.source)
        )
        offset = (
            f" at offset {_size(constraint.offset)}" if constraint.offset.points else ""
        )
        owner = (
            f" in {_name(constraint.owner)}"
            if constraint.owner != constraint.source
            else ""
        )
        lines.append(
            f"{prefix}{source} needs {_size(constraint.required)} of {constraint.axis}{offset}, {_size(constraint.available)} available{owner}."
        )
    return "\n".join(lines)
