"""Pair logical code lines independently of presentation and build state."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from difflib import SequenceMatcher

from .._sequence_matching import MatchItem, match_sequence
from .code_document import CodeLine


def match_lines(
    before: tuple[CodeLine, ...],
    after: tuple[CodeLine, ...],
) -> dict[int, int]:
    def item(line: CodeLine) -> MatchItem[str]:
        body = line.body
        return MatchItem(line.key, body, can_anchor=bool(body))

    return match_sequence(
        tuple(map(item, before)), tuple(map(item, after)), match_edits=_match_edits
    )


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
