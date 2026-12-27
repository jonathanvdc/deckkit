"""Detached evidence from a single layout pass, in measurement request order."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING, TypedDict

from typing_extensions import Unpack

from ..identity import ViewIdentity
from ..layout import ChildRole, Layout, LayoutGeometry, Overflow, ProposedSize
from ..units import Length
from .queries import Query

if TYPE_CHECKING:
    from ..views import View


@dataclass(frozen=True)
class MeasurementFailure:
    """An overflow raised during a probe and caught by a layout policy."""

    identity: str | None
    available: tuple[Length, Length]
    required: tuple[Length | None, Length | None]


@dataclass(frozen=True)
class MeasurementAttempt:
    """One request, including cache hits. Indices are local to this scene."""

    index: int
    parent: int | None
    identity: ViewIdentity
    key: str | None
    view_type: type[View]
    layout_type: type[Layout]
    role: ChildRole
    proposal: ProposedSize
    geometry: LayoutGeometry | None
    overflow: Overflow
    cached_from: int | None = None
    failure: MeasurementFailure | None = None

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
    where: Callable[[MeasurementAttempt], bool]


@dataclass(frozen=True)
class MeasurementTrace(Query[MeasurementAttempt]):
    attempts: tuple[MeasurementAttempt, ...]

    def walk(self) -> Iterator[MeasurementAttempt]:
        return iter(self.attempts)

    def children(self, attempt: MeasurementAttempt) -> tuple[MeasurementAttempt, ...]:
        """Requests issued directly by this call. Cache hits have no children."""
        if (
            not 0 <= attempt.index < len(self.attempts)
            or self.attempts[attempt.index] is not attempt
        ):
            raise ValueError("Measurement does not belong to this trace")
        return tuple(a for a in self.attempts if a.parent == attempt.index)

    def find_all(
        self,
        *,
        key: str | int | None = None,
        identity: ViewIdentity | None = None,
        view_type: type[object] | None = None,
        layout_type: type[object] | None = None,
        role: ChildRole | None = None,
        cache_hit: bool | None = None,
        where: Callable[[MeasurementAttempt], bool] | None = None,
    ) -> tuple[MeasurementAttempt, ...]:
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

    def find(self, **filters: Unpack[_Filters]) -> MeasurementAttempt:
        return self._one(self.find_all(**filters), filters)
