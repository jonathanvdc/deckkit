"""Resolve authored transitions and fallback choices before scheduling playback."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from .animation import (
    Easing,
    EffectInstance,
    EffectKind,
    FallbackPolicy,
    TransitionEffect,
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
