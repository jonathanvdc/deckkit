"""Bibliographic source data and theme-overridable citation views."""

from __future__ import annotations

from builtins import format as format_value
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from types import MappingProxyType

from .context import Context
from .expanded_views import ExpandedContainer, ExpandedDeferred, ExpandedMetadata
from .layout.policies import PassthroughLayout
from .theme import SpacingUnit, SpanStyle
from .variables import _VARIABLE_VALUES, Occurrence, Variable
from .view_expansion import expand_view
from .views.primitive_view import PrimitiveView
from .views.semantic.semantic_view import SemanticView
from .views.text import InlineField, Text
from .views.view import View
from .views.vstack import VStack


@dataclass(frozen=True)
class Author:
    """A personal name whose parts can be rendered in different orders."""

    family: str
    given: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.family, str) or not self.family.strip():
            raise ValueError("Author.family must be a nonempty string")
        if not isinstance(self.given, str):
            raise TypeError("Author.given must be a string")

    @property
    def name(self) -> str:
        return f"{self.given} {self.family}" if self.given else self.family


@dataclass(frozen=True)
class Reference:
    """Metadata for a work cited in a deck."""

    title: str
    authors: tuple[Author | str, ...] = ()
    year: int | str | None = None
    container: str | None = None
    publisher: str | None = None
    url: str | None = None
    doi: str | None = None
    kind: str | None = None
    volume: str | None = None
    issue: str | None = None
    pages: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.title, str) or not self.title.strip():
            raise ValueError("Reference.title must be a nonempty string")
        if isinstance(self.authors, str):
            raise TypeError("Reference.authors must be a sequence of authors")
        authors = tuple(self.authors)
        if any(
            not isinstance(author, Author)
            and (not isinstance(author, str) or not author.strip())
            for author in authors
        ):
            raise ValueError("Reference.authors must contain authors or nonempty names")
        object.__setattr__(self, "authors", authors)


def _label(key: str, locator: str | None) -> Callable[[Mapping[str, int]], str]:
    suffix = f", {locator}" if locator else ""
    return lambda numbers: f"[{numbers[key]}{suffix}]"


@dataclass(frozen=True)
class Citation(SemanticView):
    """An in-slide citation of one work, optionally at a location within it."""

    source_key: str
    reference: Reference
    occurrence: Occurrence[Mapping[str, int]]
    locator: str | None = None

    def number(self, *, format: str = "d") -> View:
        """Display the work's assigned number with a Python format specifier."""
        return self.occurrence.view(
            format=lambda numbers: format_value(numbers[self.source_key], format)
        )

    def inline_reference(self, *, style: SpanStyle | None = None) -> InlineField:
        """Read this citation's label without registering a new occurrence."""
        return self.occurrence.inline(
            format=_label(self.source_key, self.locator), style=style
        )

    def body(self, context: Context) -> View:
        return self.occurrence.view(format=_label(self.source_key, self.locator))


@dataclass(frozen=True)
class BibliographyEntry(SemanticView):
    """One cited work and its number, available to the theme as data."""

    source_key: str
    reference: Reference
    number: int

    def body(self, context: Context) -> View:
        reference = self.reference
        authors = ", ".join(
            author.name if isinstance(author, Author) else author
            for author in reference.authors
        )
        year = f" ({reference.year})" if reference.year is not None else ""
        byline = authors + year if authors else year.strip()
        link = reference.url or (
            f"https://doi.org/{reference.doi}" if reference.doi else None
        )
        parts = (
            f"{byline}." if byline else None,
            reference.title,
            reference.container,
            reference.volume,
            f"({reference.issue})" if reference.issue else None,
            reference.pages,
            reference.publisher,
            link,
        )
        return Text(f"[{self.number}] " + " ".join(part for part in parts if part))


@dataclass(frozen=True)
class Bibliography(SemanticView):
    """The cited works available at the chosen point in the deck."""

    entries: tuple[BibliographyEntry, ...]

    def body(self, context: Context) -> View:
        return VStack(
            *(entry.key(entry.source_key) for entry in self.entries),
            spacing=context.environment[SpacingUnit],
        )


@dataclass(frozen=True)
class _BibliographySelection(PrimitiveView):
    sources: Mapping[str, Reference]
    numbers: Variable[Mapping[str, int]]
    final: bool

    def expand(self, context: Context, metadata: ExpandedMetadata) -> ExpandedDeferred:
        def resolve(resolved_context: Context) -> ExpandedContainer:
            values = resolved_context.environment[_VARIABLE_VALUES]
            numbers = values.value(self.numbers, final=self.final)
            bibliography = Bibliography(
                tuple(
                    BibliographyEntry(key, self.sources[key], number)
                    for key, number in numbers.items()
                )
            )
            child = expand_view(
                bibliography, resolved_context, root=metadata.view_identity
            )
            return ExpandedContainer(metadata, PassthroughLayout(), (child,))

        return ExpandedDeferred(metadata, PassthroughLayout(), resolve, context)


class Citations:
    """A catalog whose citation numbers are local to the compiled deck."""

    def __init__(self, sources: Mapping[str, Reference]) -> None:
        catalog = dict(sources)
        for key, reference in catalog.items():
            if not isinstance(key, str) or not key:
                raise ValueError("Citation keys must be nonempty strings")
            if not isinstance(reference, Reference):
                raise TypeError("Citation sources must be Reference records")
        self.sources: Mapping[str, Reference] = MappingProxyType(catalog)
        self._numbers: Variable[Mapping[str, int]] = Variable(
            initial=MappingProxyType({})
        )

    def _occurrence(self, key: str) -> Occurrence[Mapping[str, int]]:
        if key not in self.sources:
            raise KeyError(f"Unknown citation source {key!r}")
        return self._numbers.update(
            lambda numbers: MappingProxyType({**numbers, key: len(numbers) + 1}),
            key=key,
        )

    def cite(self, key: str, *, locator: str | None = None) -> Citation:
        """Display a citation and register the work at its first occurrence."""
        occurrence = self._occurrence(key)
        return occurrence.anchor(Citation(key, self.sources[key], occurrence, locator))

    def inline(
        self, key: str, *, locator: str | None = None, style: SpanStyle | None = None
    ) -> InlineField:
        """Register a citation and display its numbered label within prose."""
        occurrence = self._occurrence(key)
        field = occurrence.inline(format=_label(key, locator), style=style)
        return replace(field, occurrence=occurrence)

    def bibliography(self, *, final: bool = False) -> View:
        """List sources cited through the current build or through the whole deck."""
        return _BibliographySelection(self.sources, self._numbers, final)


__all__ = [
    "Author",
    "Bibliography",
    "BibliographyEntry",
    "Citation",
    "Citations",
    "Reference",
]
