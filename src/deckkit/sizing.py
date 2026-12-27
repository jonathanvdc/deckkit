"""Optional, immutable derivations of local fitting extents."""

from __future__ import annotations

from collections.abc import Hashable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from functools import cached_property
from typing import TYPE_CHECKING, Literal

from .geometry import Bounds, RelativePoint, Transform, _components
from .units import Length, pt, require_length

if TYPE_CHECKING:
    from .fitting import FitDecision
    from .inspection.trace import MeasurementRequest
    from .layout import (
        ConstraintFailure,
        Dimension,
        FitAssessment,
        LayoutGeometry,
        LayoutViolation,
        ProposedSize,
    )


class Binding:
    """Resolve one symbolic calculation in the context of one concrete offer.

    A derived expression keeps its template and this binding. Only callers
    inspecting its inputs force the next layer of the graph.
    """

    def __init__(self, proposal: ProposedSize):
        self._width = proposal.source("width")
        self._height = proposal.source("height")
        self.symbolic = any(d and d._has_parameter for d in (self._width, self._height))
        self._memo: dict[SizeContribution, SizeContribution] = {}

    def resolve(self, expr: SizeContribution) -> SizeContribution:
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

    def dimension(self, d: LayoutDimension) -> LayoutDimension:
        if d.source is None or not d.source._has_parameter:
            return d
        return replace(d, source=self.resolve(d.source))

    def geometry(self, geometry: LayoutGeometry) -> LayoutGeometry:
        return geometry.map_rectangles(
            lambda rect: LayoutRect(
                self.dimension(rect.x),
                self.dimension(rect.y),
                self.dimension(rect.width),
                self.dimension(rect.height),
            )
        )

    def violation(self, violation: LayoutViolation) -> LayoutViolation:
        return replace(
            violation,
            sizing=self.sizing(violation.sizing) if violation.sizing else None,
            available_sizing=self.sizing(violation.available_sizing)
            if violation.available_sizing
            else None,
        )

    def failure(self, failure: ConstraintFailure) -> ConstraintFailure:
        return replace(
            failure,
            required_source=self.resolve(failure.required_source)
            if failure.required_source
            else None,
            available_source=self.resolve(failure.available_source)
            if failure.available_source
            else None,
        )

    def assessment(self, assessment: FitAssessment) -> FitAssessment:
        if not assessment.failures:
            return assessment
        return replace(
            assessment, failures=tuple(self.failure(c) for c in assessment.failures)
        )

    def decision(self, decision: FitDecision[object]) -> FitDecision[object]:
        return replace(
            decision,
            candidates=tuple(
                replace(
                    c,
                    probes=tuple(
                        replace(p, assessment=self.assessment(p.assessment))
                        for p in c.probes
                    ),
                )
                for c in decision.candidates
            ),
        )


@dataclass(frozen=True)
class _BoundInputs:
    binding: Binding
    template: SizeContribution


@dataclass(frozen=True, eq=False)
class SizeContribution:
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
        "multiply",
        "divide",
        "difference",
        "proposal",
    ]
    _operands: tuple[SizeContribution, ...] | _BoundInputs = field(
        default=(), repr=False
    )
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
    def inputs(self) -> tuple[SizeContribution, ...]:
        raw = self._operands
        if isinstance(raw, _BoundInputs):
            return tuple(raw.binding.resolve(i) for i in raw.template.inputs)
        return raw

    @property
    def controlling(self) -> tuple[SizeContribution, ...]:
        if self.operation in ("maximum", "minimum"):
            return tuple(i for i in self.inputs if i.extent == self.extent)
        if (
            self.operation == "clamp"
            and self.inputs
            and self.inputs[0].extent != self.extent
        ):
            return ()
        return self.inputs

    def paths(self) -> Iterator[tuple[SizeContribution, ...]]:
        """Attribute each contributing computation once per axis and variant."""
        stack: list[
            tuple[SizeContribution, tuple[SizeContribution, ...], tuple[Hashable, ...]]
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
                len(inputs) > 1 and current.operation not in ("maximum", "minimum")
            ):
                yield path
            else:
                stack.extend((child, path, variants) for child in reversed(inputs))

    def attribute(self, cause: ConstraintFailure) -> Iterator[ConstraintFailure]:
        seen = set()
        for path in self.paths():
            sources = [step.request for step in path if step.request is not None]
            named = [s for s in sources if s.key is not None]
            source = (named or sources)[-1].identity if sources else cause.source
            variants = tuple(v for step in path for v in step.variants)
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
    width: SizeContribution
    height: SizeContribution

    def dimension(self, axis: Dimension) -> SizeContribution:
        return self.width if axis == "width" else self.height


@dataclass(frozen=True)
class LayoutDimension:
    """A numeric dimension. Only traced computations carry an expression."""

    axis: Dimension
    value: Length
    source: SizeContribution | None = field(default=None, compare=False, repr=False)

    def __post_init__(self) -> None:
        require_length(self.value)
        if self.source and (
            self.source.axis != self.axis or self.source.extent != self.value
        ):
            raise ValueError("Dimension and its expression must agree")

    @classmethod
    def fixed(
        cls,
        axis: Dimension,
        value: Length,
        *,
        label: str | None = None,
        trace: bool = False,
    ) -> LayoutDimension:
        return cls(
            axis,
            value,
            SizeContribution(axis, value, "fixed", label=label) if trace else None,
        )

    def constant(self, value: Length, label: str | None = None) -> LayoutDimension:
        return self.fixed(self.axis, value, label=label, trace=self.source is not None)

    def evidence(self) -> SizeContribution:
        return self.source or SizeContribution(self.axis, self.value, "fixed")

    def _operand(
        self, other: LayoutDimension | Length, label: str | None = None
    ) -> LayoutDimension:
        if isinstance(other, LayoutDimension):
            if self.axis != other.axis:
                raise ValueError("Dimension arithmetic requires the same axis")
            return other
        return self.constant(other, label)

    def adding(
        self, other: LayoutDimension | Length, label: str | None = None
    ) -> LayoutDimension:
        return self.total(self.axis, (self, self._operand(other, label)))

    def __add__(self, other: LayoutDimension | Length) -> LayoutDimension:
        return self.adding(other)

    def subtracting(
        self, other: LayoutDimension | Length, label: str | None = None
    ) -> LayoutDimension:
        right = self._operand(other, label)
        value = self.value - right.value
        source = None
        if self.source or right.source:
            source = SizeContribution(
                self.axis, value, "difference", (self.evidence(), right.evidence())
            )
        return LayoutDimension(self.axis, value, source)

    def __sub__(self, other: LayoutDimension | Length) -> LayoutDimension:
        return self.subtracting(other)

    @classmethod
    def spaced(
        cls, axis: Dimension, items: Sequence[LayoutDimension], gap: Length
    ) -> tuple[tuple[Length, ...], LayoutDimension]:
        """Compute origins and the total with identical rounding for both."""
        if any(i.axis != axis for i in items):
            raise ValueError("Cannot combine different axes")
        origins = []
        cursor = pt(0)
        for part in items:
            origins.append(cursor)
            cursor += part.value + gap
        value = max(pt(0), cursor - gap)
        source = None
        if any(i.source for i in items):
            parts = tuple(i.evidence() for i in items)
            if len(items) > 1 and gap != pt(0):
                parts = (
                    *parts,
                    SizeContribution(
                        axis, gap * (len(items) - 1), "fixed", label="spacing"
                    ),
                )
            source = SizeContribution(axis, value, "sum", parts)
        return tuple(origins), cls(axis, value, source)

    def on_axis(self, axis: Dimension) -> LayoutDimension:
        """Express a projected component in the destination coordinate system."""
        if axis == self.axis:
            return self
        source = (
            SizeContribution(
                axis,
                self.value,
                "transform",
                (self.source,),
                label=f"projected {self.axis}",
            )
            if self.source
            else None
        )
        return LayoutDimension(axis, self.value, source)

    def _scaled(
        self, value: Length, factor: float, operation: Literal["multiply", "divide"]
    ) -> LayoutDimension:
        source = None
        if self.source:
            source = SizeContribution(
                self.axis, value, operation, (self.source,), factor=factor
            )
        return LayoutDimension(self.axis, value, source)

    def __mul__(self, factor: float) -> LayoutDimension:
        return self._scaled(self.value * factor, factor, "multiply")

    def __truediv__(self, factor: float) -> LayoutDimension:
        return self._scaled(self.value / factor, factor, "divide")

    def clamped(
        self,
        minimum: Length | None = None,
        maximum: Length | None = None,
        *,
        label: str | None = None,
    ) -> LayoutDimension:
        value = self.value
        if minimum is not None:
            value = max(minimum, value)
        if maximum is not None:
            value = min(maximum, value)
        source = None
        if self.source:
            source = SizeContribution(
                self.axis,
                value,
                "clamp",
                (self.source,),
                label,
                limits=(minimum, maximum),
            )
        return LayoutDimension(self.axis, value, source)

    @classmethod
    def _combine(
        cls,
        axis: Dimension,
        items: Sequence[LayoutDimension],
        op: Literal["maximum", "minimum", "sum"],
    ) -> LayoutDimension:
        if any(i.axis != axis for i in items):
            raise ValueError("Cannot combine different axes")
        values = (i.value for i in items)
        if op == "sum":
            value = sum(values, pt(0))
        else:
            value = (max if op == "maximum" else min)(values, default=pt(0))
        source = None
        if any(i.source for i in items):
            source = SizeContribution(
                axis, value, op, tuple(i.evidence() for i in items)
            )
        return cls(axis, value, source)

    @classmethod
    def maximum(
        cls, axis: Dimension, items: Sequence[LayoutDimension]
    ) -> LayoutDimension:
        return cls._combine(axis, items, "maximum")

    @classmethod
    def minimum(
        cls, axis: Dimension, items: Sequence[LayoutDimension]
    ) -> LayoutDimension:
        return cls._combine(axis, items, "minimum")

    @classmethod
    def total(
        cls, axis: Dimension, items: Sequence[LayoutDimension]
    ) -> LayoutDimension:
        return cls._combine(axis, items, "sum")


@dataclass(frozen=True)
class LayoutSize:
    width: LayoutDimension
    height: LayoutDimension

    def __post_init__(self) -> None:
        if self.width.axis != "width" or self.height.axis != "height":
            raise ValueError("Invalid axes for a layout size")

    def dimension(self, axis: Dimension) -> LayoutDimension:
        return self.width if axis == "width" else self.height

    def variant(self, key: Hashable) -> LayoutSize:
        def mark(d: LayoutDimension) -> LayoutDimension:
            if not d.source:
                return d
            return replace(
                d, source=replace(d.source, variants=(key, *d.source.variants))
            )

        return LayoutSize(mark(self.width), mark(self.height))

    @property
    def sizing(self) -> SizeDerivation | None:
        if self.width.source is None and self.height.source is None:
            return None
        return SizeDerivation(self.width.evidence(), self.height.evidence())

    def padded(self, horizontal: Length, vertical: Length) -> LayoutSize:
        return LayoutSize(
            self.width.adding(horizontal, "padding"),
            self.height.adding(vertical, "padding"),
        )

    @classmethod
    def maximum(
        cls, sizes: Sequence[LayoutSize], *, width: bool = True, height: bool = True
    ) -> LayoutSize:
        return cls(
            LayoutDimension.maximum("width", [s.width for s in sizes])
            if width
            else sizes[0].width,
            LayoutDimension.maximum("height", [s.height for s in sizes])
            if height
            else sizes[0].height,
        )


@dataclass(frozen=True)
class LayoutRect:
    """Local geometry whose coordinates and extents retain their derivations."""

    x: LayoutDimension
    y: LayoutDimension
    width: LayoutDimension
    height: LayoutDimension

    def __post_init__(self) -> None:
        if (
            self.x.axis != "width"
            or self.y.axis != "height"
            or self.width.axis != "width"
            or self.height.axis != "height"
        ):
            raise ValueError("Invalid axes for a layout rectangle")

    @classmethod
    def box(cls, size: LayoutSize, x: Length = pt(0), y: Length = pt(0)) -> LayoutRect:
        return cls(
            LayoutDimension("width", x),
            LayoutDimension("height", y),
            size.width,
            size.height,
        )

    @classmethod
    def from_bounds(cls, box: Bounds) -> LayoutRect:
        return cls.box(
            LayoutSize(
                LayoutDimension("width", box.width),
                LayoutDimension("height", box.height),
            ),
            box.x,
            box.y,
        )

    @cached_property
    def bounds(self) -> Bounds:
        return Bounds(self.x.value, self.y.value, self.width.value, self.height.value)

    @property
    def size(self) -> LayoutSize:
        return LayoutSize(self.width, self.height)

    def sized(self, size: LayoutSize) -> LayoutRect:
        return LayoutRect(self.x, self.y, size.width, size.height)

    def translated(
        self, dx: LayoutDimension | Length, dy: LayoutDimension | Length
    ) -> LayoutRect:
        return LayoutRect(self.x + dx, self.y + dy, self.width, self.height)

    def inset(self, horizontal: Length, vertical: Length) -> LayoutRect:
        return LayoutRect(
            self.x + horizontal,
            self.y + vertical,
            self.width.subtracting(2 * horizontal, "inset").clamped(minimum=pt(0)),
            self.height.subtracting(2 * vertical, "inset").clamped(minimum=pt(0)),
        )

    def aligned(self, size: LayoutSize, anchor: RelativePoint) -> LayoutRect:
        return LayoutRect(
            self.x + (self.width - size.width) * anchor.x,
            self.y + (self.height - size.height) * anchor.y,
            size.width,
            size.height,
        )

    def filling(self, offer: ProposedSize) -> LayoutRect:
        return LayoutRect(
            LayoutDimension("width", pt(0)) if offer.width else self.x,
            LayoutDimension("height", pt(0)) if offer.height else self.y,
            offer.width or self.width,
            offer.height or self.height,
        )

    def rotated_size(self, degrees: float) -> LayoutSize:
        c, s = map(abs, _components(degrees))
        if not s:
            return self.size
        if not c:
            return LayoutSize(
                self.height.on_axis("width"), self.width.on_axis("height")
            )
        return LayoutSize(
            self.width * c + self.height.on_axis("width") * s,
            self.height * c + self.width.on_axis("height") * s,
        )

    def transformed(self, transform: Transform) -> LayoutRect:
        if not transform.angle:
            return self.translated(transform.x, transform.y)
        c, s = _components(transform.angle)
        x, y = self.x + self.width / 2, self.y + self.height / 2
        center_x = x * c - y.on_axis("width") * s + transform.x
        center_y = x.on_axis("height") * s + y * c + transform.y
        size = self.rotated_size(transform.angle)
        return LayoutRect(
            center_x - size.width / 2,
            center_y - size.height / 2,
            size.width,
            size.height,
        )

    @classmethod
    def union(cls, rectangles: Sequence[LayoutRect]) -> LayoutRect:
        """Enclose the extremal edges, including the origins of displaced children."""
        if len(rectangles) == 1:
            return rectangles[0]
        left = LayoutDimension.minimum("width", [r.x for r in rectangles])
        top = LayoutDimension.minimum("height", [r.y for r in rectangles])
        right = LayoutDimension.maximum("width", [r.x + r.width for r in rectangles])
        bottom = LayoutDimension.maximum("height", [r.y + r.height for r in rectangles])
        return cls(left, top, right - left, bottom - top)
