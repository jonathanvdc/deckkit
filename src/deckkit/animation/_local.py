"""Plan intermediate artwork, ownership and timing for component slots."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace

from ..drawables import (
    DrawableGroup,
    DrawableRichText,
    DrawableText,
)
from ..drawables._text_reveal import TextReveal
from ..expanded_views import ExpandedView
from ..identity import ViewIdentity
from ..layout import LayoutEngine, ProposedSize
from ..view_expansion import expand_view
from ..views import View
from . import (
    AfterPrevious,
    Animation,
    EffectInstance,
    Endpoint,
    LocalAnimation,
    MotionSpace,
    Transition,
    TransitionEffect,
    VisualState,
)
from ._changes import effect_kind, same_position
from ._scene import (
    BuildPair,
    BuildSlotEndpoint,
    visual_state,
)
from ._timing import resolve_timing
from .slots import _RevealAt, _SlotDestination, _TextPrefix


@dataclass
class _SlotPlayback:
    endpoint: BuildSlotEndpoint
    initial: dict[str, VisualState]
    final: dict[str, VisualState]
    current: dict[str, VisualState]
    space: MotionSpace | None
    step: int
    pair: BuildPair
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
            {prefix.identity: visual_state(prefix, slot.space, slot.step)}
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
    # A temporary view enters and leaves as one unit. Retain its hierarchy
    # for group effects, editing and previews, even in a moving slot.
    if all(isinstance(node, DrawableGroup) for node in artwork.walk()):
        return {}
    return {artwork.identity: visual_state(artwork, slot.space, slot.step)}


def _begin_slot_playback(
    owner: str,
    name: str,
    left: BuildSlotEndpoint | None,
    right: BuildSlotEndpoint | None,
    claimed: set[str],
    pair: BuildPair,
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
        before = visual_state(left.node, space, pair.before.step).bounds
        after = visual_state(right.node, space, pair.after.step).bounds
        if not same_position(before, after):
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


@dataclass(frozen=True)
class LocalPlayback:
    effects: tuple[EffectInstance, ...]
    claimed: frozenset[str]
    completion_ms: int


def local_effects(
    plans: dict[str, LocalAnimation],
    old_slots: dict[tuple[str, str], BuildSlotEndpoint],
    new_slots: dict[tuple[str, str], BuildSlotEndpoint],
    engine: LayoutEngine,
    pair: BuildPair,
    resolve: Callable[[ExpandedView], ExpandedView],
) -> LocalPlayback:
    effects: list[EffectInstance] = []
    claimed: set[str] = set()
    played: set[str] = set()

    def reveal_descendants(
        owner: str,
        name: str,
        slot: _SlotPlayback | None,
        right: BuildSlotEndpoint | None,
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

    completion = 0.0
    for owner in plans:
        if owner not in played:
            end, _ = play(owner, 0.0)
            completion = max(completion, end)
    return LocalPlayback(tuple(effects), frozenset(claimed), round(completion * 1000))
