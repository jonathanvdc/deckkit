"""Detached evidence from a single layout pass, in measurement request order."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from functools import cached_property
from typing import TYPE_CHECKING, TypedDict

from typing_extensions import Unpack

from ..identity import ViewIdentity
from ..layout import ChildRole
from ..layout.evidence import MeasurementRequest
from .queries import Query

if TYPE_CHECKING:
    from .snapshot import LayoutNode


class _Filters(TypedDict, total=False):
    key: str | int
    identity: ViewIdentity
    view_type: type[object]
    layout_type: type[object]
    role: ChildRole
    cache_hit: bool
    where: Callable[[MeasurementRequest], bool]


@dataclass(frozen=True)
class MeasurementStats:
    """Actual work in one trace or below one request."""

    requests: int
    cache_hits: int

    @property
    def computations(self) -> int:
        return self.requests - self.cache_hits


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
        if not isinstance(request, MeasurementRequest):
            raise TypeError("Expected a measurement request from this trace")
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

    @cached_property
    def _stats(self) -> tuple[MeasurementStats, ...]:
        # Requests are recorded in preorder. Accumulate child totals
        # bottom-up, with one extra bucket for the complete trace.
        calls = [0] * (len(self.requests) + 1)
        hits = [0] * len(calls)
        for r in reversed(self.requests):
            target = -1 if r.parent is None else r.parent
            calls[target] += 1 + calls[r.index]
            hits[target] += r.cache_hit + hits[r.index]
        return tuple(MeasurementStats(n, h) for n, h in zip(calls, hits))

    @property
    def stats(self) -> MeasurementStats:
        """Totals for the entire build, including top-level requests."""
        return self._stats[-1]

    def descendant_stats(self, request: MeasurementRequest) -> MeasurementStats:
        """Count only actual descendants of this request.

        Cache hits have no descendants. Counts never replay an earlier
        computation against a new proposal.
        """
        self._require(request)
        return self._stats[request.index]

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
