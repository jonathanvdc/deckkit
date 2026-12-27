from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any, ClassVar

from ..context import Context
from .view import View

if TYPE_CHECKING:
    from ..layout import LayoutValueKey


class CompositeView(View, ABC):
    """A view described by composing other views."""

    forwarded_layout_preferences: ClassVar[tuple[LayoutValueKey[Any], ...]] = ()
    forwarded_layout_values: ClassVar[tuple[LayoutValueKey[Any], ...]] = ()

    def _resolve_body(self, context: Context) -> View:
        """Resolve the body used during expansion."""
        return self.body(context)

    @abstractmethod
    def body(self, context: Context) -> View:
        """Return this component's composition for the current context."""
        raise NotImplementedError
