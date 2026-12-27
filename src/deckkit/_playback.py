"""Sample the compiled animation while preserving the drawable hierarchy."""

from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, replace
from itertools import chain

from .animation import (
    AfterPrevious,
    Easing,
    EffectInstance,
    EffectKind,
    FallbackPolicy,
    OnAdvance,
    TransitionEffect,
    VisualState,
)
from .compiler import CompiledSlide
from .drawables import Drawable, DrawableGroup, DrawableMetadata


@dataclass(frozen=True)
class Placement:
    x: float = 0
    y: float = 0
    opacity: float = 1


_UNCHANGED = Placement()


@dataclass(frozen=True)
class Frame:
    drawable: Drawable
    placements: dict[str, Placement]


@dataclass(frozen=True)
class _Effect:
    source: EffectInstance
    start: int
    duration: int
    easing: Easing
    translate: bool

    @property
    def end(self) -> int:
        return self.start + self.duration

    def progress(self, time: int) -> float:
        if time >= self.end:
            return 1
        fraction = (time - self.start) / self.duration
        if self.easing is Easing.EASE_IN_OUT:
            return fraction * fraction * (3 - 2 * fraction)
        if self.easing is Easing.EASE_IN:
            return fraction * fraction
        if self.easing is Easing.EASE_OUT:
            return 1 - (1 - fraction) ** 2
        return fraction


def _schedule(source: EffectInstance, start: int, group_motion: bool) -> _Effect:
    transition = source.transition
    animation = transition.animation if transition else source.animation
    duration = animation.duration
    before, after = source.before, source.after
    translate = (
        source.kind is EffectKind.MOVE and before is not None and after is not None
    )
    if translate and not group_motion and before is not None and after is not None:
        translate = (
            abs((before.bounds.width - after.bounds.width).points) < 1 / 12_700
            and abs((before.bounds.height - after.bounds.height).points) < 1 / 12_700
        )
    if source.kind in (EffectKind.INSERT, EffectKind.REMOVE):
        fade = (
            transition is not None
            and (transition.insertion if before is None else transition.removal)
            is TransitionEffect.FADE
        )
        if not fade:
            duration = 0
    elif duration and not translate:
        if animation.fallback is FallbackPolicy.ERROR:
            raise ValueError(
                f"{source.identity}: animated artwork changes need a fallback"
            )
        if animation.fallback is FallbackPolicy.DISCRETE:
            duration = 0
    return _Effect(
        source,
        start + round(animation.delay * 1000),
        round(duration * 1000),
        animation.easing,
        translate,
    )


@dataclass(frozen=True)
class _Artwork:
    drawable: Drawable
    space: str | None
    source_origin: tuple[float, float] | None = None
    placement: Placement = _UNCHANGED

    @classmethod
    def from_state(
        cls, state: VisualState, space: str | None, placement: Placement = _UNCHANGED
    ) -> _Artwork:
        return cls(
            state.drawable,
            space,
            (
                (state.drawable.bounds.x - state.bounds.x).points,
                (state.drawable.bounds.y - state.bounds.y).points,
            ),
            placement,
        )


class _Scene:
    def __init__(self, root: Drawable, spaces: set[str]) -> None:
        self.nodes: dict[str, Drawable] = {}
        self.leaves: dict[str, _Artwork] = {}
        self.parents: dict[str, str | None] = {}
        self.spaces: dict[str, str | None] = {}

        def visit(node: Drawable, parent: str | None, space: str | None) -> None:
            if node.identity in spaces:
                space = node.identity
            self.nodes[node.identity] = node
            self.parents[node.identity] = parent
            self.spaces[node.identity] = space
            if isinstance(node, DrawableGroup):
                for child in node.children:
                    visit(child, node.identity, space)
            else:
                self.leaves[node.identity] = _Artwork(node, space)

        visit(root, None, None)


def _merge_children(current: dict[str, None], earlier: list[str]) -> dict[str, None]:
    """Retain exiting siblings immediately below their next surviving neighbor."""
    if not current:
        return dict.fromkeys(earlier)
    pending: list[str] = []
    below: dict[str, list[str]] = {}
    for key in earlier:
        if key in current:
            if pending:
                below[key] = pending
                pending = []
        else:
            pending.append(key)
    if not below:
        current.update(dict.fromkeys(pending))
        return current
    result: dict[str, None] = {}
    for key in current:
        result.update(dict.fromkeys(below.get(key, ())))
        result[key] = None
    result.update(dict.fromkeys(pending))
    return result


class Playback:
    """Lay out a slide's builds on a clock and sample its scene at a time."""

    def __init__(self, slide: CompiledSlide, click_hold_ms: int) -> None:
        self.spaces = {space.identity: space for space in slide.animation.motion_spaces}
        self.scenes = tuple(
            _Scene(
                DrawableGroup(
                    "preview",
                    state.drawable.bounds,
                    DrawableMetadata(),
                    (state.drawable,),
                ),
                set(self.spaces),
            )
            for state in slide.states
        )
        self.starts = [0]
        self.ends = [0]
        self.end = previous_start = previous_end = 0
        scheduled = []
        for build in slide.animation.builds:
            if isinstance(build.trigger, OnAdvance):
                start = self.end + click_hold_ms
            else:
                anchor = (
                    previous_end
                    if isinstance(build.trigger, AfterPrevious)
                    else previous_start
                )
                start = anchor + round(build.trigger.delay * 1000)
            effects = [
                _schedule(effect, start, effect.identity in self.spaces)
                for effect in build.effects
            ]
            previous_start = start
            previous_end = max((effect.end for effect in effects), default=start)
            self.end = max(self.end, previous_end)
            self.starts.append(start)
            self.ends.append(self.end)
            scheduled.append(tuple(sorted(effects, key=lambda effect: effect.start)))
        self._builds = tuple(scheduled)

    def sample_times(self, interval_ms: int, quantum_ms: int) -> list[int]:
        # Keep gaps as frame holds and keep discrete effects even when they
        # occur between the regular interpolation samples.
        times = {0, self.end, *self.starts}
        for effect in chain.from_iterable(self._builds):
            times.update(range(effect.start, effect.end, interval_ms))
            times.update((effect.start, effect.end))
        return sorted(
            {((time + quantum_ms - 1) // quantum_ms) * quantum_ms for time in times}
        )

    def settled_steps(self) -> Iterator[tuple[int, int]]:
        """Yield endpoints that are reached before the next build starts."""
        for step, time in enumerate(self.ends):
            if step == len(self.ends) - 1 or time < self.starts[step + 1]:
                yield step, time

    def frame(self, time: int) -> Frame:
        if time < 0:
            raise ValueError("Playback time must be nonnegative")
        step = bisect_right(self.starts, time) - 1
        # A compiled endpoint is a complete checkpoint. Replay the current
        # build and any overlapping predecessors, even on a backward seek.
        baseline = max(0, bisect_right(self.ends, time, hi=step) - 1)
        scene_order = range(step, baseline - 1, -1)
        visible: dict[str, tuple[_Artwork, ...]] = {
            key: (art,) for key, art in self.scenes[baseline].leaves.items()
        }
        locations: dict[str, tuple[float, float]] = {}
        for key, space in self.spaces.items():
            initial = space.origins[baseline]
            parent_origin = (
                self.spaces[space.parent].origins[baseline] if space.parent else None
            )
            locations[key] = (
                initial.x.points - (parent_origin.x.points if parent_origin else 0),
                initial.y.points - (parent_origin.y.points if parent_origin else 0),
            )
        slots = {}
        for effect in chain.from_iterable(self._builds[baseline:step]):
            source = effect.source
            if source.local_slot is not None:
                slots[source.identity] = source.local_slot
            if effect.start > time:
                continue
            before, after = source.before, source.after
            progress = effect.progress(time)
            if source.identity in self.spaces:
                assert before is not None and after is not None
                locations[source.identity] = (
                    before.bounds.x.points
                    + (after.bounds.x - before.bounds.x).points * progress,
                    before.bounds.y.points
                    + (after.bounds.y - before.bounds.y).points * progress,
                )
            elif progress == 1:
                visible[source.identity] = (
                    (_Artwork.from_state(after, source.space),) if after else ()
                )
            elif effect.translate:
                assert before is not None and after is not None
                visible[source.identity] = (
                    _Artwork.from_state(
                        before,
                        source.space,
                        Placement(
                            (after.bounds.x - before.bounds.x).points * progress,
                            (after.bounds.y - before.bounds.y).points * progress,
                        ),
                    ),
                )
            else:
                visible[source.identity] = tuple(
                    _Artwork.from_state(state, source.space, Placement(opacity=opacity))
                    for state, opacity in ((before, 1 - progress), (after, progress))
                    if state is not None and opacity
                )

        origins: dict[str, tuple[float, float]] = {}

        def origin(key: str) -> tuple[float, float]:
            if key not in origins:
                x, y = locations[key]
                parent = self.spaces[key].parent
                px, py = origin(parent) if parent else (0.0, 0.0)
                origins[key] = (x + px, y + py)
            return origins[key]

        def position(space: str | None, source_step: int) -> tuple[float, float]:
            if space is None:
                return 0, 0
            original = self.spaces[space].origins[source_step]
            x, y = origin(space)
            return x - original.x.points, y - original.y.points

        # Use the newest active state's paint order, retaining old branches
        # for exits. Slot intermediates live under their authored slot.
        nodes: dict[str, tuple[Drawable, int]] = {}
        children: dict[str, dict[str, None]] = defaultdict(dict)
        for index in scene_order:
            scene = self.scenes[index]
            for key, node in scene.nodes.items():
                nodes.setdefault(key, (node, index))
                if isinstance(node, DrawableGroup):
                    # Preorder visits a group before its own descendants.
                    # A previously seen child outside the group was reparented.
                    order = children[key]
                    siblings = [
                        child.identity
                        for child in node.children
                        if child.identity not in nodes or child.identity in order
                    ]
                    children[key] = _merge_children(order, siblings)
        for key, art in visible.items():
            if art and key not in nodes:
                slot = slots[key]
                node, index = nodes[slot]
                parent = (
                    slot
                    if isinstance(node, DrawableGroup)
                    else self.scenes[index].parents[slot]
                )
                assert parent is not None
                children[parent][key] = None

        placements: dict[str, Placement] = {}

        def render(key: str, px: float, py: float) -> tuple[Drawable, ...]:
            entry = nodes.get(key)
            # A hidden leaf leaves an empty layout group under the same key.
            # Its outgoing artwork remains authoritative until the exit ends.
            if (
                entry is not None
                and isinstance(entry[0], DrawableGroup)
                and not visible.get(key)
            ):
                node, index = entry
                assert isinstance(node, DrawableGroup)
                x, y = position(self.scenes[index].spaces[key], index)
                if (x, y) != (px, py):
                    placements[key] = Placement(x - px, y - py)
                return (
                    replace(
                        node,
                        children=tuple(
                            child
                            for name in children[key]
                            for child in render(name, x, y)
                        ),
                    ),
                )
            variants: list[Drawable] = []
            for art in visible.get(key, ()):
                node = art.drawable
                if not node.metadata.opacity:
                    continue
                # Crossfading variants must have distinct render identities.
                identity = f"{key}/preview:{len(variants)}"
                if art.space is not None and art.source_origin is not None:
                    current_x, current_y = origin(art.space)
                    x, y = (
                        current_x - art.source_origin[0],
                        current_y - art.source_origin[1],
                    )
                else:
                    x, y = position(art.space, baseline)
                placement = Placement(
                    x + art.placement.x - px,
                    y + art.placement.y - py,
                    art.placement.opacity,
                )
                if placement != _UNCHANGED:
                    placements[identity] = placement
                variants.append(replace(node, identity=identity))
            return tuple(variants)

        (drawable,) = render("preview", 0, 0)
        return Frame(drawable, placements)
