"""Detached evidence from a single layout pass, in measurement request order."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from functools import cached_property
from typing import TYPE_CHECKING, TypedDict, Union

from typing_extensions import Unpack

from ..fitting import FitDecision
from ..identity import ViewIdentity
from ..layout import (
    Axes,
    AxisSet,
    ChildRole,
    ConstraintFailure,
    FitAssessment,
    Layout,
    LayoutDecisions,
    LayoutGeometry,
    ProposedSize,
    assess_fit,
)
from ..layout.provenance import SizeDerivation
from ..units import Length
from .queries import Query

if TYPE_CHECKING:
    from ..views import View
    from .snapshot import LayoutNode


@dataclass(frozen=True)
class _MeasurementRef:
    """A producing request in exactly one layout pass."""

    scope: object
    index: int
    parent: int | None


@dataclass(frozen=True)
class MeasurementFailure:
    """An overflow raised during a probe and caught by a layout policy."""

    identity: str | None
    available: tuple[Length, Length]
    required: tuple[Length | None, Length | None]


@dataclass(frozen=True)
class OpaqueValue:
    """Type information retained in place of an arbitrary live object."""

    type_name: str


SnapshotValue = Union[bool, int, float, str, Length, ViewIdentity, None, OpaqueValue]


@dataclass(frozen=True)
class EnvironmentOverride:
    """Safe snapshot of a named input. Opaque objects retain only their type name."""

    name: str
    type_name: str
    value: SnapshotValue
    relevant: bool


@dataclass(frozen=True)
class MeasurementResult:
    """One computation. Reuse of its plan shares this detached result."""

    origin: int
    geometry: LayoutGeometry | None
    overflow: AxisSet
    failure: MeasurementFailure | None = None
    violations: tuple[ConstraintFailure, ...] = ()
    fit: FitDecision[object] | None = None
    decisions: LayoutDecisions | None = None

    @property
    def sizing(self) -> SizeDerivation | None:
        return self.geometry.sizing if self.geometry else None


@dataclass(frozen=True)
class MeasurementRequest:
    """One request, including cache hits. Indices are local to this scene."""

    index: int
    parent: int | None
    identity: ViewIdentity
    key: str | None
    view_type: type[View]
    layout_type: type[Layout]
    role: ChildRole
    proposal: ProposedSize
    environment: tuple[EnvironmentOverride, ...]
    result: MeasurementResult
    _input: ProposedSize = field(repr=False, compare=False)

    @property
    def sizing(self) -> SizeDerivation | None:
        return (
            self.proposal.binding.sizing(self.result.sizing)
            if self.result.sizing
            else None
        )

    @property
    def cached_from(self) -> int | None:
        return self.result.origin if self.result.origin != self.index else None

    @property
    def constraints(self) -> tuple[ConstraintFailure, ...]:
        return self.constraints_for(self.proposal)

    def constraints_for(
        self, proposal: ProposedSize, axes: Axes = "both"
    ) -> tuple[ConstraintFailure, ...]:
        """Apply a fit test to recorded geometry, including ideal-size probes."""
        return self.assess(proposal, axes).constraints

    def probe(self, proposal: ProposedSize, axes: Axes) -> FitAssessment:
        """Keep the test relative to the search's input for later reuse."""
        return self.assess(proposal, axes, measured=self._input)

    def assess(
        self,
        proposal: ProposedSize,
        axes: Axes = "both",
        *,
        measured: ProposedSize | None = None,
    ) -> FitAssessment:
        binding = (measured or self.proposal).binding
        return assess_fit(
            self.result.geometry,
            self.result.overflow,
            proposal,
            axes,
            self.identity,
            tuple(binding.failure(v) for v in self.result.violations),
            binding.sizing(self.result.sizing) if self.result.sizing else None,
        )

    @property
    def cache_hit(self) -> bool:
        return self.cached_from is not None


class _Filters(TypedDict, total=False):
    key: str | int
    identity: ViewIdentity
    view_type: type[object]
    layout_type: type[object]
    role: ChildRole
    cache_hit: bool
    where: Callable[[MeasurementRequest], bool]


@dataclass(frozen=True)
class MeasurementTrace(Query[MeasurementRequest]):
    requests: tuple[MeasurementRequest, ...]

    def walk(self) -> Iterator[MeasurementRequest]:
        return iter(self.requests)

    @cached_property
    def _children(self) -> tuple[tuple[MeasurementRequest, ...], ...]:
        buckets: list[list[MeasurementRequest]] = [[] for _ in self.requests]
        for request in self.requests:
            if request.parent is not None:
                buckets[request.parent].append(request)
        return tuple(tuple(group) for group in buckets)

    @cached_property
    def _by_identity(self) -> dict[ViewIdentity, tuple[MeasurementRequest, ...]]:
        index: dict[ViewIdentity, list[MeasurementRequest]] = {}
        for r in self.requests:
            index.setdefault(r.identity, []).append(r)
        return {identity: tuple(group) for identity, group in index.items()}

    def _require(self, request: MeasurementRequest) -> None:
        if (
            not 0 <= request.index < len(self.requests)
            or self.requests[request.index] is not request
        ):
            raise ValueError("Measurement does not belong to this trace")

    def parent(self, request: MeasurementRequest) -> MeasurementRequest | None:
        self._require(request)
        return self.requests[request.parent] if request.parent is not None else None

    def children(self, request: MeasurementRequest) -> tuple[MeasurementRequest, ...]:
        """Requests issued directly by this call. Cache hits have no children."""
        self._require(request)
        return self._children[request.index]

    def descendants(
        self, request: MeasurementRequest
    ) -> tuple[MeasurementRequest, ...]:
        result = []
        stack = list(reversed(self.children(request)))
        while stack:
            child = stack.pop()
            result.append(child)
            stack.extend(reversed(self._children[child.index]))
        return tuple(result)

    def requests_for(
        self, node: LayoutNode | ViewIdentity
    ) -> tuple[MeasurementRequest, ...]:
        if isinstance(node, ViewIdentity):
            return self._by_identity.get(node, ())
        if node.measurement is not None:
            self._require(node.measurement)
        return self._by_identity.get(node.identity, ())

    def find_all(
        self,
        *,
        key: str | int | None = None,
        identity: ViewIdentity | None = None,
        view_type: type[object] | None = None,
        layout_type: type[object] | None = None,
        role: ChildRole | None = None,
        cache_hit: bool | None = None,
        where: Callable[[MeasurementRequest], bool] | None = None,
    ) -> tuple[MeasurementRequest, ...]:
        return self._select(
            lambda a: (
                (key is None or a.key == str(key))
                and (identity is None or a.identity == identity)
                and (view_type is None or issubclass(a.view_type, view_type))
                and (layout_type is None or issubclass(a.layout_type, layout_type))
                and (role is None or a.role is role)
                and (cache_hit is None or a.cache_hit == cache_hit)
            ),
            where,
        )

    def find(self, **filters: Unpack[_Filters]) -> MeasurementRequest:
        return self._one(self.find_all(**filters), filters)
