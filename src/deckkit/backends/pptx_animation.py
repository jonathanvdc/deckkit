"""Lower backend-neutral builds into a PowerPoint-oriented animation plan."""

from __future__ import annotations

from contextlib import nullcontext
from dataclasses import dataclass
from enum import Enum

from ..animation import (
    AfterPrevious,
    AnimationProgram,
    EffectKind,
    OnAdvance,
    WithPrevious,
)
from ..animation._changes import same_actions
from ..animation._timing import (
    Interpolation,
    ScheduledEffect,
    ScheduleError,
    same_size,
    schedule,
)
from ..compiler import CompiledSlide
from ..drawables import Bounds, Drawable, DrawableGroup
from ..structure import SlideLocation


class PptxTrigger(str, Enum):
    ON_CLICK = "on-click"
    WITH_PREVIOUS = "with-previous"
    AFTER_PREVIOUS = "after-previous"


class PptxBehaviorKind(str, Enum):
    APPEAR = "appear"
    DISAPPEAR = "disappear"
    FADE_IN = "fade-in"
    FADE_OUT = "fade-out"
    MOTION = "motion"
    CROSSFADE = "crossfade"
    DISCRETE = "discrete"


@dataclass(frozen=True)
class PptxBehavior:
    identity: str
    kind: PptxBehaviorKind
    duration_ms: int
    delay_ms: int
    before: Bounds | None = None
    after: Bounds | None = None
    replacement: Drawable | None = None
    local_slot: str | None = None


@dataclass(frozen=True)
class PptxBuild:
    trigger: PptxTrigger
    delay_ms: int
    behaviors: tuple[PptxBehavior, ...]
    start_ms: int


@dataclass(frozen=True)
class PptxLoweringDiagnostic:
    identity: str
    message: str


@dataclass(frozen=True)
class PptxAnimationPlan:
    builds: tuple[PptxBuild, ...]
    diagnostics: tuple[PptxLoweringDiagnostic, ...] = ()


class PptxLoweringError(ValueError):
    pass


def _trigger(value: object) -> tuple[PptxTrigger, int]:
    if isinstance(value, OnAdvance):
        return PptxTrigger.ON_CLICK, 0
    if isinstance(value, WithPrevious):
        return PptxTrigger.WITH_PREVIOUS, round(value.delay * 1000)
    if isinstance(value, AfterPrevious):
        return PptxTrigger.AFTER_PREVIOUS, round(value.delay * 1000)
    raise TypeError(f"Unsupported build trigger: {type(value).__name__}")


def _lower_effect(
    event: ScheduledEffect,
) -> tuple[PptxBehavior, PptxLoweringDiagnostic | None]:
    effect, timing = event.source, event.timing
    fade = timing.interpolation is Interpolation.DISSOLVE
    diagnostic = None
    if effect.kind is EffectKind.INSERT:
        kind = PptxBehaviorKind.FADE_IN if fade else PptxBehaviorKind.APPEAR
    elif effect.kind is EffectKind.REMOVE:
        kind = PptxBehaviorKind.FADE_OUT if fade else PptxBehaviorKind.DISAPPEAR
    elif timing.interpolation is Interpolation.TRANSLATE:
        kind = PptxBehaviorKind.MOTION
    elif fade:
        kind = PptxBehaviorKind.CROSSFADE
        diagnostic = PptxLoweringDiagnostic(
            effect.identity, f"{timing.fallback_reason}. Using a crossfade"
        )
    else:
        kind = PptxBehaviorKind.DISCRETE
    replace_shape = effect.kind in (
        EffectKind.CHANGE,
        EffectKind.INSERT,
        EffectKind.ACTION,
    ) or (
        effect.kind is EffectKind.MOVE
        and effect.before is not None
        and not isinstance(effect.before.drawable, DrawableGroup)
        and effect.after is not None
        and (
            not same_size(effect.before.bounds, effect.after.bounds)
            or not same_actions(effect.before.drawable, effect.after.drawable)
        )
    )
    return PptxBehavior(
        effect.identity,
        kind,
        timing.duration_ms,
        timing.delay_ms,
        effect.before.bounds if effect.before else None,
        effect.after.bounds if effect.after else None,
        effect.after.drawable if effect.after and replace_shape else None,
        effect.local_slot,
    ), diagnostic


def plan(
    program: AnimationProgram, *, location: SlideLocation | None = None
) -> PptxAnimationPlan:
    builds = []
    diagnostics = []
    # Native visibility sets and motion paths require at least one millisecond.
    try:
        scheduled = schedule(program, minimum_duration_ms=1)
    except ScheduleError as error:
        with location.context(error.step) if location else nullcontext():
            raise PptxLoweringError(str(error)) from error
    for build in scheduled:
        trigger, trigger_delay = _trigger(build.trigger)
        behaviors = []
        for event in build.effects:
            behavior, diagnostic = _lower_effect(event)
            behaviors.append(behavior)
            if diagnostic is not None:
                diagnostics.append(diagnostic)
        builds.append(
            PptxBuild(trigger, trigger_delay, tuple(behaviors), build.start_ms)
        )
    return PptxAnimationPlan(tuple(builds), tuple(diagnostics))


def plan_slide(
    slide: CompiledSlide, *, location: SlideLocation | None = None
) -> PptxAnimationPlan:
    return plan(slide.animation, location=location)
