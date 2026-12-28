"""Human-readable summaries of placement and measurement evidence."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

from .._font_fitting import FontFitDecision
from .._selection import slide_address
from ..fitting import AlternativeFitDecision, FitCandidate, LargestFitDecision
from ..identity import KeySegment, RootSegment, ViewIdentity
from ..layout import (
    DIMENSIONS,
    AnchorTarget,
    AxisSet,
    ConstraintFailure,
    ExportedAnchor,
)
from ..layout.policies import GridDecisions
from ..layout.provenance import SizeExpression
from ..units import Length, exceeds, matches, pt

if TYPE_CHECKING:
    from .comparison import BuildComparison
    from .report import SceneInspection
    from .snapshot import LayoutNode, LayoutSnapshot


def _name(identity: ViewIdentity) -> str:
    segment = identity.segments[-1]
    if isinstance(segment, RootSegment):
        return segment.name
    if isinstance(segment, KeySegment):
        return f"{segment.view_type.__name__} {segment.key!r}"
    return f"{segment.view_type.__name__} [{segment.slot}]"


def _scoped_name(identity: ViewIdentity) -> str:
    """Include the enclosing key even for a repeated keyed leaf."""
    name = _name(identity)
    for segment in reversed(identity.segments[:-1]):
        if isinstance(segment, KeySegment):
            return f"{name} in {segment.key!r}"
    return name


def describe_target(target: AnchorTarget) -> str:
    """A scoped placement name, including its exported anchor when present."""
    if isinstance(target, ExportedAnchor):
        return f"anchor {target.name!r} on {_scoped_name(target.owner)}"
    return _scoped_name(target)


def _value(key: object) -> str:
    return repr(key.value if isinstance(key, Enum) else key)


def _size(value: Length | None) -> str:
    return f"{value.points:g} pt" if value is not None else "unconstrained"


def describe_variants(values: tuple[object, ...]) -> str:
    return " / ".join(f"variant {_value(v)}" for v in values)


def _term_key(item: SizeExpression) -> object:
    # The same measured child may tie itself in minimum and ideal probes,
    # including after adding the same cell padding.
    if item.request:
        return (item.request.identity, item.extent, item.variants)
    if item.operation == "fixed":
        return (item.label, item.extent)
    if item.operation == "sum" and all(
        i.request or i.operation == "fixed" for i in item.inputs
    ):
        return (item.label, tuple(_term_key(i) for i in item.inputs), item.variants)
    return item


def _distinct_extrema(part: SizeExpression) -> tuple[SizeExpression, ...]:
    # A second pass over the same children can tie the first maximum.
    winners: dict[object, SizeExpression] = {}
    expanded = set()
    pending = list(part.controlling)
    while pending:
        winner = pending.pop()
        if winner in expanded:
            continue
        expanded.add(winner)
        if winner.operation == part.operation and not winner.variants:
            pending.extend(winner.controlling)
        else:
            winners.setdefault(_term_key(winner), winner)
    return tuple(reversed(winners.values()))


def _visible_term(part: SizeExpression) -> SizeExpression:
    """Skip transparent wrappers before charging the explanation budget."""
    while not part.variants:
        if part.operation in ("maximum", "minimum"):
            unique = _distinct_extrema(part)
            if len(unique) != 1:
                break
            part = unique[0]
        elif (
            part.operation == "forward"
            and part.request is not None
            and part.request.key is None
            and part.inputs
            and part.inputs[0].operation in ("maximum", "minimum", "sum")
        ):
            part = part.inputs[0]
        else:
            break
    return part


def describe_size(item: SizeExpression) -> str:
    """Show a compact calculation, stopping at named views and variants."""
    budget = 32

    def join(
        items: tuple[SizeExpression, ...], separator: str, nested: bool = False
    ) -> str:
        parts = []
        for entry in items:
            if budget <= 0:
                parts.append("…")
                break
            parts.append(term(entry, nested))
        return separator.join(parts)

    def term(part: SizeExpression, nested: bool = False) -> str:
        nonlocal budget
        budget -= 1
        part = _visible_term(part)
        size = _size(part.extent)
        if budget <= 0:
            return size
        op, inputs = part.operation, part.inputs
        if part.variants:
            return f"{size} {describe_variants(part.variants)}"
        if op == "forward" and part.request is not None:
            identity = part.request.identity
            name = _name(identity)
            if len(identity.segments) > 1 and isinstance(
                identity.segments[-2], KeySegment
            ):
                name += f" in {identity.segments[-2].key!r}"
            return f"{size} {name}"
        if op in ("sum", "difference", "multiply", "divide") and part.label:
            return f"{size} {part.label}"
        if op == "clamp" and inputs:
            if part.controlling:
                return term(inputs[0], nested)
            return f"{size} {part.label or 'limit'} (clamped from {term(inputs[0])})"
        if op == "interpolate" and part.factor is not None:
            lower, upper, at, _, _ = inputs
            return f"{size} ({part.factor:.1%} from {term(lower)} to {term(upper)} at {term(at)})"
        if op in ("multiply", "divide") and inputs and part.factor is not None:
            if part.factor == 1:
                return term(inputs[0], nested)
            operator = "×" if op == "multiply" else "÷"
            formula = f"{term(inputs[0], True)} {operator} {part.factor:g}"
        elif op in ("maximum", "minimum") and inputs:
            unique = _distinct_extrema(part)
            return f"{op}({join(unique, ', ')})"
        elif op in ("sum", "difference") and inputs:
            operator = " + " if op == "sum" else " − "
            formula = join(inputs, operator, True)
        elif op == "transform" and inputs:
            return f"{size} {part.label or op} of " + join(inputs, ", ")
        else:
            return f"{size} {part.label or op}"
        return f"({formula})" if nested else formula

    return term(item)


def _trial(candidate: FitCandidate[object]) -> str:
    if isinstance(candidate.value, Length):
        label = _size(candidate.value)
    elif isinstance(candidate.value, ViewIdentity):
        label = _name(candidate.value)
    else:
        label = _value(candidate.value)
    if len(candidate.probes) == 1 and not isinstance(candidate.value, ViewIdentity):
        return label
    phases = " → ".join(probe.phase for probe in candidate.probes)
    return f"{label} ({phases})"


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
            if exceeds(excess, pt(0))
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

    def explain(self, node: LayoutNode) -> str:
        """Pair the local comparison with its enclosing offer when comparable."""
        c = self.failure
        text = self.text
        if c.variants:
            text += f" Variant source is {_scoped_name(c.source)}."
        if (
            node.proposal is None
            or c.available_source is None
            or c.contribution != AxisSet.of(c.axis)
        ):
            return text
        outer = node.proposal.length(c.axis)
        if outer is None or matches(outer, c.available):
            return text
        return f"{text} {_scoped_name(c.owner)} has a local {c.axis} limit of {_size(c.available)}. The enclosing offer is {_size(outer)}."

    @property
    def text(self) -> str:
        c = self.failure
        prefix = f"At {_trial(self.trial)}, " if self.trial else "Current placement — "
        message = prefix + self._comparison()
        if c.kind == "exception":
            message += " Measurement failed before the fit test."
        if c.reason:
            message += f" {c.reason.rstrip('.')}."
        if c.contribution and c.contribution != AxisSet.of(c.axis):
            axes = " and ".join(axis for axis in DIMENSIONS if c.contribution.on(axis))
            message += f" This limits {axes} in the enclosing layout."
        return message

    def _comparison(self) -> str:
        c = self.failure
        owner = f" in {_name(c.owner)}" if c.owner != c.source else ""
        if self.edges:
            edges = ", ".join(
                f"{edge} edge at {_size(position)} exceeds the frame by {_size(excess)}"
                for edge, position, excess in self.edges
            )
            return f"{self.source} {edges}{owner}."
        source, detail = self.source, ""
        # A transformed or composite demand belongs to the enclosing view.
        # The contributing child may be smaller, or measured on another axis.
        if any(
            step.operation == "sum"
            or step.axis != c.axis
            or not matches(step.extent, c.required)
            for step in c.path
        ):
            source, owner = _name(c.owner), ""
            detail = f" including {describe_size(c.path[0])}"
            if c.variants:
                detail += f" for {self.source}"
        excess = (
            f" ({_size(c.required - c.available)} over)"
            if exceeds(c.required, c.available)
            else ""
        )
        return f"{source} needs {_size(c.required)} of {c.axis}{detail}, {_size(c.available)} available{owner}{excess}."


def descriptions(
    node: LayoutNode, *, local: bool = False
) -> Iterator[ConstraintDescription]:
    for cause in node.local_constraints if local else node.constraints:
        yield ConstraintDescription(cause)
    fit = node.fit
    if fit:
        limit = fit.limiting_candidate
        if limit:
            # A wrapping layout can test a candidate against a narrower offer
            # than the one it eventually receives. Only suppress a selected
            # failure if the same comparison already appears in the placement.
            reported = (
                {_comparison_key(c) for c in node.constraints}
                if limit is fit.selected
                else set()
            )
            for cause in limit.constraints:
                if _comparison_key(cause) not in reported:
                    yield ConstraintDescription(cause, limit)


def _comparison_key(c: ConstraintFailure) -> tuple[object, ...]:
    return (
        c.kind,
        c.axis,
        c.available,
        c.required,
        c.offset,
        c.variants,
        c.reason,
        c.contribution,
    )


def _count(n: int, unit: str) -> str:
    return f"{n} {unit}" if n == 1 else f"{n} {unit}s"


def explain(node: LayoutNode, layout: LayoutSnapshot | None = None) -> str:
    trace = layout.trace if layout is not None else None
    box = node.geometry.bounds
    required = node.geometry.fitting_bounds
    lines = [_name(node.identity)]
    if node.hidden:
        lines.append("Hidden in this build.")
    if node.proposal:
        lines.append(
            f"Available {_size(node.proposal.length('width'))} × {_size(node.proposal.length('height'))}"
        )
        for axis in DIMENSIONS:
            source = node.proposal.source(axis)
            if source:
                lines.append(f"Available {axis} from {describe_size(source)}")
    lines.append(
        f"Allocated {_size(box.width)} × {_size(box.height)}, required {_size(required.width)} × {_size(required.height)}"
    )
    decisions = node.decisions
    if isinstance(decisions, GridDecisions):
        if decisions.initial_height is not None:
            outcome = (
                "Kept"
                if decisions.initial_widths == decisions.column_widths
                else "Redistributed"
            )
            widths = ", ".join(map(_size, decisions.initial_widths))
            lines.append(
                f"{outcome} initial column widths {widths} after measuring {_size(decisions.initial_height)} of height."
            )
        lines.append("Column widths " + ", ".join(map(_size, decisions.column_widths)))
        lines.append("Row heights " + ", ".join(map(_size, decisions.row_heights)))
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
        policy = ""
        if isinstance(fit, AlternativeFitDecision):
            policy = " using first-fit"
        elif isinstance(fit, LargestFitDecision):
            policy = f" using {fit.strategy}"
        labels = [_trial(c) for c in fit.candidates]
        counts = Counter(labels)
        labels = [
            f"#{index} {label}" if counts[label] > 1 else label
            for index, label in enumerate(labels, 1)
        ]
        result = f"Selected {labels[fit.selected_index]}{policy} on {axes}"
        if isinstance(fit, FontFitDecision):
            result += f" from {_size(fit.sizes[0])} to {_size(fit.sizes[-1])}"
        lines.append(result)
        trials = []
        for label, c in zip(labels, fit.candidates):
            status = "fits" if c.fits else "rejected"
            if c is fit.selected:
                status = "selected" if c.fits else "selected with overflow"
            trials.append(f"{label} {status}")
        lines.append("Tried " + ", ".join(trials))
        probes = sum(len(c.probes) for c in fit.candidates)
        lines.append(f"{_count(len(trials), 'candidate')}, {_count(probes, 'probe')}.")
    else:
        if decisions.font_size is not None:
            lines.append(f"Font size {_size(decisions.font_size)}")
        for alternative in decisions.alternatives:
            lines.append(f"Selected {_name(alternative)}")
    if node.measurement is None:
        if node.proposal is None:
            lines.append("No measurement was requested.")
        elif trace is not None or node.proposal.traced:
            lines.append("This placement has no linked measurement request.")
        else:
            lines.append("Use inspect(trace=True) for measurement history.")
    if node.sizing:
        sizing = node.sizing
        for dimension in (sizing.width, sizing.height):
            lines.append(
                f"{dimension.axis.capitalize()} set by {describe_size(dimension)}"
            )

    lines.extend(d.explain(node) for d in descriptions(node))
    if layout is not None and trace is not None:
        ancestor = layout.parent(node)
        while ancestor is not None:
            parent = ancestor.measurement
            if parent is not None and parent.cached_from is not None:
                lines.append(
                    f"Ancestor {_name(ancestor.identity)} reused measurement #{parent.cached_from} at request #{parent.index}."
                )
                break
            ancestor = layout.parent(ancestor)
    if trace is not None and node.measurement is not None:
        request = node.measurement
        if request.cached_from is not None:
            lines.append(f"Reused measurement #{request.cached_from}.")
        work = trace.descendant_stats(request)
        lines.append(
            f"Measurement #{request.index} issued {_count(work.requests, 'nested measurement request')} with {_count(work.cache_hits, 'cache hit')}."
        )
    return "\n".join(lines)


def describe_comparison(diff: BuildComparison) -> str:
    before, after = diff.before, diff.after
    same = before.location == after.location

    def slide(scene: SceneInspection) -> str:
        loc = scene.location
        return slide_address(loc.number, loc.key, None if same else loc.label)

    source, destination = slide(before), slide(after)
    if not same and source == destination:

        def section(scene: SceneInspection) -> str:
            info = scene.location.section
            if not info:
                return ""
            return f" in section {info.number} ({info.title!r})" + (
                f" [{info.key!r}]" if info.key else ""
            )

        source += section(before)
        destination += section(after)
    target = "" if same else f"{destination}, "
    lines = [
        f"{source}, step {before.step} → {target}step {after.step}",
        f"{len(diff.inserted)} inserted, {len(diff.removed)} removed.",
    ]
    if diff.matched:
        lines.append(f"{len(diff.matched)} matched, {len(diff.changed)} changed.")
    for kind, count in diff.change_counts.items():
        if count:
            unit = "placement" if count == 1 else "placements"
            label = kind.value.replace("-", " ").capitalize()
            lines.append(f"{label} changed on {count} {unit}.")
    return "\n".join(lines)
