"""Optional, immutable derivations of local fitting extents."""

from __future__ import annotations

from collections.abc import Hashable, Iterator
from dataclasses import dataclass, field, replace
from functools import cached_property
from typing import TYPE_CHECKING, Literal

from ..units import Length

if TYPE_CHECKING:
    from .axes import Dimension
    from .constraints import ConstraintFailure
    from .evidence import MeasurementRequest
    from .proposals import ProposedSize


class ProposalBinding:
    """Resolve one symbolic calculation in the context of one concrete offer.

    A derived expression keeps its template and this binding. Only callers
    inspecting its inputs force the next layer of the graph.
    """

    def __init__(self, proposal: ProposedSize):
        self._width = proposal.source("width")
        self._height = proposal.source("height")
        self.symbolic = any(d and d._has_parameter for d in (self._width, self._height))
        self._memo: dict[SizeExpression, SizeExpression] = {}

    def resolve(self, expr: SizeExpression) -> SizeExpression:
        if not expr._has_parameter:
            return expr
        if expr.operation == "proposal":
            source = self._width if expr.axis == "width" else self._height
            return source or expr
        if expr not in self._memo:
            self._memo[expr] = replace(expr, _operands=_BoundInputs(self, expr))
        return self._memo[expr]

    def sizing(self, sizing: SizeDerivation) -> SizeDerivation:
        width, height = self.resolve(sizing.width), self.resolve(sizing.height)
        if width is sizing.width and height is sizing.height:
            return sizing
        return SizeDerivation(width, height)


@dataclass(frozen=True)
class _BoundInputs:
    binding: ProposalBinding
    template: SizeExpression


@dataclass(frozen=True, eq=False)
class SizeExpression:
    """A dimension and the inputs used by the policy to derive it."""

    axis: Dimension
    extent: Length
    operation: Literal[
        "forward",
        "maximum",
        "sum",
        "fixed",
        "clamp",
        "transform",
        "minimum",
        "interpolate",
        "multiply",
        "divide",
        "difference",
        "proposal",
    ]
    _operands: tuple[SizeExpression, ...] | _BoundInputs = field(default=(), repr=False)
    label: str | None = None
    request: MeasurementRequest | None = field(default=None, repr=False)
    variants: tuple[Hashable, ...] = ()
    factor: float | None = None
    limits: tuple[Length | None, Length | None] | None = None

    _has_parameter: bool = field(init=False, compare=False, repr=False)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "_has_parameter",
            self._operands.binding.symbolic
            if isinstance(self._operands, _BoundInputs)
            else self.operation == "proposal"
            or any(i._has_parameter for i in self._operands),
        )

    @cached_property
    def inputs(self) -> tuple[SizeExpression, ...]:
        raw = self._operands
        if isinstance(raw, _BoundInputs):
            return tuple(raw.binding.resolve(i) for i in raw.template.inputs)
        return raw

    @property
    def controlling(self) -> tuple[SizeExpression, ...]:
        if self.operation in ("maximum", "minimum"):
            return tuple(i for i in self.inputs if i.extent == self.extent)
        if (
            self.operation == "clamp"
            and self.inputs
            and self.inputs[0].extent != self.extent
        ):
            return ()
        return self.inputs

    def paths(self) -> Iterator[tuple[SizeExpression, ...]]:
        """Attribute each contributing computation once per axis and variant."""
        return self._paths(expand_totals=False)

    def _paths(self, *, expand_totals: bool) -> Iterator[tuple[SizeExpression, ...]]:
        stack: list[
            tuple[SizeExpression, tuple[SizeExpression, ...], tuple[Hashable, ...]]
        ] = [(self, (), ())]
        visited: set[tuple[object, Dimension, tuple[Hashable, ...]]] = set()
        while stack:
            current, prefix, variants = stack.pop()
            variants = (*variants, *current.variants)
            origin = current.request.result.origin if current.request else current
            key = (origin, current.axis, variants)
            if key in visited:
                continue
            visited.add(key)
            path = (*prefix, current)
            inputs = current.controlling
            if current.operation == "sum":
                inputs = tuple(
                    i for i in inputs if i.operation != "fixed" or not i.label
                )
            if not inputs or (
                not expand_totals
                and len(inputs) > 1
                and current.operation not in ("maximum", "minimum")
            ):
                yield path
            else:
                stack.extend((child, path, variants) for child in reversed(inputs))

    @cached_property
    def _shared_variants(self) -> tuple[Hashable, ...]:
        """Branches shared by all terms of a total, scoped by occurrence.

        A projection can combine two dimensions from one variant. An additive
        layout can just as easily combine unrelated variants with the same key.
        Keep the total as the cause in both cases.
        """
        common: list[tuple[object, Hashable]] | None = None
        for path in self._paths(expand_totals=True):
            branches: list[tuple[object, Hashable]] = [
                (step.request.identity if step.request else step, key)
                for step in path[1:]
                for key in step.variants
            ]
            if common is None:
                common = branches
            else:
                for i, branch in enumerate(common):
                    if i >= len(branches) or branch != branches[i]:
                        del common[i:]
                        break
            if not common:
                return ()
        return tuple(key for _, key in common or ())

    def attribute(self, cause: ConstraintFailure) -> Iterator[ConstraintFailure]:
        seen = set()
        for path in self.paths():
            sources = [step.request for step in path if step.request is not None]
            named = [s for s in sources if s.key is not None]
            source = (named or sources)[-1].identity if sources else cause.source
            variants = tuple(v for step in path for v in step.variants)
            if len(path[-1].inputs) > 1:
                variants += path[-1]._shared_variants
            # Separate passes may measure the same contributor under different offers.
            key = (source, variants, path[-1].axis)
            if key in seen:
                continue
            seen.add(key)
            yield replace(
                cause, source=source, path=path, variants=(*cause.variants, *variants)
            )


@dataclass(frozen=True)
class SizeDerivation:
    width: SizeExpression
    height: SizeExpression

    def dimension(self, axis: Dimension) -> SizeExpression:
        return self.width if axis == "width" else self.height
