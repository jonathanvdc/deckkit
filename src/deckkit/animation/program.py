"""Compiled effects and motion spaces shared by animation consumers."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import Enum
from typing import TYPE_CHECKING

from .timeline import Trigger
from .transitions import Animation, Transition

if TYPE_CHECKING:
    from ..drawables import Bounds, Drawable
    from ..geometry import Point


class EffectKind(str, Enum):
    INSERT = "insert"
    REMOVE = "remove"
    MOVE = "move"
    CHANGE = "change"
    ACTION = "action"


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
        origin = self.origins[step]
        return replace(bounds, x=bounds.x - origin.x, y=bounds.y - origin.y)


@dataclass(frozen=True)
class BuildProgram:
    trigger: Trigger
    effects: tuple[EffectInstance, ...]
    # A local sequence can end with a pause or a visually identical endpoint.
    minimum_duration_ms: int = 0


@dataclass(frozen=True)
class AnimationProgram:
    """Resolved builds independent of PPTX, HTML, or frame sampling."""

    builds: tuple[BuildProgram, ...]
    motion_spaces: tuple[MotionSpace, ...] = ()
