"""Backend-independent presentation builds and animation intent."""

from .program import (
    AnimationProgram,
    BuildProgram,
    EffectInstance,
    EffectKind,
    MotionSpace,
    VisualState,
)
from .slots import (
    BuildChange,
    Endpoint,
    LocalAnimation,
    LocalStep,
    RevealSlot,
    SetSlot,
    SlotAction,
    TypeSlot,
    Typing,
)
from .timeline import (
    AfterPrevious,
    OnAdvance,
    SlideTimeline,
    StepEnum,
    TimelineStep,
    Trigger,
    WithPrevious,
)
from .transitions import Animation, Easing, FallbackPolicy, Transition, TransitionEffect

__all__ = [
    "AfterPrevious",
    "Animation",
    "AnimationProgram",
    "BuildChange",
    "BuildProgram",
    "Easing",
    "EffectInstance",
    "EffectKind",
    "Endpoint",
    "FallbackPolicy",
    "LocalAnimation",
    "LocalStep",
    "MotionSpace",
    "OnAdvance",
    "RevealSlot",
    "SetSlot",
    "SlideTimeline",
    "SlotAction",
    "StepEnum",
    "TimelineStep",
    "Transition",
    "TransitionEffect",
    "Trigger",
    "TypeSlot",
    "Typing",
    "VisualState",
    "WithPrevious",
]
