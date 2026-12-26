"""Backend-independent presentation builds and animation intent."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field, replace
from enum import Enum
from math import isfinite
from typing import TYPE_CHECKING, Generic, TypeVar, Union

if TYPE_CHECKING:
    from .context import State
    from .drawables import Bounds, Drawable
    from .drawables.drawable import TextSource
    from .geometry import Point
    from .views.view import View


class Easing(str, Enum):
    LINEAR = "linear"
    EASE_IN = "ease-in"
    EASE_OUT = "ease-out"
    EASE_IN_OUT = "ease-in-out"


class FallbackPolicy(str, Enum):
    ERROR = "error"
    CROSSFADE = "crossfade"
    DISCRETE = "discrete"


@dataclass(frozen=True)
class Animation:
    duration: float = 0.4
    easing: Easing = Easing.EASE_IN_OUT
    delay: float = 0.0
    fallback: FallbackPolicy = FallbackPolicy.ERROR

    def __post_init__(self) -> None:
        if self.duration < 0 or self.delay < 0:
            raise ValueError("Animation duration and delay must be nonnegative")

    @property
    def is_discrete(self) -> bool:
        return self.duration == 0

    @classmethod
    def discrete(cls, *, delay: float = 0.0) -> Animation:
        return cls(
            duration=0,
            easing=Easing.LINEAR,
            delay=delay,
            fallback=FallbackPolicy.DISCRETE,
        )

    @classmethod
    def smooth(
        cls,
        duration: float = 0.4,
        *,
        delay: float = 0.0,
        fallback: FallbackPolicy = FallbackPolicy.ERROR,
    ) -> Animation:
        return cls(duration, Easing.EASE_IN_OUT, delay, fallback)

    @classmethod
    def linear(
        cls,
        duration: float = 0.4,
        *,
        delay: float = 0.0,
        fallback: FallbackPolicy = FallbackPolicy.ERROR,
    ) -> Animation:
        return cls(duration, Easing.LINEAR, delay, fallback)


class TransitionEffect(str, Enum):
    APPEAR = "appear"
    FADE = "fade"


@dataclass(frozen=True)
class Typing:
    """Cadence for revealing text in groups of user-perceived characters."""

    interval: float = 0.055
    characters_per_step: int = 1

    def __post_init__(self) -> None:
        if not isfinite(self.interval) or self.interval <= 0:
            raise ValueError("Typing interval must be finite and positive")
        if type(self.characters_per_step) is not int or self.characters_per_step < 1:
            raise ValueError("Typing characters_per_step must be a positive integer")


_DEFAULT_TYPING = Typing()
_DEFAULT_SLOT_ANIMATION = Animation.discrete()


@dataclass(frozen=True)
class Transition:
    insertion: TransitionEffect
    removal: TransitionEffect
    animation: Animation = field(default_factory=Animation.smooth)

    @classmethod
    def fade(cls, duration: float = 0.3) -> Transition:
        return cls(
            TransitionEffect.FADE,
            TransitionEffect.FADE,
            Animation(duration, Easing.EASE_IN_OUT, fallback=FallbackPolicy.CROSSFADE),
        )

    @classmethod
    def appear(cls) -> Transition:
        return cls(
            TransitionEffect.APPEAR,
            TransitionEffect.APPEAR,
            Animation.discrete(),
        )


@dataclass(frozen=True)
class OnAdvance:
    """Start a build when the presenter advances the presentation."""


@dataclass(frozen=True)
class WithPrevious:
    delay: float = 0.0

    def __post_init__(self) -> None:
        if self.delay < 0:
            raise ValueError("Trigger delay must be nonnegative")


@dataclass(frozen=True)
class AfterPrevious:
    delay: float = 0.0

    def __post_init__(self) -> None:
        if self.delay < 0:
            raise ValueError("Trigger delay must be nonnegative")


Trigger = Union[OnAdvance, WithPrevious, AfterPrevious]


@dataclass(frozen=True)
class TimelineStep:
    state: State
    trigger: Trigger = field(default_factory=OnAdvance)
    animation: Animation = field(default_factory=Animation.discrete)


@dataclass(frozen=True)
class SlideTimeline:
    initial: State
    subsequent: tuple[TimelineStep, ...] = ()

    def __post_init__(self) -> None:
        from .context import State

        if not isinstance(self.initial, State):
            raise TypeError("timeline initial value must be State")
        if any(not isinstance(step, TimelineStep) for step in self.subsequent):
            raise TypeError("timeline steps must be TimelineStep values")

    @classmethod
    def static(cls, state: State | None = None) -> SlideTimeline:
        """Create a timeline with one state and no presentation advances."""
        from .context import State

        if state is not None and not isinstance(state, State):
            raise TypeError("timeline state must be State")
        return cls(state if state is not None else State())

    @classmethod
    def advance_through(cls, initial: State, *states: State) -> SlideTimeline:
        """Advance through arbitrary state snapshots on successive presenter clicks."""
        from .context import State

        if not isinstance(initial, State) or any(
            not isinstance(state, State) for state in states
        ):
            raise TypeError("timeline values must be State values")
        return cls(initial, tuple(TimelineStep(state) for state in states))

    @classmethod
    def steps(cls, count: int) -> SlideTimeline:
        """Create ``count`` click-advanced states numbered ``step=0`` onward."""
        from .context import State

        if isinstance(count, bool) or not isinstance(count, int):
            raise TypeError("step count must be an integer")
        if count < 1:
            raise ValueError("step count must be at least one")
        return cls.advance_through(*(State(step=number) for number in range(count)))


@dataclass(frozen=True, init=False)
class BuildSequence:
    """An opening phase followed by named builds, in presentation order."""

    names: tuple[str, ...]
    _timeline: SlideTimeline = field(repr=False)

    def __init__(
        self,
        *names: str,
        initial: State | None = None,
        steps: Mapping[str, TimelineStep] | None = None,
    ) -> None:
        from .context import State

        if not names:
            raise ValueError("BuildSequence needs an opening phase")
        seen = set()
        for name in names:
            if not isinstance(name, str):
                raise TypeError("Build names must be strings")
            if not name or name.strip() != name:
                raise ValueError(
                    "Build names must be nonempty without surrounding whitespace"
                )
            if name in seen:
                raise ValueError(f"Duplicate build name {name!r}")
            seen.add(name)
        object.__setattr__(self, "names", names)
        if steps is not None and not isinstance(steps, Mapping):
            raise TypeError(
                "BuildSequence steps must map phase names to TimelineStep values"
            )
        overrides = {} if steps is None else dict(steps)
        for name in overrides:
            if self._index(name) == 0:
                raise ValueError(
                    "The opening phase takes initial state and has no trigger"
                )
        default = TimelineStep(State())
        timeline = SlideTimeline(
            State() if initial is None else initial,
            tuple(overrides.get(name, default) for name in names[1:]),
        )
        for state in (timeline.initial, *(step.state for step in timeline.subsequent)):
            if not isinstance(state, State):
                raise TypeError("Each build snapshot must be a State")
            if "build" in state or "step" in state:
                raise ValueError("BuildSequence supplies the 'build' and 'step' fields")
        object.__setattr__(self, "_timeline", timeline)

    def __len__(self) -> int:
        return len(self.names)

    def __getitem__(self, index: int) -> Build:
        """Interpret a zero-based timeline step as a named position."""
        return Build(self, index)

    def __iter__(self) -> Iterator[Build]:
        return (self[i] for i in range(len(self)))

    def current(self, state: State) -> Build:
        """Look up the named position in any state with a numerical step."""
        return self[state["step"]]

    @property
    def advances(self) -> int:
        """Number of presenter advances, excluding the opening phase."""
        return sum(
            isinstance(step.trigger, OnAdvance) for step in self._timeline.subsequent
        )

    def _index(self, name: str) -> int:
        try:
            return self.names.index(name)
        except ValueError:
            raise ValueError(
                f"Unknown build name {name!r}. Expected one of {self.names!r}"
            ) from None

    def at(self, name: str) -> Build:
        """Select a named position without mutating this sequence."""
        return self[self._index(name)]

    def timeline(self) -> SlideTimeline:
        """Produce ordinary slide states for compilation and preview."""
        from .context import State

        def snapshot(state: State, index: int) -> State:
            return state.merging(State(build=Build(self, index), step=index))

        return SlideTimeline(
            snapshot(self._timeline.initial, 0),
            tuple(
                replace(step, state=snapshot(step.state, i))
                for i, step in enumerate(self._timeline.subsequent, start=1)
            ),
        )


_Value = TypeVar("_Value")


@dataclass(frozen=True)
class Build:
    """A slide's immutable position within a named sequence."""

    sequence: BuildSequence
    index: int

    def __post_init__(self) -> None:
        if type(self.index) is not int:
            raise TypeError("Build index must be an integer")
        if not 0 <= self.index < len(self.sequence):
            raise IndexError(
                f"Build index {self.index} is outside the sequence of {len(self.sequence)} phases"
            )

    @property
    def name(self) -> str:
        return self.sequence.names[self.index]

    def is_one_of(self, name: str, *others: str) -> bool:
        """Match one or more exact names, checking every name for typos."""
        return self.index in tuple(self.sequence._index(n) for n in (name, *others))

    def before(self, name: str) -> bool:
        return self.index < self.sequence._index(name)

    def reached(self, name: str) -> bool:
        """True at the named phase and every phase after it."""
        return self.index >= self.sequence._index(name)

    def after(self, name: str) -> bool:
        return self.index > self.sequence._index(name)

    def value(self, /, **changes: _Value) -> _Value:
        """Keep the latest named value, starting with the opening phase."""
        # Validate future changes too, even when previewing just the first phase.
        positions = {
            self.sequence._index(name): value for name, value in changes.items()
        }
        if 0 not in positions:
            raise ValueError(
                f"Missing value for opening build {self.sequence.names[0]!r}"
            )
        return positions[max(i for i in positions if i <= self.index)]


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
        from .views.view import _as_view

        super().__init__(slot)
        if not isinstance(content, Endpoint):
            content = _as_view(content, "SetSlot.content")
        object.__setattr__(self, "content", content)
        object.__setattr__(self, "animation", animation)
        if not all(
            isfinite(value) for value in (self.animation.duration, self.animation.delay)
        ):
            raise ValueError("Slot animation timing must be finite")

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

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.typing, Typing):
            raise TypeError("TypeSlot requires a Typing value")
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
        if not ends:
            return (_ReplaceAt(0, Endpoint.AFTER, discrete),)

        stride = self.typing.characters_per_step
        stops = ends[stride - 1 :: stride]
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
                for index, end in enumerate(stops, start=1)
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
        if not isfinite(self.trigger.delay):
            raise ValueError("Local step delay must be finite")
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


class EffectKind(str, Enum):
    INSERT = "insert"
    REMOVE = "remove"
    MOVE = "move"
    CHANGE = "change"


@dataclass(frozen=True)
class VisualState:
    # Geometry is relative to the effect's motion space. Artwork retains its
    # measured slide coordinates.
    bounds: Bounds
    drawable: Drawable


@dataclass(frozen=True)
class EffectInstance:
    identity: str
    kind: EffectKind
    before: VisualState | None
    after: VisualState | None
    animation: Animation = field(default_factory=Animation.discrete)
    transition: Transition | None = None
    # Intermediate artwork inherits the slot's export order and group.
    local_slot: str | None = None
    space: str | None = None


@dataclass(frozen=True)
class MotionSpace:
    """A matched group's coordinate system, with one origin per slide state."""

    identity: str
    parent: str | None
    origins: tuple[Point, ...]

    def local_bounds(self, bounds: Bounds, step: int) -> Bounds:
        from .units import pt

        origin = self.origins[step]
        return replace(
            bounds,
            x=pt(round((bounds.x - origin.x).points, 9)),
            y=pt(round((bounds.y - origin.y).points, 9)),
        )


@dataclass(frozen=True)
class BuildProgram:
    trigger: Trigger
    effects: tuple[EffectInstance, ...]


@dataclass(frozen=True)
class AnimationProgram:
    """Resolved builds independent of PPTX, HTML, or frame sampling."""

    builds: tuple[BuildProgram, ...]
    motion_spaces: tuple[MotionSpace, ...] = ()
