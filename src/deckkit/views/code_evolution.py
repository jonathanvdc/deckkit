"""Prepare editable code snapshots for a presentation build."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher
from types import MappingProxyType
from typing import Literal

from ..animation import Animation, FallbackPolicy, Transition
from ._code_source import _code_text, _highlight_lines, _source_lines
from .code import Code
from .code_document import CodeHighlighter, CodeLine, CodeMark, _scope

_Change = Literal["added", "edited"]


@dataclass(frozen=True)
class _Line:
    source: CodeLine
    key: str
    change: _Change | None


@dataclass(frozen=True)
class _Version:
    index: int
    lines: tuple[_Line, ...]


@dataclass(frozen=True, init=False)
class CodeEvolution:
    """Prepare named code versions once, then select them from slide state.

    Pass structured versions as pairs of a name and a sequence of CodeLine
    values. A repeated explicit line key identifies the same line across builds.
    """

    language: str | None
    _versions: Mapping[str, _Version]

    def __init__(
        self,
        *versions: tuple[str, Sequence[CodeLine]],
        language: str | None = None,
    ) -> None:
        _scope(language, "CodeEvolution.language")
        if not versions:
            raise ValueError("CodeEvolution requires at least one version")

        prepared: dict[str, _Version] = {}
        previous: tuple[_Line, ...] = ()
        for index, (name, source) in enumerate(versions):
            if not isinstance(name, str) or not name.strip() or name in prepared:
                raise ValueError(
                    "CodeEvolution version names must be nonempty and unique"
                )
            lines = tuple(source)
            if not all(isinstance(line, CodeLine) for line in lines):
                raise TypeError("CodeEvolution versions must contain CodeLine values")
            keys = _explicit_keys(lines)
            matches = _match_lines(tuple(line.source for line in previous), lines, keys)
            current = []
            for position, line in enumerate(lines):
                prior = previous[matches[position]] if position in matches else None
                change: _Change | None = None
                if prior is None:
                    key = (
                        f"explicit:{line.key}"
                        if line.key is not None
                        else f"auto:{index}:{position}"
                    )
                    if index:
                        change = "added"
                else:
                    key = prior.key
                    if _body(prior.source) != _body(line):
                        change = "edited"
                current.append(_Line(line, key, change))
            previous = tuple(current)
            prepared[name] = _Version(index, previous)
        object.__setattr__(self, "language", language)
        object.__setattr__(self, "_versions", MappingProxyType(prepared))

    @classmethod
    def from_text(
        cls,
        *versions: tuple[str, str],
        language: str | None = None,
        highlighter: CodeHighlighter | None = None,
    ) -> CodeEvolution:
        """Prepare source versions, optionally highlighting each complete snippet."""
        if highlighter is not None and language is None:
            raise ValueError("A highlighter requires a language")
        _scope(language, "CodeEvolution.language")
        structured = []
        for name, source in versions:
            normalized, text = _source_lines(source)
            lines = _highlight_lines(normalized, text, language, highlighter)
            structured.append(
                (
                    name,
                    tuple(
                        CodeLine(line) if isinstance(line, str) else line
                        for line in lines
                    ),
                )
            )
        return cls(*structured, language=language)

    def at(
        self,
        version: str,
        *,
        focus_line: int | None = None,
        show_changes: bool = True,
    ) -> Code:
        """Select a version and optionally emphasize a one-based source line.

        Changes are relative to the preceding declared version. The focus band
        follows its own identity across builds and can overlap an edit band.
        """
        selected = self._versions[version]
        if focus_line is not None and (
            type(focus_line) is not int or not 1 <= focus_line <= len(selected.lines)
        ):
            raise ValueError(
                "focus_line must be a one-based line number in the selected version"
            )

        lines = []
        for number, line in enumerate(selected.lines, start=1):
            source = line.source
            marks = list(source.marks)
            if show_changes and line.change is not None:
                marks.append(
                    CodeMark(line.change, f"evolution:{selected.index}:{line.key}")
                )
            if number == focus_line:
                marks.append(CodeMark("focus", "evolution:focus"))
            lines.append(
                CodeLine(
                    *source.spans,
                    background_style=source.background_style,
                    mark=source.mark,
                    mark_key=source.mark_key,
                    marks=marks,
                    key=line.key,
                )
            )
        return (
            Code(
                lines[0] if lines else CodeLine(),
                *lines[1:],
                language=self.language,
                animate_lines=True,
            )
            .animation(Animation.smooth(fallback=FallbackPolicy.CROSSFADE))
            .transition(Transition.fade())
        )


def _body(line: CodeLine) -> str:
    return _code_text(line).lstrip(" \t")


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
            by_text[_body(lines[index])].append(index)
    return by_text


def _match_lines(
    before: tuple[CodeLine, ...],
    after: tuple[CodeLine, ...],
    new_keys: dict[str, int],
) -> dict[int, int]:
    # Exact unique lines keep their identity even across a reorder.
    old_keys = _explicit_keys(before)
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
        return ("key", line.key) if line.key is not None else ("text", _body(line))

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
