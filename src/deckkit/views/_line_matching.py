"""Pair logical code lines independently of presentation and build state."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator, Sequence
from difflib import SequenceMatcher

from .code_document import CodeLine


def line_body(line: CodeLine) -> str:
    return line.text.lstrip(" \t")


def _explicit_keys(lines: Sequence[CodeLine]) -> dict[str, int]:
    keys = {}
    for index, line in enumerate(lines):
        if line.key is not None:
            if line.key in keys:
                raise ValueError(
                    "CodeEvolution line keys must be unique within each version"
                )
            keys[line.key] = index
    return keys


def _unkeyed_bodies(
    lines: Sequence[CodeLine], indices: Iterator[int]
) -> dict[str, list[int]]:
    by_text: dict[str, list[int]] = defaultdict(list)
    for index in indices:
        if lines[index].key is None:
            by_text[line_body(lines[index])].append(index)
    return by_text


def match_lines(
    before: tuple[CodeLine, ...],
    after: tuple[CodeLine, ...],
) -> dict[int, int]:
    # Exact unique lines keep their identity even across a reorder.
    old_keys = _explicit_keys(before)
    new_keys = _explicit_keys(after)
    matched = {
        index: old_keys[key] for key, index in new_keys.items() if key in old_keys
    }
    old_bodies = _unkeyed_bodies(before, iter(range(len(before))))
    new_bodies = _unkeyed_bodies(after, iter(range(len(after))))
    for body, new_indices in new_bodies.items():
        old_indices = old_bodies.get(body, [])
        if body and len(old_indices) == len(new_indices) == 1:
            matched[new_indices[0]] = old_indices[0]

    # Use the anchors that kept their relative order to bound local matching.
    # Reordered lines already have identities, and are excluded from these gaps.
    def token(line: CodeLine) -> tuple[str, str]:
        return ("key", line.key) if line.key is not None else ("text", line_body(line))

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
        # Equal occurrence counts within a gap give repeated lines a local order.
        # When counts differ, leave the repeated lines unresolved.
        for body in old_gap.keys() & new_gap.keys():
            old_indices, new_indices = old_gap[body], new_gap[body]
            if len(old_indices) == len(new_indices):
                matched.update(zip(new_indices, old_indices))
                used.update(old_indices)
        edits = _match_edits(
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


def _match_edits(
    before: Sequence[tuple[int, str]], after: Sequence[tuple[int, str]]
) -> dict[int, int]:
    scores = {
        (old_index, new_index): score
        for old_index, old in before
        if old
        for new_index, new in after
        if new
        if (score := SequenceMatcher(None, old, new, autojunk=False).ratio()) >= 0.65
    }
    old_best: dict[int, float] = defaultdict(float)
    new_best: dict[int, float] = defaultdict(float)
    for (old, new), score in scores.items():
        old_best[old] = max(old_best[old], score)
        new_best[new] = max(new_best[new], score)

    # Pair only mutual best matches, and decline ties on either side.
    old_ties: dict[int, int] = defaultdict(int)
    new_ties: dict[int, int] = defaultdict(int)
    for (old, new), score in scores.items():
        old_ties[old] += score == old_best[old]
        new_ties[new] += score == new_best[new]
    return {
        new: old
        for (old, new), score in scores.items()
        if score == old_best[old] == new_best[new]
        and old_ties[old] == new_ties[new] == 1
    }
