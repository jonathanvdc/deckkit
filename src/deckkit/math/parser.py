"""A deliberately small, non-executing mathematical notation reader."""

from __future__ import annotations

import re
from typing import NoReturn

from .expressions import (
    LEFT_DELIMITERS,
    RIGHT_DELIMITERS,
    Delimited,
    Fraction,
    MathExpr,
    Matrix,
    Named,
    Radical,
    Row,
    Script,
    Symbol,
)

_COMMANDS = {
    "times": "×",
    "div": "÷",
    "cdot": "⋅",
    "pm": "±",
    "mp": "∓",
    "circ": "∘",
    "ast": "∗",
    "le": "≤",
    "leq": "≤",
    "ge": "≥",
    "geq": "≥",
    "ne": "≠",
    "neq": "≠",
    "equiv": "≡",
    "approx": "≈",
    "sim": "∼",
    "propto": "∝",
    "ll": "≪",
    "gg": "≫",
    "sum": "∑",
    "prod": "∏",
    "coprod": "∐",
    "int": "∫",
    "iint": "∬",
    "iiint": "∭",
    "oint": "∮",
    "bigcup": "⋃",
    "bigcap": "⋂",
    "in": "∈",
    "notin": "∉",
    "subset": "⊂",
    "subseteq": "⊆",
    "supset": "⊃",
    "supseteq": "⊇",
    "cap": "∩",
    "cup": "∪",
    "oplus": "⊕",
    "otimes": "⊗",
    "land": "∧",
    "lor": "∨",
    "neg": "¬",
    "forall": "∀",
    "exists": "∃",
    "emptyset": "∅",
    "to": "→",
    "rightarrow": "→",
    "Rightarrow": "⇒",
    "leftarrow": "←",
    "Leftarrow": "⇐",
    "leftrightarrow": "↔",
    "Leftrightarrow": "⇔",
    "mapsto": "↦",
    "infty": "∞",
    "partial": "∂",
    "nabla": "∇",
    "ell": "ℓ",
    "hbar": "ℏ",
    "dots": "…",
    "ldots": "…",
    "cdots": "⋯",
    "vdots": "⋮",
    "ddots": "⋱",
    "langle": "⟨",
    "rangle": "⟩",
    "lceil": "⌈",
    "rceil": "⌉",
    "lfloor": "⌊",
    "rfloor": "⌋",
    "vert": "|",
    "Vert": "‖",
    "|": "‖",
    "varepsilon": "ε",
    "varphi": "φ",
    "vartheta": "ϑ",
    "varrho": "ϱ",
    "varpi": "ϖ",
    "varsigma": "ς",
    **{c: c for c in "{}%_#&$"},
}
_GREEK = [
    "alpha",
    "beta",
    "gamma",
    "delta",
    "epsilon",
    "zeta",
    "eta",
    "theta",
    "iota",
    "kappa",
    "lambda",
    "mu",
    "nu",
    "xi",
    "omicron",
    "pi",
    "rho",
    "sigma",
    "tau",
    "upsilon",
    "phi",
    "chi",
    "psi",
    "omega",
]
_COMMANDS.update(zip(_GREEK, "αβγδϵζηθικλμνξοπρστυϕχψω"))
_COMMANDS.update(zip((k.title() for k in _GREEK), "ΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡΣΤΥΦΧΨΩ"))
_OPERATORS = {
    "sin",
    "cos",
    "tan",
    "cot",
    "sec",
    "csc",
    "arcsin",
    "arccos",
    "arctan",
    "sinh",
    "cosh",
    "tanh",
    "log",
    "ln",
    "exp",
    "lim",
    "min",
    "max",
    "sup",
    "inf",
    "det",
    "gcd",
    "dim",
    "mod",
    "arg",
}
_SPACE = {
    ",": "\u2009",
    ":": "\u2005",
    ";": "\u2004",
    " ": " ",
    "quad": "\u2003",
    "qquad": "\u2003\u2003",
}
_MATRICES = {
    "matrix": "",
    "pmatrix": "()",
    "bmatrix": "[]",
    "Bmatrix": "{}",
    "vmatrix": "||",
    "Vmatrix": "‖‖",
    "cases": "{",
}
_NUMBER = re.compile(r"[0-9]+(?:\.[0-9]+)?|\.[0-9]+")
_TOKEN = re.compile(r"\\(?:[A-Za-z]+|.)|.", re.DOTALL)


class MathSyntaxError(ValueError):
    """A notation error. offset is zero-based in the authored string."""

    def __init__(self, source: str, offset: int, message: str):
        self.source = source
        self.offset = offset
        super().__init__(f"{message} at character {offset + 1}")


class _Parser:
    def __init__(self, source: str):
        if not isinstance(source, str):
            raise TypeError("Expected a math source string")
        self.source = source
        self.pos = 0

    def fail(self, message: str, at: int | None = None) -> NoReturn:
        raise MathSyntaxError(self.source, self.pos if at is None else at, message)

    def peek(self) -> str:
        while self.pos < len(self.source) and self.source[self.pos].isspace():
            self.pos += 1
        match = _TOKEN.match(self.source, self.pos)
        return match[0] if match else ""

    def take(self, expected: str | None = None) -> str:
        token = self.peek()
        if expected is not None and token != expected:
            self.fail(f"Expected {expected!r}")
        if not token:
            self.fail("Expected an expression")
        self.pos += len(token)
        return token

    def raw(self) -> str:
        self.take("{")
        start = self.pos
        parts: list[str] = []
        while self.pos < len(self.source):
            char = self.source[self.pos]
            self.pos += 1
            if char == "}":
                if not parts:
                    self.fail("Expected nonempty text", start)
                return "".join(parts)
            if (
                char == "\\"
                and self.pos < len(self.source)
                and self.source[self.pos] in "{}&_$%#\\"
            ):
                char = self.source[self.pos]
                self.pos += 1
            elif char in "{}\\\r\n":
                self.fail("Expected plain single-line text", self.pos - 1)
            parts.append(char)
        self.fail("Unclosed text group", start - 1)

    def row(self, *stops: str) -> MathExpr:
        parts = []
        while self.peek() and self.peek() not in stops:
            # A row retains a whole number as one selectable, editable atom.
            # Unbraced arguments still consume one token, as in \frac12.
            number = _NUMBER.match(self.source, self.pos)
            if number is None:
                base = self.atom()
            else:
                self.pos = number.end()
                base = Symbol(number[0])
            lower = upper = None
            while self.peek() in ("^", "_"):
                marker = self.take()
                if marker == "^":
                    if upper is not None:
                        self.fail("Duplicate superscript", self.pos - 1)
                    upper = self.atom()
                else:
                    if lower is not None:
                        self.fail("Duplicate subscript", self.pos - 1)
                    lower = self.atom()
            parts.append(Script(base, lower, upper) if lower or upper else base)
        if not parts:
            self.fail("Expected a nonempty expression")
        return parts[0] if len(parts) == 1 else Row(*parts)

    def delimiter(self) -> str:
        token = self.take()
        value = _COMMANDS.get(token[1:], "") if token.startswith("\\") else token
        if value == ".":
            return ""
        if len(value) != 1 or value not in LEFT_DELIMITERS + RIGHT_DELIMITERS:
            self.fail("Invalid delimiter", self.pos - len(token))
        return value

    def matrix(self) -> MathExpr:
        name = self.raw()
        if name not in _MATRICES:
            self.fail(f"Unsupported environment {name!r}")
        rows: list[list[MathExpr]] = [[]]
        while True:
            rows[-1].append(self.row("&", r"\\", r"\end"))
            stop = self.take()
            if stop == "&":
                continue
            if len(rows[-1]) != len(rows[0]):
                self.fail("Matrix rows must have equal length")
            if stop == r"\end":
                break
            rows.append([])
        if self.raw() != name:
            self.fail(f"Expected end of {name}")
        body = Matrix(rows)
        pair = _MATRICES[name]
        return Delimited(body, pair[0], pair[1:]) if pair else body

    def atom(self) -> MathExpr:
        token = self.take()
        if token == "{":
            body = self.row("}")
            self.take("}")
            return body
        if token in (
            "}",
            "&",
            "^",
            "_",
            "$",
            "#",
            "%",
            "\\",
            r"\\",
            r"\right",
            r"\end",
        ):
            self.fail(f"Unexpected {token!r}", self.pos - len(token))
        if not token.startswith("\\"):
            return Symbol(token)
        command = token[1:]
        if command in _COMMANDS:
            return Symbol(_COMMANDS[command])
        if command in _OPERATORS:
            return Symbol(command, "operator")
        if command in _SPACE:
            return Symbol(_SPACE[command], "space")
        if command in ("mathrm", "text", "operatorname"):
            return Symbol(
                self.raw(), "operator" if command == "operatorname" else "text"
            )
        if command == "frac":
            return Fraction(self.atom(), self.atom())
        if command == "sqrt":
            degree = None
            if self.peek() == "[":
                self.take()
                degree = self.row("]")
                self.take("]")
            return Radical(self.atom(), degree)
        if command == "left":
            left = self.delimiter()
            body = self.row(r"\right")
            self.take(r"\right")
            return Delimited(body, left, self.delimiter())
        if command == "begin":
            return self.matrix()
        if command == "term":
            return Named(self.raw(), self.atom())
        self.fail(f"Unsupported math command {token}", self.pos - len(token))


def parse_math(source: str) -> MathExpr:
    """Parse one expression, without evaluating macros or accessing files."""
    try:
        return _Parser(source).row()
    except RecursionError:
        raise MathSyntaxError(source, 0, "Math expression nested too deeply") from None


def parse_alignment(source: str) -> tuple[MathExpr | None, ...]:
    """Read alignment cells, consuming nested environments and escapes normally."""
    parser = _Parser(source)
    cells: list[MathExpr | None] = []
    try:
        while True:
            cells.append(None if parser.peek() in ("", "&") else parser.row("&"))
            if not parser.peek():
                return tuple(cells)
            parser.take("&")
    except RecursionError:
        raise MathSyntaxError(source, 0, "Math expression nested too deeply") from None
