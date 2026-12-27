from __future__ import annotations

from contextlib import nullcontext
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

from ._bundled_fonts import DefaultFontResolver
from ._selection import state_at
from .animation import (
    AnimationProgram,
    SlideTimeline,
    StepEnum,
)
from .animation._compile import compile_animation
from .deck import Deck
from .drawables import (
    Drawable,
    DrawableGroup,
    DrawableRichText,
    DrawableText,
)
from .expanded_views import ExpandedView
from .fonts import FontResolver, _cache_file_font_paths
from .identity import TypeNames
from .layout import LayoutContext, LayoutEngine
from .measurement import PillowMeasurer, TextMeasurer
from .reconcile import Change, reconcile, with_geometry
from .structure import CurrentOutline, CurrentSlide, DeckOutline, SlideLocation
from .theme import Theme
from .units import Length, pt, require_length
from .views import Context, Environment, Slide, State, View

if TYPE_CHECKING:
    from ._variable_evaluation import VariableBuild, VariableEvaluation
    from .inspection import (
        DeckInspection,
        LayoutSnapshot,
        SceneInspection,
        SlideInspection,
    )
    from .variables import Variable


@dataclass(frozen=True)
class CompiledView:
    """One view evaluated for one state, environment and canvas.

    The resolved tree preserves logical identity/properties for reconciliation;
    the layout contains measured text and concrete geometry for export. Both
    artifacts come from the same evaluation. Animated components retain the
    context needed to build intermediate slot content.
    """

    expanded_tree: ExpandedView
    drawable: Drawable
    layout: LayoutSnapshot | None = field(default=None, compare=False, repr=False)
    location: SlideLocation = field(
        default_factory=lambda: SlideLocation(1), compare=False, repr=False
    )
    step: int = field(default=0, compare=False, repr=False)

    def inspect(self) -> SceneInspection:
        from .inspection.report import inspect_view

        return inspect_view(self, self.location, self.step)


@dataclass(frozen=True)
class CompiledDeck:
    """Ordered logical slides, each with zero or more presentation steps."""

    slides: tuple[CompiledSlide, ...]

    outline: DeckOutline = field(init=False)

    def __post_init__(self) -> None:
        # A compiled deck can be assembled from independent slides or builds.
        outline = DeckOutline.reindex(slide.location for slide in self.slides)
        slides = tuple(
            slide._at(location)
            for slide, location in zip(self.slides, outline.locations)
        )
        object.__setattr__(self, "slides", slides)
        object.__setattr__(self, "outline", outline)

    def slide(self, number: int | str) -> CompiledSlide:
        return self.slides[self.outline.slide(number).number - 1]

    def inspect(self) -> DeckInspection:
        """Query the captured placements without compiling again."""
        from .inspection.report import inspect_deck

        return inspect_deck(self)

    @classmethod
    def from_views(cls, *views: CompiledView) -> CompiledDeck:
        """Package already-compiled single views as static logical slides."""
        return cls(
            tuple(CompiledSlide((view,), AnimationProgram(())) for view in views)
        )

    def expanding_steps(self) -> CompiledDeck:
        """Return a static deck containing every animation endpoint as a slide."""
        return CompiledDeck(
            tuple(page for slide in self.slides for page in slide.expanding_steps())
        )


@dataclass(frozen=True, init=False)
class CompiledSlide:
    """One logical slide compiled at every presentation-step boundary."""

    states: tuple[CompiledView, ...]
    animation: AnimationProgram
    notes: str | None = None

    def __init__(
        self,
        states: tuple[CompiledView, ...],
        animation: AnimationProgram,
        *,
        notes: str | None = None,
    ) -> None:
        if not states:
            raise ValueError("A compiled slide requires an initial state")
        if len(states) != len(animation.builds) + 1:
            raise ValueError("Compiled slide states must match its animation steps")
        if notes is not None and not isinstance(notes, str):
            raise TypeError("Slide notes must be a string or None")
        # Individual views can come from arbitrary builds and slide numbers.
        location = states[0].location
        normalized = tuple(
            view
            if view.location == location and view.step == step
            else replace(view, location=location, step=step)
            for step, view in enumerate(states)
        )
        object.__setattr__(self, "states", normalized)
        object.__setattr__(self, "animation", animation)
        object.__setattr__(self, "notes", notes)

    @property
    def initial(self) -> CompiledView:
        return self.states[0]

    @property
    def location(self) -> SlideLocation:
        return self.initial.location

    def _at(self, location: SlideLocation) -> CompiledSlide:
        if self.location == location:
            return self
        return replace(
            self, states=tuple(replace(v, location=location) for v in self.states)
        )

    @property
    def is_animated(self) -> bool:
        return bool(self.animation.builds)

    def state(self, step: int | StepEnum = 0) -> CompiledView:
        return state_at(self.states, self.location.number, step)

    def inspect(self) -> SlideInspection:
        from .inspection.report import inspect_slide

        return inspect_slide(self)

    def expanding_steps(self) -> tuple[CompiledSlide, ...]:
        """Represent every endpoint as an independent static logical slide."""
        return tuple(
            CompiledSlide(
                (
                    state
                    if index == 0
                    else replace(state, location=replace(self.location, key=None)),
                ),
                AnimationProgram(()),
                notes=self.notes,
            )
            for index, state in enumerate(self.states)
        )


def _preserve_text_placement(states: list[CompiledView]) -> tuple[CompiledView, ...]:
    """Use row placement for a text identity whenever any build requires it."""
    row_identities = {
        node.identity
        for view in states
        for node in view.drawable.walk()
        if isinstance(node, (DrawableText, DrawableRichText))
        and node.text_placement == "rows"
    }
    if not row_identities:
        return tuple(states)

    def place_rows(node: Drawable) -> Drawable:
        if isinstance(node, DrawableGroup):
            children = tuple(place_rows(child) for child in node.children)
            if any(new is not old for new, old in zip(children, node.children)):
                return replace(node, children=children)
        elif (
            isinstance(node, (DrawableText, DrawableRichText))
            and node.identity in row_identities
            and node.text_placement == "block"
        ):
            return replace(node, text_placement="rows")
        return node

    return tuple(replace(view, drawable=place_rows(view.drawable)) for view in states)


class Compiler:
    def __init__(
        self,
        theme: Theme,
        *,
        width: Length = pt(960),
        height: Length = pt(540),
        measurer: TextMeasurer | None = None,
        font_resolver: FontResolver | None = None,
    ) -> None:
        require_length(width)
        require_length(height)
        self.environment = Environment(theme)
        self.width, self.height = width, height
        self.measurer = measurer if measurer is not None else PillowMeasurer()
        self.font_resolver = (
            font_resolver if font_resolver is not None else DefaultFontResolver()
        )
        self.layout_engine = LayoutEngine(
            LayoutContext(self.measurer, self.font_resolver)
        )

    @_cache_file_font_paths()
    def compile_view(
        self,
        view: View,
        state: State | None = None,
        *,
        slide_number: int = 1,
        inspect: bool = False,
        trace: bool = False,
    ) -> CompiledView:
        evaluation = self._variable_evaluation(slide_number)
        slide = view if isinstance(view, Slide) else None
        location = (
            SlideLocation.for_slide(slide, slide_number)
            if slide is not None
            else SlideLocation(slide_number)
        )
        with location.context(0) if slide is not None else nullcontext():
            evaluation.begin_slide(slide)
            build = evaluation.expand(
                view,
                Context(
                    state if state is not None else State(),
                    self._slide_environment(location),
                ),
            )
            step = state.get("step", 0) if state is not None else 0
            return self._layout_build(
                evaluation,
                build,
                location,
                step if type(step) is int else 0,
                inspect=inspect,
                trace=trace,
            )

    def _slide_environment(
        self, location: SlideLocation, outline: DeckOutline | None = None
    ) -> Environment:
        return self.environment.with_tokens(
            {CurrentSlide: location, CurrentOutline: outline}
        )

    @staticmethod
    def _variable_evaluation(
        slide_number: int, variables: tuple[Variable[Any], ...] = ()
    ) -> VariableEvaluation:
        from ._variable_evaluation import VariableEvaluation

        if isinstance(slide_number, bool) or not isinstance(slide_number, int):
            raise TypeError("Slide number must be an integer")
        if slide_number < 1:
            raise ValueError("Slide number must be positive")
        return VariableEvaluation(variables, first_slide_number=slide_number)

    def _layout_build(
        self,
        evaluation: VariableEvaluation,
        build: VariableBuild,
        location: SlideLocation,
        step: int,
        *,
        inspect: bool,
        trace: bool,
    ) -> CompiledView:
        expanded_tree = evaluation.resolve(build)
        result = self.layout_engine.layout_result(
            expanded_tree, self.width, self.height, inspect=inspect, trace=trace
        )
        return CompiledView(
            result.expanded_tree, result.drawable, result.layout, location, step
        )

    @_cache_file_font_paths()
    def compile_slide(
        self,
        slide: Slide,
        state: State | None = None,
        *,
        slide_number: int = 1,
        inspect: bool = False,
        trace: bool = False,
    ) -> CompiledSlide:
        """Compile a slide's initial state and all declared timeline steps."""
        evaluation = self._variable_evaluation(slide_number)
        if not isinstance(slide, Slide):
            raise TypeError("compile_slide() requires a Slide")
        location = SlideLocation.for_slide(slide, slide_number)
        timeline, builds = self._expand_slide(evaluation, slide, state, location)
        return self._layout_slide(
            evaluation, slide, timeline, builds, location, inspect=inspect, trace=trace
        )

    def _expand_slide(
        self,
        evaluation: VariableEvaluation,
        slide: Slide,
        state: State | None,
        location: SlideLocation,
        outline: DeckOutline | None = None,
    ) -> tuple[SlideTimeline, tuple[VariableBuild, ...]]:
        shared = state if state is not None else State()
        with location.context():
            timeline = slide.timeline()
            if not isinstance(timeline, SlideTimeline):
                raise TypeError("Slide.timeline() must return SlideTimeline")
            evaluation.begin_slide(
                slide, location.section, structured=bool(outline and outline.sections)
            )
        environment = self._slide_environment(location, outline)
        builds = []
        names = TypeNames()
        for index, local in enumerate(
            (timeline.initial, *(step.state for step in timeline.subsequent))
        ):
            with location.context(index):
                builds.append(
                    evaluation.expand(
                        slide,
                        Context(shared.merging(local), environment),
                        names=names,
                    )
                )
        return timeline, tuple(builds)

    def _layout_slide(
        self,
        evaluation: VariableEvaluation,
        slide: Slide,
        timeline: SlideTimeline,
        builds: tuple[VariableBuild, ...],
        location: SlideLocation,
        *,
        inspect: bool,
        trace: bool,
    ) -> CompiledSlide:
        layouts = []
        for index, build in enumerate(builds):
            with location.context(index):
                layouts.append(
                    self._layout_build(
                        evaluation, build, location, index, inspect=inspect, trace=trace
                    )
                )
        with location.context():
            states = _preserve_text_placement(layouts)
        animation = compile_animation(
            states,
            timeline,
            location,
            self.layout_engine,
            lambda index, tree: evaluation.resolve(builds[index], tree),
        )
        with location.context():
            return CompiledSlide(
                states,
                animation,
                notes=slide.speaker_notes,
            )

    @_cache_file_font_paths()
    def compile_deck(
        self,
        deck: Deck,
        state: State | None = None,
        *,
        inspect: bool = False,
        trace: bool = False,
    ) -> CompiledDeck:
        """Compile every slide timeline, overlaying it on optional shared state."""
        evaluation = self._variable_evaluation(1, deck.variables)
        slides = []
        for location, slide in zip(deck.outline.locations, deck):
            timeline, builds = self._expand_slide(
                evaluation, slide, state, location, deck.outline
            )
            slides.append((location, slide, timeline, builds))
        return CompiledDeck(
            tuple(
                self._layout_slide(
                    evaluation,
                    slide,
                    timeline,
                    builds,
                    location,
                    inspect=inspect,
                    trace=trace,
                )
                for location, slide, timeline, builds in slides
            )
        )

    def changes(self, before: CompiledView, after: CompiledView) -> tuple[Change, ...]:
        return with_geometry(
            reconcile(before.expanded_tree, after.expanded_tree),
            before.drawable,
            after.drawable,
        )
