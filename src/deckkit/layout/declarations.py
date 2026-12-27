"""Optional declarations shared by top-level and delegated layout policies."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Protocol

from .measurement import (
    Layout,
    LayoutChildInfo,
    LayoutDependencies,
    LayoutOccurrence,
    SharedWidth,
)
from .values import LayoutValues


class DeclaresDependencies(Protocol):
    """Describe inputs and search guarantees from resolved child information."""

    def dependencies(
        self, children: Sequence[LayoutChildInfo]
    ) -> LayoutDependencies: ...


class DeclaresRelationships(Protocol):
    """Register shared widths before resolving participant inputs."""

    def relationships(
        self, children: Sequence[LayoutOccurrence]
    ) -> Sequence[SharedWidth]: ...


class DeclaresPreferences(Protocol):
    """Publish static values for a parent policy before it measures children."""

    def preferences(self, children: Sequence[LayoutOccurrence]) -> LayoutValues: ...


def dependencies_of(
    policy: Layout, children: Sequence[LayoutChildInfo]
) -> LayoutDependencies:
    """Use conservative dependencies for policies without an explicit declaration."""
    hook: Callable[[Sequence[LayoutChildInfo]], LayoutDependencies] | None = getattr(
        policy, "dependencies", None
    )
    if callable(hook):
        return hook(children)
    # Opaque wrappers may read any input. Their children still need
    # the same enclosing scopes as they would under a known container.
    return LayoutDependencies.union(
        LayoutDependencies(), *(child.dependencies for child in children)
    )


def relationships_of(
    policy: Layout, children: Sequence[LayoutOccurrence]
) -> Sequence[SharedWidth]:
    """Collect the relationships declared for these occurrences, if any."""
    hook: Callable[[Sequence[LayoutOccurrence]], Sequence[SharedWidth]] | None = (
        getattr(policy, "relationships", None)
    )
    if callable(hook):
        return hook(children)
    return ()


def preferences_of(
    policy: Layout, children: Sequence[LayoutOccurrence]
) -> LayoutValues:
    """Only pass child preferences through wrappers that opt into forwarding."""
    hook: Callable[[Sequence[LayoutOccurrence]], LayoutValues] | None = getattr(
        policy, "preferences", None
    )
    if callable(hook):
        return hook(children)
    return LayoutValues()
