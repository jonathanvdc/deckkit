"""Serialize the mathematical tree in the DrawingML dialect of Office Math."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..drawables.math import DrawableMath
from ..math._font import symbol_text
from ..math.expressions import (
    Delimited,
    Fraction,
    MathExpr,
    Matrix,
    Named,
    Path,
    Radical,
    Row,
    Script,
    Symbol,
    atom_kinds,
    unwrapped,
    uses_limits,
)
from ._pptx_drawing import apply_font, xml_element

A14 = "http://schemas.microsoft.com/office/drawing/2010/main"
MATH = "http://schemas.openxmlformats.org/officeDocument/2006/math"


def _m(parent: Any, name: str, value: str | None = None) -> Any:
    element = parent.makeelement(f"{{{MATH}}}{name}")
    if value is not None:
        element.set(f"{{{MATH}}}val", value)
    parent.append(element)
    return element


@dataclass(frozen=True)
class _Writer:
    node: DrawableMath
    path: Path = ()
    display: bool = True

    def child(self, index: int, *, compact: bool = False) -> _Writer:
        return _Writer(self.node, (*self.path, index), self.display and not compact)

    def properties(self) -> Any:
        from pptx.text.text import Font

        properties = xml_element("a:rPr")
        apply_font(
            Font(properties),
            self.node.geometry.font,
            self.node.geometry.size,
            self.node.color_at(self.path),
            self.node.metadata.opacity,
            None,
        )
        return properties

    def construct(self, parent: Any, name: str, **settings: str) -> Any:
        element = _m(parent, name)
        properties = _m(element, name + "Pr")
        for option, value in settings.items():
            _m(properties, option, value)
        _m(properties, "ctrlPr").append(self.properties())
        return element

    def emit(self, parent: Any, expr: MathExpr) -> Any:
        """Append one expression, returning the operand slot of an n-ary operator."""
        if isinstance(expr, Named):
            return self.child(0).emit(parent, expr.body)
        if isinstance(expr, Symbol):
            if expr.kind == "large":
                return self.nary(parent, expr, None)
            run = _m(parent, "r")
            if expr.kind in ("text", "operator"):
                _m(_m(run, "rPr"), "nor")
            run.append(self.properties())
            text = _m(run, "t")
            text.text = symbol_text(expr)
            if text.text.strip() != text.text:
                text.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        elif isinstance(expr, Row):
            # In OMML the argument of a sum or integral lives inside the
            # operator. Keep adjacent factors there until the next infix.
            # Each plain parenthesis pair has its own active operand. A
            # comma or plus inside it cannot terminate an outer summation.
            targets = [parent]
            for i, (item, kind) in enumerate(zip(expr.items, atom_kinds(expr))):
                if kind == "close" and len(targets) > 1:
                    targets.pop()
                token = unwrapped(item)
                if kind in ("relation", "punctuation") or (
                    kind == "binary"
                    and isinstance(token, Symbol)
                    and token.value not in "⋅×∗*/÷"
                ):
                    targets[-1] = targets[-2] if len(targets) > 1 else parent
                operand = self.child(i).emit(targets[-1], item)
                if operand is not None:
                    targets[-1] = operand
                if kind == "open":
                    targets.append(targets[-1])
        elif isinstance(expr, Fraction):
            fraction = self.construct(parent, "f")
            self.child(0, compact=True).emit(_m(fraction, "num"), expr.numerator)
            self.child(1, compact=True).emit(_m(fraction, "den"), expr.denominator)
        elif isinstance(expr, Radical):
            radical = self.construct(
                parent, "rad", degHide="1" if expr.degree is None else "0"
            )
            degree = _m(radical, "deg")
            if expr.degree:
                self.child(1, compact=True).emit(degree, expr.degree)
            self.child(0).emit(_m(radical, "e"), expr.body)
        elif isinstance(expr, Delimited):
            pair = self.construct(parent, "d", begChr=expr.left, endChr=expr.right)
            self.child(0).emit(_m(pair, "e"), expr.body)
        elif isinstance(expr, Matrix):
            matrix = self.construct(parent, "m")
            index = 0
            for row in expr.rows:
                mr = _m(matrix, "mr")
                for item in row:
                    self.child(index, compact=True).emit(_m(mr, "e"), item)
                    index += 1
        elif isinstance(expr, Script):
            base = unwrapped(expr.base)
            if isinstance(base, Symbol) and base.kind == "large":
                return self.nary(parent, base, expr)
            if uses_limits(base, self.display):
                self.limits(parent, expr)
            else:
                name = (
                    "sSubSup"
                    if expr.lower and expr.upper
                    else ("sSub" if expr.lower else "sSup")
                )
                script = self.construct(parent, name)
                self.child(0).emit(_m(script, "e"), expr.base)
                if expr.lower:
                    self.child(1, compact=True).emit(_m(script, "sub"), expr.lower)
                if expr.upper:
                    self.child(2 if expr.lower else 1, compact=True).emit(
                        _m(script, "sup"), expr.upper
                    )
        else:
            raise TypeError(f"Unsupported math expression {type(expr).__name__}")
        return None

    def nary(self, parent: Any, symbol: Symbol, script: Script | None) -> Any:
        lower = script.lower if script else None
        upper = script.upper if script else None
        writer = self
        if script:
            writer = self.child(0)
            base = script.base
            while isinstance(base, Named):
                writer, base = writer.child(0), base.body
        nary = writer.construct(
            parent,
            "nary",
            chr=symbol.value,
            limLoc="undOvr" if uses_limits(symbol, self.display) else "subSup",
            subHide="0" if lower else "1",
            supHide="0" if upper else "1",
        )
        sub, sup = _m(nary, "sub"), _m(nary, "sup")
        if lower:
            self.child(1, compact=True).emit(sub, lower)
        if upper:
            self.child(2 if lower else 1, compact=True).emit(sup, upper)
        return _m(nary, "e")

    def limits(self, parent: Any, script: Script) -> None:
        high = self.construct(parent, "limUpp") if script.upper else None
        body = _m(high, "e") if high is not None else parent
        if script.lower:
            low = self.construct(body, "limLow")
            self.child(0).emit(_m(low, "e"), script.base)
            self.child(1, compact=True).emit(_m(low, "lim"), script.lower)
        else:
            self.child(0).emit(body, script.base)
        if script.upper:
            self.child(2 if script.lower else 1, compact=True).emit(
                _m(high, "lim"), script.upper
            )


def equation(node: DrawableMath) -> Any:
    from lxml.etree import Element

    extension = Element(f"{{{A14}}}m", nsmap={"a14": A14, "m": MATH})
    container = extension
    if node.display:
        container = _m(extension, "oMathPara")
        _m(_m(container, "oMathParaPr"), "jc", "center")
    _Writer(node, display=node.display).emit(_m(container, "oMath"), node.expression)
    return extension
