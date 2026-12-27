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
from .values import LayoutValues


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
    # Opaque wrappers may read any input. Their children still need
    # the same enclosing scopes as they would under a known container.
    return LayoutDependencies.union(
        LayoutDependencies(), *(child.dependencies for child in children)
    )


def relationships_of(
    policy: Layout, children: Sequence[LayoutOccurrence]
) -> Sequence[SharedWidth]:
    """Collect the relationships declared for these occurrences, if any."""
    if isinstance(policy, DeclaresRelationships):
        return policy.relationships(children)
    return ()


@runtime_checkable
class DeclaresPreferences(Protocol):
    """Publish static values for a parent policy before it measures children."""

    def preferences(self, children: Sequence[LayoutOccurrence]) -> LayoutValues: ...


def preferences_of(
    policy: Layout, children: Sequence[LayoutOccurrence]
) -> LayoutValues:
    """Only pass child preferences through wrappers that opt into forwarding."""
    if isinstance(policy, DeclaresPreferences):
        return policy.preferences(children)
    return LayoutValues()
