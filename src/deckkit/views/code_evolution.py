"""Prepare editable code snapshots for a presentation build."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Literal

from ..animation import Animation, FallbackPolicy, Transition
from ..geometry import RelativePoint
from ..layout import Axes
from ..selection import Selection, TextSelection
from ._line_matching import line_body, match_lines
from .code import Code
from .code_document import CodeDocument, CodeHighlighter, CodeLine, CodeMark, _scope
from .decorations import Outline
from .modifier_views import SizeReservationSpec

_Change = Literal["added", "edited"]


@dataclass(frozen=True)
class _Line:
    source: CodeLine
    key: str
    change: _Change | None


@dataclass(frozen=True)
class _Version:
    index: int
    document: CodeDocument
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
        *versions: tuple[str, CodeDocument | Sequence[CodeLine]],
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
            document = (
                source
                if isinstance(source, CodeDocument)
                else CodeDocument(tuple(source) or (CodeLine(),), language)
            )
            if document.language is not None:
                if language is not None and language != document.language:
                    raise ValueError("All versions must use the same language")
                language = document.language
            lines = document.lines if document.text else ()
            matches = match_lines(tuple(line.source for line in previous), lines)
            current = []
            for position, line in enumerate(lines):
                prior = previous[matches[position]] if position in matches else None
                change: _Change | None = None
                if prior is None:
                    key = (
                        line.key if line.key is not None else f"auto:{index}:{position}"
                    )
                    if index:
                        change = "added"
                else:
                    key = prior.key
                    if line_body(prior.source) != line_body(line):
                        change = "edited"
                current.append(_Line(line, key, change))
            previous = tuple(current)
            prepared[name] = _Version(index, document, previous)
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
        return cls(
            *(
                (
                    name,
                    CodeDocument.from_text(
                        source, language=language, highlighter=highlighter
                    ),
                )
                for name, source in versions
            )
        )

    def at(
        self,
        version: str,
        *,
        focus: Selection | int | None = None,
        show_changes: bool = True,
        axes: Axes | None = None,
        alignment: RelativePoint = RelativePoint.top_left,
    ) -> Code:
        """Select a version and optionally emphasize a selection or one-based line.

        Changes are relative to the preceding declared version. The focus band
        follows its own identity across builds and can overlap an edit band.
        Set axes to "both", "width" or "height" to reserve space for
        all versions while keeping the listing aligned to the top left.
        """
        if not isinstance(alignment, RelativePoint):
            raise TypeError("CodeEvolution alignment must be a RelativePoint")
        selected = self._versions[version]
        selection = TextSelection.lines(focus) if isinstance(focus, int) else focus
        focus_rows: tuple[int, int] | None = None
        if selection is not None:
            if not selected.lines:
                raise ValueError(
                    "Expected a selection or one-based line in a nonempty version"
                )
            focus_rows = selected.document.source.resolve(selection).lines
        lines = []
        for number, line in enumerate(selected.lines, start=1):
            source = line.source
            marks = list(source.marks)
            if show_changes and line.change is not None:
                marks.append(
                    CodeMark(line.change, f"evolution:{selected.index}:{line.key}")
                )
            if focus_rows and focus_rows[0] <= number <= focus_rows[1]:
                marks.append(CodeMark("focus", "evolution:focus"))
            lines.append(
                CodeLine(
                    *source.spans,
                    background_style=source.background_style,
                    marks=marks,
                    key=line.key,
                )
            )
        listing = (
            Code(
                lines[0] if lines else CodeLine(),
                *lines[1:],
                language=self.language,
                animate_lines=True,
            )
            .animation(Animation.smooth(fallback=FallbackPolicy.CROSSFADE))
            .transition(Transition.fade())
        )
        if axes is not None:
            references = tuple(
                Code(
                    other.document
                    if other.document.language == self.language
                    else replace(other.document, language=self.language),
                    animate_lines=True,
                )
                for other in self._versions.values()
                if other is not selected
            )
            listing = listing._reserving(
                SizeReservationSpec(references, axes, alignment)
            )
        if selection is not None and focus_rows is None:
            return listing.decorate(selection, Outline(), key="evolution:focus")
        return listing
