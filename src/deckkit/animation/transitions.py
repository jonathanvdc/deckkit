"""Transition settings for movement, visibility and visual replacements."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from ..units import require_nonnegative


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
        require_nonnegative(self.duration, "Animation duration")
        require_nonnegative(self.delay, "Animation delay")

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
