"""Structured findings from final slide states. Fatal compilation errors still raise."""

from __future__ import annotations

from collections.abc import Callable, Hashable, Iterable, Sequence
from dataclasses import dataclass
from enum import Enum
from typing import overload

from .._selection import require_slide_number, step_index
from ..animation import StepEnum
from ..identity import KeySegment, StructuralSegment, ViewIdentity


class Severity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


@dataclass(frozen=True)
class DiagnosticLocation:
    slide: int
    step: int
    identity: ViewIdentity | None = None
    key: str | None = None
    label: str | None = None
    drawable_identity: str | None = None
    slide_key: str | None = None

    @property
    def source(self) -> str:
        if self.drawable_identity:
            return self.drawable_identity
        if self.key is None:
            return str(self.identity or self.label or "")
        source = f"key {self.key!r}"
        if self.identity is None:
            return source
        # Lexical scopes are part of the keyed identity even if parents move.
        owners = []
        for segment in self.identity.segments[:-1]:
            if isinstance(segment, KeySegment):
                owners.append(repr(segment.key))
            elif isinstance(segment, StructuralSegment):
                owners.append(f"{segment.view_type.__name__}[{segment.slot!r}]")
        return source + (" in " + " / ".join(owners) if owners else "")


@dataclass(frozen=True)
class Diagnostic:
    code: str
    severity: Severity
    location: DiagnosticLocation
    message: str
    details: object = None
    group_key: Hashable | None = None

    @property
    def fingerprint(self) -> Hashable:
        """Group by source and evidence, independent of step and arbitrary payloads."""
        loc = self.location
        return (
            self.code,
            self.severity,
            loc.slide,
            loc.slide_key,
            loc.identity,
            loc.key,
            loc.drawable_identity,
            self.message if self.group_key is None else self.group_key,
        )


@dataclass(frozen=True)
class DiagnosticGroup:
    first: Diagnostic
    steps: tuple[int, ...]

    def __str__(self) -> str:
        d = self.first
        steps = ", ".join(str(step) for step in self.steps)
        loc = d.location
        key = f" [{loc.slide_key!r}]" if loc.slide_key is not None else ""
        return f"Slide {loc.slide}{key} (steps {steps}) {d.severity.value} {d.code} {d.message} — {loc.source}"


class DiagnosticError(Exception):
    def __init__(self, errors: Diagnostics):
        self.diagnostics = errors
        super().__init__(errors.summary())


@dataclass(frozen=True, init=False)
class Diagnostics(Sequence[Diagnostic]):
    """Immutable, ordered findings for a scene, slide, deck or filtered subset."""

    _items: tuple[Diagnostic, ...]

    def __init__(self, items: Iterable[Diagnostic] = ()):
        object.__setattr__(self, "_items", tuple(items))

    def __len__(self) -> int:
        return len(self._items)

    @overload
    def __getitem__(self, index: int) -> Diagnostic: ...
    @overload
    def __getitem__(self, index: slice) -> Diagnostics: ...

    def __getitem__(self, index: int | slice) -> Diagnostic | Diagnostics:
        if isinstance(index, slice):
            return Diagnostics(self._items[index])
        return self._items[index]

    def raise_for_errors(self) -> None:
        if errors := self.errors:
            raise DiagnosticError(errors)

    def filter(
        self,
        *,
        code: str | None = None,
        severity: Severity | None = None,
        slide: int | str | None = None,
        step: int | StepEnum | None = None,
        where: Callable[[Diagnostic], bool] | None = None,
    ) -> Diagnostics:
        if slide is not None and not isinstance(slide, str):
            require_slide_number(slide)
        if step is not None:
            step = step_index(step)
        return Diagnostics(
            d
            for d in self
            if (code is None or d.code == code)
            and (severity is None or d.severity == severity)
            and (
                slide is None
                or (
                    d.location.slide_key if isinstance(slide, str) else d.location.slide
                )
                == slide
            )
            and (step is None or d.location.step == step)
            and (where is None or where(d))
        )

    @property
    def warnings(self) -> Diagnostics:
        return self.filter(severity=Severity.WARNING)

    @property
    def errors(self) -> Diagnostics:
        return self.filter(severity=Severity.ERROR)

    def grouped(self) -> tuple[DiagnosticGroup, ...]:
        """Group identical findings across steps, preserving the first occurrence."""
        groups: dict[Hashable, list[Diagnostic]] = {}
        for d in self:
            groups.setdefault(d.fingerprint, []).append(d)
        return tuple(
            DiagnosticGroup(
                items[0], tuple(dict.fromkeys(d.location.step for d in items))
            )
            for items in groups.values()
        )

    def summary(self) -> str:
        groups = self.grouped()
        return "\n".join(map(str, groups)) if groups else "No layout diagnostics."
