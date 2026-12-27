"""Authored slide states, step enums and presentation triggers."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from enum import Enum, EnumMeta, unique
from typing import TYPE_CHECKING, Any, ClassVar, TypeVar, Union, cast

from typing_extensions import Self

from ..units import require_nonnegative
from .transitions import Animation

if TYPE_CHECKING:
    from ..context import State


@dataclass(frozen=True)
class OnAdvance:
    """Start a build when the presenter advances the presentation."""


@dataclass(frozen=True)
class WithPrevious:
    delay: float = 0.0

    def __post_init__(self) -> None:
        require_nonnegative(self.delay, "Trigger delay")


@dataclass(frozen=True)
class AfterPrevious:
    delay: float = 0.0

    def __post_init__(self) -> None:
        require_nonnegative(self.delay, "Trigger delay")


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
        from ..context import State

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
        from ..context import State

        if state is not None and not isinstance(state, State):
            raise TypeError("timeline state must be State")
        return cls(state if state is not None else State())

    @classmethod
    def advance_through(cls, initial: State, *states: State) -> SlideTimeline:
        """Advance through arbitrary state snapshots on successive presenter clicks."""
        from ..context import State

        if not isinstance(initial, State) or any(
            not isinstance(state, State) for state in states
        ):
            raise TypeError("timeline values must be State values")
        return cls(initial, tuple(TimelineStep(state) for state in states))

    @classmethod
    def steps(cls, count: int) -> SlideTimeline:
        """Create ``count`` click-advanced states numbered ``step=0`` onward."""
        from ..context import State

        if isinstance(count, bool) or not isinstance(count, int):
            raise TypeError("step count must be an integer")
        if count < 1:
            raise ValueError("step count must be at least one")
        return cls.advance_through(*(State(step=number) for number in range(count)))


_Value = TypeVar("_Value")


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
        steps._cache_positions()
        return cls


class StepEnum(Enum, metaclass=_StepEnumMeta):
    """Slide steps ordered by declaration, independent of their enum values."""

    __ordered_steps: ClassVar[tuple[Self, ...]]
    _step_index: int

    @classmethod
    def _cache_positions(cls) -> None:
        cls.__ordered_steps = tuple(cls)
        for index, member in enumerate(cls.__ordered_steps):
            member._step_index = index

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
        index = state["step"]
        if type(index) is not int:
            raise TypeError("Step index must be an integer")
        if not 0 <= index < len(cls):
            raise IndexError(
                f"Step index {index} is outside the sequence of {len(cls)} steps"
            )
        return cls.__ordered_steps[index]

    @classmethod
    def _index_of(cls, member: Self) -> int:
        if type(member) is not cls:
            raise ValueError(
                f"Unknown step {member!r}. Expected a member of {cls.__name__}"
            )
        return member.index

    @classmethod
    def timeline(
        cls,
        *,
        initial: State | None = None,
        overrides: Mapping[Self, TimelineStep] | None = None,
    ) -> SlideTimeline:
        """Create a numbered timeline with optional overrides keyed by member."""
        from ..context import State

        numbered = SlideTimeline.steps(len(cls))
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
            i = cls._index_of(key) - 1
            if i < 0:
                raise ValueError(
                    "The opening step takes initial state and has no trigger"
                )
            subsequent[i] = replace(
                step, state=snapshot(step.state, subsequent[i].state)
            )
        return SlideTimeline(opening, tuple(subsequent))

    def latest(self, changes: Mapping[Self, _Value]) -> _Value:
        """Return the last value set at or before this member in declaration order."""
        opening = latest = type(self).__ordered_steps[0]
        for member in changes:
            # Validate future changes even when previewing an earlier step.
            if latest.index < self._index_of(member) <= self.index:
                latest = member
        if opening not in changes:
            raise ValueError(f"Missing value for opening step {opening!r}")
        return changes[latest]
