"""Lower backend-neutral builds into a PowerPoint-oriented animation plan."""

from __future__ import annotations

from contextlib import nullcontext
from dataclasses import dataclass
from enum import Enum

from .._animation_timing import Interpolation, resolve_timing
from .._diagnostics import SlideLocation
from ..animation import (
    AfterPrevious,
    AnimationProgram,
    EffectInstance,
    EffectKind,
    OnAdvance,
    WithPrevious,
)
from ..compiler import CompiledSlide
from ..drawables import Bounds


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


@dataclass(frozen=True)
class PptxBuild:
    trigger: PptxTrigger
    delay_ms: int
    behaviors: tuple[PptxBehavior, ...]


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
    effect: EffectInstance,
) -> tuple[PptxBehavior, PptxLoweringDiagnostic | None]:
    try:
        timing = resolve_timing(effect)
    except ValueError as error:
        raise PptxLoweringError(str(error)) from error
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
    return PptxBehavior(
        effect.identity,
        kind,
        timing.duration_ms,
        timing.delay_ms,
        effect.before.bounds if effect.before else None,
        effect.after.bounds if effect.after else None,
    ), diagnostic


def plan(
    program: AnimationProgram, *, location: SlideLocation | None = None
) -> PptxAnimationPlan:
    builds = []
    diagnostics = []
    for step, build in enumerate(program.builds, start=1):
        with location.context(step) if location else nullcontext():
            trigger, trigger_delay = _trigger(build.trigger)
            behaviors = []
            for effect in build.effects:
                behavior, diagnostic = _lower_effect(effect)
                behaviors.append(behavior)
                if diagnostic is not None:
                    diagnostics.append(diagnostic)
            builds.append(PptxBuild(trigger, trigger_delay, tuple(behaviors)))
    return PptxAnimationPlan(tuple(builds), tuple(diagnostics))


def plan_slide(
    slide: CompiledSlide, *, location: SlideLocation | None = None
) -> PptxAnimationPlan:
    return plan(slide.animation, location=location)
