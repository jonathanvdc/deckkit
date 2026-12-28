"""Lay out mathematical expressions in the current math style."""

from __future__ import annotations

from dataclasses import dataclass, replace
from functools import cached_property

from uharfbuzz import OTMathConstant as C

from ._boxes import Box, Positioned, Rule
from ._font import Glyph, MathMetrics
from .expressions import (
    Delimited,
    Fraction,
    MathExpr,
    Matrix,
    Named,
    Radical,
    Row,
    Script,
    Symbol,
    SymbolKind,
    unwrapped,
)
from .notation import row_atoms, symbol_text, uses_limits


def _gap(left: SymbolKind, right: SymbolKind) -> float:
    """Space between adjacent atom classes in eighteenth-em units."""
    if left in ("open", "space") or right in ("close", "space", "punctuation"):
        return 0
    if "relation" in (left, right):
        return 5
    if "binary" in (left, right):
        return 4
    if left in ("punctuation", "large", "operator") or right in ("large", "operator"):
        return 3
    return 0


@dataclass(frozen=True)
class Typesetter:
    base: MathMetrics
    display: bool = True
    level: int = 0

    @cached_property
    def metrics(self) -> MathMetrics:
        if not self.level:
            return self.base
        fraction = self.base.percent(
            C.SCRIPT_PERCENT_SCALE_DOWN
            if self.level == 1
            else C.SCRIPT_SCRIPT_PERCENT_SCALE_DOWN
        )
        return replace(self.base, size=self.base.size * fraction)

    @property
    def em(self) -> float:
        return self.metrics.size

    @property
    def axis(self) -> float:
        return self.metrics.constant(C.AXIS_HEIGHT)

    @property
    def script(self) -> Typesetter:
        return replace(self, display=False, level=self.level + 1)

    def layout(self, expr: MathExpr) -> Box:
        if isinstance(expr, Symbol):
            return self.symbol(expr)
        if isinstance(expr, Row):
            return self.row(expr)
        if isinstance(expr, Named):
            box = self.layout(expr.body)
            return Box(
                box.width, box.ascent, box.descent, (box.at(),), italic=box.italic
            )
        if isinstance(expr, Script):
            return self.scripts(expr)
        if isinstance(expr, Fraction):
            return self.fraction(expr)
        if isinstance(expr, Radical):
            return self.radical(expr)
        if isinstance(expr, Delimited):
            return self.delimited(expr)
        if isinstance(expr, Matrix):
            return self.matrix(expr)
        raise TypeError(f"Unsupported math expression {type(expr).__name__}")

    def symbol(self, expr: Symbol) -> Box:
        value = symbol_text(expr)
        if expr.kind == "large" and self.display:
            run = self.metrics.vertical(
                value, self.metrics.constant(C.DISPLAY_OPERATOR_MIN_HEIGHT)
            )
            dy = (run.ascent - run.descent) / 2 - self.axis
            return Box(
                run.width,
                run.ascent - dy,
                run.descent + dy,
                glyphs=run.shifted(0, dy),
                italic=run.italic,
            )
        run = self.metrics.shape(value)
        return Box(
            run.width,
            max(0.0, run.ascent),
            max(0.0, run.descent),
            glyphs=run.glyphs,
            italic=run.italic,
        )

    def row(self, expr: Row) -> Box:
        # Spacing sees through names and nested rows. Rebuild the same
        # hierarchy of boxes so anchors and styles still address the tree.
        kinds = [kind for _, _, kind in row_atoms(expr)]
        gaps = iter(
            _gap(kinds[i - 1], kind) * self.em / 18 if i and not self.level else 0.0
            for i, kind in enumerate(kinds)
        )

        def group(item: MathExpr) -> tuple[float, Box]:
            if not isinstance(item, (Row, Named)):
                return next(gaps), self.layout(item)
            leading = pen = 0.0
            placed: list[Positioned] = []
            for child in item.children:
                gap, box = group(child)
                if placed:
                    pen += gap
                else:
                    leading = gap
                placed.append(box.at(pen))
                pen += box.width
            return leading, Box.enclose(pen, *placed)

        return group(expr)[1]

    def fraction(self, expr: Fraction) -> Box:
        style = replace(self, display=False) if self.display else self.script
        numerator = style.layout(expr.numerator)
        denominator = style.layout(expr.denominator)
        c = self.metrics.constant
        thickness = c(C.FRACTION_RULE_THICKNESS)
        width = max(numerator.width, denominator.width) + 0.2 * self.em
        top = -self.axis - thickness / 2
        above = max(
            c(
                C.FRACTION_NUMERATOR_DISPLAY_STYLE_SHIFT_UP
                if self.display
                else C.FRACTION_NUMERATOR_SHIFT_UP
            ),
            numerator.descent
            - top
            + c(
                C.FRACTION_NUM_DISPLAY_STYLE_GAP_MIN
                if self.display
                else C.FRACTION_NUMERATOR_GAP_MIN
            ),
        )
        below = max(
            c(
                C.FRACTION_DENOMINATOR_DISPLAY_STYLE_SHIFT_DOWN
                if self.display
                else C.FRACTION_DENOMINATOR_SHIFT_DOWN
            ),
            denominator.ascent
            + top
            + thickness
            + c(
                C.FRACTION_DENOM_DISPLAY_STYLE_GAP_MIN
                if self.display
                else C.FRACTION_DENOMINATOR_GAP_MIN
            ),
        )
        box = Box.enclose(
            width,
            numerator.at((width - numerator.width) / 2, -above),
            denominator.at((width - denominator.width) / 2, below),
        )
        return replace(box, rules=(Rule(0, top, width, thickness),))

    def scripts(self, expr: Script) -> Box:
        style = self.script
        base = self.layout(expr.base)
        sub = style.layout(expr.lower) if expr.lower else None
        sup = style.layout(expr.upper) if expr.upper else None
        nucleus = unwrapped(expr.base)
        if uses_limits(nucleus, self.display):
            return self.limits(base, sub, sup)
        c = self.metrics.constant
        down = up = 0.0
        if sub:
            down = max(c(C.SUBSCRIPT_SHIFT_DOWN), sub.ascent - c(C.SUBSCRIPT_TOP_MAX))
            if not isinstance(nucleus, Symbol) or nucleus.kind == "large":
                down = max(down, base.descent + c(C.SUBSCRIPT_BASELINE_DROP_MIN))
        if sup:
            up = max(
                c(C.SUPERSCRIPT_SHIFT_UP), sup.descent + c(C.SUPERSCRIPT_BOTTOM_MIN)
            )
            if not isinstance(nucleus, Symbol) or nucleus.kind == "large":
                up = max(up, base.ascent - c(C.SUPERSCRIPT_BASELINE_DROP_MAX))
        if sub and sup:
            down = max(
                down, sup.descent + sub.ascent + c(C.SUB_SUPERSCRIPT_GAP_MIN) - up
            )
        # A slanted integral's advance already reaches its upper tip.
        # Tuck the lower limit underneath instead of adding that slant twice.
        large = isinstance(nucleus, Symbol) and nucleus.kind == "large"
        attach = max(0.0, base.width - base.italic) if large else base.width
        parts = [base.at()]
        if sub:
            parts.append(sub.at(attach, down))
        if sup:
            parts.append(sup.at(attach + base.italic, -up))
        width = max(p.x + p.box.width for p in parts) + c(C.SPACE_AFTER_SCRIPT)
        return Box.enclose(width, *parts)

    def limits(self, base: Box, sub: Box | None, sup: Box | None) -> Box:
        c = self.metrics.constant
        width = max(b.width for b in (base, sub, sup) if b)
        parts = [base.at((width - base.width) / 2)]
        if sub:
            down = max(
                c(C.LOWER_LIMIT_BASELINE_DROP_MIN),
                base.descent + c(C.LOWER_LIMIT_GAP_MIN) + sub.ascent,
            )
            parts.append(sub.at((width - sub.width) / 2, down))
        if sup:
            up = max(
                c(C.UPPER_LIMIT_BASELINE_RISE_MIN),
                base.ascent + c(C.UPPER_LIMIT_GAP_MIN) + sup.descent,
            )
            parts.append(sup.at((width - sup.width) / 2, -up))
        return Box.enclose(width, *parts)

    def radical(self, expr: Radical) -> Box:
        body = self.layout(expr.body)
        c = self.metrics.constant
        gap = c(
            C.RADICAL_DISPLAY_STYLE_VERTICAL_GAP
            if self.display
            else C.RADICAL_VERTICAL_GAP
        )
        rule = c(C.RADICAL_RULE_THICKNESS)
        minimum = body.height + rule + gap
        sign = self.metrics.vertical("√", minimum)
        # Divide the additional height of the next larger variant between
        # the gap under the bar and the depth of the check mark.
        top = -body.ascent - gap - rule - (sign.height - minimum) / 2
        bottom = top + sign.height
        left = 0.0
        index: tuple[Positioned, ...] = ()
        if expr.degree is not None:
            degree = self.script.script.layout(expr.degree)
            before = c(C.RADICAL_KERN_BEFORE_DEGREE)
            left = max(0.0, before + degree.width + c(C.RADICAL_KERN_AFTER_DEGREE))
            y = bottom - sign.height * self.metrics.percent(
                C.RADICAL_DEGREE_BOTTOM_RAISE_PERCENT
            )
            index = (degree.at(before, y - degree.descent),)
        start = left + sign.width
        width = start + body.width + 0.06 * self.em
        box = Box.enclose(width, body.at(start), *index)
        return replace(
            box,
            ascent=max(box.ascent, -top + c(C.RADICAL_EXTRA_ASCENDER)),
            descent=max(box.descent, bottom),
            glyphs=sign.shifted(left, top + sign.ascent),
            rules=(Rule(start - rule, top, width - start + rule, rule),),
        )

    def delimited(self, expr: Delimited) -> Box:
        body = self.layout(expr.body)
        target = 1.9 * max(body.ascent - self.axis, body.descent + self.axis)
        pen = 0.0
        above, below = body.ascent, body.descent
        glyphs: list[Glyph] = []
        start = 0.0
        for i, char in enumerate((expr.left, expr.right)):
            if i:
                start = pen
                pen += body.width
            if not char:
                continue
            run = self.metrics.vertical(char, target)
            dy = (run.ascent - run.descent) / 2 - self.axis
            glyphs.extend(run.shifted(pen, dy))
            above = max(above, run.ascent - dy)
            below = max(below, run.descent + dy)
            pen += run.width
        return Box(pen, above, below, (body.at(start),), tuple(glyphs))

    def matrix(self, expr: Matrix) -> Box:
        style = replace(self, display=False)
        rows = [[style.layout(item) for item in row] for row in expr.rows]
        widths = [max(box.width for box in column) for column in zip(*rows)]
        hgap = self.em
        vgap = 0.32 * self.em
        width = sum(widths) + (len(widths) - 1) * hgap
        y = 0.0
        cells = []
        for row in rows:
            y += max(0.68 * self.em, *(cell.ascent for cell in row))
            x = 0.0
            for cell, w in zip(row, widths):
                cells.append(cell.at(x + (w - cell.width) / 2, y))
                x += w + hgap
            y += max(0.18 * self.em, *(cell.descent for cell in row)) + vgap
        height = y - vgap
        baseline = height / 2 + self.axis
        return Box(
            width,
            baseline,
            height - baseline,
            tuple(replace(cell, y=cell.y - baseline) for cell in cells),
        )
