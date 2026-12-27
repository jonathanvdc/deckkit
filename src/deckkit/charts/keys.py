"""Names shared by mark authors, decorations and external annotations."""

from __future__ import annotations

from collections.abc import Hashable
from dataclasses import dataclass
from enum import Enum, auto
from typing import Literal


class _Group(Enum):
    ABSENT = auto()


def _escape(value: str) -> str:
    # Keep arbitrary names from introducing extra key components.
    return value.replace("%", "%25").replace("/", "%2F")


def _key(value: str | int) -> str:
    if not isinstance(value, (str, int)):
        raise TypeError("Mark keys must be strings or integers")
    return _escape(str(value))


def label_key(key: str) -> str:
    return f"label:{key}"


def leader_key(label: str) -> str:
    return f"leader:{label}"


def missing_key(key: str) -> str:
    return f"missing:{key}"


_DataPart = Literal[
    "mark", "label", "leader", "missing", "estimate", "interval", "lower", "upper"
]
_EndPart = Literal["mark", "label", "leader"]


def _part(key: str, part: _DataPart) -> str:
    if part == "mark":
        return key
    if part == "label":
        return label_key(key)
    if part == "leader":
        return leader_key(label_key(key))
    if part == "missing":
        return missing_key(key)
    if part in ("estimate", "interval", "lower", "upper"):
        return f"{key}/{part}"
    raise ValueError(f"Unknown mark part {part!r}")


@dataclass(frozen=True)
class SeriesKeys:
    """The attachment names exported by one chart series or group."""

    name: str
    group: Hashable = _Group.ABSENT

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name:
            raise ValueError("A series name must be a nonempty string")

    @property
    def _prefix(self) -> str:
        prefix = f"series:{_escape(self.name)}"
        if self.group is not _Group.ABSENT:
            return f"{prefix}/group:{_escape(repr(self.group))}"
        return prefix

    def datum(self, key: str | int, *, part: _DataPart = "mark") -> str:
        """Select a keyed bar, point, interval component or its decoration."""
        return _part(f"{self._prefix}/datum:{_key(key)}", part)

    def run(self, first: str | int = 0) -> str:
        """Select a continuous line by its first row’s key or group-local index."""
        return f"{self._prefix}/run:{_key(first)}"

    def end(self, *, part: _EndPart = "mark") -> str:
        """Select a direct line label, endpoint marker or leader."""
        if part not in ("mark", "label", "leader"):
            raise ValueError(f"Unknown line end part {part!r}")
        return _part(f"{self._prefix}/end", part)
