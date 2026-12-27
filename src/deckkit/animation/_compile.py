"""Compile visual states and component-local plans into an animation program."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import TYPE_CHECKING

from ..expanded_views import ExpandedComponent, ExpandedView
from ..identity import ViewIdentity
from ..layout import LayoutEngine
from ..structure import SlideLocation
from . import (
    AnimationProgram,
    BuildChange,
    BuildProgram,
    EffectInstance,
    LocalAnimation,
    SlideTimeline,
    TimelineStep,
)
from ._changes import effect_kind
from ._local import local_effects
from ._scene import (
    BuildPair,
    BuildScene,
    BuildSlotEndpoint,
    animation_index,
    motion_spaces,
    visual_state,
)

if TYPE_CHECKING:
    from ..compiler import CompiledView


def _compile_build(
    step: TimelineStep,
    local_effects: tuple[EffectInstance, ...],
    claimed: frozenset[str],
    pair: BuildPair,
) -> BuildProgram:
    groups = pair.spaces.keys()
    old, new = pair.before.items, pair.after.items
    effects = pair.group_effects()
    for identity in sorted((old.keys() | new.keys()) - claimed - groups):
        a, b = old.get(identity), new.get(identity)
        space = pair.space_for(identity)
        left = visual_state(a.drawable, space, pair.before.step) if a else None
        right = visual_state(b.drawable, space, pair.after.step) if b else None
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


def _build_participants(
    view: CompiledView,
) -> tuple[
    dict[ViewIdentity, ExpandedComponent], dict[tuple[str, str], BuildSlotEndpoint]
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
            slots[owner, node.metadata.key] = BuildSlotEndpoint(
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
        # Group owners and slots only when their content animation coincides
        # with movement. A later independent move can animate its leaves.
        animated_slots = []
        for plans, (_, left), (_, right) in zip(
            local_plans, participants, participants[1:]
        ):
            animated_slots.append(
                {
                    right[key].node.identity
                    for owner, plan in plans.items()
                    for step in plan.steps
                    for update in step.updates
                    if (key := (owner, update.slot)) in left
                    and key in right
                    and left[key].node.identity == right[key].node.identity
                }
            )
        spaces, members = motion_spaces(
            tuple(s.drawable for s in states),
            [set(plans) for plans in local_plans],
            animated_slots,
        )
    programs = []
    for index, (before, after, step) in enumerate(
        zip(states, states[1:], timeline.subsequent), start=1
    ):
        with location.context(index):
            groups = frozenset(spaces)
            pair = BuildPair(
                spaces,
                BuildScene(
                    index - 1,
                    animation_index(before.drawable, step.animation, groups),
                    members[index - 1],
                ),
                BuildScene(
                    index,
                    animation_index(after.drawable, step.animation, groups),
                    members[index],
                ),
            )
            local, claimed = local_effects(
                local_plans[index - 1],
                participants[index - 1][1],
                participants[index][1],
                engine,
                pair,
                partial(resolve, index),
            )
            programs.append(_compile_build(step, local, claimed, pair))
    return AnimationProgram(tuple(programs), tuple(spaces.values()))
