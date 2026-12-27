"""Optional declarations shared by top-level and delegated layout policies."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol, runtime_checkable

from .measurement import (
    Layout,
    LayoutChildInfo,
    LayoutDependencies,
    LayoutOccurrence,
    SharedWidth,
)


@runtime_checkable
class DeclaresDependencies(Protocol):
    """Describe inputs and search guarantees from resolved child information."""

    def dependencies(
        self, children: Sequence[LayoutChildInfo]
    ) -> LayoutDependencies: ...


@runtime_checkable
class DeclaresRelationships(Protocol):
    """Register shared widths before resolving participant inputs."""

    def relationships(
        self, children: Sequence[LayoutOccurrence]
    ) -> Sequence[SharedWidth]: ...


def dependencies_of(
    policy: Layout, children: Sequence[LayoutChildInfo]
) -> LayoutDependencies:
    """Use conservative dependencies for policies without an explicit declaration."""
    if isinstance(policy, DeclaresDependencies):
        return policy.dependencies(children)
    return LayoutDependencies()


def relationships_of(
    policy: Layout, children: Sequence[LayoutOccurrence]
) -> Sequence[SharedWidth]:
    """Collect the relationships declared for these occurrences, if any."""
    if isinstance(policy, DeclaresRelationships):
        return policy.relationships(children)
    return ()
