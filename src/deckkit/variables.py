"""Typed values that change at authored occurrences in a deck."""

from __future__ import annotations

from builtins import format as format_value
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any, Generic, Optional, Protocol, TypeVar, Union, cast, overload

from .context import Context
from .expanded_views import (
    ExpandedContainer,
    ExpandedDeferred,
    ExpandedMetadata,
    ExpandedPrimitive,
    ExpandedView,
)
from .layout.policies import PassthroughLayout, TextLayout
from .layout.policies.primitives import SpacerLayout
from .measurement import TextFlow
from .theme import SpanStyle, TextStyle
from .tokens import DesignToken
from .units import pt
from .views.primitive_view import _TextPrimitive
from .views.slide import Slide
from .views.text import InlineField, Text
from .views.view import View, _as_view

T = TypeVar("T")
_Present = TypeVar("_Present")
_Value_co = TypeVar("_Value_co", covariant=True)
ViewT = TypeVar("ViewT", bound=View)
Formatter = Union[str, Callable[[T], str]]
SlidePredicate = Callable[[Slide], bool]


class _Reader(Protocol[_Value_co]):
    """Formatting reads a present value. Updates retain the full variable type."""

    def _read(self, values: _VariableValues, *, final: bool) -> _Value_co | None: ...


def _display(
    reader: _Reader[T], formatter: Formatter[T], *, final: bool = False
) -> Callable[[_VariableValues], str]:
    return lambda values: _format(reader._read(values, final=final), formatter)


class Variable(Generic[T]):
    """A typed value updated in deck, build, and authored occurrence order.

    Initial values and updates should be immutable. An updater returns a new
    value and may be evaluated again when the deck is compiled again.
    """

    def __init__(
        self, *, initial: T, on_slide: Callable[[T, Slide], T] | None = None
    ) -> None:
        """Set the initial value and an optional update at each slide boundary.

        Register the variable with the deck to run `on_slide` before the first
        build of each logical slide.
        """
        if on_slide is not None and not callable(on_slide):
            raise TypeError("Variable.on_slide must be callable")
        self._initial = initial
        self._on_slide = on_slide

    @property
    def initial(self) -> T:
        return self._initial

    def update(self, transform: Callable[[T], T], *, key: str) -> Occurrence[T]:
        """Declare an update applied the first time this key occurs."""
        return Occurrence(self, key, transform)

    def set(self, value: T, *, key: str) -> Occurrence[T]:
        """Declare a replacement applied the first time this key occurs."""
        return self.update(lambda previous: value, key=key)

    def _read(self, values: _VariableValues, *, final: bool) -> T:
        return values.value(self, final=final)

    # Keep the declared T as a fallback when inference joins the members
    # of a heterogeneous union into a wider type.
    @overload
    def view(
        self: _Reader[_Present], *, format: Formatter[_Present] = ..., final: bool = ...
    ) -> View: ...

    @overload
    def view(self, *, format: Callable[[T], str], final: bool = ...) -> View: ...

    def view(self, *, format: Formatter[Any] = "", final: bool = False) -> View:
        """Display the value at the end of the current build or the whole deck."""
        return _VariableText(_display(self, format, final=final))

    @overload
    def inline(
        self: _Reader[_Present],
        *,
        format: Formatter[_Present] = ...,
        final: bool = ...,
        style: SpanStyle | None = ...,
    ) -> InlineField: ...

    @overload
    def inline(
        self,
        *,
        format: Callable[[T], str],
        final: bool = ...,
        style: SpanStyle | None = ...,
    ) -> InlineField: ...

    def inline(
        self,
        *,
        format: Formatter[Any] = "",
        final: bool = False,
        style: SpanStyle | None = None,
    ) -> InlineField:
        """Read the build or final value inside a composed paragraph."""
        return _inline(_display(self, format, final=final), style)


@dataclass(frozen=True)
class Occurrence(Generic[T]):
    """One keyed update and a reference to the value it produced."""

    variable: Variable[T]
    key: str
    _transform: Callable[[T], T] = field(compare=False, repr=False)

    def __post_init__(self) -> None:
        if self.variable is section_count or self.variable is slide_count:
            raise ValueError(
                "Built-in slide and section counters are read-only. Create a Counter for custom numbering."
            )
        if not isinstance(self.key, str) or not self.key:
            raise ValueError("An occurrence key must be a nonempty string")
        if not callable(self._transform):
            raise TypeError("An occurrence update must be callable")

    @overload
    def anchor(self, view: str) -> Text: ...

    @overload
    def anchor(self, view: ViewT) -> ViewT: ...

    def anchor(self, view: str | View) -> View:
        """Attach the update to authored content, preserving its view type."""
        return _as_view(view, "Occurrence.anchor() content")._with(
            ("variable_occurrence", self)
        )

    def _read(self, values: _VariableValues, *, final: bool) -> T | None:
        # A captured result is the same at every build, including the last.
        return values.captured.get((self.variable, self.key))

    @overload
    def view(self: _Reader[_Present], *, format: Formatter[_Present] = ...) -> View: ...

    @overload
    def view(self, *, format: Callable[[T], str]) -> View: ...

    def view(self, *, format: Formatter[Any] = "") -> View:
        """Display the result at this occurrence, including from earlier slides."""
        return _VariableText(_display(self, format))

    label = view

    @overload
    def inline(
        self: _Reader[_Present],
        *,
        format: Formatter[_Present] = ...,
        style: SpanStyle | None = ...,
    ) -> InlineField: ...

    @overload
    def inline(
        self, *, format: Callable[[T], str], style: SpanStyle | None = ...
    ) -> InlineField: ...

    def inline(
        self, *, format: Formatter[Any] = "", style: SpanStyle | None = None
    ) -> InlineField:
        """Refer to a captured occurrence without registering a new update."""
        return _inline(_display(self, format), style)


class Counter(Variable[Optional[int]]):
    """A variable advanced by occurrences and optionally by slide boundaries."""

    def __init__(
        self,
        *,
        start: int = 1,
        advance_on: SlidePredicate | None = None,
        reset_on: SlidePredicate | None = None,
    ) -> None:
        if isinstance(start, bool) or not isinstance(start, int):
            raise TypeError("A counter start must be an integer")

        def advance(value: int | None) -> int:
            return start if value is None else value + 1

        def on_slide(value: int | None, slide: Slide) -> int | None:
            if reset_on is not None and reset_on(slide):
                value = None
            return (
                advance(value)
                if advance_on is not None and advance_on(slide)
                else value
            )

        self._advance = advance
        super().__init__(
            initial=None,
            on_slide=on_slide
            if advance_on is not None or reset_on is not None
            else None,
        )

    def occurrence(self, key: str) -> Occurrence[int | None]:
        return self.update(self._advance, key=key)

    def reset(self, *, key: str) -> Occurrence[int | None]:
        """Declare a reset at an authored occurrence."""
        return self.set(None, key=key)


def _is_section_slide(slide: Slide) -> bool:
    from .views.slides import SectionSlide

    return isinstance(slide, SectionSlide)


slide_count = Counter(advance_on=lambda slide: True)
section_count = Counter(advance_on=_is_section_slide)


def _format(value: T | None, formatter: Formatter[T]) -> str:
    if value is None:
        return ""
    return formatter(value) if callable(formatter) else format_value(value, formatter)


@dataclass(frozen=True)
class _VariableValues:
    current: Mapping[Variable[Any], Any]
    final: Mapping[Variable[Any], Any]
    captured: Mapping[tuple[Variable[Any], str], Any]

    def value(self, variable: Variable[T], *, final: bool = False) -> T:
        values = self.final if final else self.current
        return cast(T, values.get(variable, variable.initial))


_VARIABLE_VALUES = DesignToken[_VariableValues](
    "presentation.variable-values", value_type=_VariableValues
)


def _inline(
    render: Callable[[_VariableValues], str], style: SpanStyle | None
) -> InlineField:
    return InlineField(
        lambda ctx: render(ctx.environment[_VARIABLE_VALUES]), style=style
    )


@dataclass(frozen=True)
class _VariableText(_TextPrimitive):
    render: Callable[[_VariableValues], str]
    flow: TextFlow = "verbatim"

    def expand(self, context: Context, metadata: ExpandedMetadata) -> ExpandedPrimitive:
        return _deferred_text(context, metadata, self.render, flow=self.flow)


def _deferred_text(
    context: Context,
    metadata: ExpandedMetadata,
    render: Callable[[_VariableValues], str],
    *,
    flow: TextFlow = "verbatim",
    live_slide_number: bool = False,
) -> ExpandedDeferred:
    def resolve(resolved_context: Context) -> ExpandedView:
        value = render(resolved_context.environment[_VARIABLE_VALUES])
        if not value:
            return ExpandedContainer(metadata, SpacerLayout(pt(0), pt(0)), ())
        text = Text(value, flow=flow).expand(resolved_context, metadata)
        if live_slide_number:
            return replace(
                text,
                layout=TextLayout(
                    text.styled_lines,
                    text.flow,
                    font_sample="0123456789",
                    base_size=resolved_context.environment[TextStyle].size,
                ),
                is_slide_number=True,
            )
        return text

    return ExpandedDeferred(metadata, PassthroughLayout(), resolve, context)


__all__ = ["Counter", "Occurrence", "Variable", "section_count", "slide_count"]
