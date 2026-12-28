"""Keyword schemas shared by layout queries, comparisons and stability checks."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Literal, TypedDict

from ..animation import StepEnum
from ..identity import KeyScope, ViewIdentity
from ..layout import ChildRole
from ..units import Length

if TYPE_CHECKING:
    from .snapshot import LayoutNode

_When = Literal["always", "present", "visible"]


class _NodeFilters(TypedDict, total=False):
    key: str | int
    tag: str
    identity: ViewIdentity
    scope: KeyScope
    view_type: type[object]
    layout_type: type[object]
    hidden: bool
    overflow: bool
    local_overflow: bool
    role: ChildRole


class _LayoutFilters(_NodeFilters, total=False):
    where: Callable[[LayoutNode], bool]


class _Window(_LayoutFilters, total=False):
    from_step: int | StepEnum
    through_step: int | StepEnum
    when: _When


class _Options(_Window, total=False):
    tolerance: Length | None
