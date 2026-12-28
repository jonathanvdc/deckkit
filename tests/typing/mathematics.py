"""Check the author-facing boundary between text, formulas and builds."""

from __future__ import annotations

from enum import auto

from typing_extensions import assert_type

from deckkit.animation import StepEnum
from deckkit.drawables import Drawable, DrawableMath, DrawableText
from deckkit.graphs import Graph
from deckkit.inspection import DrawingQuery, LayoutSnapshot, MathInspection, MathTerm
from deckkit.math import MathExpr, Named, Script, Symbol, TermChange, parse_math
from deckkit.themes import Color
from deckkit.units import pt
from deckkit.views import (
    AlignedMath,
    Highlight,
    Inline,
    Math,
    MathEvolution,
    MathSelection,
    Outline,
    SelectableText,
    Text,
    TextSpan,
)


class Area(StepEnum):
    PIECES = auto()
    COMBINED = auto()


def derivation(step: Area) -> None:
    square = Script(Symbol("x"), upper=Symbol("2"))
    assert_type(square.key("square"), Named)
    assert_type(parse_math("x^2"), MathExpr)
    strip = MathSelection.term("strip")
    total = Math(r"x^2+\term{strip}{6x}+9").style(strip, foreground=Color("#114466"))
    assert_type(total.anchor("corner", "9"), Math)
    assert_type(total.highlight(square, padding=pt(2)), Math)
    versions = MathEvolution(
        {Area.PIECES: r"x^2+\term{strip}{3x}+3x+9", Area.COMBINED: total}
    )
    assert_type(versions, MathEvolution[Area])
    assert_type(versions.compare(step).changes, tuple[TermChange, ...])
    area = versions.at(
        step, focus=strip, reserve="both", vertical_alignment="first_baseline"
    )
    assert_type(area, Math)
    assert_type(area.decorate(strip, Outline()), Math)
    assert_type(area.decorate(strip, Highlight()), Math)
    assert_type(AlignedMath("(x+3)^2 &= A", (None, "=", area)), AlignedMath)
    assert_type(area.as_inline(key="area"), Inline)
    assert_type(Text.compose("Area ", area).highlight("Area"), SelectableText)
    assert_type(Text.compose("cm", TextSpan.superscript("2")), Text)
    assert_type(Text.compose("A", TextSpan.subscript("n")), Text)
    versions.at("unknown")  # type: ignore[arg-type]
    MathSelection.expression(square, occurrence="last")  # type: ignore[arg-type]


def inspect_formula(layout: LayoutSnapshot) -> None:
    assert_type(layout.equations(), tuple[MathInspection, ...])
    formula = layout.math("area")
    assert_type(formula.term("strip"), MathTerm)
    assert_type(formula.select("3x"), tuple[MathTerm, ...])


def inspect_ink(query: DrawingQuery) -> None:
    assert_type(query.find(text="x^2"), Drawable)
    formula = query.find(text="x^2", drawable_type=DrawableMath)
    assert_type(formula.expression, MathExpr)
    assert_type(query.find_all(drawable_type=DrawableText), tuple[DrawableText, ...])


def shared_evolution_contract(step: Area, graph: Graph) -> None:
    from deckkit.evolution import Evolution
    from deckkit.graphs import GraphComparison, GraphEvolution
    from deckkit.math import MathComparison
    from deckkit.views import Code, CodeComparison, CodeDocument, CodeEvolution

    formulas: Evolution[Area, Math, Math, MathComparison] = MathEvolution({step: "x"})
    code: Evolution[Area, CodeDocument, Code, CodeComparison] = CodeEvolution.from_text(
        {step: "x"}
    )
    graphs: Evolution[Area, Graph, Graph, GraphComparison] = GraphEvolution(
        {step: graph}
    )
    assert_type(code.at(step), Code)
    assert_type(formulas.compare(step), MathComparison)
    assert_type(graphs.compare(step, since=step), GraphComparison)
