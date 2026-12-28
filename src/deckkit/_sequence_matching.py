"""Match explicitly keyed and repeated elements across ordered snapshots."""

from __future__ import annotations

from bisect import bisect_left
from collections import defaultdict
from collections.abc import Callable, Hashable, Iterator, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Generic, TypeVar

_T = TypeVar("_T", bound=Hashable)


@dataclass(frozen=True)
class MatchItem(Generic[_T]):
    key: str | None
    body: _T
    can_anchor: bool = True


def _explicit_keys(items: Sequence[MatchItem[_T]]) -> dict[str, int]:
    return {item.key: i for i, item in enumerate(items) if item.key is not None}


def _unkeyed_bodies(
    items: Sequence[MatchItem[_T]], indices: Iterator[int]
) -> dict[_T, list[int]]:
    by_body: dict[_T, list[int]] = defaultdict(list)
    for index in indices:
        if items[index].key is None:
            by_body[items[index].body].append(index)
    return by_body


def match_sequence(
    before: Sequence[MatchItem[_T]],
    after: Sequence[MatchItem[_T]],
    *,
    match_edits: Callable[
        [Sequence[tuple[int, _T]], Sequence[tuple[int, _T]]], dict[int, int]
    ]
    | None = None,
) -> dict[int, int]:
    """Map new indices to previous indices. Keys must be unique on each side."""
    # Exact unique items keep their identity even across a reorder.
    old_keys = _explicit_keys(before)
    new_keys = _explicit_keys(after)
    matched = {
        index: old_keys[key] for key, index in new_keys.items() if key in old_keys
    }
    old_bodies = _unkeyed_bodies(before, iter(range(len(before))))
    new_bodies = _unkeyed_bodies(after, iter(range(len(after))))
    for body, new_indices in new_bodies.items():
        old_indices = old_bodies.get(body, [])
        if (
            after[new_indices[0]].can_anchor
            and len(old_indices) == len(new_indices) == 1
        ):
            matched[new_indices[0]] = old_indices[0]

    # Use the anchors that kept their relative order to bound local matching.
    # Reordered items already have identities, and are excluded from these gaps.
    def token(item: MatchItem[_T]) -> tuple[str, Hashable]:
        return ("key", item.key) if item.key is not None else ("body", item.body)

    alignment = SequenceMatcher(
        None, tuple(map(token, before)), tuple(map(token, after)), autojunk=False
    )
    anchors = [
        (old + offset, new + offset)
        for old, new, count in alignment.get_matching_blocks()
        for offset in range(count)
        if matched.get(new + offset) == old + offset
    ]
    used = set(matched.values())
    old_start = new_start = 0
    for old_stop, new_stop in (*anchors, (len(before), len(after))):
        old_gap = _unkeyed_bodies(
            before, (index for index in range(old_start, old_stop) if index not in used)
        )
        new_gap = _unkeyed_bodies(
            after,
            (index for index in range(new_start, new_stop) if index not in matched),
        )
        # Equal occurrence counts within a gap give repeated items a local order.
        # When counts differ, leave the repeated items unresolved.
        for body in old_gap.keys() & new_gap.keys():
            old_indices, new_indices = old_gap[body], new_gap[body]
            if len(old_indices) == len(new_indices):
                matched.update(zip(new_indices, old_indices))
                used.update(old_indices)
        if match_edits is not None:
            edits = match_edits(
                [
                    (i, body)
                    for body in old_gap.keys() - new_gap.keys()
                    for i in old_gap[body]
                ],
                [
                    (j, body)
                    for body in new_gap.keys() - old_gap.keys()
                    for j in new_gap[body]
                ],
            )
            matched.update(edits)
            used.update(edits.values())
        old_start, new_start = old_stop + 1, new_stop + 1
    return matched


def moved_indices(matches: dict[int, int]) -> set[int]:
    """Keep a longest order-preserving subsequence stationary."""
    tails: list[int] = []
    ends: list[int] = []
    previous: dict[int, int] = {}
    for new, old in sorted(matches.items()):
        i = bisect_left(tails, old)
        if i:
            previous[new] = ends[i - 1]
        if i == len(tails):
            tails.append(old)
            ends.append(new)
        else:
            tails[i] = old
            ends[i] = new
    moved = set(matches)
    if ends:
        current = ends[-1]
        while True:
            moved.remove(current)
            if current not in previous:
                break
            current = previous[current]
    return moved
