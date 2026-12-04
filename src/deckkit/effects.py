"""Themeable visual effects applied to painted content."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Union

from typing_extensions import TypeAlias

from .context import Environment
from .theme import Color, ColorStyle
from .tokens import DesignToken
from .units import Length, pt, require_length

_BLACK = Color("#000000")


@dataclass(frozen=True)
class Shadow:
    """An outer shadow, with blur and offsets in physical lengths."""

    radius: Length
    x: Length = pt(0)
    y: Length = pt(0)
    color: ColorStyle = _BLACK
    opacity: float = 0.25

    def __post_init__(self) -> None:
        for value in (self.radius, self.x, self.y):
            require_length(value)
        if self.radius < pt(0):
            raise ValueError("Shadow radius must be nonnegative")
        if not 0 <= self.opacity <= 1:
            raise ValueError("Shadow opacity must be between zero and one")
        if not isinstance(self.color, (Color, DesignToken)):
            raise TypeError("Shadow color must be a Color or a color token")

    @classmethod
    def drop(
        cls,
        *,
        radius: Length,
        x: Length = pt(0),
        y: Length = pt(0),
        color: ColorStyle = _BLACK,
        opacity: float = 0.25,
    ) -> Shadow:
        """Create a drop shadow."""
        return cls(radius, x, y, color, opacity)


ShadowStyle: TypeAlias = Union[Shadow, DesignToken[Shadow]]


class ShadowFallback(str, Enum):
    """Whether PowerPoint uses native effects or rasterizes some shadow targets."""

    ERROR = "error"
    RASTERIZE = "rasterize"


@dataclass(frozen=True)
class ResolvedShadow:
    radius: Length
    x: Length
    y: Length
    color: str
    opacity: float


def resolve_shadow(
    style: ShadowStyle | None, environment: Environment
) -> ResolvedShadow | None:
    if style is None:
        return None
    shadow = environment[style] if isinstance(style, DesignToken) else style
    if not isinstance(shadow, Shadow):
        raise TypeError("A shadow style must resolve to a Shadow")
    if shadow.opacity == 0:
        return None
    color = shadow.color
    color = environment[color] if isinstance(color, DesignToken) else color
    return ResolvedShadow(shadow.radius, shadow.x, shadow.y, color.hex, shadow.opacity)
