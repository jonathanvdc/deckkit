"""Prepare editable code snapshots for a presentation build."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from copy import copy
from dataclasses import dataclass, replace
from types import MappingProxyType

from ..animation import Animation, FallbackPolicy, Transition
from ..geometry import RelativePoint
from ..layout import Axes
from ..selection import Selection, TextSelection
from .code import Code
from .code_comparison import CodeComparison
from .code_document import CodeDocument, CodeHighlighter, CodeLine, CodeMark, _scope
from .code_format import CodeFormat
from .decorations import Outline
from .modifier_views import SizeReservationSpec


@dataclass(frozen=True)
class _Version:
    index: int
    comparison: CodeComparison
    keys: tuple[str, ...]
    formatting: CodeFormat

    @property
    def document(self) -> CodeDocument:
        return self.comparison.after


def _line_keys(
    comparison: CodeComparison,
    previous: tuple[str, ...],
    version: int,
    reserved: set[str],
) -> tuple[str, ...]:
    keys = []
    for row in comparison.alignment:
        if row.after is None:
            continue
        if row.before is not None:
            keys.append(previous[row.before.number - 1])
        elif row.after.line.key is not None:
            keys.append(row.after.line.key)
        else:
            key = f"auto:{version}:{row.after.number - 1}"
            while key in reserved:
                key = "_" + key
            keys.append(key)
    return tuple(keys)


@dataclass(frozen=True, init=False)
class CodeEvolution:
    """Prepare named code versions once, then select them from slide state.

    Pass structured versions as pairs of a name and a sequence of CodeLine
    values. A repeated explicit line key identifies the same line across builds.
    """

    language: str | None
    _versions: Mapping[str, _Version]
    _mark_prefix: str

    def __init__(
        self,
        *versions: tuple[str, CodeDocument | Sequence[CodeLine]],
        language: str | None = None,
    ) -> None:
        _scope(language, "CodeEvolution.language")
        if not versions:
            raise ValueError("CodeEvolution requires at least one version")

        documents: dict[str, CodeDocument] = {}
        for name, source in versions:
            if not isinstance(name, str) or not name.strip() or name in documents:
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
            documents[name] = document

        # Keep generated animation identities out of the authored namespace,
        # including keys that first appear in a later version.
        reserved = {
            line.key
            for doc in documents.values()
            for line in doc.lines
            if line.key is not None
        }
        # Reserve one stable namespace for every generated focus and edit band.
        prefixes = {
            mark.key.partition(":")[0]
            for doc in documents.values()
            for line in doc.lines
            for mark in line.marks
        }
        prefix = "evolution"
        while prefix in prefixes:
            prefix = "_" + prefix
        object.__setattr__(self, "_mark_prefix", prefix)
        prepared: dict[str, _Version] = {}
        previous = CodeDocument((CodeLine(),), language)
        keys: tuple[str, ...] = ()
        for index, (name, document) in enumerate(documents.items()):
            if document.language is None and language is not None:
                document = replace(document, language=language)
            comparison = CodeComparison(previous, document)
            keys = _line_keys(comparison, keys, index, reserved)
            prepared[name] = _Version(index, comparison, keys, CodeFormat(document))
            previous = document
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

    def formatted(
        self, format_listing: Callable[[str, CodeFormat], CodeFormat]
    ) -> CodeEvolution:
        """Apply source-preserving formatting once to every named version.

        Use soft_breaks and range styles here so size reservations measure
        the formatted peers too. Return a format for the supplied document,
        which already has its language resolved. Apply view modifiers to at().
        """
        versions = {}
        for name, version in self._versions.items():
            try:
                formatting = format_listing(name, version.formatting)
            except TypeError as error:
                raise TypeError(f"Formatting version {name!r}: {error}") from error
            except ValueError as error:
                raise ValueError(f"Formatting version {name!r}: {error}") from error
            if not isinstance(formatting, CodeFormat):
                raise TypeError(f"Format for {name!r} must return CodeFormat")
            if formatting.document is not version.document:
                raise ValueError(
                    f"Format for {name!r} must preserve the source document"
                )
            versions[name] = replace(version, formatting=formatting)
        result = copy(self)
        object.__setattr__(result, "_versions", MappingProxyType(versions))
        return result

    def changes(self, version: str, *, since: str | None = None) -> CodeComparison:
        """Compare a version to its predecessor, or to a named baseline.

        The first version follows an empty document. A named baseline
        compares the endpoints directly, independent of intervening edits.
        """
        target = self._versions[version]
        if since is None:
            return target.comparison
        return CodeComparison(self._versions[since].document, target.document)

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
            if not selected.keys:
                raise ValueError(
                    "Expected a selection or one-based line in a nonempty version"
                )
            focus_rows = selected.document.source.resolve(selection).lines
        lines = []
        for pair in selected.comparison.alignment:
            if pair.after is None:
                continue
            number = pair.after.number
            source = pair.after.line
            key = selected.keys[number - 1]
            marks = list(source.marks)
            if show_changes and selected.index:
                for role in ("added", "edited"):
                    if role in pair.kinds:
                        marks.append(
                            CodeMark(
                                role, f"{self._mark_prefix}:{selected.index}:{key}"
                            )
                        )
            if focus_rows and focus_rows[0] <= number <= focus_rows[1]:
                marks.append(CodeMark("focus", f"{self._mark_prefix}:focus"))
            lines.append(
                CodeLine(
                    *source.spans,
                    background_style=source.background_style,
                    marks=marks,
                    key=key,
                )
            )
        listing = (
            Code(selected.formatting._keyed(tuple(lines)), animate_lines=True)
            .animation(Animation.smooth(fallback=FallbackPolicy.CROSSFADE))
            .transition(Transition.fade())
        )
        if axes is not None:
            references = tuple(
                Code(other.formatting, animate_lines=True)
                for other in self._versions.values()
                if other is not selected
            )
            listing = listing._reserving(
                SizeReservationSpec(references, axes, alignment)
            )
        if selection is not None and focus_rows is None:
            return listing.decorate(
                selection, Outline(), key=f"{self._mark_prefix}:focus"
            )
        return listing
