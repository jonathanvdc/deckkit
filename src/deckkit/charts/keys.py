"""Names shared by mark authors, decorations and external annotations."""

from __future__ import annotations

from collections.abc import Hashable, Iterable
from dataclasses import dataclass, field
from enum import Enum, auto
from itertools import chain
from typing import Literal

from .._keys import key_name


class _Group(Enum):
    ABSENT = auto()


def _escape(value: str) -> str:
    # Keep arbitrary names from introducing extra key components.
    return value.replace("%", "%25").replace("/", "%2F")


def _key(value: str | int) -> str:
    return _escape(key_name(value, "mark"))


def validate_series_name(name: str) -> None:
    if not isinstance(name, str) or not name:
        raise ValueError("A series name must be a nonempty string")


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
_IntervalPart = Literal["interval", "estimate", "upper", "lower"]


def interval_key(prefix: str, part: _IntervalPart) -> str:
    return f"{prefix}/{part}"


def interval_parts(prefix: str) -> Iterable[str]:
    parts: tuple[_IntervalPart, ...] = ("estimate", "interval", "lower", "upper")
    return (interval_key(prefix, part) for part in parts)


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
        return interval_key(key, part)
    raise ValueError(f"Unknown mark part {part!r}")


def _group_token(group: Hashable) -> str:
    try:
        hash(group)
    except TypeError:
        raise TypeError("A series group must be hashable") from None
    # Grouping follows Python key equality. Keep interchangeable integral
    # coordinates stable across numeric type conversions.
    if isinstance(group, int) or (isinstance(group, float) and group.is_integer()):
        return repr(int(group))
    return repr(group)


def validate_observation_keys(entries: Iterable[tuple[Hashable, str | None]]) -> None:
    """Check row names while all observations, including clipped ones, exist."""
    seen: set[tuple[Hashable, str]] = set()
    for group, key in entries:
        if key is not None:
            if (group, key) in seen:
                raise ValueError(f"Duplicate mark key {key!r} within a series")
            seen.add((group, key))


def validate_groups(
    observed: Iterable[Hashable], declared: Iterable[Hashable] = ()
) -> None:
    """Each group of a keyed mark must identify exactly one series."""
    names: dict[Hashable, str] = {}
    groups: dict[str, Hashable] = {}
    for group in chain(observed, declared):
        token = _group_token(group)
        if names.setdefault(group, token) != token:
            raise ValueError("Equal chart groups must have the same representation")
        other = groups.setdefault(token, group)
        if other is not group and other != group:
            raise ValueError(f"Distinct chart groups share representation {token!r}")


@dataclass(frozen=True)
class SeriesKeys:
    """The attachment names exported by one chart series or group."""

    name: str
    group: Hashable = field(default=_Group.ABSENT, compare=False)
    _prefix: str = field(init=False, repr=False)

    def __post_init__(self) -> None:
        validate_series_name(self.name)
        prefix = f"series:{_escape(self.name)}"
        if self.group is not _Group.ABSENT:
            prefix += f"/group:{_escape(_group_token(self.group))}"
        object.__setattr__(self, "_prefix", prefix)

    def datum(self, key: str | int, *, part: _DataPart = "mark") -> str:
        """Select a keyed bar, point, interval component or its decoration."""
        return _part(f"{self._prefix}/datum:{_key(key)}", part)

    def run(self, first: str | int = 0) -> str:
        """Select a continuous line by its first row’s key or group-local index."""
        return f"{self._prefix}/run:{_key(first)}"

    def vertex(self, key: str | int) -> str:
        """Select a line observation independently of the path it starts."""
        return f"{self._prefix}/vertex:{_key(key)}"

    def end(self, *, part: _EndPart = "mark") -> str:
        """Select a direct line label, endpoint marker or leader."""
        if part not in ("mark", "label", "leader"):
            raise ValueError(f"Unknown line end part {part!r}")
        return _part(f"{self._prefix}/end", part)
