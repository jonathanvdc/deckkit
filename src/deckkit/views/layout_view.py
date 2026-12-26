from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Hashable
from dataclasses import dataclass, field
from typing import Callable, ClassVar

from ..identity import ViewIdentity
from ..layout import Layout
from ..units import Length
from .view import View


@dataclass(frozen=True, init=False)
class LayoutView(View, ABC):
    """Base class for views whose children are arranged by a layout policy."""

    # Reusable items may share their outer scope while owning private
    # descendants. Keep the item itself addressable by its original identity.
    _scope_children: ClassVar[bool] = False
    _scope_child_contents: ClassVar[bool] = False
    children: tuple[View | None, ...]

    # Alternatives are measured after the ordinary children. Each owns a
    # private key scope and participates in reconciliation only if selected.
    references: tuple[View, ...] = field(default=(), init=False)
    alternatives: tuple[View, ...] = field(default=(), init=False)

    def __init__(
        self,
        *children: View | None,
        references: tuple[View, ...] = (),
        alternatives: tuple[View, ...] = (),
    ) -> None:
        object.__setattr__(self, "children", tuple(children))
        object.__setattr__(self, "references", tuple(references))
        object.__setattr__(self, "alternatives", tuple(alternatives))

    @abstractmethod
    def resolve_layout(self, lookup: Callable[[str], ViewIdentity]) -> Layout:
        """Return the policy used to arrange this occurrence's children."""
        raise NotImplementedError

    @property
    def _selected_keys(self) -> tuple[Hashable, ...]:
        """Authored choices that share a structural slot across builds."""
        return ()

    @property
    def _expanded_spacing(self) -> Length | None:
        """Spacing metadata retained for logical reconciliation, when applicable."""
        return None
