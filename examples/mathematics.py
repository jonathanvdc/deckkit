"""Run python -m examples.mathematics to build the editable deck and SVG states."""

from __future__ import annotations

from enum import auto
from pathlib import Path

from deckkit import Deck
from deckkit.animation import SlideTimeline, StepEnum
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
from deckkit.math import Row, Script, Symbol, parse_math
from deckkit.themes import Color
from deckkit.units import pt
from deckkit.views import (
    AlignedMath,
    Canvas,
    Code,
    Context,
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


def mosaic(palette: tuple[Color, ...], side: float, gap: float = 4) -> View:
    """Tile the square in successive L-shaped strips of odd length."""
    n = len(palette)
    length = (side - (n - 1) * gap) / n
    return VStack(
        *(
            HStack(
                *(box(length, length, palette[max(i, j)]) for j in range(n)),
                spacing=pt(gap),
            )
            for i in reversed(range(n))
        ),
        spacing=pt(gap),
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
                mosaic((GOLD, PEACH, PAPER, MINT, Color("#38B99A"), TEAL), 348, 5),
                727,
                296,
            ),
            dark=True,
        ),
        notes="Start in the lower left corner. Each new color adds a row and a column. The cover uses native rectangles and one editable equation.",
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
            at(mosaic((TEAL,) * (n - 1) + (GOLD,), 290), 210, 304),
            at(
                VStack(
                    words(swatch(TEAL), "  Start with ", Math(f"{n - 1}^2"), " tiles."),
                    words(
                        swatch(GOLD),
                        "  Add ",
                        str(n),
                        " along the top and ",
                        str(n - 1),
                        " on the right.",
                    ),
                    formula.font(size=pt(45)).key("border"),
                    words(
                        "Each tile covers 1 cm",
                        TextSpan.superscript("2"),
                        ".",
                        size=20,
                        color=MUTED,
                    ),
                    spacing=pt(29),
                    alignment="leading",
                ),
                426,
                305,
                LEFT,
            ),
        )


def odd_sum() -> Slide:
    k = Symbol("k")
    total = Script(
        Symbol("∑"), lower=Row(k, Symbol("="), Symbol("1")), upper=Symbol("n")
    )
    series = Row(total, parse_math("(2k-1)"))
    proof = AlignedMath(
        ("S_n", Row(Symbol("="), series)),
        r"&= \sum_{k=1}^n \left(k^2-(k-1)^2\right)",
        r"&= n^2 - 0^2",
        r"&= n^2",
        vertical_spacing=pt(17),
        horizontal_spacing=pt(9),
    ).font(size=pt(30))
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
                    Math(r"(1-0)+(4-1)+(9-4)+(16-9)").font(size=pt(21)),
                    Math(r"1+3+5+7=16").font(size=pt(31)).foreground_style(TEAL),
                    words("The same sum in Python", size=18, color=MUTED),
                    Code("n = 4\nsum(2 * k - 1 for k in range(1, n + 1))").font(
                        size=pt(15)
                    ),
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
        notes="Write out the first four differences of squares. Every interior square occurs once with each sign. The first line constructs a sum with typed expressions. The other rows use alignment stops.",
    ).key("series")


class Expansion(StepEnum):
    PIECES = auto()
    PAIR = auto()
    COLLECT = auto()


def expanded_area(source: str) -> Math:
    return (
        Math(source)
        .style(MathSelection.term("corner"), foreground=CLAY)
        .style(MathSelection.term("strip"), foreground=TEAL)
    )


EXPANSION = MathEvolution(
    {
        Expansion.PIECES: expanded_area(r"x^2+\term{corner}{9}+\term{strip}{3x}+3x"),
        Expansion.PAIR: expanded_area(r"x^2+\term{strip}{3x}+3x+\term{corner}{9}"),
        Expansion.COLLECT: expanded_area(r"x^2+\term{strip}{6x}+\term{corner}{9}"),
    }
)


def partition() -> View:
    def region(value: str, w: int, h: int, fill: Color, color: Color) -> View:
        return (
            Math(value)
            .font(size=pt(31))
            .foreground_style(color)
            .frame(width=pt(w), height=pt(h))
            .background(Rectangle(fill=fill))
        )

    return VStack(
        HStack(
            region("3x", 189, 81, MINT, TEAL),
            region("9", 81, 81, PEACH, CLAY),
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
            Expansion.PIECES: "The four pieces cover the whole square.",
            Expansion.PAIR: "Place the two equal strips side by side.",
            Expansion.COLLECT: "Combine the strips into one term.",
        }
        area = EXPANSION.at(step, axes="both", alignment=LEFT)
        if step is not Expansion.COLLECT:
            area = area.style(
                MathSelection.expression("3x", occurrence=2), foreground=TEAL
            )
        return page(
            4,
            "Algebra",
            "Cut a square into four pieces",
            at(partition(), 216, 310),
            at(words("SIDE LENGTH", size=15, color=MUTED, bold=True), 429, 196, LEFT),
            at(Math("x+3").font(size=pt(32)), 428, 234, LEFT),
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
            at(words(description[step], size=21, color=MUTED), 428, 416, LEFT),
        )


def complete() -> Slide:
    def add_nine(expr: str) -> Math:
        return Math(expr).highlight("9", background=GOLD, padding=pt(4))

    work = AlignedMath(
        "x^2+6x &= 7",
        (add_nine("x^2+6x+9"), add_nine("= 7+9")),
        "(x+3)^2 &= 16",
        r"x+3 &= \pm 4",
        r"x &= -3 \pm 4",
        horizontal_spacing=pt(10),
        vertical_spacing=pt(19),
    ).font(size=pt(31))
    return Slide(
        page(
            5,
            "Algebra",
            "Fill in the missing corner",
            at(work, 244, 307),
            at(box(1, 297, RULE), 478, 305),
            at(
                VStack(
                    words("How much should we add?", bold=True, size=24),
                    words(
                        "Halve the coefficient of ",
                        Math("x"),
                        ", then square it.",
                        size=21,
                    ),
                    Math(r"\left(\frac{6}{2}\right)^2=9")
                    .highlight("9", background=GOLD, padding=pt(4))
                    .font(size=pt(32)),
                    words("Add the same amount to both sides.", size=21),
                    Math(r"x \in \{-7, 1\}").font(size=pt(34)).foreground_style(TEAL),
                    alignment="leading",
                    spacing=pt(19),
                ),
                522,
                308,
                LEFT,
            ),
        ),
        notes="The missing corner has side length three. Add its area on both sides to preserve equality. The equals signs align because each row shares the same measured columns.",
    ).key("complete")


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
        notes="Look at the sign under the radical. The callout follows the selected subexpression, including when a different font size changes the formula's geometry. The curves are quadratic Bézier segments.",
    ).key("roots")


def shear(amount: float, color: Color) -> View:
    def render(context: CanvasContext, size: CanvasSize) -> CanvasScene:
        side = size.height.points - 8

        def corner(x: float, y: float) -> Point:
            return Point(pt(4 + side * (x + amount * y)), pt(4 + side * (1 - y)))

        commands = (
            MoveTo(corner(0, 0)),
            LineTo(corner(1, 0)),
            LineTo(corner(1, 1)),
            LineTo(corner(0, 1)),
            ClosePath(),
        )
        grid = Stroke(PAPER, pt(2))
        parts = [Line(corner(t, 0), corner(t, 1), grid) for t in (0.25, 0.5, 0.75)]
        parts.extend(Line(corner(0, t), corner(1, t), grid) for t in (0.25, 0.5, 0.75))
        return CanvasScene(Curve(commands, fill=color, stroke=None), *parts)

    return Canvas(render).frame(width=pt(8 + 148 * (1 + amount)), height=pt(156))


def determinant() -> Slide:
    return Slide(
        page(
            7,
            "Matrices",
            "Slide the top edge and keep the area",
            at(shear(0, TEAL), 137, 275),
            at(
                Math(r"A=\begin{bmatrix}1&\frac{1}{2}\\0&1\end{bmatrix}").font(
                    size=pt(29)
                ),
                326,
                242,
            ),
            at(Math(r"\rightarrow").font(size=pt(39)), 326, 321),
            at(shear(0.5, CLAY), 533, 275),
            at(
                AlignedMath(
                    r"\det(A)&=1\cdot1-\frac{1}{2}\cdot0",
                    r"&=1",
                    vertical_spacing=pt(9),
                ).font(size=pt(26)),
                795,
                275,
            ),
            at(box(852, 1, RULE), 480, 397),
            at(
                words(
                    "Each horizontal slice keeps its length, so the area stays at one square unit.",
                    size=23,
                    bold=True,
                ),
                55,
                443,
                LEFT,
            ),
        ),
        notes="The top edge moves half a unit to the right. All sixteen pieces keep their area. The shear matrix uses a nested fraction and stretchy square brackets.",
    ).key("determinant")


class Strips(StepEnum):
    FOUR = 4
    EIGHT = 8
    SIXTEEN = 16


def upper_sum(n: int) -> View:
    def render(context: CanvasContext, size: CanvasSize) -> CanvasScene:
        origin = pt(4)
        side = size.width - origin * 2
        width = side / n

        def point(x: float, y: float) -> Point:
            return Point(origin + side * x, origin + side * (1 - y))

        bars = []
        for k in range(1, n + 1):
            height = side * (k / n) ** 2
            bars.append(
                Rect(
                    Bounds(
                        origin + width * (k - 1), origin + side - height, width, height
                    ),
                    fill=MINT,
                    stroke=Stroke(TEAL, pt(1)),
                )
            )
        return CanvasScene(
            *bars,
            Line(point(0, 0), point(1, 0), Stroke(INK, pt(2))),
            Line(point(0, 0), point(0, 1), Stroke(INK, pt(2))),
            Curve(
                (MoveTo(point(0, 0)), QuadraticTo(point(0.5, 0), point(1, 1))),
                stroke=Stroke(CLAY, pt(4)),
            ),
        )

    return Canvas(render).frame(width=pt(270), height=pt(270))


class Integral(Slide):
    def timeline(self) -> SlideTimeline:
        return Strips.timeline()

    def body(self, context: Context) -> View:
        n = Strips.current(context.state).value
        estimate = sum(k * k for k in range(1, n + 1)) / n**3
        return page(
            8,
            "Calculus",
            "How much area lies under the curve?",
            at(upper_sum(n), 210, 298),
            at(Math("0").font(size=pt(16)), 74, 443),
            at(Math("1").font(size=pt(16)), 342, 443),
            at(Math("1").font(size=pt(16)), 64, 167),
            at(Math("y=x^2").font(size=pt(25)).foreground_style(CLAY), 141, 222),
            at(
                VStack(
                    words(
                        "Use the right edge of each strip for its height.",
                        size=20,
                        color=MUTED,
                    ),
                    Math(
                        r"U_n=\frac{1}{n}\sum_{k=1}^n \left(\frac{k}{n}\right)^2"
                    ).font(size=pt(31)),
                    words(
                        str(n),
                        " strips give ",
                        Math(f"U_{{{n}}}" + r"\approx" + f"{estimate:.4f}"),
                        ".",
                        size=22,
                        bold=True,
                    ),
                    box(409, 1, RULE),
                    Math(r"\lim_{n\to\infty} U_n = \int_0^1 x^2\,dx = \frac{1}{3}")
                    .font(size=pt(30))
                    .foreground_style(TEAL),
                    alignment="leading",
                    spacing=pt(20),
                ),
                425,
                315,
                LEFT,
            ),
        )


def mathematics_deck() -> Deck:
    return Deck(
        [
            cover(),
            Borders(
                notes="Advance twice to add a border. Count the upper right tile once. The legend swatches are ordinary views embedded on the text baseline."
            ).key("borders"),
            odd_sum(),
            Expand(
                notes="Advance to bring the strips together and once more to combine them. Named terms give the corner and the first strip stable identities."
            ).key("expand"),
            complete(),
            discriminant(),
            determinant(),
            Integral(
                notes="With four, eight and sixteen strips, the upper sums approach one third. Each advance recomputes the heights and the value from the same strip count."
            ).key("integral"),
        ]
    )


def main() -> None:
    report = mathematics_deck().inspect()
    if report.diagnostics:
        raise RuntimeError(report.diagnostics.summary())
    output = Path("output")
    output.mkdir(exist_ok=True)
    pptx.render(report.compiled, output / "mathematics.pptx", embed_fonts=True)
    # Give readers without a slide show player a separate page per build.
    pptx.render(
        report.compiled.expanding_steps(),
        output / "mathematics-handout.pptx",
        embed_fonts=True,
    )
    svg.write_svgs(
        report.compiled,
        output / "mathematics-states",
        all_states=True,
        embed_fonts=True,
    )


if __name__ == "__main__":
    main()
