"""Resolve authored transitions and fallback choices before scheduling playback."""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum

from ..geometry import Bounds
from . import (
    AfterPrevious,
    Animation,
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
from ._changes import effect_kind


class Interpolation(Enum):
    UNSUPPORTED = "unsupported"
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


def _animation(effect: EffectInstance) -> Animation:
    return effect.transition.animation if effect.transition else effect.animation


def resolve_timing(effect: EffectInstance) -> EffectTiming:
    transition = effect.transition
    animation = _animation(effect)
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
    elif duration and effect.kind is not EffectKind.ACTION:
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
                mode = Interpolation.UNSUPPORTED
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
        timing = resolve_timing(source)
        if timing.interpolation is Interpolation.UNSUPPORTED:
            raise ScheduleError(step, f"{source.identity}: {timing.fallback_reason}")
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


@dataclass
class _Write:
    step: int
    event: ScheduledEffect
    superseded: bool = False


class _Click:
    """Resolve overlapping updates before their durations affect later triggers."""

    def __init__(self) -> None:
        self.tracks: dict[str, list[_Write]] = {}
        self.slot_ends: dict[str, int] = {}

    def build(
        self, sources: tuple[EffectInstance, ...], step: int, origin: int
    ) -> list[_Write]:
        writes = []
        ends: dict[str, int] = {}
        for source in sources:
            write = self._add(source, step, origin)
            if write is None:
                continue
            writes.append(write)
            slot = source.local_slot
            if slot is not None:
                if write.event.start_ms < self.slot_ends.get(slot, 0):
                    raise ScheduleError(step, f"Overlapping animations for slot {slot}")
                ends[slot] = max(ends.get(slot, 0), write.event.end_ms)
        # Events within one update can run in parallel, in any paint order.
        self.slot_ends.update(ends)
        return writes

    def _add(self, source: EffectInstance, step: int, origin: int) -> _Write | None:
        start = origin + round(_animation(source).delay * 1000)
        track = self.tracks.setdefault(source.identity, [])
        before = source.before
        while track and track[-1].step != step:
            previous = track[-1]
            if previous.event.end_ms <= start:
                break
            if (
                previous.event.start_ms < start
                or source.local_slot
                or previous.event.source.local_slot
            ):
                raise ScheduleError(
                    step,
                    f"Overlapping animations for {source.identity} in steps {previous.step} and {step}",
                )
            # An update which hasn't started can be replaced. Reclassify
            # against the last artwork that will actually reach the screen.
            previous.superseded = True
            track.pop()
            before = previous.event.source.before
        if before is not source.before:
            kind = effect_kind(before, source.after)
            if kind is None:
                return None
            source = replace(source, kind=kind, before=before)
        event = ScheduledEffect.at(source, step, origin)
        write = _Write(step, event)
        track.append(write)
        return write


def schedule(
    program: AnimationProgram, *, minimum_duration_ms: int = 0
) -> tuple[ScheduledBuild, ...]:
    """Resolve a timeline on the target's clock, independent of click holds."""
    pending = []
    start = end = 0
    click = _Click()
    for step, build in enumerate(program.builds, 1):
        trigger = build.trigger
        if isinstance(trigger, OnAdvance):
            click = _Click()
            start = 0
        elif isinstance(trigger, (AfterPrevious, WithPrevious)):
            start = (end if isinstance(trigger, AfterPrevious) else start) + round(
                trigger.delay * 1000
            )
        else:
            raise TypeError(f"Unsupported build trigger: {type(trigger).__name__}")
        writes = click.build(build.effects, step, start)
        end = max(
            (
                w.event.start_ms + max(minimum_duration_ms, w.event.timing.duration_ms)
                for w in writes
            ),
            default=start,
        )
        end = max(end, start + build.minimum_duration_ms)
        pending.append((trigger, start, end, writes))
    return tuple(
        ScheduledBuild(
            trigger, start, end, tuple(w.event for w in writes if not w.superseded)
        )
        for trigger, start, end, writes in pending
    )
