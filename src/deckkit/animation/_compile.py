"""Compile visual states and component-local plans into an animation program."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import partial
from typing import TYPE_CHECKING

from .._diagnostics import SlideLocation
from ..drawables import (
    Bounds,
    Drawable,
    DrawableGroup,
    DrawableRichText,
    DrawableText,
)
from ..drawables._text_reveal import TextReveal
from ..expanded_views import ExpandedComponent, ExpandedView
from ..geometry import Point
from ..identity import ViewIdentity
from ..layout import LayoutEngine, ProposedSize
from ..units import pt
from ..view_expansion import expand_view
from ..views import Context, View
from . import (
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
)
from ._changes import effect_kind
from ._timing import resolve_timing
from .slots import _RevealAt, _SlotDestination, _TextPrefix

if TYPE_CHECKING:
    from ..compiler import CompiledView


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


def _visual_state(node: Drawable, space: MotionSpace | None, step: int) -> VisualState:
    return VisualState(
        space.local_bounds(node.bounds, step) if space else node.bounds, node
    )


def _compile_build(
    step: TimelineStep,
    local_effects: tuple[EffectInstance, ...],
    claimed: frozenset[str],
    pair: _BuildPair,
) -> BuildProgram:
    groups = pair.spaces.keys()
    old, new = pair.before.items, pair.after.items
    effects = pair.group_effects()
    for identity in sorted((old.keys() | new.keys()) - claimed - groups):
        a, b = old.get(identity), new.get(identity)
        space = pair.space_for(identity)
        left = _visual_state(a.drawable, space, pair.before.step) if a else None
        right = _visual_state(b.drawable, space, pair.after.step) if b else None
        kind = effect_kind(left, right)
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

    def artwork(self, pair: _BuildPair, scene: _BuildScene) -> dict[str, VisualState]:
        return {
            node.identity: _visual_state(
                node, pair.space_for(node.identity), scene.step
            )
            for node in self.node.walk()
            if node.identity in scene.items and node.identity not in pair.spaces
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
class _BuildScene:
    step: int
    items: dict[str, _AnimatedDrawable]
    parents: dict[str, str | None]


@dataclass(frozen=True)
class _BuildPair:
    spaces: dict[str, MotionSpace]
    before: _BuildScene
    after: _BuildScene

    def space_for(self, identity: str) -> MotionSpace | None:
        previous, current = (
            self.before.parents.get(identity),
            self.after.parents.get(identity),
        )
        if (
            identity in self.before.parents
            and identity in self.after.parents
            and previous != current
        ):
            raise ValueError(
                f"{identity}: cannot move between motion spaces during a build"
            )
        owner = current or previous
        return self.spaces[owner] if owner else None

    def group_effects(self) -> list[EffectInstance]:
        effects = []
        for identity, space in self.spaces.items():
            old, new = self.before.items.get(identity), self.after.items.get(identity)
            if new is None:
                continue
            parent = self.spaces.get(space.parent) if space.parent else None
            left, right = space.origins[self.before.step : self.after.step + 1]
            states = []
            for index, point, item in (
                (self.before.step, left, old or new),
                (self.after.step, right, new),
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
    pair: _BuildPair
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
            kind = effect_kind(before, after)
            if kind is None:
                continue
            animation = timing
            scene = self.pair.before if after is None else self.pair.after
            if reveal and identity in scene.items:
                animation, transition = scene.items[identity].timing(kind, timing.delay)
            elif (before is None or after is None) and not timing.is_discrete:
                transition = Transition(
                    TransitionEffect.FADE, TransitionEffect.FADE, timing
                )
            space = (
                self.pair.space_for(identity)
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
        self.end = timing.delay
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
    pair: _BuildPair,
    delegated: set[str],
    final: dict[str, VisualState],
) -> _SlotPlayback:
    endpoint = right or left
    if endpoint is None:
        raise ValueError(f"{owner}: unknown build slot {name!r}")
    space = pair.spaces.get(endpoint.node.identity) or pair.space_for(
        endpoint.node.identity
    )
    initial = left.artwork(pair, pair.before) if left else {}
    for identity in delegated:
        initial.pop(identity, None)
        final.pop(identity, None)
    owned = initial.keys() | final.keys()
    if owned & claimed:
        raise ValueError(f"{owner}: overlapping animation slots for {name!r}")
    if initial and final and left and right:
        before = _visual_state(left.node, space, pair.before.step).bounds
        after = _visual_state(right.node, space, pair.after.step).bounds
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
        pair.after.step if right else pair.before.step,
        pair,
    )


def _local_effects(
    plans: dict[str, LocalAnimation],
    old_slots: dict[tuple[str, str], _BuildSlotEndpoint],
    new_slots: dict[tuple[str, str], _BuildSlotEndpoint],
    engine: LayoutEngine,
    pair: _BuildPair,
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
                    else right.artwork(pair, pair.after)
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
                            pair,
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
                        f"{pair.after.step}:{version}:{index}",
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


def compile_animation(
    states: tuple[CompiledView, ...],
    timeline: SlideTimeline,
    location: SlideLocation,
    engine: LayoutEngine,
    resolve: Callable[[int, ExpandedView], ExpandedView],
) -> AnimationProgram:
    if not timeline.subsequent:
        return AnimationProgram(())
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
            groups = frozenset(spaces)
            pair = _BuildPair(
                spaces,
                _BuildScene(
                    index - 1,
                    _animation_index(before.drawable, step.animation, groups),
                    members[index - 1],
                ),
                _BuildScene(
                    index,
                    _animation_index(after.drawable, step.animation, groups),
                    members[index],
                ),
            )
            local, claimed = _local_effects(
                local_plans[index - 1],
                participants[index - 1][1],
                participants[index][1],
                engine,
                pair,
                partial(resolve, index),
            )
            programs.append(_compile_build(step, local, claimed, pair))
    return AnimationProgram(tuple(programs), tuple(spaces.values()))
