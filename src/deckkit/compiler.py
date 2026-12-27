from __future__ import annotations

from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass, field, fields, replace
from functools import cached_property, partial
from typing import TYPE_CHECKING, Any

from ._animation_timing import resolve_timing
from ._bundled_fonts import DefaultFontResolver
from ._diagnostics import SlideLocation
from .animation import (
    AfterPrevious,
    Animation,
    AnimationProgram,
    BuildChange,
    BuildProgram,
    EffectInstance,
    EffectKind,
    Endpoint,
    LocalAnimation,
    MotionSpace,
    SlideTimeline,
    TimelineStep,
    Transition,
    TransitionEffect,
    VisualState,
    _RevealAt,
    _SlotDestination,
    _TextPrefix,
)
from .deck import Deck
from .drawables import (
    Bounds,
    Drawable,
    DrawableGroup,
    DrawableLine,
    DrawablePath,
    DrawableRichText,
    DrawableText,
)
from .drawables._text_reveal import TextReveal
from .expanded_views import ExpandedComponent, ExpandedView
from .fonts import FontResolver, _cache_file_font_paths
from .geometry import Point
from .identity import TypeNames, ViewIdentity
from .layout import LayoutContext, LayoutEngine, ProposedSize
from .measurement import PillowMeasurer, TextMeasurer
from .reconcile import Change, reconcile, with_geometry
from .theme import Theme
from .units import Length, pt, require_length
from .view_expansion import expand_view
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


@dataclass(frozen=True)
class CompiledSlide:
    """One logical slide compiled at every presentation-step boundary."""

    states: tuple[CompiledView, ...]
    animation: AnimationProgram
    label: str | None = field(default=None, compare=False, repr=False)
    notes: str | None = None

    def __post_init__(self) -> None:
        if not self.states:
            raise ValueError("A compiled slide requires an initial state")
        if len(self.states) != len(self.animation.builds) + 1:
            raise ValueError("Compiled slide states must match its animation steps")
        if self.notes is not None and not isinstance(self.notes, str):
            raise TypeError("Slide notes must be a string or None")

    @property
    def initial(self) -> CompiledView:
        return self.states[0]

    @property
    def is_animated(self) -> bool:
        return bool(self.animation.builds)

    def inspect(self) -> SlideInspection:
        from .inspection.report import inspect_slide

        return inspect_slide(self, self.initial.location.number)

    def expanding_steps(self) -> tuple[CompiledSlide, ...]:
        """Represent every endpoint as an independent static logical slide."""
        return tuple(
            CompiledSlide(
                (state,), AnimationProgram(()), label=self.label, notes=self.notes
            )
            for state in self.states
        )


@dataclass(frozen=True)
class _AnimatedDrawable:
    drawable: Drawable
    animation: Animation
    transition: Transition | None

    def timing(
        self, kind: EffectKind, offset: float = 0
    ) -> tuple[Animation, Transition | None]:
        animation = self.animation
        transition = (
            self.transition if kind in (EffectKind.INSERT, EffectKind.REMOVE) else None
        )
        if offset:
            animation = replace(animation, delay=offset + animation.delay)
            if transition:
                timing = transition.animation
                transition = replace(
                    transition, animation=replace(timing, delay=offset + timing.delay)
                )
        return animation, transition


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


def _animation_index(
    root: Drawable,
    default: Animation,
    groups: frozenset[str] = frozenset(),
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
        if node.identity in groups:
            result[node.identity] = _AnimatedDrawable(node, animation, transition)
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


def _visual_state(node: Drawable, space: MotionSpace | None, step: int) -> VisualState:
    return VisualState(
        space.local_bounds(node.bounds, step) if space else node.bounds, node
    )


def _effect_kind(
    before: VisualState | None, after: VisualState | None
) -> EffectKind | None:
    """Classify both authored endpoints and local slot intermediates."""
    if before is None:
        return EffectKind.INSERT if after is not None else None
    if after is None:
        return EffectKind.REMOVE
    if type(before.drawable) is not type(after.drawable) or _visual_properties(
        before.drawable
    ) != _visual_properties(after.drawable):
        return EffectKind.CHANGE
    if before.bounds != after.bounds:
        return EffectKind.MOVE
    return None


def _compile_build(
    before: CompiledView,
    after: CompiledView,
    step: TimelineStep,
    local_effects: tuple[EffectInstance, ...],
    claimed: frozenset[str],
    motion: _MotionBuild,
) -> BuildProgram:
    groups = frozenset(motion.spaces)
    old = _animation_index(before.drawable, step.animation, groups)
    new = _animation_index(after.drawable, step.animation, groups)
    effects = motion.group_effects(old, new)
    for identity in sorted((old.keys() | new.keys()) - claimed - groups):
        a, b = old.get(identity), new.get(identity)
        space = motion.space_for(identity)
        left = _visual_state(a.drawable, space, motion.index - 1) if a else None
        right = _visual_state(b.drawable, space, motion.index) if b else None
        kind = _effect_kind(left, right)
        if kind is None:
            continue
        item = b or a
        assert item is not None
        animation, transition = item.timing(kind)
        effects.append(
            EffectInstance(
                identity,
                kind,
                left,
                right,
                animation,
                transition,
                space=space.identity if space else None,
            )
        )
    return BuildProgram(step.trigger, (*effects, *local_effects))


@dataclass(frozen=True)
class _BuildSlotEndpoint:
    node: Drawable
    context: Context

    @cached_property
    def items(self) -> dict[str, _AnimatedDrawable]:
        return _animation_index(self.node, Animation.discrete())

    def artwork(self, motion: _MotionBuild, step: int) -> dict[str, VisualState]:
        return {
            identity: _visual_state(item.drawable, motion.space_for(identity), step)
            for identity, item in self.items.items()
        }


def _build_participants(
    view: CompiledView,
) -> tuple[
    dict[ViewIdentity, ExpandedComponent], dict[tuple[str, str], _BuildSlotEndpoint]
]:
    components = {}
    slots = {}
    drawn = {node.identity: node for node in view.drawable.walk()}
    for node in view.expanded_tree.walk():
        if not isinstance(node, ExpandedComponent) or node.build_context is None:
            continue
        if node.animate_build is not None:
            if node.identity in drawn and not node.metadata.hidden:
                components[node.view_identity] = node
        elif node.metadata.key is not None and node.identity in drawn:
            owner = str(node.metadata.key_scope.owner)
            slots[owner, node.metadata.key] = _BuildSlotEndpoint(
                drawn[node.identity], node.build_context
            )
    return components, slots


def _local_plans(
    before: dict[ViewIdentity, ExpandedComponent],
    after: dict[ViewIdentity, ExpandedComponent],
) -> dict[str, LocalAnimation]:
    plans = {}
    for owner in dict.fromkeys((*before, *after)):
        old, new = before.get(owner), after.get(owner)
        component = new or old
        assert component and component.animate_build and component.build_context
        plan = component.animate_build(
            BuildChange(
                old.build_state if old else None, new.build_state if new else None
            ),
            component.build_context,
        )
        if plan is not None and plan.steps:
            plans[str(owner)] = plan
    return plans


def _motion_members(root: Drawable, spaces: set[str]) -> dict[str, str | None]:
    members: dict[str, str | None] = {}

    def visit(node: Drawable, parent: str | None) -> None:
        members[node.identity] = parent
        for child in node.children:
            visit(child, node.identity if node.identity in spaces else parent)

    visit(root, None)
    return members


def _motion_spaces(
    states: tuple[CompiledView, ...],
    owners: set[str],
    animated_slots: set[str],
) -> tuple[dict[str, MotionSpace], tuple[dict[str, str | None], ...]]:
    if not owners:
        return {}, tuple({} for _ in states)
    origins = [
        {
            node.identity: Point(
                pt(round(node.bounds.x.points, 9)), pt(round(node.bounds.y.points, 9))
            )
            for node in state.drawable.walk()
            if node.identity in owners or node.identity in animated_slots
        }
        for state in states
    ]
    moving = {
        owner
        for owner in owners
        if len({points[owner] for points in origins if owner in points}) > 1
    }
    zero = Point(pt(0), pt(0))
    members = tuple(_motion_members(state.drawable, moving) for state in states)
    moving_slots = set()
    for slot in animated_slots:
        positions = set()
        for items, points in zip(members, origins):
            if slot in points:
                parent = items[slot]
                origin = points[parent] if parent is not None else zero
                position = points[slot]
                positions.add(
                    (
                        round((position.x - origin.x).points, 9),
                        round((position.y - origin.y).points, 9),
                    )
                )
        if len(positions) > 1:
            moving_slots.add(slot)
    if moving_slots:
        moving.update(moving_slots)
        members = tuple(_motion_members(state.drawable, moving) for state in states)
    if not moving:
        return {}, tuple({} for _ in states)
    spaces: dict[str, MotionSpace] = {}
    pending: set[str] = set()

    def resolve(owner: str) -> MotionSpace:
        if owner in spaces:
            return spaces[owner]
        parents = {items[owner] for items in members if owner in items}
        if len(parents) != 1 or owner in pending:
            raise ValueError(
                f"{owner}: moving views must retain their parent motion space"
            )
        pending.add(owner)
        (parent,) = parents
        parent_positions = resolve(parent).origins if parent else (zero,) * len(states)
        # Keep an unmounted group at its last local position until it returns.
        offsets = [
            Point(points[owner].x - p.x, points[owner].y - p.y)
            if owner in points
            else None
            for points, p in zip(origins, parent_positions)
        ]
        offset = next(point for point in offsets if point is not None)
        positions = []
        for point, p in zip(offsets, parent_positions):
            if point is not None:
                offset = point
            positions.append(Point(p.x + offset.x, p.y + offset.y))
        space = MotionSpace(owner, parent, tuple(positions))
        spaces[owner] = space
        pending.remove(owner)
        return space

    for identity in sorted(moving):
        resolve(identity)
    return spaces, members


@dataclass(frozen=True)
class _MotionBuild:
    index: int
    spaces: dict[str, MotionSpace]
    before: dict[str, str | None]
    after: dict[str, str | None]

    def space_for(self, identity: str) -> MotionSpace | None:
        previous, current = self.before.get(identity), self.after.get(identity)
        if identity in self.before and identity in self.after and previous != current:
            raise ValueError(
                f"{identity}: cannot move between motion spaces during a build"
            )
        owner = current or previous
        return self.spaces[owner] if owner else None

    def group_effects(
        self,
        before: dict[str, _AnimatedDrawable],
        after: dict[str, _AnimatedDrawable],
    ) -> list[EffectInstance]:
        effects = []
        for identity, space in self.spaces.items():
            old, new = before.get(identity), after.get(identity)
            if new is None:
                continue
            parent = self.spaces.get(space.parent) if space.parent else None
            left, right = space.origins[self.index - 1 : self.index + 1]
            states = []
            for index, point, item in (
                (self.index - 1, left, old or new),
                (self.index, right, new),
            ):
                bounds = Bounds(point.x, point.y, pt(0), pt(0))
                if parent is not None:
                    bounds = parent.local_bounds(bounds, index)
                states.append(VisualState(bounds, item.drawable))
            if states[0].bounds != states[1].bounds:
                effects.append(
                    EffectInstance(
                        identity,
                        EffectKind.MOVE,
                        states[0],
                        states[1],
                        new.animation if old else Animation.discrete(),
                        space=space.parent,
                    )
                )
        return effects


@dataclass
class _SlotPlayback:
    endpoint: _BuildSlotEndpoint
    initial: dict[str, VisualState]
    final: dict[str, VisualState]
    current: dict[str, VisualState]
    space: MotionSpace | None
    step: int
    motion: _MotionBuild
    start: float = -1
    end: float = 0
    text_reveal: TextReveal | None = None

    def effects(
        self, target: dict[str, VisualState], timing: Animation, *, reveal: bool
    ) -> list[EffectInstance]:
        effects = []
        for identity in dict.fromkeys((*self.current, *target)):
            before, after = self.current.get(identity), target.get(identity)
            transition = None
            kind = _effect_kind(before, after)
            if kind is None:
                continue
            animation = timing
            if reveal and identity in self.endpoint.items:
                animation, transition = self.endpoint.items[identity].timing(
                    kind, timing.delay
                )
            elif (before is None or after is None) and not timing.is_discrete:
                transition = Transition(
                    TransitionEffect.FADE, TransitionEffect.FADE, timing
                )
            space = (
                self.motion.space_for(identity)
                if identity in self.initial or identity in self.final
                else self.space
            )
            effects.append(
                EffectInstance(
                    identity,
                    kind,
                    before,
                    after,
                    animation,
                    transition,
                    self.endpoint.node.identity,
                    space.identity if space else None,
                )
            )
        self.current = target
        self.start = timing.delay
        self.end = timing.delay + timing.duration
        if reveal:
            for effect in effects:
                self.end = max(self.end, resolve_timing(effect).end_ms / 1000)
        return effects


def _destination_text(
    artwork: dict[str, VisualState],
) -> DrawableText | DrawableRichText | None:
    if len(artwork) == 1:
        node = next(iter(artwork.values())).drawable
        if isinstance(node, (DrawableText, DrawableRichText)):
            return node
    return None


def _slot_target(
    content: View | Endpoint | _TextPrefix,
    slot: _SlotPlayback,
    engine: LayoutEngine,
    resolve: Callable[[ExpandedView], ExpandedView],
    version: str,
) -> dict[str, VisualState]:
    if content is Endpoint.BEFORE:
        return slot.initial
    if content is Endpoint.AFTER:
        return slot.final
    if content is Endpoint.HIDDEN:
        return {}
    if isinstance(content, _TextPrefix):
        if slot.text_reveal is None:
            node = _destination_text(slot.final)
            assert node is not None and node.metadata.text_source is not None
            slot.text_reveal = TextReveal(node, node.metadata.text_source)
        prefix = slot.text_reveal.prefix(
            content.end,
            f"{slot.endpoint.node.identity}/animation:{version}",
        )
        return (
            {prefix.identity: _visual_state(prefix, slot.space, slot.step)}
            if prefix
            else {}
        )
    if not isinstance(content, View):
        raise TypeError("Slot content must be a View or Endpoint")
    endpoint = slot.endpoint
    bounds = endpoint.node.bounds
    expanded = expand_view(
        content,
        endpoint.context,
        root=ViewIdentity.root(f"{endpoint.node.identity}/animation:{version}"),
    )
    artwork = engine.measure(
        resolve(expanded),
        ProposedSize(bounds.width, bounds.height),
        x=bounds.x,
        y=bounds.y,
        opacity=endpoint.node.metadata.opacity,
    )
    return {
        identity: _visual_state(item.drawable, slot.space, slot.step)
        for identity, item in _animation_index(artwork, Animation.discrete()).items()
    }


def _begin_slot_playback(
    owner: str,
    name: str,
    left: _BuildSlotEndpoint | None,
    right: _BuildSlotEndpoint | None,
    claimed: set[str],
    motion: _MotionBuild,
    delegated: set[str],
    final: dict[str, VisualState],
) -> _SlotPlayback:
    endpoint = right or left
    if endpoint is None:
        raise ValueError(f"{owner}: unknown build slot {name!r}")
    space = motion.spaces.get(endpoint.node.identity) or motion.space_for(
        endpoint.node.identity
    )
    initial = left.artwork(motion, motion.index - 1) if left else {}
    for identity in delegated:
        initial.pop(identity, None)
        final.pop(identity, None)
    owned = initial.keys() | final.keys()
    if owned & claimed:
        raise ValueError(f"{owner}: overlapping animation slots for {name!r}")
    if initial and final and left and right:
        before = _visual_state(left.node, space, motion.index - 1).bounds
        after = _visual_state(right.node, space, motion.index).bounds
        if (before.x, before.y) != (after.x, after.y):
            raise ValueError(
                f"{owner}: build slot {name!r} moves relative to its container during its content animation"
            )
    claimed.update(owned)
    return _SlotPlayback(
        endpoint,
        initial,
        final,
        initial,
        space,
        motion.index if right else motion.index - 1,
        motion,
    )


def _local_effects(
    plans: dict[str, LocalAnimation],
    old_slots: dict[tuple[str, str], _BuildSlotEndpoint],
    new_slots: dict[tuple[str, str], _BuildSlotEndpoint],
    engine: LayoutEngine,
    motion: _MotionBuild,
    resolve: Callable[[ExpandedView], ExpandedView],
) -> tuple[tuple[EffectInstance, ...], frozenset[str]]:
    effects: list[EffectInstance] = []
    claimed: set[str] = set()
    played: set[str] = set()

    def reveal_descendants(
        owner: str,
        name: str,
        slot: _SlotPlayback | None,
        right: _BuildSlotEndpoint | None,
        when: float,
    ) -> tuple[float, set[str]]:
        if right is None:
            raise ValueError(f"{owner}: RevealSlot requires destination slot {name!r}")
        descendants = [
            node.identity
            for node in right.node.walk()
            if node.identity in plans and node.identity not in played
        ]
        # A temporary view may have reserved the destination. Release only
        # the unpainted leaves before descendants acquire their own claims.
        releasable = (
            slot.final.keys() - slot.current.keys() - slot.initial.keys()
            if slot is not None and descendants
            else set()
        )
        claimed.difference_update(releasable)
        delegated: set[str] = set()
        end = when
        for descendant in descendants:
            if descendant not in played:
                child_end, child_slots = play(descendant, when)
                end = max(end, child_end)
                delegated.update(child_slots)
        if slot is not None:
            for identity in delegated:
                slot.final.pop(identity, None)
            claimed.update(releasable - delegated)
        return end, delegated

    def play(owner: str, origin: float) -> tuple[float, set[str]]:
        played.add(owner)
        owned: set[str] = set()
        start = end = origin
        plan = plans[owner]
        slots: dict[str, _SlotPlayback] = {}
        for version, step in enumerate(plan.steps):
            start = (
                end if isinstance(step.trigger, AfterPrevious) else start
            ) + step.trigger.delay
            end = start
            for action in step.updates:
                name = action.slot
                slot = slots.get(name)
                left = old_slots.get((owner, name))
                right = new_slots.get((owner, name))
                final = (
                    slot.final
                    if slot is not None
                    else right.artwork(motion, motion.index)
                    if right is not None
                    else {}
                )
                text = _destination_text(final)
                destination = _SlotDestination(
                    text.metadata.text_source if text is not None else None
                )
                for index, operation in enumerate(action._plan(destination)):
                    when = start + operation.offset
                    if slot is not None and (when <= slot.start or when < slot.end):
                        raise ValueError(
                            f"{owner}: overlapping changes to build slot {name!r}"
                        )

                    delegated: set[str] = set()
                    delegated_end = when
                    content: View | Endpoint | _TextPrefix
                    if isinstance(operation, _RevealAt):
                        delegated_end, delegated = reveal_descendants(
                            owner, name, slot, right, when
                        )
                        content = Endpoint.AFTER
                        animation = Animation.discrete(delay=when)
                    else:
                        content = operation.content
                        animation = replace(operation.animation, delay=when)

                    if slot is None:
                        slot = slots[name] = _begin_slot_playback(
                            owner,
                            name,
                            left,
                            right,
                            claimed,
                            motion,
                            delegated,
                            final,
                        )
                        owned.update(slot.initial)
                        owned.update(slot.final)
                    owned.update(delegated)

                    target = _slot_target(
                        content,
                        slot,
                        engine,
                        resolve,
                        f"{motion.index}:{version}:{index}",
                    )
                    effects.extend(
                        slot.effects(
                            target, animation, reveal=isinstance(operation, _RevealAt)
                        )
                    )
                    slot.end = max(slot.end, delegated_end)
                    end = max(end, slot.end)

        for name, slot in slots.items():
            if slot.current != slot.final:
                raise ValueError(
                    f"{owner}: animation for build slot {name!r} must finish at its authored endpoint"
                )
        # AfterPrevious uses the last step. A parent revealing this entire
        # component must wait for every slot, including longer parallel work.
        return max((slot.end for slot in slots.values()), default=origin), owned

    for owner in plans:
        if owner not in played:
            play(owner, 0.0)
    return tuple(effects), frozenset(claimed)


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
            SlideLocation(slide_number, slide._diagnostic_label()) if slide else None
        )
        with location.context(0) if location else nullcontext():
            evaluation.begin_slide(slide)
            build = evaluation.expand(
                view, Context(state if state is not None else State(), self.environment)
            )
            step = state.get("step", 0) if state is not None else 0
            return self._layout_build(
                evaluation,
                build,
                location or SlideLocation(slide_number),
                step if type(step) is int else 0,
                inspect=inspect,
                trace=trace,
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
        location = SlideLocation(slide_number, slide._diagnostic_label())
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
    ) -> tuple[SlideTimeline, tuple[VariableBuild, ...]]:
        shared = state if state is not None else State()
        with location.context():
            timeline = slide.timeline()
            if not isinstance(timeline, SlideTimeline):
                raise TypeError("Slide.timeline() must return SlideTimeline")
            evaluation.begin_slide(slide)
        builds = []
        names = TypeNames()
        for index, local in enumerate(
            (timeline.initial, *(step.state for step in timeline.subsequent))
        ):
            with location.context(index):
                builds.append(
                    evaluation.expand(
                        slide,
                        Context(shared.merging(local), self.environment),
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
        participants = [_build_participants(state) for state in states]
        local_plans = []
        for index, ((old, _), (new, _)) in enumerate(
            zip(participants, participants[1:]), start=1
        ):
            with location.context(index):
                local_plans.append(_local_plans(old, new))
        with location.context():
            animated_slots = {
                (owner, update.slot)
                for plans in local_plans
                for owner, plan in plans.items()
                for step in plan.steps
                for update in step.updates
            }
            spaces, members = _motion_spaces(
                states,
                {owner for plan in local_plans for owner in plan},
                {
                    slot.node.identity
                    for _, slots in participants
                    for key, slot in slots.items()
                    if key in animated_slots
                },
            )
        programs = []
        for index, (before, after, step) in enumerate(
            zip(states, states[1:], timeline.subsequent), start=1
        ):
            with location.context(index):
                motion = _MotionBuild(index, spaces, members[index - 1], members[index])
                local, claimed = _local_effects(
                    local_plans[index - 1],
                    participants[index - 1][1],
                    participants[index][1],
                    self.layout_engine,
                    motion,
                    partial(evaluation.resolve, builds[index]),
                )
                programs.append(
                    _compile_build(before, after, step, local, claimed, motion)
                )
        with location.context():
            return CompiledSlide(
                states,
                AnimationProgram(tuple(programs), tuple(spaces.values())),
                label=location.label,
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
        for number, slide in enumerate(deck, start=1):
            location = SlideLocation(number, slide._diagnostic_label())
            timeline, builds = self._expand_slide(evaluation, slide, state, location)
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
