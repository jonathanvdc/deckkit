"""Layout contracts and layout assembly. All geometry is measured in points."""

from __future__ import annotations

from collections.abc import Callable, Hashable, Mapping, Sequence
from copy import copy
from dataclasses import InitVar, dataclass, field, replace
from enum import Enum, auto
from functools import cache, cached_property
from types import MappingProxyType
from typing import (
    TYPE_CHECKING,
    Any,
    Generic,
    Literal,
    Protocol,
    TypeVar,
    Union,
    cast,
    runtime_checkable,
)

from .effects import ResolvedShadow
from .fonts import FontResolver
from .geometry import Cutout, PathGeometry, Point, RelativePoint, Transform
from .identity import ViewIdentity
from .measurement import TextMeasurer
from .sizing import (
    Binding,
    LayoutDimension,
    LayoutSize,
    SizeContribution,
    SizeDerivation,
)
from .units import Length, pt, require_length

if TYPE_CHECKING:
    from .expanded_views import ExpandedView
    from .fitting import FitDecision
    from .inspection import LayoutSnapshot, MeasurementRequest
    from .inspection._recording import TraceRecorder
    from .inspection.trace import MeasurementResult

from .drawables import (
    Bounds,
    Drawable,
    DrawableGroup,
    DrawableMetadata,
)

_Payload = TypeVar("_Payload")

Axes = Union[Literal["width", "height", "both"], "AxisSet"]


def validate_axes(axes: Axes) -> None:
    if isinstance(axes, AxisSet) and axes:
        return
    if axes not in ("width", "height", "both"):
        raise ValueError("axes must be 'width', 'height' or 'both'")


@dataclass(frozen=True)
class AxisSet:
    """Dimensions affected by a sizing operation, constraint or transformation."""

    width: bool = False
    height: bool = False

    @classmethod
    def of(cls, axes: Axes) -> AxisSet:
        validate_axes(axes)
        return (
            axes
            if isinstance(axes, AxisSet)
            else cls(axes != "height", axes != "width")
        )

    def __and__(self, other: AxisSet) -> AxisSet:
        return AxisSet(self.width and other.width, self.height and other.height)

    def on(self, axes: Axes) -> AxisSet:
        return self & AxisSet.of(axes)

    def rotated(self, degrees: float) -> AxisSet:
        if not self or not degrees % 180:
            return self
        if degrees % 180 == 90:
            return AxisSet(self.height, self.width)
        return AxisSet(True, True)

    def __or__(self, other: AxisSet) -> AxisSet:
        return AxisSet(self.width or other.width, self.height or other.height)

    def __bool__(self) -> bool:
        return self.width or self.height


@dataclass(frozen=True)
class LayoutViolation:
    """An unsatisfied constraint in its original coordinates, relative to its owner."""

    axes: AxisSet
    available: Bounds
    required: Bounds
    source: ViewIdentity | None = None
    transform: Transform = field(default_factory=Transform)
    # A sizing reference can contribute on a subset of the owner's axes.
    contribution: AxisSet | None = None
    # The child whose measured extent violated this constraint, when known.
    subject: ViewIdentity | None = None
    kind: Literal["extent", "containment"] = "extent"
    _projected: tuple[AxisSet, AxisSet] | None = None
    sizing: SizeDerivation | None = field(default=None, compare=False, repr=False)
    variants: tuple[Hashable, ...] = ()

    available_sizing: SizeDerivation | None = field(
        default=None, compare=False, repr=False
    )

    def bound(self, offer: ProposedSize) -> LayoutViolation:
        return replace(
            self,
            sizing=offer.binding.sizing(self.sizing) if self.sizing else None,
            available_sizing=offer.binding.sizing(self.available_sizing)
            if self.available_sizing
            else None,
        )

    def contribution_for(self, axis: Dimension) -> AxisSet:
        if self._projected is not None:
            return self._projected[0 if axis == "width" else 1]
        return self.axes.on(axis).rotated(self.transform.angle) & self.overflow

    def failures(self, owner: ViewIdentity) -> tuple[ConstraintFailure, ...]:
        cause = self.source or owner
        failures = tuple(
            ConstraintFailure(
                cause,
                self.subject or cause,
                axis,
                getattr(self.available, axis),
                getattr(self.required, axis),
                mask,
                self.kind,
                self.available,
                self.required,
                variants=self.variants,
                available_source=self.available_sizing.dimension(axis)
                if self.available_sizing
                else None,
            )
            for axis in DIMENSIONS
            if (mask := self.contribution_for(axis))
        )

        if self.sizing is None:
            return failures
        return tuple(result for f in failures for result in self.sizing.attribute(f))

    def __post_init__(self) -> None:
        if not self.axes:
            raise ValueError("A layout violation must affect at least one axis")

    @property
    def overflow(self) -> AxisSet:
        return (
            self.contribution
            if self.contribution is not None
            else self.axes.rotated(self.transform.angle)
        )


Dimension = Literal["width", "height"]
DIMENSIONS: tuple[Dimension, ...] = ("width", "height")


@dataclass(frozen=True)
class ConstraintFailure:
    """One cause in local coordinates and the dimensions affected at the test."""

    owner: ViewIdentity
    source: ViewIdentity
    axis: Dimension
    available: Length
    required: Length
    contribution: AxisSet
    kind: Literal["extent", "containment", "exception"]
    available_bounds: Bounds | None = None
    required_bounds: Bounds | None = None
    path: tuple[SizeContribution, ...] = ()
    variants: tuple[Hashable, ...] = ()

    available_source: SizeContribution | None = field(
        default=None, compare=False, repr=False
    )

    def bound(self, offer: ProposedSize) -> ConstraintFailure:
        return replace(
            self,
            path=tuple(offer.binding.resolve(step) for step in self.path),
            available_source=offer.binding.resolve(self.available_source)
            if self.available_source
            else None,
        )

    @property
    def offset(self) -> Length:
        a, b = self.available_bounds, self.required_bounds
        if a is None or b is None:
            return pt(0)
        return b.x - a.x if self.axis == "width" else b.y - a.y


@dataclass(frozen=True)
class FitAssessment:
    fits: bool
    limiting_axes: AxisSet
    constraints: tuple[ConstraintFailure, ...]


def assess_fit(
    geometry: LayoutGeometry | None,
    overflow: AxisSet,
    proposal: ProposedSize,
    axes: Axes,
    owner: ViewIdentity,
    violations: tuple[ConstraintFailure, ...],
    sizing: SizeDerivation | None = None,
) -> FitAssessment:
    """Evaluate the same geometry for live plans and detached requests."""
    mask = AxisSet.of(axes)
    if geometry is None:
        affected = AxisSet()
        for cause in violations:
            affected |= cause.contribution
        return FitAssessment(False, affected, violations)
    affected = geometry.limits(proposal, overflow, mask)
    causes = [
        replace(c, contribution=c.contribution & mask)
        for c in violations
        if c.contribution & mask
    ]
    required = geometry.fitting_bounds
    exceeded = geometry.exceeds(proposal) & mask
    for axis in DIMENSIONS:
        if exceeded.on(axis):
            available = proposal.length(axis)
            assert available is not None
            failure = ConstraintFailure(
                owner,
                owner,
                axis,
                available,
                getattr(required, axis),
                AxisSet.of(axis),
                "extent",
                required_bounds=required,
                available_source=proposal.source(axis),
            )
            if sizing:
                causes.extend(sizing.attribute(failure))
            else:
                causes.append(failure)
    return FitAssessment(not affected, affected, tuple(causes))


FitMeasurement = Literal["ideal", "proposed"]
StackAxis = Literal["horizontal", "vertical"]
VerticalAlignmentName = Literal[
    "top", "center", "bottom", "first_baseline", "last_baseline", "cap_center"
]


def _mean(guides: Sequence[Length]) -> Length:
    return sum(guides, pt(0)) / len(guides)


@dataclass(frozen=True, eq=False)
class VerticalAlignment:
    """A vertical guide with a fallback and a rule for merging child guides."""

    default_value: Callable[[LayoutPlan], Length]
    combine: Callable[[Sequence[Length]], Length] = _mean


_TOP = VerticalAlignment(lambda plan: pt(0))
_CENTER = VerticalAlignment(lambda plan: plan.height / 2)
_BOTTOM = VerticalAlignment(lambda plan: plan.height)
FIRST_BASELINE = VerticalAlignment(_BOTTOM.default_value, min)
LAST_BASELINE = VerticalAlignment(_BOTTOM.default_value, max)
CAP_CENTER = VerticalAlignment(_CENTER.default_value, min)

_VERTICAL_ALIGNMENTS = {
    "top": _TOP,
    "center": _CENTER,
    "bottom": _BOTTOM,
    "first_baseline": FIRST_BASELINE,
    "last_baseline": LAST_BASELINE,
    "cap_center": CAP_CENTER,
}


def resolve_vertical_alignment(
    alignment: VerticalAlignmentName | VerticalAlignment,
) -> VerticalAlignment:
    if isinstance(alignment, VerticalAlignment):
        return alignment
    if not isinstance(alignment, str) or alignment not in _VERTICAL_ALIGNMENTS:
        raise ValueError(f"Unknown vertical alignment {alignment!r}")
    return _VERTICAL_ALIGNMENTS[alignment]


class _Keep(Enum):
    VALUE = auto()


@dataclass(frozen=True, init=False)
class ProposedSize:
    """A dimension is either ideal or an inseparable value and origin."""

    width: LayoutDimension | None = None
    height: LayoutDimension | None = None
    stack_axis: StackAxis | None = None
    _traced: bool = field(default=False, compare=False, repr=False)

    def __init__(
        self,
        width: Length | LayoutDimension | None = None,
        height: Length | LayoutDimension | None = None,
        stack_axis: StackAxis | None = None,
        *,
        _traced: bool = False,
    ) -> None:
        def normalize(
            axis: Dimension, value: Length | LayoutDimension | None
        ) -> LayoutDimension | None:
            if value is None:
                return None
            d = (
                value
                if isinstance(value, LayoutDimension)
                else LayoutDimension.fixed(axis, value, trace=_traced)
            )
            if d.axis != axis:
                raise ValueError("Proposed dimension has the wrong axis")
            if d.value < pt(0):
                raise ValueError("Proposed dimensions must be nonnegative")
            return d

        object.__setattr__(self, "width", normalize("width", width))
        object.__setattr__(self, "height", normalize("height", height))
        object.__setattr__(self, "stack_axis", stack_axis)
        object.__setattr__(
            self,
            "_traced",
            _traced
            or any(
                d is not None and d.source is not None
                for d in (self.width, self.height)
            ),
        )

    def dimension(self, axis: Dimension) -> LayoutDimension | None:
        return self.width if axis == "width" else self.height

    def length(self, axis: Dimension) -> Length | None:
        d = self.dimension(axis)
        return d.value if d else None

    def source(self, axis: Dimension) -> SizeContribution | None:
        d = self.dimension(axis)
        return d.source if d else None

    def fixed(
        self, axis: Dimension, value: Length, label: str = "fixed"
    ) -> LayoutDimension:
        return LayoutDimension.fixed(axis, value, label=label, trace=self._traced)

    def resolved(self, axis: Dimension, fallback: Length = pt(0)) -> LayoutDimension:
        """Fill an offered axis, using a fixed length for an unconstrained axis."""
        return self.dimension(axis) or self.fixed(axis, fallback, "fallback")

    @cached_property
    def binding(self) -> Binding:
        return Binding(self)

    def _local(self) -> ProposedSize:
        def parameter(d: LayoutDimension | None) -> LayoutDimension | None:
            if d is None:
                return None
            return LayoutDimension(
                d.axis, d.value, SizeContribution(d.axis, d.value, "proposal")
            )

        return replace(
            self,
            width=parameter(self.width),
            height=parameter(self.height),
            _traced=True,
        )

    def _bound(self, parent: ProposedSize | None) -> ProposedSize:
        def resolve(d: LayoutDimension | None) -> LayoutDimension | None:
            if d is None:
                return None
            if d.source and parent:
                return replace(d, source=parent.binding.resolve(d.source))
            if d.source:
                return d
            return LayoutDimension.fixed(
                d.axis,
                d.value,
                label="canvas" if parent is None else "proposal",
                trace=True,
            )

        return replace(
            self, width=resolve(self.width), height=resolve(self.height), _traced=True
        )

    def replacing(
        self,
        *,
        width: Length | LayoutDimension | None | _Keep = _Keep.VALUE,
        height: Length | LayoutDimension | None | _Keep = _Keep.VALUE,
        stack_axis: StackAxis | None | _Keep = _Keep.VALUE,
        label: str = "fixed",
    ) -> ProposedSize:
        def part(
            axis: Dimension, value: Length | LayoutDimension | None | _Keep
        ) -> LayoutDimension | None:
            if isinstance(value, _Keep):
                return self.dimension(axis)
            return (
                self.fixed(axis, value, label) if isinstance(value, Length) else value
            )

        return ProposedSize(
            part("width", width),
            part("height", height),
            self.stack_axis if isinstance(stack_axis, _Keep) else stack_axis,
            _traced=self._traced,
        )

    def ideal(self, axes: Axes) -> ProposedSize:
        """Request ideal size only along the specified axes."""
        mask = AxisSet.of(axes)
        return self.replacing(
            width=None if mask.width else _Keep.VALUE,
            height=None if mask.height else _Keep.VALUE,
        )

    def remaining(
        self,
        *,
        width: Length | LayoutDimension = pt(0),
        height: Length | LayoutDimension = pt(0),
        label: str = "used",
    ) -> ProposedSize:
        def remainder(
            axis: Dimension, amount: Length | LayoutDimension
        ) -> LayoutDimension | None:
            available = self.dimension(axis)
            if available is None or amount == pt(0):
                return available
            return available.subtracting(amount, label).clamped(minimum=pt(0))

        return self.replacing(
            width=remainder("width", width), height=remainder("height", height)
        )

    def inset(self, horizontal: Length, vertical: Length) -> ProposedSize:
        return self.remaining(width=horizontal, height=vertical, label="padding")

    def constrained(
        self,
        *,
        min_width: Length | None = None,
        max_width: Length | None = None,
        min_height: Length | None = None,
        max_height: Length | None = None,
    ) -> ProposedSize:
        def limit(
            axis: Dimension, low: Length | None, high: Length | None
        ) -> LayoutDimension | None:
            value = self.dimension(axis)
            if value is None or (low is None and high is None):
                return value
            return value.clamped(low, high)

        return self.replacing(
            width=limit("width", min_width, max_width),
            height=limit("height", min_height, max_height),
        )


class _SharedWidthGroup:
    """An identity shared by the layout nodes that use one width."""

    __slots__ = ()


_Value = TypeVar("_Value", bound=Hashable)


@dataclass(frozen=True, eq=False)
class MeasurementKey(Generic[_Value]):
    """Identity-keyed, typed input that can vary between layout probes."""

    name: str
    value_type: type[_Value]
    validate: Callable[[_Value], None] | None = None


@dataclass(frozen=True)
class MeasurementEnvironment:
    """Hashable measurement overrides, scoped to a child measurement."""

    _values: frozenset[tuple[MeasurementKey[Any], Hashable]] = frozenset()

    def get(self, key: MeasurementKey[_Value]) -> _Value | None:
        for current, value in self._values:
            if current is key:
                return cast(_Value, value)
        return None

    def restricted(
        self, keys: frozenset[MeasurementKey[Any]] | None
    ) -> MeasurementEnvironment:
        if keys is None or not self._values:
            return self
        return MeasurementEnvironment(
            frozenset(pair for pair in self._values if pair[0] in keys)
        )

    def without(self, *keys: MeasurementKey[Any]) -> MeasurementEnvironment:
        return MeasurementEnvironment(
            frozenset(pair for pair in self._values if pair[0] not in keys)
        )

    def with_value(
        self, key: MeasurementKey[_Value], value: _Value
    ) -> MeasurementEnvironment:
        if not isinstance(value, key.value_type):
            raise TypeError(f"{key.name} requires {key.value_type.__name__}")
        if key.validate is not None:
            key.validate(value)
        return MeasurementEnvironment(self.without(key)._values | {(key, value)})


@dataclass(frozen=True)
class LayoutContext:
    """Services available while views respond to layout proposals."""

    measurer: TextMeasurer
    font_resolver: FontResolver
    environment: MeasurementEnvironment = MeasurementEnvironment()
    _trace: TraceRecorder | None = field(default=None, repr=False, compare=False)
    _shared_width: (
        Callable[
            [_SharedWidthGroup, MeasurementEnvironment],
            LayoutDimension,
        ]
        | None
    ) = field(default=None, repr=False, compare=False)

    @property
    def tracing(self) -> bool:
        return self._trace is not None


class LayoutOverflow(ValueError):
    def __init__(
        self,
        identity: str | None,
        available: tuple[Length, Length],
        required: tuple[Length | None, Length | None],
    ) -> None:
        self.identity, self.available, self.required = identity, available, required
        component = (
            identity.rsplit("/", 1)[-1].rsplit(".", 1)[-1] if identity else "View"
        )
        dimensions = [
            f"{component} needs {needed.points:,.6g} pt of {axis}, "
            f"but only {room.points:,.6g} pt is available."
            for axis, room, needed in zip(("width", "height"), available, required)
            if needed is not None
        ]
        details = " ".join(dimensions) or f"{component} exceeds the available space."
        path = f"\nView path: {identity}" if identity else ""
        super().__init__(
            f"{details} Shorten content, increase its frame, or allocate flexible space."
            f"{path}"
        )


class ChildRole(Enum):
    CONTENT = auto()
    REFERENCE = auto()
    ALTERNATIVE = auto()


@dataclass(frozen=True)
class LayoutCapabilities:
    """Subtree inputs and those for which increasing a value can only worsen fit.

    Undeclared policies use every input and make no search guarantees.
    """

    dependencies: frozenset[MeasurementKey[Any]] | None = None
    monotone: frozenset[MeasurementKey[Any]] = frozenset()

    def reads(self, key: MeasurementKey[Any]) -> bool:
        return self.dependencies is None or key in self.dependencies

    def is_monotone(self, key: MeasurementKey[Any]) -> bool:
        return not self.reads(key) or key in self.monotone

    @classmethod
    def combining(cls, children: Sequence[LayoutChild]) -> LayoutCapabilities:
        keys: set[MeasurementKey[Any]] = set()
        for child in children:
            if child.capabilities.dependencies is None:
                return cls()
            keys.update(child.capabilities.dependencies)
        return cls(frozenset(keys))

    @classmethod
    def preserving(cls, children: Sequence[LayoutChild]) -> LayoutCapabilities:
        combined = cls.combining(children)
        if not combined.dependencies:
            return combined
        safe = frozenset(
            k
            for k in combined.dependencies
            if all(c.capabilities.is_monotone(k) for c in children)
        )
        return cls(combined.dependencies, safe)


@runtime_checkable
class _DeclaresCapabilities(Protocol):
    def capabilities(self, children: Sequence[LayoutChild]) -> LayoutCapabilities: ...


class LayoutChild(Protocol):
    """A layout's opaque child: identity, allocation weight and cached measurement."""

    identity: str
    view_identity: ViewIdentity
    role: ChildRole
    stretches_cross_axis: bool
    hidden: bool
    capabilities: LayoutCapabilities
    flex: float
    flex_minimum: tuple[Length, Length] | None

    def measure(
        self,
        proposal: ProposedSize,
        *,
        environment: MeasurementEnvironment | None = None,
        observe: Callable[[MeasurementRequest], None] | None = None,
    ) -> Measurement: ...


@dataclass(frozen=True)
class Measurement:
    """The proposal and its result. Synthetic placements can have no proposal."""

    proposal: ProposedSize | None
    plan: LayoutPlan
    _request: MeasurementRequest | None = field(default=None, compare=False, repr=False)

    @property
    def width(self) -> Length:
        return self.plan.width

    @property
    def height(self) -> Length:
        return self.plan.height

    @cached_property
    def geometry(self) -> LayoutGeometry:
        """Forward the measured result using the proposal at this call site."""
        raw = self.plan.geometry
        if self._request is None or self.proposal is None:
            return raw
        inner = self.proposal.binding.sizing(raw.sizing) if raw.sizing else None

        def source(axis: Dimension) -> SizeContribution:
            return SizeContribution(
                axis,
                getattr(raw.fitting_bounds, axis),
                "forward",
                (inner.dimension(axis),) if inner else (),
                request=self._request,
            )

        return replace(raw, sizing=SizeDerivation(source("width"), source("height")))

    @property
    def size(self) -> LayoutSize:
        return self.geometry.size

    @property
    def allocation(self) -> LayoutSize:
        return self.geometry.allocation

    def fits(self, proposal: ProposedSize, axes: Axes = "both") -> bool:
        return self.plan.fits(proposal, axes)

    def assess(self, proposal: ProposedSize, axes: Axes = "both") -> FitAssessment:
        return self.plan.assess(proposal, axes)


@dataclass(frozen=True)
class Placement:
    child: LayoutChild
    measurement: Measurement
    x: Length = pt(0)
    y: Length = pt(0)
    propagates_guides: bool = True
    rotation: float = 0
    contributes_to_fit: bool = True
    forwards_shadow: bool = False
    hidden: bool = False

    @property
    def plan(self) -> LayoutPlan:
        return self.measurement.plan

    def resolve(
        self, parent: ResolvedGeometry | None = None, *, annotation: bool = False
    ) -> ResolvedGeometry:
        return ResolvedGeometry(
            self.plan.geometry,
            self.plan.exports,
            self.transform if parent is None else self.transform.then(parent.transform),
            self.is_hidden or (parent is not None and parent.hidden),
            self.plan.exports.anchor_available
            and (parent is None or parent.anchors_available),
            annotation or not self.plan.placements,
        )

    @property
    def projected_size(self) -> LayoutSize:
        size = self.measurement.size
        if not self.rotation:
            return size
        fit = self.fitting_bounds

        def project(axis: Dimension) -> LayoutDimension:
            parts = [
                d
                for d in (size.width, size.height)
                if AxisSet.of(d.axis).rotated(self.rotation).on(axis)
            ]
            return LayoutDimension.projected(
                axis, getattr(fit, axis), parts, f"rotation {self.rotation:g}°"
            )

        return LayoutSize(project("width"), project("height"))

    def with_plan(self, plan: LayoutPlan) -> Placement:
        return replace(self, measurement=replace(self.measurement, plan=plan))

    @property
    def is_hidden(self) -> bool:
        """A placement can suppress paint without changing the measured child."""
        return self.hidden or self.child.hidden

    @property
    def transform(self) -> Transform:
        origin = Transform(self.x, self.y)
        if not self.rotation:
            return origin
        return Transform.rotation(self.rotation, self.plan.bounds.center).then(origin)

    @property
    def bounds(self) -> Bounds:
        return self.transform.bounds(self.plan.bounds)

    @property
    def fitting_bounds(self) -> Bounds:
        return self.transform.bounds(self.plan.geometry.fitting_bounds)

    def __post_init__(self) -> None:
        require_length(self.x)
        require_length(self.y)


@dataclass(frozen=True)
class ExportedAnchor:
    """The identity of named geometry exported by a layout node."""

    owner: ViewIdentity
    name: str

    def __post_init__(self) -> None:
        if not self.name:
            raise ValueError("Exported anchor names must not be empty")


@dataclass(frozen=True)
class MemberGeometry:
    """One named attachment rectangle in the node's local coordinates."""

    bounds: Bounds | None
    visible: bool = True
    obstacle: bool = True


@dataclass(frozen=True)
class NodeGeometry:
    """Space for placement, visible content and the boundary for attachments."""

    reserved: Bounds
    visible: Bounds | None
    enclosure: Bounds
    members: Mapping[str, MemberGeometry] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "members", MappingProxyType(dict(self.members)))


class _Unset(Enum):
    VARIANT = auto()


@dataclass(frozen=True)
class LayoutDecisions:
    """Final choices of a layout policy, excluding measurement-only candidates."""

    variant: Hashable = _Unset.VARIANT
    alternatives: tuple[ViewIdentity, ...] = ()
    font_size: Length | None = None

    @property
    def has_variant(self) -> bool:
        return self.variant is not _Unset.VARIANT


@dataclass(frozen=True)
class LayoutSelection:
    """Logical alternatives and whether descendants need layout decisions applied."""

    alternatives: tuple[ViewIdentity, ...] = ()
    nested: bool = False

    def __bool__(self) -> bool:
        return bool(self.alternatives) or self.nested

    @classmethod
    def from_placements(cls, placements: tuple[Placement, ...]) -> LayoutSelection:
        active = []
        for placement in placements:
            child = placement.child
            if child.role is ChildRole.REFERENCE:
                raise ValueError("A measurement reference cannot be placed")
            if child.role is ChildRole.ALTERNATIVE:
                active.append(child.view_identity)
        return cls(tuple(active), any(p.hidden or p.plan.selection for p in placements))


@dataclass(frozen=True)
class LayoutGeometry:
    """Allocation and fitting rectangle in the same local coordinate system."""

    bounds: Bounds
    fitting_bounds: Bounds
    sizing: SizeDerivation | None = field(default=None, compare=False, repr=False)

    @property
    def size(self) -> LayoutSize:
        box = self.fitting_bounds
        return LayoutSize(
            LayoutDimension(
                "width", box.width, self.sizing.width if self.sizing else None
            ),
            LayoutDimension(
                "height", box.height, self.sizing.height if self.sizing else None
            ),
        )

    @property
    def allocation(self) -> LayoutSize:
        if self.bounds == self.fitting_bounds:
            return self.size
        return LayoutSize(
            LayoutDimension.fixed(
                "width",
                self.bounds.width,
                label="allocation",
                trace=self.sizing is not None,
            ),
            LayoutDimension.fixed(
                "height",
                self.bounds.height,
                label="allocation",
                trace=self.sizing is not None,
            ),
        )

    @classmethod
    def box(
        cls,
        width: Length | LayoutDimension,
        height: Length | LayoutDimension,
        *,
        fitting_bounds: Bounds | None = None,
    ) -> LayoutGeometry:
        if isinstance(width, Length) and isinstance(height, Length):
            box = Bounds(pt(0), pt(0), width, height)
            return cls(box, fitting_bounds or box)
        w = (
            width
            if isinstance(width, LayoutDimension)
            else LayoutDimension("width", width)
        )
        h = (
            height
            if isinstance(height, LayoutDimension)
            else LayoutDimension("height", height)
        )
        box = Bounds(pt(0), pt(0), w.value, h.value)
        return cls(
            box,
            fitting_bounds or box,
            LayoutSize(w, h).sizing
            if fitting_bounds is None or fitting_bounds == box
            else None,
        )

    @classmethod
    def container(
        cls, allocation: LayoutSize, placements: Sequence[Placement]
    ) -> LayoutGeometry:
        """Keep allocation and the union of participating content distinct."""
        if all(
            p.contributes_to_fit and p.plan.geometry.fitting_bounds == p.plan.bounds
            for p in placements
        ):
            return cls.box(allocation.width, allocation.height)
        return cls.enclosing(allocation, placements)

    @classmethod
    def enclosing(
        cls, allocation: LayoutSize, placements: Sequence[Placement]
    ) -> LayoutGeometry:
        """Use the union of projected content as the fitting rectangle."""
        contributors = [p for p in placements if p.contributes_to_fit]
        fit = cls.union(contributors)

        def project(axis: Dimension) -> LayoutDimension:
            return LayoutDimension.projected(
                axis,
                getattr(fit, axis),
                [p.projected_size.dimension(axis) for p in contributors],
                "placed bounds",
            )

        return cls(
            Bounds(pt(0), pt(0), allocation.width.value, allocation.height.value),
            fit,
            LayoutSize(project("width"), project("height")).sizing,
        )

    @staticmethod
    def union(placements: Sequence[Placement]) -> Bounds:
        boxes = (p.fitting_bounds for p in placements if p.contributes_to_fit)
        return Bounds.enclosing(
            tuple(
                corner
                for box in boxes
                for corner in (
                    Point(box.x, box.y),
                    Point(box.x + box.width, box.y + box.height),
                )
            )
        )

    def variant(self, key: Hashable) -> LayoutGeometry:
        return (
            replace(self, sizing=self.size.variant(key).sizing) if self.sizing else self
        )

    def filling(self, proposal: ProposedSize) -> LayoutGeometry:
        """Fill proposed axes and retain both rectangles on ideal axes."""
        width, height = proposal.dimension("width"), proposal.dimension("height")
        if width is None and height is None:
            return self
        fit = self.fitting_bounds
        size = LayoutSize(width or self.size.width, height or self.size.height)
        return LayoutGeometry(
            Bounds(
                pt(0),
                pt(0),
                width.value if width else self.bounds.width,
                height.value if height else self.bounds.height,
            ),
            Bounds(
                pt(0) if width else fit.x,
                pt(0) if height else fit.y,
                size.width.value,
                size.height.value,
            ),
            size.sizing,
        )

    def padded(self, horizontal: Length, vertical: Length) -> LayoutGeometry:
        fit = self.fitting_bounds
        size = self.size.padded(horizontal, vertical)
        return LayoutGeometry(
            Bounds(
                pt(0),
                pt(0),
                self.bounds.width + horizontal,
                self.bounds.height + vertical,
            ),
            Bounds(fit.x, fit.y, size.width.value, size.height.value),
            size.sizing,
        )

    def aligned(self, width: Length, height: Length, alignment: RelativePoint) -> Point:
        # If the whole allocation fits, keep decorations in the frame too.
        # Otherwise align the primary content on each constrained axis.
        fit = self.fitting_bounds
        return Point(
            (width - self.bounds.width) * alignment.x
            if self.bounds.width <= width
            else (width - fit.width) * alignment.x - fit.x,
            (height - self.bounds.height) * alignment.y
            if self.bounds.height <= height
            else (height - fit.height) * alignment.y - fit.y,
        )

    def aligned_fit(
        self, offset: Point, required: tuple[Length, Length], alignment: RelativePoint
    ) -> Bounds:
        """Expand the child's fitting rectangle about its alignment point."""
        box = self.fitting_bounds
        width, height = required
        return Bounds(
            offset.x + box.x + (box.width - width) * alignment.x,
            offset.y + box.y + (box.height - height) * alignment.y,
            width,
            height,
        )

    def limits(self, proposal: ProposedSize, overflow: AxisSet, axes: Axes) -> AxisSet:
        return (overflow | self.exceeds(proposal)).on(axes)

    def exceeds(self, proposal: ProposedSize) -> AxisSet:
        """Compare just this fitting rectangle to the proposal."""
        box = self.fitting_bounds
        return AxisSet(
            proposal.width is not None and box.width > proposal.width.value,
            proposal.height is not None and box.height > proposal.height.value,
        )


@dataclass(frozen=True)
class ConnectorTargets:
    start: ViewIdentity | ExportedAnchor
    end: ViewIdentity | ExportedAnchor


@dataclass(frozen=True)
class LayoutExports:
    """Geometry made available to ancestors, annotations and graph edges."""

    anchors: Mapping[str, Bounds | PathGeometry] = field(default_factory=dict)
    vertical_guides: Mapping[VerticalAlignment, Length] = field(default_factory=dict)
    path: PathGeometry | None = None
    cutouts: Mapping[str | None, tuple[Cutout, ...]] = field(default_factory=dict)

    node: NodeGeometry | None = None
    hidden_anchors: frozenset[str] = frozenset()
    anchor_available: bool = True
    targets: ConnectorTargets | None = None

    def __post_init__(self) -> None:
        if any(not name for name in self.anchors):
            raise ValueError("Layout anchor names must not be empty")
        if not all(
            isinstance(value, (Bounds, PathGeometry)) for value in self.anchors.values()
        ):
            raise TypeError("Layout anchors must map names to Bounds or PathGeometry")
        anchors = dict(self.anchors)
        hidden = set(self.hidden_anchors)
        if self.node is not None:
            for name, member in self.node.members.items():
                if not name:
                    raise ValueError("Member names must not be empty")
                if member.bounds is not None:
                    anchors.setdefault(name, member.bounds)
                    if not member.visible:
                        hidden.add(name)
        if not hidden.issubset(anchors):
            raise ValueError("Hidden anchors must refer to exported geometry")
        object.__setattr__(self, "hidden_anchors", frozenset(hidden))
        object.__setattr__(self, "anchors", MappingProxyType(anchors))
        object.__setattr__(self, "cutouts", MappingProxyType(dict(self.cutouts)))
        for value in self.vertical_guides.values():
            require_length(value)
        object.__setattr__(
            self, "vertical_guides", MappingProxyType(dict(self.vertical_guides))
        )

    def inheriting(self, placements: tuple[Placement, ...]) -> LayoutExports:
        inherited: dict[VerticalAlignment, list[Length]] = {}
        for placement in placements:
            if placement.propagates_guides and not placement.rotation:
                for guide, value in placement.plan.exports.vertical_guides.items():
                    inherited.setdefault(guide, []).append(placement.y + value)
        guides = {
            guide: guide.combine(values)
            for guide, values in inherited.items()
            if guide not in self.vertical_guides
        }
        guides.update(self.vertical_guides)
        return replace(self, vertical_guides=guides) if inherited else self

    def forwarding(self, primary: Placement, bounds: Bounds) -> LayoutExports:
        """Export a wrapped child's named geometry in this plan's coordinates."""
        child = primary.plan.exports
        geometry = child.node
        if geometry is None and not child.anchors:
            return self
        transform = primary.transform
        anchors = {
            name: transform.path(a)
            if isinstance(a, PathGeometry)
            else transform.bounds(a)
            for name, a in child.anchors.items()
        }
        if geometry is not None:
            geometry = NodeGeometry(
                bounds,
                transform.bounds(geometry.visible)
                if geometry.visible is not None and not primary.is_hidden
                else None,
                transform.bounds(geometry.enclosure),
                {
                    k: replace(
                        m,
                        bounds=transform.bounds(m.bounds),
                        visible=m.visible and not primary.is_hidden,
                    )
                    if m.bounds is not None
                    else m
                    for k, m in geometry.members.items()
                },
            )
        hidden = frozenset(anchors) if primary.is_hidden else child.hidden_anchors
        return replace(
            self,
            anchors={**anchors, **self.anchors},
            node=geometry,
            hidden_anchors=self.hidden_anchors | hidden.difference(self.anchors),
        )


@dataclass(frozen=True)
class AnchorGeometry:
    bounds: Bounds
    path: PathGeometry | None
    obstacle: bool
    transform: Transform
    visible: bool


@dataclass(frozen=True)
class ResolvedGeometry:
    """Local placement data resolved in an enclosing coordinate system."""

    geometry: LayoutGeometry
    exports: LayoutExports
    transform: Transform
    hidden: bool
    anchors_available: bool
    obstacle: bool

    @property
    def bounds(self) -> Bounds:
        return self.transform.bounds(self.geometry.bounds)

    @property
    def fitting_bounds(self) -> Bounds:
        return self.transform.bounds(self.geometry.fitting_bounds)

    @property
    def visible(self) -> bool:
        return not self.hidden

    @property
    def visible_bounds(self) -> Bounds | None:
        if self.hidden:
            return None
        node = self.exports.node
        box = node.visible if node else self.geometry.bounds
        return self.transform.bounds(box) if box is not None else None

    @property
    def path(self) -> PathGeometry | None:
        return self.transform.path(self.exports.path) if self.exports.path else None

    def anchor(self, name: str | None = None) -> AnchorGeometry | None:
        if not self.anchors_available:
            return None
        if name is None:
            node = self.exports.node
            box = node.enclosure if node else self.geometry.bounds
            return AnchorGeometry(
                self.transform.bounds(box),
                self.path,
                self.obstacle,
                self.transform,
                self.visible and (node is None or node.visible is not None),
            )
        local = self.exports.anchors.get(name)
        if local is None:
            return None
        if isinstance(local, PathGeometry):
            path = self.transform.path(local)
            bounds = path.bounds
        else:
            path = None
            bounds = self.transform.bounds(local)
        return AnchorGeometry(
            bounds,
            path,
            True,
            self.transform,
            self.visible and name not in self.exports.hidden_anchors,
        )

    @property
    def anchors(self) -> Mapping[str, AnchorGeometry]:
        return MappingProxyType(
            {
                name: a
                for name in self.exports.anchors
                if (a := self.anchor(name)) is not None
            }
        )

    def guide(self, guide: VerticalAlignment) -> tuple[Point, Point] | None:
        y = self.exports.vertical_guides.get(guide)
        if y is None:
            return None
        return self.transform.point(Point(pt(0), y)), self.transform.point(
            Point(self.geometry.bounds.width, y)
        )

    @property
    def guides(self) -> Mapping[VerticalAlignment, tuple[Point, Point]]:
        return MappingProxyType(
            {
                guide: line
                for guide in self.exports.vertical_guides
                if (line := self.guide(guide)) is not None
            }
        )


class LayoutConstraint(Protocol):
    """A local requirement evaluated once when a plan is built."""

    def evaluate(self, available: Bounds) -> LayoutViolation | None: ...


@dataclass(frozen=True)
class FitsWithin:
    """Constrain the projected extent, independently of the placement offset."""

    placement: Placement
    axes: Axes = "both"

    def _excess(self, a: Bounds, b: Bounds) -> AxisSet:
        return AxisSet(b.width > a.width, b.height > a.height)

    def evaluate(self, available: Bounds) -> LayoutViolation | None:
        p = self.placement
        required = p.fitting_bounds
        excess = self._excess(available, required).on(self.axes)
        if not excess:
            return None
        return LayoutViolation(
            excess,
            available,
            required,
            subject=p.child.view_identity,
            kind=self.kind,
            sizing=p.projected_size.sizing,
        )

    @property
    def kind(self) -> Literal["extent", "containment"]:
        return "extent"


class Contains(FitsWithin):
    """Require the projected fitting rectangle to stay inside the frame."""

    @property
    def kind(self) -> Literal["extent", "containment"]:
        return "containment"

    def _excess(self, a: Bounds, b: Bounds) -> AxisSet:
        return AxisSet(
            b.x < a.x or b.x + b.width > a.x + a.width,
            b.y < a.y or b.y + b.height > a.y + a.height,
        )


def _evaluate(
    constraints: Sequence[LayoutConstraint], geometry: LayoutGeometry
) -> tuple[LayoutViolation, ...]:
    return tuple(
        replace(v, available_sizing=geometry.allocation.sizing)
        if v.available_sizing is None and v.available == geometry.bounds
        else v
        for rule in constraints
        if (v := rule.evaluate(geometry.bounds)) is not None
    )


@dataclass(frozen=True)
class LayoutPlan:
    geometry: LayoutGeometry
    placements: tuple[Placement, ...] = ()
    payload: object = None
    exports: LayoutExports = field(default_factory=LayoutExports)
    violations: tuple[LayoutViolation, ...] = ()
    decisions: LayoutDecisions = LayoutDecisions()
    fit: FitDecision[object] | None = field(default=None, compare=False, repr=False)

    constraints: InitVar[Sequence[LayoutConstraint]] = ()
    local_overflow: AxisSet = field(init=False)
    overflow: AxisSet = field(init=False)
    selection: LayoutSelection = field(init=False)

    @property
    def sizing(self) -> SizeDerivation | None:
        return self.geometry.sizing

    @classmethod
    def box(
        cls,
        width: Length | LayoutDimension,
        height: Length | LayoutDimension,
        placements: tuple[Placement, ...] = (),
        *,
        fitting_bounds: Bounds | None = None,
        violations: tuple[LayoutViolation, ...] = (),
        constraints: Sequence[LayoutConstraint] = (),
        payload: object = None,
        exports: LayoutExports | None = None,
    ) -> LayoutPlan:
        geometry = LayoutGeometry.box(width, height, fitting_bounds=fitting_bounds)
        return cls(
            geometry,
            placements,
            payload,
            exports or LayoutExports(),
            violations,
            constraints=constraints,
        )

    @property
    def width(self) -> Length:
        return self.geometry.bounds.width

    @property
    def height(self) -> Length:
        return self.geometry.bounds.height

    def reference_violations(
        self,
        source: ViewIdentity,
        transform: Transform,
        axes: Axes,
        *,
        offer: ProposedSize | None = None,
    ) -> tuple[LayoutViolation, ...]:
        """Preserve evidence from measured-only children without retaining their plans."""
        if not self.overflow.rotated(transform.angle).on(axes):
            return ()
        # Project axes one placement at a time, exactly as fitting does.
        # Two nested non-orthogonal rotations may cancel geometrically while
        # each still propagates the constraint to both axes.
        evidence = list(self.violations)
        for placement in self.placements:
            if placement.contributes_to_fit and placement.plan.overflow:
                nested = placement.plan.reference_violations(
                    placement.child.view_identity,
                    placement.transform,
                    "both",
                    offer=placement.measurement.proposal,
                )
                if self.decisions.has_variant:
                    nested = tuple(
                        replace(v, variants=(self.decisions.variant, *v.variants))
                        for v in nested
                    )
                evidence.extend(nested)
        results = []
        for v in evidence:
            contribution = v.overflow.rotated(transform.angle).on(axes)
            if contribution:
                results.append(
                    replace(
                        v.bound(offer) if offer else v,
                        source=v.source or source,
                        transform=v.transform.then(transform),
                        contribution=contribution,
                        _projected=(
                            v.contribution_for("width")
                            .rotated(transform.angle)
                            .on(axes),
                            v.contribution_for("height")
                            .rotated(transform.angle)
                            .on(axes),
                        ),
                    )
                )
        return tuple(results)

    def require_payload(self, kind: type[_Payload]) -> _Payload:
        if not isinstance(self.payload, kind):
            raise TypeError(
                f"Layout requires a {kind.__name__} payload, got {type(self.payload).__name__}"
            )
        return self.payload

    def fits(self, proposal: ProposedSize, axes: Axes = "both") -> bool:
        return not self.geometry.limits(proposal, self.overflow, axes)

    def assess(self, proposal: ProposedSize, axes: Axes = "both") -> FitAssessment:
        owner = ViewIdentity.root("measurement")
        return assess_fit(
            self.geometry,
            self.overflow,
            proposal,
            axes,
            owner,
            self.failures(owner),
            self.sizing,
        )

    def failures(self, owner: ViewIdentity) -> tuple[ConstraintFailure, ...]:
        return tuple(
            c
            for v in self.reference_violations(owner, Transform(), "both")
            for c in v.failures(owner)
        )

    @classmethod
    def rotating(
        cls, child: LayoutChild, measurement: Measurement, degrees: float
    ) -> LayoutPlan:
        from .geometry import rotated_size

        width, height = rotated_size(measurement.width, measurement.height, degrees)
        p = Placement(
            child,
            measurement,
            (width - measurement.width) / 2,
            (height - measurement.height) / 2,
            rotation=degrees,
        )
        geometry = LayoutGeometry(
            Bounds(pt(0), pt(0), width, height),
            p.fitting_bounds,
            p.projected_size.sizing,
        )
        return cls(geometry, (p,)).forwarding(p)

    @classmethod
    def framing(
        cls,
        child: LayoutChild,
        measured: Measurement,
        allocation: LayoutSize,
        alignment: RelativePoint = RelativePoint.center,
        *,
        required: LayoutSize | None = None,
        violations: tuple[LayoutViolation, ...] = (),
    ) -> LayoutPlan:
        """Align content and constrain its fitting extent within an allocation."""
        width, height = allocation.width.value, allocation.height.value
        size = required or allocation
        offset = measured.geometry.aligned(width, height, alignment)
        fit = measured.geometry.aligned_fit(
            offset, (size.width.value, size.height.value), alignment
        )
        geometry = LayoutGeometry(Bounds(pt(0), pt(0), width, height), fit, size.sizing)
        p = Placement(child, measured, offset.x, offset.y)
        return cls.wrapping(
            p, geometry=geometry, violations=violations, constraints=(FitsWithin(p),)
        )

    @classmethod
    def wrapping(
        cls,
        primary: Placement,
        *,
        geometry: LayoutGeometry | None = None,
        violations: tuple[LayoutViolation, ...] = (),
        constraints: Sequence[LayoutConstraint] = (),
        decisions: LayoutDecisions = LayoutDecisions(),
        fit: FitDecision[object] | None = None,
    ) -> LayoutPlan:
        """Place one child, forwarding its exports and shadow in the wrapper's frame."""
        if geometry is None:
            geometry = primary.plan.geometry
            if geometry.sizing and primary.measurement.proposal:
                geometry = replace(
                    geometry,
                    sizing=primary.measurement.proposal.binding.sizing(geometry.sizing),
                )
        return cls(
            geometry,
            (replace(primary, forwards_shadow=True),),
            violations=violations,
            constraints=constraints,
            decisions=decisions,
            fit=fit,
        ).forwarding(primary)

    def __post_init__(self, constraints: Sequence[LayoutConstraint]) -> None:
        if constraints:
            object.__setattr__(
                self,
                "violations",
                self.violations + _evaluate(constraints, self.geometry),
            )
        combined = AxisSet()
        for violation in self.violations:
            combined |= violation.overflow
        object.__setattr__(self, "local_overflow", combined)
        for p in self.placements:
            if p.contributes_to_fit and p.plan.overflow:
                combined |= p.plan.overflow.rotated(p.rotation)
        object.__setattr__(self, "overflow", combined)
        if self.exports.node is not None and self.exports.node.reserved != self.bounds:
            raise ValueError("Reserved geometry must match the layout size")
        object.__setattr__(self, "exports", self.exports.inheriting(self.placements))
        selection = LayoutSelection.from_placements(self.placements)
        object.__setattr__(self, "selection", selection)
        if selection.alternatives != self.decisions.alternatives:
            object.__setattr__(
                self,
                "decisions",
                replace(self.decisions, alternatives=selection.alternatives),
            )

    @property
    def bounds(self) -> Bounds:
        return self.geometry.bounds

    @property
    def anchor_bounds(self) -> Bounds:
        """Local attachment rectangle for annotations targeting this view."""
        return self.exports.node.enclosure if self.exports.node else self.bounds

    @property
    def node_geometry(self) -> NodeGeometry:
        if self.exports.node is not None:
            return self.exports.node
        members = {
            name: MemberGeometry(
                a.bounds if isinstance(a, PathGeometry) else a,
                visible=name not in self.exports.hidden_anchors,
                obstacle=False,
            )
            for name, a in self.exports.anchors.items()
        }
        return NodeGeometry(self.bounds, self.bounds, self.anchor_bounds, members)

    def forwarding(self, primary: Placement) -> LayoutPlan:
        exports = self.exports.forwarding(primary, self.bounds)
        return self if exports is self.exports else replace(self, exports=exports)

    def vertical_guide(
        self, alignment: VerticalAlignmentName | VerticalAlignment
    ) -> Length:
        guide = resolve_vertical_alignment(alignment)
        if guide in self.exports.vertical_guides:
            return self.exports.vertical_guides[guide]
        value = guide.default_value(self)
        require_length(value)
        return value


@runtime_checkable
class Layout(Protocol):
    """Policies measure children and return placements; they never create layout nodes."""

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan: ...


def checked(plan: LayoutPlan, identity: str | None) -> LayoutPlan:
    for value in (plan.width, plan.height):
        require_length(value)
    if not all(v >= pt(0) for v in (plan.width, plan.height)):
        raise ValueError(
            f"Invalid layout size at {identity}: {(plan.width, plan.height)}"
        )
    return plan


@dataclass(frozen=True)
class _SharedWidthLayout:
    """Center one child within the widest ideal width in its group."""

    group: _SharedWidthGroup

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan:
        (child,) = children
        plan = child.measure(ProposedSize())
        assert context._shared_width is not None
        width = context._shared_width(self.group, context.environment)
        return LayoutPlan.box(
            width,
            plan.allocation.height,
            (Placement(child, plan, (width.value - plan.width) / 2),),
        )


@dataclass(frozen=True)
class _Computation:
    plan: LayoutPlan
    evidence: MeasurementResult | None = None


class _Child:
    def __init__(
        self,
        node: ExpandedView,
        context: LayoutContext,
        shared_widths: dict[_SharedWidthGroup, list[_Child]],
    ) -> None:
        self.node = node
        self.context = context
        self.identity = node.identity
        self.view_identity = node.view_identity
        self.role = node.metadata.role
        self.hidden = node.metadata.hidden
        self.flex = node.metadata.flex
        self.flex_minimum = node.metadata.flex_minimum
        self.stretches_cross_axis = node.metadata.stretches_cross_axis
        self.children = tuple(
            _Child(child, context, shared_widths) for child in node.layout_children
        )
        policy = node.layout
        self.capabilities: LayoutCapabilities = (
            policy.capabilities(self.children)
            if isinstance(policy, _DeclaresCapabilities)
            else LayoutCapabilities()
        )
        if isinstance(node.layout, _SharedWidthLayout):
            (child,) = self.children
            shared_widths.setdefault(node.layout.group, []).append(child)
        self._cache: dict[
            tuple[ProposedSize, MeasurementEnvironment], _Computation
        ] = {}

    def _bound(self, context: LayoutContext) -> _Child:
        if self.context.environment == context.environment:
            return self
        # Bind only this handle. Descendants and the per-occurrence cache
        # are shared, and children inherit the environment on a cache miss.
        bound = copy(self)
        bound.context = context
        return bound

    def measure(
        self,
        proposal: ProposedSize,
        *,
        environment: MeasurementEnvironment | None = None,
        observe: Callable[[MeasurementRequest], None] | None = None,
    ) -> Measurement:
        context = self.context
        if environment is not None and environment != context.environment:
            context = replace(context, environment=environment)
        recorder = context._trace
        key = (proposal, context.environment.restricted(self.capabilities.dependencies))
        cached = self._cache.get(key)
        if recorder is None:
            if cached is None:
                cached = _Computation(self._compute(proposal, context))
                self._cache[key] = cached
            return Measurement(proposal, cached.plan)
        reference = recorder.begin(proposal)
        plan = None
        failure = None
        try:
            plan = cached.plan if cached else self._compute(proposal._local(), context)
        except LayoutOverflow as exc:
            failure = exc
            raise
        finally:
            request = recorder.complete(
                reference,
                self,
                context,
                plan,
                failure,
                cached.evidence if cached else None,
            )
            if observe is not None and (plan is not None or failure is not None):
                observe(request)
        if cached is None:
            self._cache[key] = _Computation(plan, request.result)
        return Measurement(proposal, plan, request)

    def _compute(self, proposal: ProposedSize, context: LayoutContext) -> LayoutPlan:
        try:
            children = tuple(child._bound(context) for child in self.children)
            plan = self.node.layout.measure(proposal, children, context)
            plan = checked(plan, self.identity)
            for modifier in self.node.modifiers:
                if modifier[0] == "alignment_guide":
                    guide, compute = modifier[1]
                    plan = replace(
                        plan,
                        exports=replace(
                            plan.exports,
                            vertical_guides={
                                **plan.exports.vertical_guides,
                                guide: compute(plan),
                            },
                        ),
                    )
            placed: set[ViewIdentity] = set()
            for placement in plan.placements:
                if not any(placement.child is child for child in children):
                    raise ValueError(
                        f"Layout at {self.identity} placed an unrelated child"
                    )
                identity = placement.child.view_identity
                if identity in placed:
                    raise ValueError(
                        f"Layout at {self.identity} placed child {identity} more than once"
                    )
                placed.add(identity)
            return plan
        except LayoutOverflow as error:
            if error.identity is not None:
                raise
            raise LayoutOverflow(
                self.identity, error.available, error.required
            ) from error

    def place(
        self,
        plan: LayoutPlan,
        x: Length = pt(0),
        y: Length = pt(0),
        opacity: float = 1.0,
        shadow: ResolvedShadow | None = None,
        rotation: float = 0,
        *,
        hidden: bool = False,
    ) -> Drawable:
        bounds = Bounds(x, y, plan.width, plan.height)
        if rotation:
            transform = Transform.rotation(rotation, bounds.center)
            return DrawableGroup(
                f"{self.identity}/rotation",
                transform.bounds(bounds),
                DrawableMetadata(
                    grouped=True, group_rotation=rotation, owner=self.view_identity
                ),
                (self.place(plan, x, y, opacity, shadow, hidden=hidden),),
            )
        opacity *= self.node.metadata.opacity
        metadata = DrawableMetadata(
            self.node.animation,
            self.node.transition,
            self.node.animation_boundary,
            opacity,
            owner=self.view_identity,
        )
        if hidden or self.node.metadata.hidden:
            return DrawableGroup(self.identity, bounds, metadata, ())
        shadow = shadow or self.node.metadata.shadow
        child_shadow = None
        if shadow is not None and len(plan.placements) == 1:
            placement = plan.placements[0]
            child = cast(_Child, placement.child)
            if placement.forwards_shadow and child.node.metadata.shadow is None:
                child_shadow, shadow = shadow, None
        children = tuple(
            cast(_Child, placement.child).place(
                placement.plan,
                x + placement.x,
                y + placement.y,
                opacity,
                child_shadow,
                placement.rotation,
                hidden=placement.hidden,
            )
            for placement in plan.placements
        )
        drawable = self.node.make_drawable(
            plan,
            bounds,
            metadata,
            children,
        )
        if shadow is None and not self.node.metadata.grouped:
            return drawable
        return replace(
            drawable,
            metadata=replace(
                drawable.metadata,
                shadow=shadow,
                grouped=self.node.metadata.grouped,
                group_name=self.node.metadata.key
                if self.node.metadata.grouped
                else None,
            ),
        )


def _measure_tree(
    node: ExpandedView, proposal: ProposedSize, context: LayoutContext
) -> tuple[_Child, Measurement]:
    """Keep measurement caches and shared widths local to a layout pass."""
    shared_widths: dict[_SharedWidthGroup, list[_Child]] = {}

    @cache
    def shared_width(
        group: _SharedWidthGroup, environment: MeasurementEnvironment
    ) -> LayoutDimension:
        plans = [
            child.measure(ProposedSize(), environment=environment)
            for child in shared_widths[group]
        ]
        return LayoutDimension.maximum("width", [p.allocation.width for p in plans])

    context = replace(context, _shared_width=shared_width)
    child = _Child(node, context, shared_widths)
    try:
        return child, child.measure(proposal)
    finally:
        shared_widths.clear()
        shared_width.cache_clear()


@dataclass(frozen=True)
class LayoutResult:
    expanded_tree: ExpandedView
    drawable: Drawable
    layout: LayoutSnapshot | None = None


class LayoutEngine:
    """Coordinate measurement, validate plans, then materialize the layout once."""

    def __init__(self, context: LayoutContext) -> None:
        self.context = context

    def measure(
        self,
        node: ExpandedView,
        proposal: ProposedSize,
        *,
        x: Length = pt(0),
        y: Length = pt(0),
        opacity: float = 1.0,
    ) -> Drawable:
        child, measured = _measure_tree(node, proposal, self.context)
        return child.place(measured.plan, x, y, opacity)

    def layout_view(
        self, node: ExpandedView, width: Length = pt(960), height: Length = pt(540)
    ) -> Drawable:
        return self.layout_result(node, width, height).drawable

    def layout_result(
        self,
        node: ExpandedView,
        width: Length,
        height: Length,
        *,
        inspect: bool = False,
        trace: bool = False,
    ) -> LayoutResult:
        context = self.context
        recorder = None
        if trace:
            from .inspection._recording import TraceRecorder

            recorder = TraceRecorder()
            context = replace(context, _trace=recorder)
        child, measurement = _measure_tree(node, ProposedSize(width, height), context)
        plan = measurement.plan
        selected = node.applying_selections(plan)
        canvas = DrawableGroup(
            "canvas",
            Bounds(pt(0), pt(0), width, height),
            DrawableMetadata(),
            (child.place(plan),),
        )
        snapshot = None
        if inspect or trace:
            from .inspection.snapshot import capture

            snapshot = capture(
                child, measurement, canvas, recorder.finish() if recorder else None
            )
        return LayoutResult(selected, canvas, snapshot)
