"""Typed occurrence identities and lexical key scopes."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Union
from urllib.parse import quote


def qualified_name(view_type: type[Any]) -> str:
    return view_type.__module__ + "." + view_type.__qualname__


class TypeNames:
    """Disambiguate factory-created classes in a slide's serialized paths."""

    def __init__(self) -> None:
        self._types: dict[str, dict[type[Any], int]] = {}

    def ordinal(self, view_type: type[Any]) -> int:
        bucket = self._types.setdefault(qualified_name(view_type), {})
        return bucket.setdefault(view_type, len(bucket))


@dataclass(frozen=True)
class RootSegment:
    name: str


@dataclass(frozen=True)
class StructuralSegment:
    slot: str | int
    view_type: type[Any]
    ordinal: int = field(default=0, compare=False, repr=False)


@dataclass(frozen=True)
class KeySegment:
    key: str
    view_type: type[Any]
    ordinal: int = field(default=0, compare=False, repr=False)


IdentitySegment = Union[RootSegment, StructuralSegment, KeySegment]


@dataclass(frozen=True)
class ViewIdentity:
    segments: tuple[IdentitySegment, ...]

    @classmethod
    def root(cls, name: str) -> ViewIdentity:
        return cls((RootSegment(name),))

    def child(
        self, slot: str | int, view_type: type[Any], *, ordinal: int = 0
    ) -> ViewIdentity:
        return ViewIdentity(
            (*self.segments, StructuralSegment(slot, view_type, ordinal))
        )

    def keyed(
        self, key: str, view_type: type[Any], *, ordinal: int = 0
    ) -> ViewIdentity:
        return ViewIdentity((*self.segments, KeySegment(key, view_type, ordinal)))

    def __str__(self) -> str:
        parts: list[str] = []
        for segment in self.segments:
            if isinstance(segment, RootSegment):
                parts.append(segment.name)
                continue
            typename = (
                qualified_name(segment.view_type)
                .replace("%", "%25")
                .replace("#", "%23")
                .replace("/", "%2F")
                .replace(":", "%3A")
            )
            if segment.ordinal:
                typename += f"#{segment.ordinal}"
            if isinstance(segment, StructuralSegment):
                parts.append(f"{segment.slot}:{typename}")
            else:
                # A key replaces its structural slot. The enclosing root
                # still identifies the slide or temporary animation target.
                parts.append(f"key:{quote(segment.key, safe='')}:{typename}")
        return "/".join(parts)


@dataclass(frozen=True)
class KeyScope:
    owner: ViewIdentity


@dataclass(frozen=True)
class ScopedKey:
    scope: KeyScope
    key: str


@dataclass(frozen=True)
class DrawableIdentity:
    """An emitted component in a typed owner's namespace."""

    owner: ViewIdentity | None
    component: str

    def __str__(self) -> str:
        return self.component
