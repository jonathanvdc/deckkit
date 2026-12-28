"""Inline objects keep their own layout, actions and build identity."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from typing_extensions import Self

from ..drawables.inline import InlinePresentation
from ..layout.policies.inline import InlineLayout
from ._ranges import SelectableText, _RangeEdit
from .layout_view import LayoutView
from .view import View


@runtime_checkable
class InlineContent(Protocol):
    """Opt into paragraph composition at the view's intrinsic size."""

    def as_inline(self) -> Inline: ...


@dataclass(frozen=True)
class Inline:
    """Insert a view at its first baseline. The optional key names a text anchor."""

    view: View
    key: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.view, View):
            raise TypeError("Inline requires a View")
        if self.key is not None and (not isinstance(self.key, str) or not self.key):
            raise ValueError("An inline anchor needs a nonempty key")

    def as_inline(self) -> Inline:
        return self


@dataclass(frozen=True, init=False)
class _InlineParagraph(SelectableText, LayoutView):
    paragraph_type: type[SelectableText]

    def __init__(
        self, paragraph_type: type[SelectableText], body: SelectableText, *objects: View
    ) -> None:
        super().__init__(*objects, body)
        object.__setattr__(self, "paragraph_type", paragraph_type)

    @property
    def _identity_type(self) -> type[SelectableText]:
        return self.paragraph_type

    def resolve_layout(self, lookup: object) -> InlineLayout:
        return InlineLayout()

    def resolve_presentation(self) -> InlinePresentation:
        return InlinePresentation()

    def _edit(self, edit: _RangeEdit) -> Self:
        *objects, paragraph = self.children
        assert isinstance(paragraph, SelectableText)
        result = self._copy()
        object.__setattr__(result, "children", (*objects, paragraph._edit(edit)))
        return result
