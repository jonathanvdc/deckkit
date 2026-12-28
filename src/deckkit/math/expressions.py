"""Immutable mathematical syntax, independent of notation and rendering."""

from __future__ import annotations

from collections.abc import Hashable, Iterable, Iterator
from dataclasses import dataclass
from typing import Literal, get_args

from .._xml import require_xml_text

SymbolKind = Literal[
    "variable",
    "ordinary",
    "operator",
    "binary",
    "relation",
    "open",
    "close",
    "punctuation",
    "large",
    "text",
    "space",
]
LARGE_OPERATORS = "∑∏∐∫∬∭∮⋃⋂"
LEFT_DELIMITERS = "([{⟨⌊⌈|‖"
RIGHT_DELIMITERS = ")]}⟩⌋⌉|‖"
Path = tuple[int, ...]


def symbol_kind(value: str) -> SymbolKind:
    if len(value) == 1:
        if value in LARGE_OPERATORS:
            return "large"
        if value in "±∓+−×÷⋅∗*/∧∨∩∪⊕⊗∘∖":
            return "binary"
        if value in "=><≈≡≠∼≔≤≥≪≫∝∈∉⊂⊆⊃⊇→←↔⇒⇐⇔↦∣⊥":
            return "relation"
        if value in LEFT_DELIMITERS:
            return "open"
        if value in RIGHT_DELIMITERS:
            return "close"
        if value in ",;:":
            return "punctuation"
        if value.isalpha():
            return "variable"
    return "ordinary"


def _literal(value: str, label: str) -> None:
    if not isinstance(value, str) or not value or "\n" in value or "\r" in value:
        raise ValueError(f"{label} must be nonempty single-line text")
    require_xml_text(value, label)


class MathExpr:
    """An expression's child order is also its stable local addressing scheme."""

    @property
    def children(self) -> tuple[MathExpr, ...]:
        return ()

    def __post_init__(self) -> None:
        if any(not isinstance(child, MathExpr) for child in self.children):
            raise TypeError("Expected a mathematical expression")

    def walk(self, path: Path = ()) -> Iterator[tuple[Path, MathExpr]]:
        yield path, self
        for i, child in enumerate(self.children):
            yield from child.walk((*path, i))

    def key(self, name: str) -> Named:
        return Named(name, self)


@dataclass(frozen=True, init=False)
class Symbol(MathExpr):
    """A variable, operator, number or upright text fragment."""

    value: str
    kind: SymbolKind

    def __init__(self, value: str, kind: SymbolKind | None = None) -> None:
        _literal(value, "Math symbol")
        if kind is None:
            if value == "-":
                value = "−"
            kind = symbol_kind(value)
        elif kind not in get_args(SymbolKind):
            raise ValueError("Unknown mathematical symbol kind")
        if kind == "large" and len(value) != 1:
            raise ValueError("A large operator must be one character")
        object.__setattr__(self, "value", value)
        object.__setattr__(self, "kind", kind)


@dataclass(frozen=True, init=False)
class Row(MathExpr):
    items: tuple[MathExpr, ...]

    def __init__(self, *items: MathExpr) -> None:
        if not items:
            raise ValueError("A mathematical row needs content")
        object.__setattr__(self, "items", items)
        self.__post_init__()

    @property
    def children(self) -> tuple[MathExpr, ...]:
        return self.items


@dataclass(frozen=True)
class Script(MathExpr):
    base: MathExpr
    lower: MathExpr | None = None
    upper: MathExpr | None = None

    def __post_init__(self) -> None:
        if self.lower is None and self.upper is None:
            raise ValueError("Expected a subscript or superscript")
        super().__post_init__()

    @property
    def children(self) -> tuple[MathExpr, ...]:
        return (
            self.base,
            *(part for part in (self.lower, self.upper) if part is not None),
        )


@dataclass(frozen=True)
class Fraction(MathExpr):
    numerator: MathExpr
    denominator: MathExpr

    @property
    def children(self) -> tuple[MathExpr, ...]:
        return self.numerator, self.denominator


@dataclass(frozen=True)
class Radical(MathExpr):
    body: MathExpr
    degree: MathExpr | None = None

    @property
    def children(self) -> tuple[MathExpr, ...]:
        return (self.body,) if self.degree is None else (self.body, self.degree)


@dataclass(frozen=True)
class Delimited(MathExpr):
    body: MathExpr
    left: str = "("
    right: str = ")"

    def __post_init__(self) -> None:
        super().__post_init__()
        for delimiter in (self.left, self.right):
            if (
                not isinstance(delimiter, str)
                or len(delimiter) > 1
                or delimiter not in LEFT_DELIMITERS + RIGHT_DELIMITERS
            ):
                raise ValueError("Invalid mathematical delimiter")

    @property
    def children(self) -> tuple[MathExpr, ...]:
        return (self.body,)


@dataclass(frozen=True, init=False)
class Matrix(MathExpr):
    rows: tuple[tuple[MathExpr, ...], ...]

    def __init__(self, rows: Iterable[Iterable[MathExpr]]) -> None:
        data = tuple(tuple(row) for row in rows)
        if not data or not data[0] or any(len(row) != len(data[0]) for row in data):
            raise ValueError("A matrix needs nonempty rows of equal length")
        object.__setattr__(self, "rows", data)
        self.__post_init__()

    @property
    def children(self) -> tuple[MathExpr, ...]:
        return tuple(item for row in self.rows for item in row)


@dataclass(frozen=True)
class Named(MathExpr):
    """Give a subexpression a stable identity and export its bounds."""

    name: str
    body: MathExpr

    def __post_init__(self) -> None:
        _literal(self.name, "Term key")
        super().__post_init__()

    @property
    def children(self) -> tuple[MathExpr, ...]:
        return (self.body,)


def unwrapped(expr: MathExpr) -> MathExpr:
    """Names are transparent to the notation and spacing rules."""
    while isinstance(expr, Named):
        expr = expr.body
    return expr


def signature(item: MathExpr) -> Hashable:
    """Compare mathematical structure independently of author-supplied keys."""
    item = unwrapped(item)
    if isinstance(item, Symbol):
        return item
    detail: Hashable = None
    if isinstance(item, Script):
        detail = item.lower is not None
    elif isinstance(item, Matrix):
        detail = len(item.rows)
    elif isinstance(item, Delimited):
        detail = (item.left, item.right)
    return type(item), detail, tuple(map(signature, item.children))


def term_paths(expr: MathExpr) -> dict[str, Path]:
    """Check tree depth and uniqueness of all local term names."""
    if not isinstance(expr, MathExpr):
        raise TypeError("Expected a mathematical expression")
    names: dict[str, Path] = {}
    for path, item in expr.walk():
        if len(path) > 100:
            raise ValueError("Mathematical expressions may nest at most 100 levels")
        if isinstance(item, Named):
            if item.name in names:
                raise ValueError(f"Duplicate math term {item.name!r}")
            names[item.name] = path
    return names


def _kind(expr: MathExpr) -> SymbolKind:
    if isinstance(expr, Named):
        return _kind(expr.body)
    if isinstance(expr, Script):
        return _kind(expr.base)
    if isinstance(expr, Symbol):
        return expr.kind
    return "ordinary"


def _atoms(expr: MathExpr) -> Iterator[MathExpr]:
    item = unwrapped(expr)
    if isinstance(item, Row):
        for child in item.items:
            yield from _atoms(child)
    else:
        yield item


def row_atoms(expr: Row) -> Iterator[tuple[int, MathExpr, SymbolKind]]:
    """Classify across group boundaries while retaining each outer item's index."""
    atoms = [(i, atom) for i, item in enumerate(expr.items) for atom in _atoms(item)]
    kinds = [_kind(item) for _, item in atoms]
    # Visible spacing changes the advance, never the role of a sign.
    significant = [i for i, kind in enumerate(kinds) if kind != "space"]
    bars: list[str] = []
    for pos, i in enumerate(significant):
        _, token = atoms[i]
        if isinstance(token, Script):
            token = unwrapped(token.base)
        if (
            isinstance(token, Symbol)
            and token.kind == "open"
            and token.value in ("|", "‖")
        ):
            if (
                bars
                and bars[-1] == token.value
                and kinds[significant[pos - 1]]
                not in ("open", "binary", "relation", "punctuation")
            ):
                kinds[i] = "close"
                bars.pop()
            else:
                bars.append(token.value)
    for pos, i in enumerate(significant):
        if kinds[i] == "binary" and (
            pos == 0
            or pos == len(significant) - 1
            or kinds[significant[pos - 1]]
            in ("binary", "open", "operator", "relation", "punctuation", "large")
            or kinds[significant[pos + 1]] in ("relation", "close", "punctuation")
        ):
            kinds[i] = "ordinary"
    for (index, item), kind in zip(atoms, kinds):
        yield index, item, kind


def operand_owners(expr: Row) -> Iterator[int | None]:
    """For each atom, yield the index of the n-ary operator taking it as input.

    Each plain delimiter pair has its own active operand. A comma or plus
    inside the pair cannot terminate an outer summation.
    """
    targets: list[int | None] = [None]
    # A grouped +b can end an operand, but a sign inside a grouped
    # operand must never split that group between two native equations.
    heads: dict[int, tuple[MathExpr, SymbolKind]] = {}
    for i, atom, kind in row_atoms(expr):
        if kind != "space":
            heads.setdefault(i, (atom, kind))
    for i, item in enumerate(expr.items):
        token = unwrapped(item)
        head, kind = heads.get(i, (token, "space"))
        grouped = isinstance(token, Row)
        if kind == "close" and not grouped and len(targets) > 1:
            targets.pop()
        if kind in ("relation", "punctuation") or (
            kind == "binary" and isinstance(head, Symbol) and head.value not in "⋅×∗*/÷"
        ):
            targets[-1] = targets[-2] if len(targets) > 1 else None
        yield targets[-1]
        base = unwrapped(token.base) if isinstance(token, Script) else token
        if isinstance(base, Symbol) and base.kind == "large":
            targets[-1] = i
        if kind == "open" and not grouped:
            targets.append(targets[-1])


def uses_limits(expr: MathExpr, display: bool) -> bool:
    base = unwrapped(expr)
    if not display or not isinstance(base, Symbol):
        return False
    if base.kind == "large":
        return base.value not in "∫∬∭∮"
    return base.kind == "operator" and base.value in ("lim", "min", "max", "sup", "inf")


def linear_text(expr: MathExpr) -> str:
    """Plain text for accessible labels and readers without equation support."""
    if isinstance(expr, Symbol):
        return expr.value
    if isinstance(expr, Named):
        return linear_text(expr.body)
    if isinstance(expr, Row):
        parts = []
        for i, item in enumerate(expr.items):
            parts.append(linear_text(item))
            base = unwrapped(item)
            if isinstance(base, Script):
                base = unwrapped(base.base)
            if (
                i + 1 < len(expr.items)
                and isinstance(base, Symbol)
                and base.kind in ("operator", "large")
            ):
                parts.append(" ")
        return "".join(parts)
    if isinstance(expr, Script):
        text = linear_text(expr.base)
        if isinstance(unwrapped(expr.base), (Row, Script, Fraction, Matrix)):
            text = f"({text})"
        for op, part in (("_", expr.lower), ("^", expr.upper)):
            if part:
                arg = linear_text(part)
                text += op + (arg if len(arg) == 1 else f"({arg})")
        return text
    if isinstance(expr, Fraction):
        return f"({linear_text(expr.numerator)})/({linear_text(expr.denominator)})"
    if isinstance(expr, Radical):
        sign = "√" if expr.degree is None else f"root[{linear_text(expr.degree)}]"
        return f"{sign}({linear_text(expr.body)})"
    if isinstance(expr, Delimited):
        return expr.left + linear_text(expr.body) + expr.right
    if isinstance(expr, Matrix):
        return "; ".join(", ".join(map(linear_text, row)) for row in expr.rows)
    raise TypeError(f"Unsupported expression {type(expr).__name__}")
