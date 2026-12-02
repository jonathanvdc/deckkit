"""Author-facing gradients and their resolved paint data."""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite

from .context import Environment
from .theme import Color, ColorStyle


@dataclass(frozen=True)
class GradientStop:
    color: ColorStyle
    offset: float
    opacity: float = 1.0

    def __post_init__(self) -> None:
        if not 0 <= self.offset <= 1:
            raise ValueError("Gradient offsets must be between zero and one")
        if not 0 <= self.opacity <= 1:
            raise ValueError("Gradient opacity must be between zero and one")


@dataclass(frozen=True)
class ResolvedGradientStop:
    color: str
    offset: float
    opacity: float


@dataclass(frozen=True)
class ResolvedLinearGradient:
    stops: tuple[ResolvedGradientStop, ...]
    angle: float


@dataclass(frozen=True)
class LinearGradient:
    """A linear fill with an angle in clockwise degrees from the positive x-axis."""

    stops: tuple[GradientStop, ...]
    angle: float = 0.0

    def __post_init__(self) -> None:
        stops = tuple(self.stops)
        if len(stops) < 2:
            raise ValueError("A linear gradient requires at least two stops")
        if not all(isinstance(stop, GradientStop) for stop in stops):
            raise TypeError("A linear gradient takes GradientStop values")
        if any(a.offset > b.offset for a, b in zip(stops, stops[1:])):
            raise ValueError("Gradient stops must be in ascending offset order")
        if not isfinite(self.angle):
            raise ValueError("Gradient angle must be finite")
        object.__setattr__(self, "stops", stops)
        object.__setattr__(self, "angle", self.angle % 360)

    def resolve(self, environment: Environment) -> ResolvedLinearGradient:
        return ResolvedLinearGradient(
            tuple(
                ResolvedGradientStop(
                    (
                        stop.color
                        if isinstance(stop.color, Color)
                        else environment[stop.color]
                    ).hex,
                    stop.offset,
                    stop.opacity,
                )
                for stop in self.stops
            ),
            self.angle,
        )
