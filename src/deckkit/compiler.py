from __future__ import annotations

from contextlib import nullcontext
from dataclasses import dataclass, field, fields, replace
from typing import TYPE_CHECKING, Any

from ._bundled_fonts import DefaultFontResolver

from .animation import (
    Animation,
    AnimationProgram,
    BuildProgram,
    EffectInstance,
    EffectKind,
    SlideTimeline,
    TimelineStep,
    Transition,
    VisualState,
)
from .deck import Deck
from ._diagnostics import SlideLocation
from .drawables import (
    Drawable,
    DrawableGroup,
    DrawableLine,
    DrawablePath,
    DrawableRichText,
    DrawableText,
)
from .expanded_views import ExpandedView
from .fonts import FontResolver
from .geometry import Point
from .layout import LayoutContext, LayoutEngine
from .measurement import PillowMeasurer, TextMeasurer
from .reconcile import Change, reconcile, with_geometry
from .theme import Theme
from .units import Length, pt, require_length
from .views import Context, Environment, Slide, State, View

if TYPE_CHECKING:
    from ._variable_evaluation import VariableBuild, VariableEvaluation
    from .variables import Variable


@dataclass(frozen=True)
class CompiledView:
    """One view evaluated for one state, environment and canvas.

    The resolved tree preserves logical identity/properties for reconciliation;
    the layout contains measured text and concrete geometry for export. Both
    artifacts come from the same evaluation. This is not an animation or a
    backend document, and it does not retain the source state or environment.
    """

    expanded_tree: ExpandedView
    drawable: Drawable


@dataclass(frozen=True)
class CompiledDeck:
    """Ordered logical slides, each with zero or more presentation steps."""

    slides: tuple[CompiledSlide, ...]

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


@dataclass(frozen=True)
class CompiledSlide:
    """One logical slide compiled at every presentation-step boundary."""

    states: tuple[CompiledView, ...]
    animation: AnimationProgram
    label: str | None = field(default=None, compare=False, repr=False)

    def __post_init__(self) -> None:
        if not self.states:
            raise ValueError("A compiled slide requires an initial state")
        if len(self.states) != len(self.animation.builds) + 1:
            raise ValueError("Compiled slide states must match its animation steps")

    @property
    def initial(self) -> CompiledView:
        return self.states[0]

    @property
    def is_animated(self) -> bool:
        return bool(self.animation.builds)

    def expanding_steps(self) -> tuple[CompiledSlide, ...]:
        """Represent every endpoint as an independent static logical slide."""
        return tuple(
            CompiledSlide((state,), AnimationProgram(()), label=self.label)
            for state in self.states
        )


@dataclass(frozen=True)
class _AnimatedDrawable:
    drawable: Drawable
    animation: Animation
    transition: Transition | None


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
        elif isinstance(node, (DrawableText, DrawableRichText)):
            if node.identity in row_identities and node.text_placement == "block":
                return replace(node, text_placement="rows")
        return node

    return tuple(replace(view, drawable=place_rows(view.drawable)) for view in states)


def _animation_index(
    root: Drawable, default: Animation
) -> dict[str, _AnimatedDrawable]:
    result: dict[str, _AnimatedDrawable] = {}

    def visit(
        node: Drawable,
        inherited_animation: Animation,
        inherited_transition: Transition | None,
    ) -> None:
        if node.metadata.animation_boundary:
            inherited_animation = Animation.discrete()
            inherited_transition = None
        animation = (
            node.metadata.animation
            if node.metadata.animation is not None
            else inherited_animation
        )
        transition = node.metadata.transition or inherited_transition
        if isinstance(node, DrawableRichText) or (
            not node.children and not isinstance(node, DrawableGroup)
        ):
            result[node.identity] = _AnimatedDrawable(node, animation, transition)
            return
        for child in node.children:
            visit(child, animation, transition)

    visit(root, default, None)
    return result


def _visual_properties(drawable: Drawable) -> tuple[tuple[str, Any], ...]:
    # Rich-text metrics describe its runs and highlights in local coordinates.
    # Fallback drawables have absolute positions that change when the block moves.
    ignored = {
        "identity",
        "bounds",
        "content_bounds",
        "metadata",
        "children",
        "_children",
    }
    properties = {
        item.name: getattr(drawable, item.name)
        for item in fields(drawable)
        if item.name not in ignored
    }

    def local(point: Point) -> tuple[float, float]:
        return (
            round((point.x - drawable.bounds.x).points, 9),
            round((point.y - drawable.bounds.y).points, 9),
        )

    # These drawables store scene-space points. Compare their geometry relative
    # to their layout bounds so ordinary translations can use motion effects.
    if isinstance(drawable, DrawableLine):
        properties["start"] = local(drawable.start)
        properties["end"] = local(drawable.end)
    elif isinstance(drawable, DrawablePath):
        properties["commands"] = tuple(
            (type(command), tuple(local(point) for point in command.points))
            for command in drawable.commands
        )
    clip = drawable.metadata.shadow_clip
    if clip is not None:
        clip = replace(clip, x=clip.x - drawable.bounds.x, y=clip.y - drawable.bounds.y)
    return (
        ("opacity", drawable.metadata.opacity),
        ("shadow", drawable.metadata.shadow),
        ("shadow_clip", clip),
        *properties.items(),
    )


def _compile_build(
    before: CompiledView, after: CompiledView, step: TimelineStep
) -> BuildProgram:
    old = _animation_index(before.drawable, step.animation)
    new = _animation_index(after.drawable, step.animation)
    effects: list[EffectInstance] = []
    for identity in sorted(old.keys() | new.keys()):
        a, b = old.get(identity), new.get(identity)
        if a is None:
            assert b is not None
            effects.append(
                EffectInstance(
                    identity,
                    EffectKind.INSERT,
                    None,
                    VisualState(b.drawable.bounds, b.drawable),
                    animation=b.animation,
                    transition=b.transition,
                )
            )
        elif b is None:
            effects.append(
                EffectInstance(
                    identity,
                    EffectKind.REMOVE,
                    VisualState(a.drawable.bounds, a.drawable),
                    None,
                    animation=a.animation,
                    transition=a.transition,
                )
            )
        else:
            if type(a.drawable) is not type(b.drawable) or _visual_properties(
                a.drawable
            ) != _visual_properties(b.drawable):
                effects.append(
                    EffectInstance(
                        identity,
                        EffectKind.CHANGE,
                        VisualState(a.drawable.bounds, a.drawable),
                        VisualState(b.drawable.bounds, b.drawable),
                        b.animation,
                    )
                )
            elif a.drawable.bounds != b.drawable.bounds:
                effects.append(
                    EffectInstance(
                        identity,
                        EffectKind.MOVE,
                        VisualState(a.drawable.bounds, a.drawable),
                        VisualState(b.drawable.bounds, b.drawable),
                        b.animation,
                    )
                )
    return BuildProgram(step.trigger, tuple(effects))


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

    def compile_view(
        self, view: View, state: State | None = None, *, slide_number: int = 1
    ) -> CompiledView:
        evaluation = self._variable_evaluation(slide_number)
        slide = view if isinstance(view, Slide) else None
        location = (
            SlideLocation(slide_number, slide._diagnostic_label()) if slide else None
        )
        with location.context(0) if location else nullcontext():
            evaluation.begin_slide(slide)
            build = evaluation.expand(
                view, Context(state if state is not None else State(), self.environment)
            )
            return self._layout_build(evaluation, build)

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
        self, evaluation: VariableEvaluation, build: VariableBuild
    ) -> CompiledView:
        expanded_tree = evaluation.resolve(build)
        return CompiledView(
            expanded_tree,
            self.layout_engine.layout_view(expanded_tree, self.width, self.height),
        )

    def compile_slide(
        self, slide: Slide, state: State | None = None, *, slide_number: int = 1
    ) -> CompiledSlide:
        """Compile a slide's initial state and all declared timeline steps."""
        evaluation = self._variable_evaluation(slide_number)
        if not isinstance(slide, Slide):
            raise TypeError("compile_slide() requires a Slide")
        location = SlideLocation(slide_number, slide._diagnostic_label())
        timeline, builds = self._expand_slide(evaluation, slide, state, location)
        return self._layout_slide(evaluation, timeline, builds, location)

    def _expand_slide(
        self,
        evaluation: VariableEvaluation,
        slide: Slide,
        state: State | None,
        location: SlideLocation,
    ) -> tuple[SlideTimeline, tuple[VariableBuild, ...]]:
        shared = state if state is not None else State()
        with location.context():
            timeline = slide.timeline()
            if not isinstance(timeline, SlideTimeline):
                raise TypeError("Slide.timeline() must return SlideTimeline")
            evaluation.begin_slide(slide)
        builds = []
        for index, local in enumerate(
            (timeline.initial, *(step.state for step in timeline.subsequent))
        ):
            with location.context(index):
                builds.append(
                    evaluation.expand(
                        slide, Context(shared.merging(local), self.environment)
                    )
                )
        return timeline, tuple(builds)

    def _layout_slide(
        self,
        evaluation: VariableEvaluation,
        timeline: SlideTimeline,
        builds: tuple[VariableBuild, ...],
        location: SlideLocation,
    ) -> CompiledSlide:
        layouts = []
        for index, build in enumerate(builds):
            with location.context(index):
                layouts.append(self._layout_build(evaluation, build))
        with location.context():
            states = _preserve_text_placement(layouts)
        programs = []
        for index, (before, after, step) in enumerate(
            zip(states, states[1:], timeline.subsequent), start=1
        ):
            with location.context(index):
                programs.append(_compile_build(before, after, step))
        return CompiledSlide(
            states, AnimationProgram(tuple(programs)), label=location.label
        )

    def compile_deck(self, deck: Deck, state: State | None = None) -> CompiledDeck:
        """Compile every slide timeline, overlaying it on optional shared state."""
        evaluation = self._variable_evaluation(1, deck.variables)
        slides = []
        for number, slide in enumerate(deck, start=1):
            location = SlideLocation(number, slide._diagnostic_label())
            timeline, builds = self._expand_slide(evaluation, slide, state, location)
            slides.append((location, timeline, builds))
        return CompiledDeck(
            tuple(
                self._layout_slide(evaluation, timeline, builds, location)
                for location, timeline, builds in slides
            )
        )

    def changes(self, before: CompiledView, after: CompiledView) -> tuple[Change, ...]:
        return with_geometry(
            reconcile(before.expanded_tree, after.expanded_tree),
            before.drawable,
            after.drawable,
        )
