"""Measurement services, policy contracts and call results."""

from __future__ import annotations

from collections.abc import Callable, Hashable, Sequence
from dataclasses import dataclass, field, replace
from enum import Enum, auto
from functools import cached_property
from typing import (
    TYPE_CHECKING,
    Any,
    Protocol,
    TypeVar,
    cast,
    runtime_checkable,
)

from ..fonts import FontResolver
from ..geometry import Transform
from ..identity import KeyScope, ViewIdentity
from ..measurement import TextMeasurer
from ..units import Length, exceeds, pt
from .axes import Axes, AxisSet
from .constraints import ConstraintFailure, FitAssessment, LayoutViolation
from .dimensions import LayoutDimension, LayoutSize
from .geometry import LayoutGeometry
from .proposals import ProposedSize
from .provenance import ProposalBinding, SizeExpression
from .values import LayoutValues, _TypedKey

if TYPE_CHECKING:
    from ..views import View
    from .evidence import MeasurementRequest
    from .placement import Placement
    from .plans import LayoutPlan, LayoutResult


class SharedWidthGroup:
    """An identity shared by the layout nodes that use one width."""

    __slots__ = ()


_Value = TypeVar("_Value", bound=Hashable)


@dataclass(frozen=True, eq=False)
class MeasurementKey(_TypedKey[_Value]):
    """Identity-keyed, typed input that can vary between layout probes."""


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
        return MeasurementEnvironment(
            self.without(key)._values | {(key, key.checked(value))}
        )


@dataclass(frozen=True)
class LayoutContext:
    """Services available while views respond to layout proposals."""

    measurer: TextMeasurer
    font_resolver: FontResolver
    environment: MeasurementEnvironment = MeasurementEnvironment()
    tracing: bool = False
    _shared_width: (
        Callable[
            [SharedWidthGroup, MeasurementEnvironment],
            LayoutDimension,
        ]
        | None
    ) = field(default=None, repr=False, compare=False)

    def shared_width(self, group: SharedWidthGroup) -> LayoutDimension:
        """Maximum ideal width of the group's participants in this environment."""
        if self._shared_width is None:
            raise ValueError(
                "Shared widths require an active layout pass and a declaration in relationships()"
            )
        return self._shared_width(group, self.environment)


@dataclass(frozen=True)
class LayoutRejection:
    """A failed sizing comparison without a live exception or traceback."""

    limit: LayoutDimension | LayoutSize
    demand: LayoutDimension | LayoutSize
    owner: ViewIdentity | None = None
    variants: tuple[Hashable, ...] = ()
    reason: str | None = None
    projection: tuple[AxisSet, AxisSet] = (AxisSet(width=True), AxisSet(height=True))
    comparisons: tuple[tuple[LayoutDimension, LayoutDimension], ...] = field(init=False)
    available: tuple[Length | None, Length | None] = field(init=False)
    required: tuple[Length | None, Length | None] = field(init=False)

    def __post_init__(self) -> None:
        available, required = self.limit, self.demand
        pairs: tuple[tuple[LayoutDimension, LayoutDimension], ...]
        if isinstance(available, LayoutSize) and isinstance(required, LayoutSize):
            pairs = (
                (available.width, required.width),
                (available.height, required.height),
            )
        elif (
            isinstance(available, LayoutDimension)
            and isinstance(required, LayoutDimension)
            and available.axis == required.axis
        ):
            pairs = ((available, required),)
        else:
            raise ValueError("Overflow requires matching dimensions")
        object.__setattr__(
            self,
            "comparisons",
            tuple((a, b) for a, b in pairs if exceeds(b.value, a.value)),
        )
        if not self.comparisons:
            raise ValueError("Overflow requires a dimension exceeding its limit")
        limits = {a.axis: a.value for a, b in pairs}
        demands = {b.axis: b.value for a, b in self.comparisons}
        object.__setattr__(
            self, "available", (limits.get("width"), limits.get("height"))
        )
        object.__setattr__(
            self, "required", (demands.get("width"), demands.get("height"))
        )

    def _bound(
        self, owner: ViewIdentity, binding: ProposalBinding | None = None
    ) -> LayoutRejection:
        if not binding and self.owner is not None:
            return self
        return replace(
            self,
            owner=self.owner or owner,
            limit=self.limit.bound(binding) if binding else self.limit,
            demand=self.demand.bound(binding) if binding else self.demand,
        )

    def exception(self) -> LayoutOverflow:
        """Create a fresh error if this probe has become a mandatory layout."""
        return LayoutOverflow(
            self.limit,
            self.demand,
            owner=self.owner,
            variants=self.variants,
            reason=self.reason,
            _projection=self.projection,
        )

    def failures(self, owner: ViewIdentity) -> tuple[ConstraintFailure, ...]:
        origin = self.owner or owner
        return tuple(
            ConstraintFailure(
                origin,
                origin,
                a,
                b,
                self.projection[0 if a.axis == "width" else 1],
                "exception",
                variants=self.variants,
                reason=self.reason,
            )
            for a, b in self.comparisons
        )


class LayoutOverflow(ValueError):
    """A failed probe retaining local comparisons and their parent-axis effects."""

    def __init__(
        self,
        available: LayoutDimension | LayoutSize,
        required: LayoutDimension | LayoutSize,
        *,
        owner: ViewIdentity | None = None,
        variants: tuple[Hashable, ...] = (),
        reason: str | None = None,
        _projection: tuple[AxisSet, AxisSet] = (
            AxisSet(width=True),
            AxisSet(height=True),
        ),
    ):
        self.rejection = LayoutRejection(
            available, required, owner, variants, reason, _projection
        )
        self.identity = str(owner) if owner else None
        self.available = self.rejection.available
        self.required = self.rejection.required
        component = (
            self.identity.rsplit("/", 1)[-1].rsplit(".", 1)[-1]
            if self.identity
            else "View"
        )
        details = " ".join(
            f"{component} needs {b.value.points:,.6g} pt of {a.axis}, "
            f"but only {a.value.points:,.6g} pt is available."
            for a, b in self.rejection.comparisons
        )
        if reason:
            details = f"{reason}. {details}"
        path = f"\nView path: {self.identity}" if self.identity else ""
        super().__init__(
            f"{details} Shorten content, increase its frame, or allocate flexible space."
            f"{path}"
        )

    def in_variant(self, key: Hashable) -> LayoutOverflow:
        return replace(
            self.rejection, variants=(key, *self.rejection.variants)
        ).exception()

    def rotated(self, degrees: float) -> LayoutOverflow:
        """Project each local axis separately through the enclosing rotation."""
        width, height = self.rejection.projection
        return replace(
            self.rejection, projection=(width.rotated(degrees), height.rotated(degrees))
        ).exception()


class ChildRole(Enum):
    CONTENT = auto()
    REFERENCE = auto()
    ALTERNATIVE = auto()


@dataclass(frozen=True)
class LayoutTraits:
    """Information used by a parent when arranging a child."""

    hidden: bool = False
    preferences: LayoutValues = field(default_factory=LayoutValues)


@dataclass(frozen=True, eq=False)
class LayoutOccurrence:
    """Static identity of one expanded view, independent of a layout pass."""

    identity: ViewIdentity
    key: str | None
    scope: KeyScope
    view_type: type[View]
    layout_type: type[Layout]
    role: ChildRole
    traits: LayoutTraits
    keyed_descendants: tuple[ViewIdentity, ...] = field(default=(), repr=False)
    tags: frozenset[str] = frozenset()

    @property
    def anchor_owners(self) -> tuple[ViewIdentity, ...]:
        """This child and the descendants addressable from its enclosing scope."""
        return (self.identity, *self.keyed_descendants)


@dataclass(frozen=True)
class SharedWidth:
    """Read a shared width and optionally contribute a direct child's ideal width."""

    group: SharedWidthGroup
    participant: LayoutOccurrence | None = None


@dataclass(frozen=True)
class LayoutDependencies:
    """Subtree inputs and those for which increasing a value can only worsen fit.

    Undeclared policies use every input and make no search guarantees.
    """

    inputs: frozenset[MeasurementKey[Any]] | None = None
    monotone: frozenset[MeasurementKey[Any]] = frozenset()
    # A possible cache dependency (including unknown inputs or a shared width)
    # does not prove the subtree contains a participant in a sizing scope.
    required: frozenset[MeasurementKey[Any]] = frozenset()
    # A layout can preserve fit at its own boundary while shifting its
    # fitting rectangle inside its allocation. That is not composable.
    simple_box: bool = False

    def reading(
        self, key: MeasurementKey[Any], *, required: bool = False
    ) -> LayoutDependencies:
        """Add an input, optionally requiring it from an enclosing scope."""
        return replace(
            self,
            inputs=None if self.inputs is None else self.inputs | {key},
            monotone=self.monotone - {key},
            required=self.required | {key} if required else self.required,
        )

    def providing(self, *keys: MeasurementKey[Any]) -> LayoutDependencies:
        """Hide locally supplied inputs from the enclosing sizing scope."""
        return replace(
            self,
            inputs=None if self.inputs is None else self.inputs.difference(keys),
            monotone=self.monotone.difference(keys),
            required=self.required.difference(keys),
        )

    def including_width(self, group: LayoutDependencies) -> LayoutDependencies:
        # Changes to a shared width can improve or worsen another child's fit.
        if self.inputs is None or group.inputs is None:
            return replace(self, inputs=None, monotone=frozenset())
        return replace(
            self,
            inputs=self.inputs | group.inputs,
            monotone=self.monotone - group.inputs,
        )

    def reads(self, key: MeasurementKey[Any]) -> bool:
        return self.inputs is None or key in self.inputs

    def is_monotone(self, key: MeasurementKey[Any]) -> bool:
        return not self.reads(key) or key in self.monotone

    @classmethod
    def union(cls, *dependencies: LayoutDependencies) -> LayoutDependencies:
        """Read all inputs of the combined policies, without assuming monotonicity."""
        inputs: set[MeasurementKey[Any]] | None = set()
        required: set[MeasurementKey[Any]] = set()
        for dependency in dependencies:
            required.update(dependency.required)
            if dependency.inputs is None:
                inputs = None
            elif inputs is not None:
                inputs.update(dependency.inputs)
        return cls(
            None if inputs is None else frozenset(inputs), required=frozenset(required)
        )

    @classmethod
    def combining(cls, children: Sequence[LayoutChildInfo]) -> LayoutDependencies:
        return cls.union(*(child.dependencies for child in children))

    @classmethod
    def preserving(cls, children: Sequence[LayoutChildInfo]) -> LayoutDependencies:
        """Preserve whether a child fits, with no promise about geometry."""
        combined = cls.combining(children)
        if not combined.inputs:
            return combined
        safe = frozenset(
            k
            for k in combined.inputs
            if all(c.dependencies.is_monotone(k) for c in children)
        )
        return replace(combined, monotone=safe)

    @classmethod
    def boxes(cls, children: Sequence[LayoutChildInfo]) -> LayoutDependencies:
        """Compose boxes whose allocation and fitting rectangle grow together.

        Simple boxes occupy their allocation, use the default top guide,
        and grow componentwise for each monotone input. Even an input-independent
        sibling can affect alignment if it supplies a different fitting origin.
        """
        if not all(c.dependencies.simple_box for c in children):
            return cls.combining(children)
        return replace(cls.preserving(children), simple_box=True)


class LayoutChildInfo(Protocol):
    """Read-only information available during dependency resolution."""

    @property
    def occurrence(self) -> LayoutOccurrence: ...
    @property
    def traits(self) -> LayoutTraits:
        return self.occurrence.traits

    @property
    def dependencies(self) -> LayoutDependencies: ...


class LayoutChild(LayoutChildInfo, Protocol):
    """A child that can be measured during the active pass."""

    @property
    def view_identity(self) -> ViewIdentity:
        return self.occurrence.identity

    @property
    def identity(self) -> str:
        return str(self.view_identity)

    def probe(
        self,
        proposal: ProposedSize,
        *,
        environment: MeasurementEnvironment | None = None,
        observe: Callable[[MeasurementRequest], None] | None = None,
    ) -> Measurement | LayoutRejection: ...

    def measure(
        self,
        proposal: ProposedSize,
        *,
        environment: MeasurementEnvironment | None = None,
        observe: Callable[[MeasurementRequest], None] | None = None,
    ) -> Measurement:
        """Measure a mandatory child, raising any unsatisfied requirement."""
        result = self.probe(proposal, environment=environment, observe=observe)
        if isinstance(result, LayoutRejection):
            raise result.exception()
        return result


@dataclass(frozen=True)
class Measurement:
    """The proposal and its result. Synthetic placements can have no proposal."""

    child: LayoutChild
    proposal: ProposedSize | None
    result: LayoutResult
    _request: MeasurementRequest | None = field(
        default=None, init=False, compare=False, repr=False
    )

    def __post_init__(self) -> None:
        if self.result.owner != self.child.view_identity:
            raise ValueError("A measurement must belong to its child")
        measured_at = self.result.measured_at
        if measured_at is not None:
            if self.proposal is None or self.proposal != measured_at:
                raise ValueError("A different proposal requires a new measurement")
            if measured_at._traced and not self.proposal._traced:
                object.__setattr__(self, "proposal", self.proposal._input("proposal"))

    @classmethod
    def _recorded(
        cls, child: LayoutChild, result: LayoutResult, request: MeasurementRequest
    ) -> Measurement:
        # A structural replacement is a new measurement and drops this association.
        value = cls(child, request.local_proposal, result)
        object.__setattr__(value, "_request", request)
        return value

    @cached_property
    def values(self) -> LayoutValues:
        if self.proposal is not None and self.proposal._traced:
            return self.result.values.bound(self.proposal.binding)
        return self.result.values

    @property
    def request(self) -> MeasurementRequest | None:
        return self._request

    def place(
        self,
        x: Length = pt(0),
        y: Length = pt(0),
        *,
        propagates_guides: bool = True,
        rotation: float = 0,
        contributes_to_fit: bool = True,
        forwards_shadow: bool = False,
        hidden: bool = False,
    ) -> Placement:
        """Place the child that produced this measurement."""
        from .placement import Placement

        return Placement(
            self,
            x,
            y,
            propagates_guides=propagates_guides,
            rotation=rotation,
            contributes_to_fit=contributes_to_fit,
            forwards_shadow=forwards_shadow,
            hidden=hidden,
        )

    @property
    def width(self) -> Length:
        return self.result.width

    @property
    def height(self) -> Length:
        return self.result.height

    @cached_property
    def resolved_geometry(self) -> LayoutGeometry:
        if self.proposal is not None and self.proposal._traced:
            return self.result.geometry.bound(self.proposal.binding)
        return self.result.geometry

    @cached_property
    def geometry(self) -> LayoutGeometry:
        """Forward the measured result using the proposal at this call site."""
        geometry = self.resolved_geometry
        if self._request is None:
            return geometry

        def forward(d: LayoutDimension) -> LayoutDimension:
            source = SizeExpression(
                d.axis,
                d.value,
                "forward",
                (d.source,) if d.source else (),
                request=self._request,
            )
            return replace(d, source=source)

        return geometry.map_rectangles(
            lambda r: r.sized(LayoutSize(forward(r.width), forward(r.height)))
        )

    @property
    def size(self) -> LayoutSize:
        return self.geometry.size

    @property
    def allocation(self) -> LayoutSize:
        return self.geometry.allocation.size

    def projected_violations(
        self, transform: Transform, axes: Axes = "both"
    ) -> tuple[LayoutViolation, ...]:
        violations = self.result.summary.projected_violations(transform, axes)
        if self.proposal is None or not self.proposal._traced:
            return violations
        return tuple(v.bound(self.proposal.binding) for v in violations)

    def fits(self, proposal: ProposedSize, axes: Axes = "both") -> bool:
        return self.result.summary.fits(proposal, axes)

    def assess(self, proposal: ProposedSize, axes: Axes = "both") -> FitAssessment:
        summary = self.result.summary
        offer = self._request.proposal if self._request else self.proposal
        if offer is not None and offer._traced:
            summary = summary.bound(offer.binding)
        return summary.assess(proposal, axes)


@runtime_checkable
class Layout(Protocol):
    """Policies measure children and return placements; they never create layout nodes."""

    def measure(
        self,
        proposal: ProposedSize,
        children: Sequence[LayoutChild],
        context: LayoutContext,
    ) -> LayoutPlan: ...
