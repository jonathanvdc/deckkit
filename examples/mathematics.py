"""Think in squares, an eight-slide talk built with DeckKit.

Run `python -m examples.mathematics` from the repository root.
Start with mathematics_deck() for the running order, Expand for moving
terms, discriminant() for a label attached to a formula, or Integral
for a diagram and equation computed from the same samples.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from enum import auto
from fractions import Fraction
from pathlib import Path

from deckkit import Deck
from deckkit.animation import (
    Animation,
    FallbackPolicy,
    SlideTimeline,
    StepEnum,
    Transition,
)
from deckkit.annotations import Anchor, Annotated, Beside, Label
from deckkit.backends import pptx, svg
from deckkit.canvas import (
    CanvasContext,
    CanvasScene,
    CanvasSize,
    ClosePath,
    Ellipse,
    Line,
    LineTo,
    MoveTo,
    QuadraticTo,
    Rect,
    Stroke,
)
from deckkit.canvas import Path as Curve
from deckkit.geometry import Bounds, Point, RelativePoint
from deckkit.math import Delimited, MathExpr, Matrix, Row, Symbol, parse_math
from deckkit.math import Fraction as MathFraction
from deckkit.themes import Color
from deckkit.units import pt
from deckkit.views import (
    AlignedMath,
    Canvas,
    Code,
    Context,
    Highlight,
    HStack,
    Inline,
    InlineContent,
    Math,
    MathEvolution,
    MathSelection,
    Rectangle,
    Slide,
    Text,
    TextSpan,
    View,
    VStack,
    ZStack,
)

PAPER = Color("#FAF7EF")
INK = Color("#103B36")
MUTED = Color("#42635D")
TEAL = Color("#00776B")
MINT = Color("#B9E7CF")
GOLD = Color("#FFCA58")
CLAY = Color("#AE4124")
PEACH = Color("#FFB088")
RULE = Color("#BDCEC3")
LEFT = RelativePoint.left


def words(
    *parts: str | TextSpan | InlineContent,
    size: float = 22,
    color: Color = INK,
    bold: bool = False,
) -> View:
    return (
        Text.compose(*parts)
        .font(size=pt(size), weight="bold" if bold else "regular")
        .foreground_style(color)
    )


def at(
    view: View, x: float, y: float, anchor: RelativePoint = RelativePoint.center
) -> View:
    return view.position(x=pt(x), y=pt(y), anchor=anchor)


def box(width: float, height: float, color: Color) -> View:
    return Rectangle(fill=color).frame(width=pt(width), height=pt(height))


def page(
    number: int, topic: str, title: str, *content: View, dark: bool = False
) -> View:
    ink, paper, accent = (PAPER, INK, GOLD) if dark else (INK, PAPER, TEAL)
    return (
        ZStack(
            at(box(960, 540, paper), 0, 0, RelativePoint.top_left),
            at(
                words("DECKKIT    /    MATHEMATICS", size=14, color=accent, bold=True),
                54,
                36,
                LEFT,
            ),
            at(
                words(
                    f"{topic.upper()}     /     {number:02}",
                    size=14,
                    color=accent,
                    bold=True,
                ),
                906,
                36,
                RelativePoint.right,
            ),
            at(box(852, 1, MUTED if dark else RULE), 480, 61),
            at(words(title, size=40, color=ink, bold=True), 52, 105, LEFT)
            if title
            else None,
            *content,
            alignment=RelativePoint.top_left,
        )
        .frame(width=pt(960), height=pt(540))
        .foreground_style(ink)
    )


def mosaic(
    palette: tuple[Color, ...], tile: int, *, label_borders: bool = False
) -> View:
    """Tiles keep their coordinates as each successive L-shaped border appears."""

    def cell(i: int, j: int) -> View:
        layer = max(i, j)
        square = box(tile, tile, palette[layer])
        if label_borders and i == j:
            # Count each L at its corner, including the shared corner once.
            color = PAPER if layer == len(palette) - 1 else INK
            square = square.overlay(
                words(str(2 * layer + 1), size=24, color=color, bold=True)
            )
        return square.key(f"tile-{i}-{j}").transition(Transition.fade())

    n = len(palette)
    return VStack(
        *(
            HStack(*(cell(i, j) for j in range(n)), spacing=pt(4))
            for i in reversed(range(n))
        ),
        spacing=pt(4),
    )


def cover() -> Slide:
    return Slide(
        page(
            1,
            "Geometry",
            "",
            at(
                words("Think in\nsquares", size=85, color=PAPER, bold=True).font(
                    line_height=pt(84)
                ),
                48,
                226,
                LEFT,
            ),
            at(
                Math(r"1+3+5+\cdots+(2n-1)=n^2")
                .font(size=pt(28))
                .foreground_style(GOLD),
                54,
                374,
                LEFT,
            ),
            at(
                words("One shape, from counting to calculus.", size=21, color=MINT),
                54,
                443,
                LEFT,
            ),
            at(
                mosaic(
                    (GOLD, PEACH, PAPER, MINT, Color("#38B99A"), TEAL),
                    54,
                    label_borders=True,
                ),
                727,
                296,
            ),
            dark=True,
        ),
        notes=(
            "Start at the gold tile in the lower left. Each number counts the tiles of "
            "its color. Ask how many more tiles the next border would need. A seventh "
            "row and column would add thirteen."
        ),
    ).key("cover")


class Side(StepEnum):
    THREE = 3
    FOUR = 4
    FIVE = 5


def swatch(color: Color) -> Inline:
    return Inline(
        box(14, 14, color).alignment_guide("first_baseline", lambda _: pt(14))
    )


class Borders(Slide):
    def timeline(self) -> SlideTimeline:
        return Side.timeline()

    def body(self, context: Context) -> View:
        n = Side.current(context.state).value
        border = 2 * n - 1
        formula = Math(f"{n}^2 - {n - 1}^2 = {border}").highlight(
            str(border), background=GOLD, padding=pt(5)
        )
        return page(
            2,
            "Counting",
            "Why does each border add an odd number?",
            at(
                mosaic((TEAL,) * (n - 1) + (GOLD,), 54),
                68,
                454,
                RelativePoint.bottom_left,
            ),
            at(
                VStack(
                    words(
                        swatch(TEAL),
                        "  Start with ",
                        Math(f"{n - 1}^2"),
                        " tiles of 1 cm",
                        TextSpan.superscript("2"),
                        " each.",
                    ),
                    words(
                        swatch(GOLD),
                        "  Add ",
                        str(n),
                        " along the top and ",
                        str(n - 1),
                        " on the right.",
                    ),
                    formula.font(size=pt(45)).key("border"),
                    box(432, 1, RULE),
                    words("For side length ", Math("n"), ", the border adds"),
                    Math("n+(n-1)=2n-1").font(size=pt(29)).foreground_style(TEAL),
                    spacing=pt(17),
                    alignment="leading",
                ),
                426,
                305,
                LEFT,
            ),
        )


def odd_sum() -> Slide:
    proof = AlignedMath(
        r"S_n &= \sum_{k=1}^n (2k-1)",
        r"&= \sum_{k=1}^n \left(k^2-(k-1)^2\right)",
        r"&= n^2 - 0^2",
        r"&= n^2",
        vertical_spacing=pt(17),
        horizontal_spacing=pt(9),
    ).font(size=pt(30))
    # An interior square occurs first with a plus sign, then with a minus.
    example = Math("(1-0)+(4-1)+(9-4)+(16-9)")
    for term, color in (("1", CLAY), ("4", TEAL), ("9", CLAY)):
        example = example.style(
            MathSelection.expression(term, occurrence="all"), foreground=color
        )
    return Slide(
        page(
            3,
            "Series",
            "Only the last square survives",
            at(proof, 253, 311),
            at(box(1, 294, RULE), 474, 314),
            at(
                VStack(
                    words(
                        "For ",
                        Math("n=4"),
                        ", the middle terms cancel.",
                        size=23,
                        bold=True,
                    ),
                    example.font(size=pt(23)),
                    Math(r"1+3+5+7=16").font(size=pt(31)).foreground_style(TEAL),
                    box(370, 1, RULE),
                    words("THE SAME SUM IN PYTHON", size=15, color=MUTED, bold=True),
                    Code("n = 4\nsum(range(1, 2 * n, 2))").font(size=pt(19)),
                    words(
                        "S",
                        TextSpan.subscript("n"),
                        " counts the tiles in all ",
                        Math("n"),
                        " borders.",
                        size=20,
                    ),
                    alignment="leading",
                    spacing=pt(18),
                ),
                520,
                311,
                LEFT,
            ),
        ),
        notes=(
            "Write out the first four differences of squares. Every interior square "
            "occurs once with each sign. In the example, pair each colored number with "
            "its negative. The only terms left are sixteen and zero. The argument works "
            "for any positive integer n."
        ),
    ).key("series")


class Expansion(StepEnum):
    PIECES = auto()
    FACTOR = auto()
    COLLECT = auto()


# Keep the corner attached to the changing right edge of the two strips.
EXPANSION = MathEvolution(
    {
        Expansion.PIECES: r"x^2+\term{strips}{3x+3x}+\term{corner}{9}",
        Expansion.FACTOR: r"x^2+\term{strips}{(3+3)x}+\term{corner}{9}",
        Expansion.COLLECT: r"x^2+\term{strips}{6x}+\term{corner}{9}",
    }
)


def partition(*, missing: bool = False) -> View:
    """Reuse the same four regions for expansion and completing the square."""

    def region(value: str, w: int, h: int, fill: Color, color: Color) -> View:
        return (
            Math(value)
            .font(size=pt(31))
            .foreground_style(color)
            .frame(width=pt(w), height=pt(h))
            .background(Rectangle(fill=fill))
        )

    corner = (
        words("?", size=33, color=CLAY, bold=True)
        .frame(width=pt(81), height=pt(81))
        .background(
            Rectangle(fill_opacity=0, stroke=Stroke(CLAY, pt(2), dash=(pt(5), pt(4))))
        )
        if missing
        else region("9", 81, 81, PEACH, CLAY)
    )
    return VStack(
        HStack(
            region("3x", 189, 81, MINT, TEAL),
            corner.key("corner").transition(Transition.fade()),
            spacing=pt(4),
        ),
        HStack(
            region("x^2", 189, 189, INK, PAPER),
            region("3x", 81, 189, MINT, TEAL),
            spacing=pt(4),
        ),
        spacing=pt(4),
    )


class Expand(Slide):
    def timeline(self) -> SlideTimeline:
        return Expansion.timeline()

    def body(self, context: Context) -> View:
        step = Expansion.current(context.state)
        description = {
            Expansion.PIECES: "Add the areas of the four pieces.",
            Expansion.FACTOR: "Factor out the length the two strips share.",
            Expansion.COLLECT: "The two widths add up to 6.",
        }
        strips = MathSelection.term("strips")
        area = (
            EXPANSION.at(
                step,
                reserve="both",
                alignment=LEFT,
                vertical_alignment="first_baseline",
            )
            .style(MathSelection.term("corner"), foreground=CLAY)
            .style(strips, foreground=TEAL)
        )
        if step is not Expansion.PIECES:
            area = area.decorate(strips, Highlight(MINT, padding=pt(4)))

        return page(
            4,
            "Algebra",
            "Cut a square into four pieces",
            at(partition(), 216, 310),
            at(
                words("Each side has length ", Math("x+3"), ".", size=24),
                428,
                202,
                LEFT,
            ),
            at(
                words(
                    "Two strips of area ",
                    Math("3x"),
                    " meet a corner of area ",
                    Math("9"),
                    ".",
                ),
                428,
                248,
                LEFT,
            ),
            at(
                HStack(
                    Math("(x+3)^2="),
                    area.key("area"),
                    spacing=pt(10),
                    alignment="first_baseline",
                ).font(size=pt(34)),
                428,
                318,
                LEFT,
            ),
            at(box(452, 1, RULE), 428, 369, LEFT),
            at(words(description[step], size=21, color=MUTED), 428, 411, LEFT),
        )


class Completion(StepEnum):
    MISSING = auto()
    FILLED = auto()


class Complete(Slide):
    def timeline(self) -> SlideTimeline:
        return Completion.timeline()

    def body(self, context: Context) -> View:
        missing = Completion.current(context.state) is Completion.MISSING

        def add_corner(expr: str) -> Math:
            return Math(expr).highlight("9", background=PEACH, padding=pt(3))

        solution = AlignedMath(
            (add_corner("x^2+6x+9"), add_corner("=7+9")),
            "(x+3)^2 &= 16",
            r"x+3 &= \pm 4",
            r"x &= -7 \quad \text{or} \quad x=1",
            horizontal_spacing=pt(10),
            vertical_spacing=pt(16),
        ).font(size=pt(30))
        return page(
            5,
            "Algebra",
            "Fill in the missing corner",
            at(partition(missing=missing), 216, 310),
            at(
                words("Solve ", Math("x^2+6x=7"), ".", size=27, bold=True),
                426,
                184,
                LEFT,
            ),
            at(box(455, 1, RULE), 426, 218, LEFT),
            at(
                VStack(
                    words(
                        "Split ", Math("6x"), " into two strips of width 3.", size=23
                    ),
                    Math(r"\left(\frac{6}{2}\right)^2=9")
                    .font(size=pt(36))
                    .foreground_style(CLAY),
                    words("Add 9 to both sides to complete the square.", size=21),
                    alignment="leading",
                    spacing=pt(17),
                ),
                426,
                350,
                LEFT,
            )
            if missing
            else at(solution, 647, 350),
        )


def parabola(offset: int) -> View:
    """Draw the exact quadratic segment and mark its real zeros."""

    def render(context: CanvasContext, size: CanvasSize) -> CanvasScene:
        mid = size.width.points / 2
        radius = mid - 10
        axis = 85
        vertex = axis + offset
        depth = 58
        curve = Curve(
            (
                MoveTo(Point(pt(10), pt(vertex - depth))),
                QuadraticTo(
                    Point(pt(mid), pt(vertex + depth)),
                    Point(pt(mid + radius), pt(vertex - depth)),
                ),
            ),
            stroke=Stroke(MINT, pt(3)),
        )
        roots: tuple[float, ...] = ()
        if offset >= 0:
            d = radius * (offset / depth) ** 0.5
            roots = (mid - d, mid + d) if d else (mid,)
        return CanvasScene(
            Line(
                Point(pt(0), pt(axis)),
                Point(size.width, pt(axis)),
                Stroke(PAPER, pt(1)),
            ),
            curve,
            *(
                Ellipse(Bounds(pt(x - 5), pt(axis - 5), pt(10), pt(10)), fill=GOLD)
                for x in roots
            ),
        )

    return Canvas(render).frame(width=pt(190), height=pt(118))


def discriminant() -> Slide:
    formula = (
        Math(r"x=\frac{-b\pm\sqrt{b^2-4ac}}{2a}")
        .style("b^2-4ac", foreground=GOLD, key="discriminant")
        .font(size=pt(44))
        .key("formula")
    )
    callout = Annotated(
        formula,
        Label(
            Anchor(
                "formula", RelativePoint.right, exported="discriminant", offset_x=pt(9)
            ),
            words(
                "Discriminant  ", Math(r"\Delta"), size=21, color=GOLD, bold=True
            ).padding(pt(7)),
            placement=Beside("right", gap=pt(48)),
            leader=Stroke(GOLD, pt(1.5)),
            key="label",
        ),
    )
    return Slide(
        page(
            6,
            "Roots",
            "How many real roots?",
            at(
                words(Math(r"ax^2+bx+c=0,\quad a\ne 0"), size=23, color=MINT),
                906,
                105,
                RelativePoint.right,
            ),
            at(callout, 480, 212),
            *(
                at(
                    VStack(
                        parabola(offset),
                        Math(r"\Delta" + op + "0")
                        .font(size=pt(24))
                        .foreground_style(GOLD),
                        words(label, size=19, color=PAPER),
                        alignment="center",
                        spacing=pt(6),
                    ),
                    x,
                    399,
                )
                for x, op, offset, label in (
                    (195, ">", 20, "Two distinct roots"),
                    (480, "=", 0, "One repeated root"),
                    (765, "<", -20, "No real roots"),
                )
            ),
            dark=True,
        ),
        notes=(
            "Completing the square works for every real quadratic with a nonzero "
            "leading coefficient. The sign under the radical tells us whether the graph "
            "crosses the axis twice, touches it once or misses it."
        ),
    ).key("roots")


class Shear(StepEnum):
    SQUARE = Fraction(0)
    QUARTER = Fraction(1, 4)
    HALF = Fraction(1, 2)


def shear(amount: float) -> View:
    """Apply the same linear map to the boundary and every grid segment."""

    def render(context: CanvasContext, size: CanvasSize) -> CanvasScene:
        side = size.height.points - 8

        def corner(x: float, y: float) -> Point:
            return Point(pt(4 + side * (x + amount * y)), pt(4 + side * (1 - y)))

        outline = Curve(
            (
                MoveTo(corner(0, 0)),
                LineTo(corner(1, 0)),
                LineTo(corner(1, 1)),
                LineTo(corner(0, 1)),
                ClosePath(),
            ),
            fill=TEAL,
            stroke=None,
        )
        grid = Stroke(PAPER, pt(2))
        cuts = (0.25, 0.5, 0.75)
        return CanvasScene(
            Rect(
                Bounds(pt(4), pt(4), pt(side), pt(side)),
                fill=MINT,
                fill_opacity=0.3,
                stroke=Stroke(MUTED, pt(1.5), dash=(pt(5), pt(4))),
            ),
            outline,
            *(Line(corner(t, 0), corner(t, 1), grid) for t in cuts),
            *(Line(corner(0, t), corner(1, t), grid) for t in cuts),
            Line(corner(0, 1), corner(1, 1), Stroke(CLAY, pt(6)), key="top"),
        )

    return (
        Canvas(render)
        .frame(width=pt(338), height=pt(228))
        .animation(Animation.smooth(fallback=FallbackPolicy.CROSSFADE))
        .key("shear")
    )


class Determinant(Slide):
    def timeline(self) -> SlideTimeline:
        return Shear.timeline()

    def body(self, context: Context) -> View:
        # Use the exact same rational number for the matrix and the picture.
        amount: Fraction = Shear.current(context.state).value

        # A named fraction can be reused in several expressions. Each copy
        # has its own measured anchor for labels or emphasis.
        value: MathExpr = Symbol(str(amount.numerator))
        if amount.denominator != 1:
            value = MathFraction(value, Symbol(str(amount.denominator)))
        shift = value.key("shift")
        one, zero = Symbol("1"), Symbol("0")
        entries = Matrix([[one, shift], [zero, one]])

        def marked(*parts: MathExpr) -> Math:
            return Math(Row(*parts)).style(MathSelection.term("shift"), foreground=CLAY)

        matrix = marked(parse_math("A="), Delimited(entries, "[", "]"))
        area = marked(parse_math(r"\det(A)=1\cdot1-"), shift, parse_math(r"\cdot0=1"))
        labeled = Annotated(
            matrix.font(size=pt(34)).key("matrix"),
            Label(
                Anchor(
                    "matrix", RelativePoint.right, exported="shift", offset_x=pt(20)
                ),
                words("Top edge shift", size=19, color=CLAY, bold=True).padding(pt(7)),
                placement=Beside("right", gap=pt(48)),
                leader=Stroke(CLAY, pt(1.5)),
            ),
        )

        return page(
            7,
            "Matrices",
            "Slide the top edge and keep the area",
            at(shear(float(amount)), 60, 297, LEFT),
            at(labeled, 477, 231, LEFT),
            at(area.font(size=pt(30)), 477, 361, LEFT),
            at(box(852, 1, RULE), 480, 445),
            at(
                words(
                    "Every horizontal slice keeps its length. The height stays at one.",
                    size=22,
                    bold=True,
                ),
                54,
                478,
                LEFT,
            ),
        )


class Strips(StepEnum):
    FOUR = 4
    EIGHT = 8
    SIXTEEN = 16
    LIMIT = None


def upper_sum(heights: tuple[float, ...]) -> View:
    """Gold marks the part of each right-endpoint rectangle above the curve."""

    def render(context: CanvasContext, size: CanvasSize) -> CanvasScene:
        origin = pt(4)
        side = size.width - origin * 2

        def point(x: float, y: float) -> Point:
            return Point(origin + side * x, origin + side * (1 - y))

        bars: list[Rect] = []
        dividers: list[Line] = []
        n = len(heights)
        for i, height in enumerate(heights):
            x = i / n
            bars.append(
                Rect(
                    Bounds(
                        origin + side * x,
                        origin + side * (1 - height),
                        side / n,
                        side * height,
                    ),
                    fill=GOLD,
                )
            )
            if i:
                dividers.append(
                    Line(point(x, 0), point(x, height), Stroke(INK, pt(1.5)))
                )

        # With this control point the Bézier parameterization is exactly (t, t²).
        curve = (MoveTo(point(0, 0)), QuadraticTo(point(0.5, 0), point(1, 1)))
        return CanvasScene(
            *bars,
            Curve((*curve, LineTo(point(1, 0)), ClosePath()), fill=TEAL, stroke=None),
            *dividers,
            Rect(
                Bounds(origin, origin, side, side),
                fill_opacity=0,
                stroke=Stroke(MINT, pt(1.5)),
            ),
            Curve(curve, stroke=Stroke(PAPER, pt(3))),
        )

    return Canvas(render).frame(width=pt(288), height=pt(288)).key("unit-square")


def estimate(heights: tuple[float, ...]) -> View:
    n = len(heights)
    value = sum(heights) / n
    return VStack(
        words(
            "Use ",
            str(n),
            " rectangles of equal width.",
            size=24,
            color=PAPER,
            bold=True,
        ),
        Math(r"U_n=\frac{1}{n}\sum_{k=1}^n \left(\frac{k}{n}\right)^2").font(
            size=pt(34)
        ),
        Math(rf"U_{{{n}}}\approx {value:.4f}").font(size=pt(33)).foreground_style(GOLD),
        box(444, 1, MUTED),
        words(
            swatch(GOLD),
            "  The right endpoint overestimates the area.",
            color=PAPER,
            size=20,
        ),
        alignment="leading",
        spacing=pt(20),
    )


def exact_area() -> View:
    return VStack(
        AlignedMath(
            r"\lim_{n\to\infty} U_n &= \int_0^1 x^2\,dx",
            r"&= \left[\frac{x^3}{3}\right]_0^1",
            (None, Math(r"=\frac{1}{3}").foreground_style(GOLD)),
            vertical_spacing=pt(9),
        ).font(size=pt(32)),
        words("The curve cuts off a third of the unit square.", color=MINT, size=22),
        alignment="leading",
        spacing=pt(18),
    )


class Integral(Slide):
    def timeline(self) -> SlideTimeline:
        return Strips.timeline()

    def body(self, context: Context) -> View:
        n = Strips.current(context.state).value
        # The drawn rectangles and the numerical estimate share one sample.
        heights = tuple((k / n) ** 2 for k in range(1, n + 1)) if n else ()
        return page(
            8,
            "Calculus",
            "How much area lies under the curve?",
            at(upper_sum(heights), 215, 309),
            at(Math("0").font(size=pt(17)), 67, 463),
            at(Math("1").font(size=pt(17)), 355, 465),
            at(Math("1").font(size=pt(17)), 60, 169),
            at(Math("y=x^2").font(size=pt(27)), 141, 215),
            at(estimate(heights) if heights else exact_area(), 428, 310, LEFT),
            dark=True,
        )


def mathematics_deck() -> Deck:
    return Deck(
        [
            cover(),
            Borders(
                notes=(
                    "Count the gold tiles. The top row includes the corner, so the "
                    "right column needs one fewer tile. Advance twice to see the border "
                    "grow from five to seven to nine tiles."
                ),
            ).key("borders"),
            odd_sum(),
            Expand(
                notes=(
                    "Read the four areas from the picture. Advance to factor the common "
                    "length out of the two strip areas. Advance again to add their "
                    "widths. Ask what happens if the corner is missing."
                ),
            ).key("expand"),
            Complete(
                notes=(
                    "Turn the previous identity around. Each strip has width three, so "
                    "the missing corner has area nine. Advance to add nine to both "
                    "sides. The diagram motivates the identity for positive lengths. "
                    "The algebra also gives a negative solution."
                ),
            ).key("complete"),
            discriminant(),
            Determinant(
                notes=(
                    "Return to a unit square. The orange matrix entry tells us how far "
                    "to slide its top edge. Advance twice, first by a quarter of a unit "
                    "and then to half a unit. The base stays put. Each of the sixteen "
                    "cells keeps its area."
                ),
            ).key("determinant"),
            Integral(
                notes=(
                    "Return to the unit square and draw y = x². Each rectangle reaches "
                    "the curve at its right edge. Advance from four strips to eight and "
                    "then sixteen. Watch the gold excess shrink. Advance once more to "
                    "evaluate the integral. We started by counting whole squares and "
                    "ended by measuring a fraction of one."
                ),
            ).key("integral"),
        ]
    )


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Build Think in squares as an animated deck, a handout and SVG previews."
    )
    parser.add_argument(
        "-o",
        "--output-dir",
        type=Path,
        default=Path("output"),
        help="Where to write the presentation and previews (default: %(default)s)",
    )
    output = parser.parse_args(argv).output_dir

    report = mathematics_deck().inspect()
    if report.diagnostics:
        raise RuntimeError(report.diagnostics.summary())
    output.mkdir(parents=True, exist_ok=True)
    presentation = output / "mathematics.pptx"
    handout = output / "mathematics-handout.pptx"
    previews = output / "mathematics-states"
    pptx.render(report.compiled, presentation, embed_fonts=True)
    # Give readers without a slide show player a separate page per build.
    pptx.render(
        report.compiled.expanding_steps(),
        handout,
        embed_fonts=True,
    )
    svg.write_svgs(
        report.compiled,
        previews,
        all_states=True,
        embed_fonts=True,
    )
    print(
        f"Presentation  {presentation}\nHandout       {handout}\nSVG previews  {previews}"
    )


if __name__ == "__main__":
    main()
