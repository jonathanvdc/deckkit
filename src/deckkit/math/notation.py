"""Notation rules shared by motion, OpenType typesetting and Office Math."""

from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache
from unicodedata import lookup, name

from .expressions import MathExpr, Named, Row, Script, Symbol, SymbolKind, unwrapped


@lru_cache(maxsize=512)
def _italic(char: str) -> str:
    if char == "ϵ":
        return "𝜖"
    if char == "h":
        return "ℎ"
    glyph = name(char, "")
    for prefix in ("LATIN ", "GREEK "):
        if glyph.startswith(prefix):
            try:
                return lookup(
                    "MATHEMATICAL ITALIC " + glyph[len(prefix) :].replace("LETTER ", "")
                )
            except KeyError:
                break
    return char


def symbol_text(symbol: Symbol) -> str:
    if symbol.kind == "variable":
        return "".join(_italic(c) for c in symbol.value)
    return symbol.value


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
