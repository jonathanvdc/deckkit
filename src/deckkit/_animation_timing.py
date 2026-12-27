"""Resolve authored transitions and fallback choices before scheduling playback."""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum

from ._visual_changes import effect_kind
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

    @classmethod
    def at(cls, source: EffectInstance, step: int, origin: int) -> ScheduledEffect:
        try:
            timing = resolve_timing(source)
        except ValueError as error:
            raise ScheduleError(step, str(error)) from error
        return cls(source, timing, origin + timing.delay_ms)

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
            event = ScheduledEffect.at(effect, step, start)
            effects.append(event)
            end = max(
                end, event.start_ms + max(minimum_duration_ms, event.timing.duration_ms)
            )
        result.append(ScheduledBuild(trigger, start, end, tuple(effects)))
    if not any(isinstance(b.trigger, WithPrevious) for b in result):
        return tuple(result)
    return _resolve_overlaps(result)


def _resolve_overlaps(builds: list[ScheduledBuild]) -> tuple[ScheduledBuild, ...]:
    """Remove pending writes superseded by a later build on the same click.

    Keep authored timing boundaries for subsequent triggers. A replacement
    starts from the artwork that actually reached the screen.
    """
    tracks: dict[str, list[tuple[int, int, ScheduledEffect]]] = {}
    slots: dict[str, tuple[int, int]] = {}
    removed: set[tuple[int, int]] = set()
    resolved: list[ScheduledBuild] = []
    for step, build in enumerate(builds, 1):
        if isinstance(build.trigger, OnAdvance):
            tracks.clear()
            slots.clear()
        events: list[ScheduledEffect] = []
        for event in sorted(build.effects, key=lambda e: e.start_ms):
            slot = event.source.local_slot
            if slot is not None:
                previous_step, end = slots.get(slot, (step, 0))
                if previous_step != step and end > event.start_ms:
                    raise ScheduleError(step, f"Overlapping animations for slot {slot}")
                slots[slot] = (step, max(end, event.end_ms))
        for event in build.effects:
            track = tracks.setdefault(event.source.identity, [])
            before = event.source.before
            while track and track[-1][0] != step:
                old_step, index, previous = track[-1]
                if previous.end_ms <= event.start_ms:
                    break
                if (
                    previous.start_ms < event.start_ms
                    or event.source.local_slot
                    or previous.source.local_slot
                ):
                    raise ScheduleError(
                        step,
                        f"Overlapping animations for {event.source.identity} in steps {old_step} and {step}",
                    )
                track.pop()
                removed.add((old_step, index))
                before = previous.source.before
            if before is not event.source.before:
                kind = effect_kind(before, event.source.after)
                if kind is None:
                    continue
                source = replace(event.source, kind=kind, before=before)
                event = ScheduledEffect.at(source, step, build.start_ms)
            track.append((step, len(events), event))
            events.append(event)
        resolved.append(replace(build, effects=tuple(events)))
    return tuple(
        replace(
            build,
            effects=tuple(
                e for i, e in enumerate(build.effects) if (step, i) not in removed
            ),
        )
        for step, build in enumerate(resolved, 1)
    )
