"""Structured findings from final slide states. Fatal compilation errors still raise."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Hashable, Iterator
from dataclasses import dataclass
from enum import Enum
from functools import cached_property

from ..identity import ViewIdentity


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
        source = (
            f"key {loc.key!r}"
            if loc.key is not None
            else str(loc.identity or loc.label or "")
        )
        if loc.drawable_identity:
            source = loc.drawable_identity
        return f"Slide {loc.slide} (steps {steps}) {d.severity.value} {d.code} {d.message} — {source}"


class DiagnosticReport(ABC):
    @abstractmethod
    def _findings(self) -> Iterator[Diagnostic]:
        """Yield findings in presentation order."""

    @cached_property
    def diagnostics(self) -> tuple[Diagnostic, ...]:
        return tuple(self._findings())

    def filter(
        self,
        *,
        code: str | None = None,
        severity: Severity | None = None,
        slide: int | None = None,
        step: int | None = None,
    ) -> tuple[Diagnostic, ...]:
        return tuple(
            d
            for d in self.diagnostics
            if (code is None or d.code == code)
            and (severity is None or d.severity == severity)
            and (slide is None or d.location.slide == slide)
            and (step is None or d.location.step == step)
        )

    @property
    def warnings(self) -> tuple[Diagnostic, ...]:
        return self.filter(severity=Severity.WARNING)

    @property
    def errors(self) -> tuple[Diagnostic, ...]:
        return self.filter(severity=Severity.ERROR)

    def grouped_diagnostics(self) -> tuple[DiagnosticGroup, ...]:
        """Group identical findings across steps, preserving the first occurrence."""
        groups: dict[Hashable, list[Diagnostic]] = {}
        for d in self.diagnostics:
            groups.setdefault(d.fingerprint, []).append(d)
        return tuple(
            DiagnosticGroup(
                items[0], tuple(dict.fromkeys(d.location.step for d in items))
            )
            for items in groups.values()
        )

    def summary(self) -> str:
        groups = self.grouped_diagnostics()
        return "\n".join(map(str, groups)) if groups else "No layout diagnostics."
