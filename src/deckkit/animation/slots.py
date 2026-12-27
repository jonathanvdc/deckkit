"""Local animation sequences for components and named build slots."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import TYPE_CHECKING, Generic, TypeVar, Union

from ..units import require_positive
from .timeline import AfterPrevious, WithPrevious
from .transitions import Animation

if TYPE_CHECKING:
    from ..drawables.drawable import TextSource
    from ..views.view import View


@dataclass(frozen=True)
class Typing:
    """Cadence for revealing text in groups of user-perceived characters."""

    interval: float = 0.055
    characters_per_step: int = 1

    def __post_init__(self) -> None:
        require_positive(self.interval, "Typing interval")
        if type(self.characters_per_step) is not int or self.characters_per_step < 1:
            raise ValueError("Typing characters_per_step must be a positive integer")


_DEFAULT_TYPING = Typing()
_DEFAULT_SLOT_ANIMATION = Animation.discrete()


Model = TypeVar("Model")


@dataclass(frozen=True)
class BuildChange(Generic[Model]):
    """The authored endpoint models of one animated view occurrence."""

    before: Model | None
    after: Model | None


class Endpoint(Enum):
    BEFORE = "before"
    AFTER = "after"
    HIDDEN = "hidden"


@dataclass(frozen=True)
class _SlotDestination:
    text: TextSource | None = None


@dataclass(frozen=True)
class _TextPrefix:
    end: int


@dataclass(frozen=True)
class _ReplaceAt:
    offset: float
    content: View | Endpoint | _TextPrefix
    animation: Animation


@dataclass(frozen=True)
class _RevealAt:
    offset: float = 0.0


_SlotPlan = tuple[Union[_ReplaceAt, _RevealAt], ...]


@dataclass(frozen=True)
class SlotAction(ABC):
    """An action targeting a named slot in the current component."""

    slot: str

    def __post_init__(self) -> None:
        if not isinstance(self.slot, str) or not self.slot:
            raise ValueError("An animation slot must have a nonempty name")

    @abstractmethod
    def _plan(self, destination: _SlotDestination) -> _SlotPlan:
        """Describe operations timed relative to the start of this action."""


@dataclass(frozen=True, init=False)
class SetSlot(SlotAction):
    """Replace a view-local slot's content, using text, a view, or an endpoint."""

    content: View | Endpoint
    animation: Animation

    def __init__(
        self,
        slot: str,
        content: str | View | Endpoint,
        animation: Animation = _DEFAULT_SLOT_ANIMATION,
    ) -> None:
        from ..views.view import _as_view

        super().__init__(slot)
        if not isinstance(content, Endpoint):
            content = _as_view(content, "SetSlot.content")
        object.__setattr__(self, "content", content)
        object.__setattr__(self, "animation", animation)

    def _plan(self, destination: _SlotDestination) -> _SlotPlan:
        return (
            _ReplaceAt(
                self.animation.delay, self.content, replace(self.animation, delay=0)
            ),
        )


@dataclass(frozen=True)
class TypeSlot(SlotAction):
    """Type a slot's destination text, leaving any leading text visible."""

    typing: Typing = _DEFAULT_TYPING
    from_boundary: str | None = None
    preceding_graphemes: int = 0

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.typing, Typing):
            raise TypeError("TypeSlot requires a Typing value")
        if type(self.preceding_graphemes) is not int or self.preceding_graphemes < 0:
            raise ValueError(
                "TypeSlot preceding_graphemes must be a nonnegative integer"
            )
        if self.from_boundary is not None and (
            not isinstance(self.from_boundary, str) or not self.from_boundary
        ):
            raise ValueError("A text boundary must have a nonempty name")

    def _plan(self, destination: _SlotDestination) -> _SlotPlan:

        source = destination.text
        if source is None:
            raise ValueError(
                f"{self.slot!r} must contain one destination text block for TypeSlot"
            )

        first = 0
        if self.from_boundary is not None:
            try:
                first = source.index.boundary(self.from_boundary)
            except ValueError:
                raise ValueError(
                    f"{self.slot!r} has no text boundary {self.from_boundary!r}"
                ) from None
        boundaries = source.index.ends
        if first and first not in boundaries:
            raise ValueError(f"Text boundary {self.from_boundary!r} splits a grapheme")
        ends = [end for end in boundaries if end > first]
        discrete = Animation.discrete()
        stride = self.typing.characters_per_step
        batch, partial = divmod(self.preceding_graphemes, stride)
        if not ends:
            delay = (batch + bool(partial)) * self.typing.interval
            finish = _ReplaceAt(delay, Endpoint.AFTER, discrete)
            if first and delay:
                # The prefix is already the complete destination. Show it
                # immediately and keep the sequence clock for later actions.
                return (_ReplaceAt(0, Endpoint.AFTER, discrete), finish)
            return (finish,)

        # A batch can straddle consecutive text slots. Schedule all
        # pieces against the same clock and finish the last partial batch.
        stops = ends[stride - partial - 1 :: stride]
        if not stops or stops[-1] != ends[-1]:
            stops.append(ends[-1])
        return (
            _ReplaceAt(0, _TextPrefix(first), discrete),
            *(
                _ReplaceAt(
                    index * self.typing.interval,
                    Endpoint.AFTER if end == ends[-1] else _TextPrefix(end),
                    discrete,
                )
                for index, end in enumerate(stops, start=batch + 1)
            ),
        )


@dataclass(frozen=True)
class RevealSlot(SlotAction):
    """Reveal the slot's destination and start its descendant animations."""

    def _plan(self, destination: _SlotDestination) -> _SlotPlan:
        return (_RevealAt(),)


@dataclass(frozen=True)
class LocalStep:
    updates: tuple[SlotAction, ...]
    trigger: WithPrevious | AfterPrevious = field(default_factory=WithPrevious)

    def __post_init__(self) -> None:
        if not isinstance(self.trigger, (WithPrevious, AfterPrevious)):
            raise TypeError("Local steps require WithPrevious or AfterPrevious")
        if any(not isinstance(update, SlotAction) for update in self.updates):
            raise TypeError("Local step updates must be SlotAction values")
        if not self.updates or len({update.slot for update in self.updates}) != len(
            self.updates
        ):
            raise ValueError("A local step needs one or more updates to distinct slots")


@dataclass(frozen=True)
class LocalAnimation:
    """Timed changes scoped to a view, starting with the enclosing build."""

    steps: tuple[LocalStep, ...]
