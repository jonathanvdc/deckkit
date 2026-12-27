"""Component hooks for overriding selected effects within one slide build."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Generic, TypeVar

from ..animation import BuildChange, LocalAnimation
from ..context import Context
from .composite_view import CompositeView
from .view import View, _as_view

Model = TypeVar("Model")


class BuildAnimatedView(Generic[Model]):
    """Mix into a composite view to animate changes between its build states."""

    def build_state(self, context: Context) -> Model:
        raise NotImplementedError

    def animate_build(
        self, change: BuildChange[Model], context: Context
    ) -> LocalAnimation | None:
        raise NotImplementedError


@dataclass(frozen=True, init=False)
class BuildSlot(CompositeView):
    """A named subtree whose painted content a local animation can replace."""

    content: View

    def __init__(self, name: str, content: str | View) -> None:
        if not isinstance(name, str) or not name:
            raise ValueError("A build slot must have a nonempty name")
        object.__setattr__(self, "content", _as_view(content, "BuildSlot.content"))
        object.__setattr__(self, "_modifiers", (("key", name),))

    def body(self, context: Context) -> View:
        return self.content
