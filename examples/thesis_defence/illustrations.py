"""Editable spot illustrations. Each design uses a 160 × 140 drawing grid."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from deckkit.canvas import (
    CanvasElement,
    CanvasScene,
    ClosePath,
    CubicTo,
    Ellipse,
    Line,
    LineTo,
    MoveTo,
    Path,
    QuadraticTo,
    Rect,
    Stroke,
)
from deckkit.drawables import Bounds
from deckkit.geometry import Point, RelativePoint
from deckkit.themes import Color
from deckkit.units import pt
from deckkit.views import Canvas, View

from .style import BLUE, INK, MINT, MIST, PAPER, RED, TEAL, at, row, stage, symbol, text

GOLD = Color("#FFBA32")
HONEY = Color("#E78412")
STRAW = Color("#FFE085")
ICE = Color("#96DBF8")


@dataclass(frozen=True)
class _Artboard:
    """Keep strokes, text and anchors in the same proportions at each size."""

    scale: float

    def pt(self, n):
        return pt(n * self.scale)

    def point(self, x, y):
        return Point(self.pt(x), self.pt(y))

    def line(self, start, end, color=INK, width=4):
        return Line(
            self.point(*start),
            self.point(*end),
            Stroke(color, self.pt(width), line_cap="round"),
        )

    def dot(self, x, y, radius, color):
        return Ellipse(
            Bounds(
                self.pt(x - radius),
                self.pt(y - radius),
                self.pt(2 * radius),
                self.pt(2 * radius),
            ),
            fill=color,
            stroke=None,
        )

    def tile(self, x, y, w, h, color, radius=4):
        return Rect(
            Bounds(self.pt(x), self.pt(y), self.pt(w), self.pt(h)),
            fill=color,
            stroke=None,
            corner_radius=self.pt(radius),
        )

    def drawing(self, parts: Iterable[CanvasElement]) -> View:
        scene = CanvasScene(*parts)
        return Canvas(lambda context, size: scene).frame(
            width=self.pt(160), height=self.pt(140)
        )

    def caption(self, name, size, color, x, y):
        return at(
            symbol(name, size * self.scale, color), x * self.scale, y * self.scale
        )

    def stack(self, *parts):
        return stage(*parts, w=160 * self.scale, h=140 * self.scale)


def emblem(*pictures):
    """Repeat a section's illustrations in the margin of its worked examples."""
    return row(*(draw(scale=0.6) for draw in pictures), gap=14)


def haystack(*, scale=1, on_red=False, on_dark=False):
    """A needle with a loop of thread, repeated at the three breaks in the talk."""
    art = _Artboard(scale)
    p = art.point
    needle = PAPER if on_dark else INK
    thread = PAPER if on_red else RED

    def strands():
        yield Path(
            (
                MoveTo(p(6, 123)),
                CubicTo(p(34, 97), p(33, 49), p(71, 47)),
                CubicTo(p(107, 42), p(112, 100), p(145, 123)),
                ClosePath(),
            ),
            fill=GOLD,
            stroke=None,
        )
        yield Path(
            (
                MoveTo(p(95, 64)),
                CubicTo(p(99, 80), p(90, 112), p(51, 123)),
                LineTo(p(145, 123)),
                CubicTo(p(121, 105), p(112, 74), p(95, 64)),
                ClosePath(),
            ),
            fill=HONEY,
            stroke=None,
        )
        # The ends break the silhouette so the pile reads at thumbnail size.
        for x, y, dx, dy in (
            (8, 103, 28, -9),
            (17, 119, 17, -25),
            (22, 79, 31, 10),
            (35, 73, 16, -20),
            (51, 43, 21, 16),
            (60, 56, 16, -14),
            (75, 40, 9, 19),
            (98, 50, -4, 19),
            (113, 72, -6, 23),
            (137, 94, -24, 10),
            (124, 116, 21, -4),
        ):
            yield art.line((x, y), (x + dx, y + dy), GOLD, 5)
        for x, y, dx, dy in (
            (16, 114, 21, -14),
            (34, 111, 7, -12),
            (38, 86, 14, -20),
            (42, 119, 14, -12),
            (49, 93, 8, -12),
            (56, 66, 9, -11),
            (67, 74, 6, -18),
            (76, 113, 10, -10),
            (99, 94, 2, 12),
            (111, 102, 14, 13),
            (86, 63, 7, 10),
        ):
            yield art.line((x, y), (x + dx, y + dy), STRAW, 4)
        yield art.line((4, 124), (149, 124), HONEY, 6)
        # The needle sinks into the foreground wisps.
        yield art.line((63, 99), (108, 14), needle, 9)
        yield art.line((102, 25), (108, 14), INK if on_dark else PAPER, 3)
        yield Path(
            (
                MoveTo(p(105, 19)),
                CubicTo(p(142, 1), p(125, 74), p(147, 66)),
                CubicTo(p(161, 61), p(148, 44), p(135, 57)),
                CubicTo(p(130, 62), p(128, 72), p(130, 76)),
            ),
            stroke=Stroke(thread, art.pt(3.5), line_cap="round"),
        )
        for start, end, color in (
            ((53, 84), (75, 98), GOLD),
            ((56, 105), (77, 82), STRAW),
            ((54, 98), (65, 88), HONEY),
            ((60, 113), (79, 93), GOLD),
        ):
            yield art.line(start, end, color, 6)

    return art.drawing(strands()).grouped("Needle in a haystack")


# The left pin sits inside the artboard. Land wires relative to that pin
# so that shrinking the hardware does not enlarge the apparent gap.
_PIN_LEFT = 25
CHIP_INPUT = RelativePoint(_PIN_LEFT / 160, 0.5)


def chip(name: str, *, scale=1):
    art = _Artboard(scale)

    def pins():
        for i in range(7):
            p = 40 + 10 * i
            for start, end in (
                ((p + 10, 15), (p + 10, 125)),
                ((_PIN_LEFT, p), (160 - _PIN_LEFT, p)),
            ):
                yield art.line(start, end, GOLD, 5)
        yield art.tile(36, 26, 88, 88, INK, 9)
        yield art.tile(43, 33, 74, 74, BLUE, 6)
        yield art.dot(52, 42, 3, ICE)

    return art.stack(art.drawing(pins()), art.caption(name, 23, PAPER, 80, 70)).grouped(
        name
    )


def programmer(*, scale=1, screen: str | None = None):
    """Reuse the programmer's laptop for the LIAR question and its answer."""
    art = _Artboard(scale)
    drawing = art.drawing(
        [
            art.tile(44, 20, 72, 86, INK, 32),
            art.tile(54, 38, 52, 52, GOLD, 20),
            art.dot(68, 59, 3, INK),
            art.dot(92, 59, 3, INK),
            art.tile(25, 74, 110, 53, RED if screen is not None else BLUE, 6),
            art.line((17, 128), (143, 128), INK, 7),
        ]
    )
    if screen is not None:
        content = at(text(screen, scale * 35, PAPER, True), scale * 80, scale * 101)
    else:
        content = art.drawing(
            art.line(start, end, PAPER, 3)
            for start, end in (
                ((69, 94), (61, 101)),
                ((61, 101), (69, 108)),
                ((84, 90), (76, 112)),
                ((91, 94), (99, 101)),
                ((99, 101), (91, 108)),
            )
        )
    return art.stack(drawing, content).grouped("Programmer")


def abstraction(*, scale=1):
    art = _Artboard(scale)
    return art.stack(
        art.drawing(
            [
                art.line((31, 26), (80, 66)),
                art.line((129, 26), (80, 66)),
                art.line((37, 109), (80, 66)),
                art.line((123, 109), (80, 66)),
                art.tile(5, 7, 52, 31, GOLD),
                art.tile(103, 7, 52, 31, GOLD),
                art.tile(52, 41, 56, 47, INK, 8),
                art.tile(1, 97, 72, 36, BLUE),
                art.tile(87, 97, 72, 36, TEAL),
            ]
        ),
        art.caption("λ", 36, PAPER, 80, 62),
        art.caption("build", 19, PAPER, 37, 114) if scale >= 1 else None,
        art.caption("ifold", 19, PAPER, 123, 114) if scale >= 1 else None,
    ).grouped("Minimalist IR")


def sharing(*, scale=1):
    return network(shared=True, scale=scale)


def network(*, shared=False, scale=1):
    art = _Artboard(scale)
    left, right = (34, 26), (126, 26)
    middle = (80, 74)
    leaves = [(22, 118), (80, 118), (138, 118)]
    joins = [middle] if shared else [(49, 72), (111, 72)]
    return art.drawing(
        [
            art.line(left, joins[0]),
            art.line(right, joins[-1]),
            art.line(joins[0], leaves[0]),
            art.line(joins[-1], leaves[2]),
            *(art.line(p, leaves[1]) for p in joins),
            *(art.dot(*p, 15, BLUE) for p in (left, right)),
            *(art.tile(x - 19, y - 14, 38, 28, GOLD) for x, y in joins),
            *(art.dot(*p, 13, TEAL) for p in leaves),
        ]
    ).grouped("Shared operator" if shared else "Skeleton IR")


def rewrite(*, scale=1):
    art = _Artboard(scale)
    return art.stack(
        art.drawing(
            [
                *(
                    art.line((x, 46), (x + dx, 98))
                    for x in (36, 124)
                    for dx in (-19, 19)
                ),
                *(art.dot(x, 43, 20, color) for x, color in ((36, BLUE), (124, TEAL))),
                *(art.dot(x, 99, 14, GOLD) for x in (17, 55, 105, 143)),
            ]
        ),
        art.caption("+", 26, PAPER, 36, 43),
        art.caption("×", 26, PAPER, 124, 43),
        art.caption("→", 30, RED, 80, 60),
    ).grouped("Rewrite rules")


def parallelism(*, scale=1):
    art = _Artboard(scale)
    return art.drawing(
        [
            art.line((80, 31), (80, 96)),
            art.line((26, 62), (134, 62)),
            art.line((26, 62), (26, 96)),
            art.line((134, 62), (134, 96)),
            art.tile(56, 9, 48, 36, INK),
            *(
                art.tile(x - 22, 84, 44, 39, color)
                for x, color in ((26, BLUE), (80, TEAL), (134, GOLD))
            ),
            *(
                art.line((x, 96), (x, 111), PAPER, 3)
                for x in (20, 31, 74, 85, 128, 139)
            ),
        ]
    ).grouped("Parallel workers")


def strategies(*, scale=1):
    art = _Artboard(scale)
    return art.drawing(
        [
            *(art.line((19, y), (141, y), INK, 5) for y in (30, 70, 110)),
            art.dot(52, 30, 15, BLUE),
            art.dot(114, 70, 15, TEAL),
            art.dot(78, 110, 15, GOLD),
        ]
    ).grouped("Strategies")


def metadata(*, scale=1):
    art = _Artboard(scale)
    return art.drawing(
        [
            art.tile(16, 15, 104, 90, BLUE, 7),
            art.tile(28, 27, 104, 90, INK, 7),
            art.tile(40, 39, 104, 90, MINT, 7),
            *(art.dot(60, y, 6, c) for y, c in ((60, BLUE), (84, TEAL), (108, HONEY))),
            *(art.line((78, y), (123, y)) for y in (60, 84, 108)),
        ]
    ).grouped("Metadata")


def wand():
    """The compiler's magic wand from the traditional workflow."""
    art = _Artboard(0.72)

    def spark(x, y, radius, color):
        p = art.point
        return Path(
            (
                MoveTo(p(x, y - radius)),
                QuadraticTo(p(x, y), p(x + radius, y)),
                QuadraticTo(p(x, y), p(x, y + radius)),
                QuadraticTo(p(x, y), p(x - radius, y)),
                QuadraticTo(p(x, y), p(x, y - radius)),
                ClosePath(),
            ),
            fill=color,
            stroke=None,
        )

    return art.drawing(
        [
            art.line((40, 123), (92, 49), INK, 13),
            art.line((82, 64), (92, 49), RED, 13),
            spark(106, 30, 27, GOLD),
            spark(63, 38, 15, BLUE),
            spark(118, 73, 18, TEAL),
        ]
    ).grouped("Compiler wand")


def hammer():
    """One operation available to the optimizer."""
    art = _Artboard(0.40)
    p = art.point
    return art.drawing(
        [
            art.line((30, 120), (96, 48), INK, 18),
            art.line((30, 120), (82, 63), GOLD, 13),
            Path(
                (
                    MoveTo(p(49, 24)),
                    CubicTo(p(60, 7), p(84, 5), p(104, 26)),
                    LineTo(p(139, 59)),
                    LineTo(p(113, 85)),
                    LineTo(p(82, 54)),
                    QuadraticTo(p(84, 29), p(49, 24)),
                    ClosePath(),
                ),
                fill=PAPER,
                stroke=None,
            ),
            art.line((137, 56), (111, 82), PAPER, 13),
        ]
    ).grouped("Hammer")


def fastener(*, threads=False, pointed=True):
    """A slim nail, a machine screw and a tapered wood screw."""
    art = _Artboard(0.40)
    p = art.point
    width = 11 if not threads else 23
    parts = [art.line((32, 113), (108, 37), INK, width)]
    if pointed:
        parts.append(
            Path(
                (
                    MoveTo(p(13, 132)),
                    LineTo(p(32 - width / 3, 113 - width / 3)),
                    LineTo(p(32 + width / 3, 113 + width / 3)),
                    ClosePath(),
                ),
                fill=INK,
                stroke=None,
            )
        )
    if threads:
        # Broad straight threads on the bolt. Shorter, spaced teeth on the screw.
        for i in range(4 if pointed else 6):
            x = 38 + i * (18 if pointed else 11)
            span = 4 + i * 3 if pointed else 9
            parts.append(art.line((x - span, 128 - x), (x + span, 162 - x), TEAL, 7))
        if pointed:
            parts.append(
                Path(
                    (
                        MoveTo(p(71, 4)),
                        LineTo(p(143, 76)),
                        LineTo(p(91, 64)),
                        LineTo(p(83, 56)),
                        ClosePath(),
                    ),
                    fill=BLUE,
                    stroke=None,
                )
            )
        else:
            parts.append(art.line((91, 17), (130, 56), BLUE, 29))
    if not threads or pointed:
        parts.append(art.line((79, 11), (136, 68), BLUE, 11))
    return art.drawing(parts).grouped("Screw" if threads else "Nail")


def configuration():
    """A folded page carrying the FPGA bitstream."""
    art = _Artboard(1)
    p = art.point
    return art.stack(
        art.drawing(
            [
                Path(
                    (
                        MoveTo(p(26, 5)),
                        LineTo(p(104, 5)),
                        LineTo(p(134, 35)),
                        LineTo(p(134, 134)),
                        LineTo(p(26, 134)),
                        ClosePath(),
                    ),
                    fill=MIST,
                    stroke=None,
                ),
                Path(
                    (
                        MoveTo(p(104, 5)),
                        LineTo(p(104, 35)),
                        LineTo(p(134, 35)),
                        ClosePath(),
                    ),
                    fill=BLUE,
                    stroke=None,
                ),
            ]
        ),
        art.caption("10110\n01101\n11001", 24, INK, 80, 77),
    ).grouped("Configuration")
