from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Callable, ClassVar

from ..identity import ViewIdentity
from ..layout import Layout
from ..units import Length
from .view import View

if TYPE_CHECKING:
    from ..expanded_views import LayoutPresentation


@dataclass(frozen=True, init=False)
class LayoutView(View, ABC):
    """Base class for views whose children are arranged by a layout policy."""

    # Reusable items may share their outer scope while owning private
    # descendants. Keep the item itself addressable by its original identity.
    # A layout-only modifier can occupy the same structural slot as
    # its primary child. Explicit keys still establish a new identity.
    _preserves_content_slot: ClassVar[bool] = False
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

    def _child_slot(self, index: int) -> str | int:
        """A local structural slot, superseded by an explicit child key."""
        return index

    @abstractmethod
    def resolve_layout(self, lookup: Callable[[str], ViewIdentity]) -> Layout:
        """Return the policy used to arrange this occurrence's children."""
        raise NotImplementedError

    def resolve_presentation(self) -> LayoutPresentation | None:
        """Optionally customize drawing after child layout."""
        return None

    @property
    def _expanded_spacing(self) -> Length | None:
        """Spacing metadata retained for logical reconciliation, when applicable."""
        return None
