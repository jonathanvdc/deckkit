"""Resolve authored transitions and fallback choices before scheduling playback."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from .animation import (
    AfterPrevious,
    AnimationProgram,
    Easing,
    EffectInstance,
    EffectKind,
    FallbackPolicy,
    OnAdvance,
    TransitionEffect,
    Trigger,
    WithPrevious,
)
from .geometry import Bounds


class Interpolation(Enum):
    DISCRETE = "discrete"
    TRANSLATE = "translate"
    DISSOLVE = "dissolve"


@dataclass(frozen=True)
class EffectTiming:
    interpolation: Interpolation
    delay_ms: int
    duration_ms: int
    easing: Easing
    fallback_reason: str | None = None

    @property
    def end_ms(self) -> int:
        return self.delay_ms + self.duration_ms


def same_size(before: Bounds, after: Bounds) -> bool:
    # Treat differences below a single drawing unit as rounding noise.
    return all(
        abs(delta.points) < 1 / 12_700
        for delta in (after.width - before.width, after.height - before.height)
    )


def resolve_timing(effect: EffectInstance) -> EffectTiming:
    transition = effect.transition
    animation = transition.animation if transition else effect.animation
    duration = round(animation.duration * 1000)
    delay = round(animation.delay * 1000)
    reason = None
    mode = Interpolation.DISCRETE
    if effect.kind in (EffectKind.INSERT, EffectKind.REMOVE):
        if transition is not None:
            action = (
                transition.insertion
                if effect.kind is EffectKind.INSERT
                else transition.removal
            )
            if action is TransitionEffect.FADE and duration:
                mode = Interpolation.DISSOLVE
    elif duration:
        if effect.kind is EffectKind.MOVE:
            assert effect.before is not None and effect.after is not None
            if same_size(effect.before.bounds, effect.after.bounds):
                mode = Interpolation.TRANSLATE
            else:
                reason = "Cannot reliably interpolate this resize"
        else:
            reason = "Visual content changed"
        if reason:
            if animation.fallback is FallbackPolicy.ERROR:
                raise ValueError(f"{effect.identity}: {reason}")
            if animation.fallback is FallbackPolicy.CROSSFADE:
                mode = Interpolation.DISSOLVE
    if mode is Interpolation.DISCRETE:
        duration = 0
    return EffectTiming(mode, delay, duration, animation.easing, reason)


@dataclass(frozen=True)
class ScheduledEffect:
    source: EffectInstance
    timing: EffectTiming
    start_ms: int

    @property
    def end_ms(self) -> int:
        return self.start_ms + self.timing.duration_ms

    def progress(self, time: int) -> float:
        if time >= self.end_ms:
            return 1
        fraction = (time - self.start_ms) / self.timing.duration_ms
        if self.timing.easing is Easing.EASE_IN_OUT:
            return fraction * fraction * (3 - 2 * fraction)
        if self.timing.easing is Easing.EASE_IN:
            return fraction * fraction
        if self.timing.easing is Easing.EASE_OUT:
            return 1 - (1 - fraction) ** 2
        return fraction


@dataclass(frozen=True)
class ScheduledBuild:
    """Offsets from the most recent presenter click or slide opening."""

    trigger: Trigger
    start_ms: int
    end_ms: int
    effects: tuple[ScheduledEffect, ...]


class ScheduleError(ValueError):
    def __init__(self, step: int, message: str):
        self.step = step
        super().__init__(message)


def schedule(
    program: AnimationProgram, *, minimum_duration_ms: int = 0
) -> tuple[ScheduledBuild, ...]:
    """Resolve a timeline on the target's clock, independent of click holds."""
    result = []
    start = end = 0
    for step, build in enumerate(program.builds, 1):
        trigger = build.trigger
        if isinstance(trigger, OnAdvance):
            start = 0
        elif isinstance(trigger, (AfterPrevious, WithPrevious)):
            start = (end if isinstance(trigger, AfterPrevious) else start) + round(
                trigger.delay * 1000
            )
        else:
            raise TypeError(f"Unsupported build trigger: {type(trigger).__name__}")
        end = start
        effects = []
        for effect in build.effects:
            try:
                timing = resolve_timing(effect)
            except ValueError as error:
                raise ScheduleError(step, str(error)) from error
            event = ScheduledEffect(effect, timing, start + timing.delay_ms)
            effects.append(event)
            end = max(
                end, event.start_ms + max(minimum_duration_ms, timing.duration_ms)
            )
        result.append(ScheduledBuild(trigger, start, end, tuple(effects)))
    return tuple(result)
