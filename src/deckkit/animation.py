"""Backend-independent presentation builds and animation intent."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from enum import Enum, EnumMeta, unique
from math import isfinite
from typing import TYPE_CHECKING, Any, Generic, TypeVar, Union, cast

from typing_extensions import Self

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

    @property
    def advance_count(self) -> int:
        """Count only builds triggered by a presenter advance."""
        return sum(isinstance(step.trigger, OnAdvance) for step in self.subsequent)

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


_Key = TypeVar("_Key")
_Value = TypeVar("_Value")


def _checked_index(index: int, count: int) -> int:
    if type(index) is not int:
        raise TypeError("Step index must be an integer")
    if not 0 <= index < count:
        raise IndexError(f"Step index {index} is outside the sequence of {count} steps")
    return index


def _step_index(keys: tuple[_Key, ...], key: _Key) -> int:
    try:
        return keys.index(key)
    except ValueError:
        raise ValueError(f"Unknown step {key!r}. Expected one of {keys!r}") from None


def _step_timeline(
    keys: tuple[_Key, ...],
    initial: State | None,
    overrides: Mapping[_Key, TimelineStep] | None,
) -> SlideTimeline:
    from .context import State

    numbered = SlideTimeline.steps(len(keys))
    if initial is None and overrides is None:
        return numbered
    if overrides is None:
        overrides = {}
    elif not isinstance(overrides, Mapping):
        raise TypeError("Step overrides must map steps to TimelineStep values")

    def snapshot(state: State, numbered: State) -> State:
        if not isinstance(state, State):
            raise TypeError("Each step snapshot must be a State")
        if "step" in state:
            raise ValueError("The timeline supplies the 'step' field")
        return state.merging(numbered)

    opening = (
        numbered.initial if initial is None else snapshot(initial, numbered.initial)
    )
    subsequent = list(numbered.subsequent)
    for key, step in overrides.items():
        if not isinstance(step, TimelineStep):
            raise TypeError("Step overrides must be TimelineStep values")
        i = _step_index(keys, key) - 1
        if i < 0:
            raise ValueError("The opening step takes initial state and has no trigger")
        subsequent[i] = replace(step, state=snapshot(step.state, subsequent[i].state))
    return SlideTimeline(opening, tuple(subsequent))


def _latest(
    keys: tuple[_Key, ...], index: int, changes: Mapping[_Key, _Value]
) -> _Value:
    # Validate future changes too, even when previewing just the first step.
    positions = {_step_index(keys, key): value for key, value in changes.items()}
    if 0 not in positions:
        raise ValueError(f"Missing value for opening step {keys[0]!r}")
    return positions[max(i for i in positions if i <= index)]


@dataclass(frozen=True, init=False)
class NamedSteps:
    """Names for the zero-based steps of a slide, including its opening state."""

    names: tuple[str, ...]

    def __init__(self, *names: str) -> None:
        if not names:
            raise ValueError("NamedSteps needs an opening step")
        seen = set()
        for name in names:
            if not isinstance(name, str):
                raise TypeError("Step names must be strings")
            if not name or name.strip() != name:
                raise ValueError(
                    "Step names must be nonempty without surrounding whitespace"
                )
            if name in seen:
                raise ValueError(f"Duplicate step name {name!r}")
            seen.add(name)
        object.__setattr__(self, "names", names)

    def __len__(self) -> int:
        return len(self.names)

    def __getitem__(self, index: int) -> NamedStep:
        """Interpret a zero-based timeline step as a named position."""
        return NamedStep(self, index)

    def __iter__(self) -> Iterator[NamedStep]:
        return (self[i] for i in range(len(self)))

    def current(self, state: State) -> NamedStep:
        """Resolve an integer step from a state snapshot."""
        return self[state["step"]]

    def _index(self, name: str) -> int:
        return _step_index(self.names, name)

    def at(self, name: str) -> NamedStep:
        """Look up a step by name."""
        return self[self._index(name)]

    def timeline(
        self,
        *,
        initial: State | None = None,
        overrides: Mapping[str, TimelineStep] | None = None,
    ) -> SlideTimeline:
        """Create a numbered timeline with optional overrides keyed by name."""
        return _step_timeline(self.names, initial, overrides)


@dataclass(frozen=True)
class NamedStep:
    """An immutable position in a slide's named steps."""

    steps: NamedSteps
    index: int

    def __post_init__(self) -> None:
        _checked_index(self.index, len(self.steps))

    @property
    def name(self) -> str:
        return self.steps.names[self.index]

    def is_at(self, name: str, *others: str) -> bool:
        """Match one or more exact names, checking every name for typos."""
        return self.index in tuple(self.steps._index(n) for n in (name, *others))

    def before(self, name: str) -> bool:
        return self.index < self.steps._index(name)

    def reached(self, name: str) -> bool:
        """True at the named step and every step after it."""
        return self.index >= self.steps._index(name)

    def after(self, name: str) -> bool:
        return self.index > self.steps._index(name)

    def latest(self, /, **changes: _Value) -> _Value:
        """Return the last value set at or before this step in declaration order."""
        return _latest(self.steps.names, self.index, changes)


class _StepEnumMeta(EnumMeta):
    # The functional enum API calls __new__ directly, skipping __init__.
    def __new__(
        mcls,
        name: str,
        bases: tuple[type, ...],
        namespace: Any,
        **kwargs: object,
    ) -> _StepEnumMeta:
        cls = super().__new__(mcls, name, bases, namespace, **kwargs)
        steps = unique(cast("type[StepEnum]", cls))
        steps._ordered_steps = tuple(steps)
        for index, member in enumerate(steps._ordered_steps):
            member._step_index = index
        return cls


class StepEnum(Enum, metaclass=_StepEnumMeta):
    """Slide steps ordered by declaration, independent of their enum values."""

    _ordered_steps: tuple[Self, ...]
    _step_index: int

    @property
    def index(self) -> int:
        """The zero-based step used for snapshots and previews."""
        return self._step_index

    def __lt__(self, other: Self) -> bool:
        if type(self) is not type(other):
            return NotImplemented
        return self.index < other.index

    def __le__(self, other: Self) -> bool:
        if type(self) is not type(other):
            return NotImplemented
        return self.index <= other.index

    def __gt__(self, other: Self) -> bool:
        if type(self) is not type(other):
            return NotImplemented
        return self.index > other.index

    def __ge__(self, other: Self) -> bool:
        if type(self) is not type(other):
            return NotImplemented
        return self.index >= other.index

    @classmethod
    def from_values(cls, name: str, values: Iterable[object]) -> type[Self]:
        """Create a step enum in input order, keeping data out of the member names."""
        members = {f"STEP_{i}": value for i, value in enumerate(values)}
        if not members:
            raise ValueError("A step enum needs an opening value")
        steps = cast(type[Self], EnumMeta.__call__(cls, name, members))
        # Enum treats descriptors as methods and auto() as a request for a value.
        # Never silently drop a step or replace data supplied by the caller.
        if len(steps) != len(members) or any(
            step.value is not members[step.name] for step in steps
        ):
            raise TypeError("Step values must be ordinary enum data")
        return steps

    @classmethod
    def current(cls, state: State) -> Self:
        """Resolve a numbered state to a member of this enum."""
        return cls._ordered_steps[_checked_index(state["step"], len(cls))]

    @classmethod
    def timeline(
        cls,
        *,
        initial: State | None = None,
        overrides: Mapping[Self, TimelineStep] | None = None,
    ) -> SlideTimeline:
        """Create a numbered timeline with optional overrides keyed by member."""
        return _step_timeline(cls._ordered_steps, initial, overrides)

    def latest(self, changes: Mapping[Self, _Value]) -> _Value:
        """Return the last value set at or before this member in declaration order."""
        return _latest(type(self)._ordered_steps, self.index, changes)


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
