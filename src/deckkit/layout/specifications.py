"""Frame and padding inputs shared by views and layout policies."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import ClassVar, Union

from ..geometry import RelativePoint
from ..units import Length, pt, require_length


class _Unbounded:
    def __repr__(self) -> str:
        return "unbounded"


unbounded = _Unbounded()
FrameMaximum = Union[Length, _Unbounded]


class Edge(Enum):
    top = "top"
    leading = "leading"
    bottom = "bottom"
    trailing = "trailing"


@dataclass(frozen=True)
class EdgeSet:
    values: frozenset[Edge]
    all: ClassVar[EdgeSet]
    horizontal: ClassVar[EdgeSet]
    vertical: ClassVar[EdgeSet]

    def __init__(self, *values: Edge) -> None:
        if not all(isinstance(value, Edge) for value in values):
            raise TypeError("EdgeSet values must be Edge values")
        object.__setattr__(self, "values", frozenset(values))


EdgeSet.all = EdgeSet(*Edge)
EdgeSet.horizontal = EdgeSet(Edge.leading, Edge.trailing)
EdgeSet.vertical = EdgeSet(Edge.top, Edge.bottom)


@dataclass(frozen=True)
class EdgeInsets:
    """Independent padding lengths for the four edges."""

    top: Length = pt(0)
    leading: Length = pt(0)
    bottom: Length = pt(0)
    trailing: Length = pt(0)

    def __post_init__(self) -> None:
        for value in (self.top, self.leading, self.bottom, self.trailing):
            require_length(value)
            if value < pt(0):
                raise ValueError("Padding must be nonnegative")

    @property
    def horizontal(self) -> Length:
        return self.leading + self.trailing

    @property
    def vertical(self) -> Length:
        return self.top + self.bottom


def padding_insets(amount: Length | EdgeInsets, edges: EdgeSet | None) -> EdgeInsets:
    if isinstance(amount, EdgeInsets):
        if edges is not None:
            raise TypeError("Padding with EdgeInsets does not take an edges argument")
        return amount
    require_length(amount)
    if amount < pt(0):
        raise ValueError("Padding must be nonnegative")
    selected = EdgeSet.all if edges is None else edges
    if not isinstance(selected, EdgeSet):
        raise TypeError("padding edges must be an EdgeSet")

    def inset(edge: Edge) -> Length:
        return amount if edge in selected.values else pt(0)

    return EdgeInsets(
        top=inset(Edge.top),
        leading=inset(Edge.leading),
        bottom=inset(Edge.bottom),
        trailing=inset(Edge.trailing),
    )


@dataclass(frozen=True)
class FrameSpec:
    width: Length | None = None
    height: Length | None = None
    min_width: Length | None = None
    ideal_width: Length | None = None
    max_width: FrameMaximum | None = None
    min_height: Length | None = None
    ideal_height: Length | None = None
    max_height: FrameMaximum | None = None
    alignment: RelativePoint = RelativePoint.center

    def __post_init__(self) -> None:
        if not isinstance(self.alignment, RelativePoint):
            raise TypeError("Frame alignment must be a RelativePoint")
        self._validate_axis(
            "width", self.width, self.min_width, self.ideal_width, self.max_width
        )
        self._validate_axis(
            "height", self.height, self.min_height, self.ideal_height, self.max_height
        )
        if all(
            value is None
            for value in (
                self.width,
                self.height,
                self.min_width,
                self.ideal_width,
                self.max_width,
                self.min_height,
                self.ideal_height,
                self.max_height,
            )
        ):
            raise ValueError("frame() requires at least one dimension")

    @staticmethod
    def _validate_axis(
        name: str,
        exact: Length | None,
        minimum: Length | None,
        ideal: Length | None,
        maximum: FrameMaximum | None,
    ) -> None:
        if exact is not None and any(v is not None for v in (minimum, ideal, maximum)):
            raise ValueError(f"Exact {name} cannot be combined with flexible {name}")
        for value in (exact, minimum, ideal):
            if value is not None:
                require_length(value)
                if value < pt(0):
                    raise ValueError("Frame dimensions must be nonnegative")
        if maximum is not None and not isinstance(maximum, _Unbounded):
            require_length(maximum)
            if maximum < pt(0):
                raise ValueError("Frame dimensions must be nonnegative")
        if minimum is not None and isinstance(maximum, Length) and minimum > maximum:
            raise ValueError(f"Minimum {name} exceeds maximum {name}")
        if ideal is not None and (
            (minimum is not None and ideal < minimum)
            or (isinstance(maximum, Length) and ideal > maximum)
        ):
            raise ValueError(f"Ideal {name} is outside the frame range")


@dataclass(frozen=True)
class FlexRange:
    """Known bounds on a view's response to a finite stack proposal."""

    minimum: Length = pt(0)
    maximum: Length | None = None

    def __post_init__(self) -> None:
        require_length(self.minimum)
        if self.maximum is not None:
            require_length(self.maximum)
        if self.minimum < pt(0) or (
            self.maximum is not None and self.maximum < self.minimum
        ):
            raise ValueError("Flex limits must be nonnegative and ordered")

    def padded(self, amount: Length) -> FlexRange:
        return FlexRange(
            self.minimum + amount,
            self.maximum + amount if self.maximum is not None else None,
        )

    def framed(
        self, exact: Length | None, minimum: Length | None, maximum: FrameMaximum | None
    ) -> FlexRange:
        if exact is not None:
            return FlexRange(exact, exact)
        if maximum is unbounded:
            # This frame fills a finite offer even around fixed-size content.
            return FlexRange(minimum if minimum is not None else pt(0))
        if self.maximum is None:
            upper = maximum if isinstance(maximum, Length) else None
        else:
            upper = _clamp(self.maximum, minimum, maximum)
        return FlexRange(_clamp(self.minimum, minimum, maximum), upper)


def _clamp(
    value: Length, minimum: Length | None, maximum: FrameMaximum | None
) -> Length:
    if minimum is not None:
        value = max(value, minimum)
    if isinstance(maximum, Length):
        value = min(value, maximum)
    return value
