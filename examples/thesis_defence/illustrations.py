"""Editable spot illustrations. Each design uses a 160 × 140 drawing grid."""

from __future__ import annotations

from collections.abc import Iterable
from math import sin

from deckkit.canvas import (
    CanvasElement,
    CanvasScene,
    CubicTo,
    Ellipse,
    Line,
    MoveTo,
    Path,
    Rect,
    Stroke,
)
from deckkit.drawables import Bounds
from deckkit.geometry import Point
from deckkit.themes import Color
from deckkit.units import pt
from deckkit.views import Canvas, View

from .style import BLUE, INK, MINT, PAPER, RED, TEAL, at, stage, symbol

GOLD = Color("#FFBA32")
HONEY = Color("#E78412")
STRAW = Color("#FFE085")
ICE = Color("#96DBF8")


def _point(x, y):
    return Point(pt(x), pt(y))


def _line(start, end, color=INK, width=4):
    return Line(
        _point(*start), _point(*end), Stroke(color, pt(width), line_cap="round")
    )


def _dot(x, y, radius, color):
    return Ellipse(
        Bounds(pt(x - radius), pt(y - radius), pt(2 * radius), pt(2 * radius)),
        fill=color,
    )


def _tile(x, y, w, h, color, radius=4):
    return Rect(
        Bounds(pt(x), pt(y), pt(w), pt(h)), fill=color, corner_radius=pt(radius)
    )


def _drawing(parts: Iterable[CanvasElement]) -> View:
    scene = CanvasScene(*parts)
    return Canvas(lambda context, size: scene).frame(width=pt(160), height=pt(140))


def haystack(*, on_red=False, on_dark=False):
    """The needle in the haystack from the original equality saturation slides."""

    def strands():
        yield Ellipse(Bounds(pt(6), pt(119), pt(148), pt(13)), fill=HONEY)
        for layer in range(10):
            y = 58 + layer * 7
            span = 18 + layer * 5.7
            for i in range(11):
                x = 77 + (i - 5) * span / 6
                tilt = 8 * sin(i * 7 + layer * 4)
                yield _line(
                    (x - tilt, y - 12),
                    (x + tilt, y + 1),
                    (HONEY, GOLD, STRAW)[(layer + 2 * i) % 3],
                    5,
                )
        yield _line((80, 77), (115, 13), PAPER if on_dark else INK, 7)
        yield _line((109, 24), (115, 13), INK if on_dark else PAPER, 2)
        yield Path(
            (
                MoveTo(_point(111, 18)),
                CubicTo(_point(153, 5), _point(122, 71), _point(146, 69)),
                CubicTo(_point(161, 68), _point(147, 44), _point(137, 56)),
            ),
            stroke=Stroke(PAPER if on_red else RED, pt(3), line_cap="round"),
        )
        for i in range(9):
            x = 36 + 9 * i
            yield _line(
                (x + 8, 70 + i % 3 * 4), (x - 5, 88), (STRAW, GOLD, HONEY)[i % 3], 5
            )

    return _drawing(strands()).grouped("Needle in a haystack")


def chip(name: str):
    def pins():
        for i in range(7):
            p = 40 + 10 * i
            for start, end in (
                ((p + 10, 15), (p + 10, 125)),
                ((25, p), (135, p)),
            ):
                yield _line(start, end, GOLD, 5)
        yield _tile(36, 26, 88, 88, INK, 9)
        yield _tile(43, 33, 74, 74, BLUE, 6)
        yield _dot(52, 42, 3, ICE)

    return stage(
        _drawing(pins()), at(symbol(name, 23, PAPER), 80, 70), w=160, h=140
    ).grouped(name)


def programmer():
    return _drawing(
        [
            _tile(44, 20, 72, 86, INK, 32),
            _tile(54, 38, 52, 52, GOLD, 20),
            _dot(68, 59, 3, INK),
            _dot(92, 59, 3, INK),
            _tile(25, 74, 110, 53, BLUE, 6),
            _line((17, 128), (143, 128), INK, 7),
            *(
                _line(start, end, PAPER, 3)
                for start, end in (
                    ((69, 94), (61, 101)),
                    ((61, 101), (69, 108)),
                    ((84, 90), (76, 112)),
                    ((91, 94), (99, 101)),
                    ((99, 101), (91, 108)),
                )
            ),
        ]
    ).grouped("Programmer")


def abstraction():
    return stage(
        _drawing(
            [
                _line((32, 29), (70, 62)),
                _line((128, 29), (90, 62)),
                _tile(5, 12, 54, 34, GOLD),
                _tile(101, 12, 54, 34, TEAL),
                _tile(47, 49, 66, 52, INK, 9),
            ]
        ),
        at(symbol("λ", 37, PAPER), 80, 74),
        at(symbol("build", 18, BLUE), 39, 121),
        at(symbol("ifold", 18, BLUE), 121, 121),
        w=160,
        h=140,
    ).grouped("Minimalist IR")


def network(*, shared=False):
    left, right = (34, 26), (126, 26)
    middle = (80, 74)
    leaves = [(22, 118), (80, 118), (138, 118)]
    joins = [middle] if shared else [(49, 72), (111, 72)]
    return _drawing(
        [
            _line(left, joins[0]),
            _line(right, joins[-1]),
            _line(joins[0], leaves[0]),
            _line(joins[-1], leaves[2]),
            *(_line(p, leaves[1]) for p in joins),
            *(_dot(*p, 15, BLUE) for p in (left, right)),
            *(_tile(x - 19, y - 14, 38, 28, GOLD) for x, y in joins),
            *(_dot(*p, 13, TEAL) for p in leaves),
        ]
    ).grouped("Shared operator" if shared else "Skeleton IR")


def rewrite():
    return stage(
        _drawing(
            [
                *(_line((x, 46), (x + dx, 98)) for x in (36, 124) for dx in (-19, 19)),
                *(_dot(x, 43, 20, color) for x, color in ((36, BLUE), (124, TEAL))),
                *(_dot(x, 99, 14, GOLD) for x in (17, 55, 105, 143)),
            ]
        ),
        at(symbol("+", 26, PAPER), 36, 43),
        at(symbol("×", 26, PAPER), 124, 43),
        at(symbol("→", 30, RED), 80, 60),
        w=160,
        h=140,
    ).grouped("Rewrite rules")


def parallelism():
    return _drawing(
        [
            _line((80, 31), (80, 96)),
            _line((26, 62), (134, 62)),
            _line((26, 62), (26, 96)),
            _line((134, 62), (134, 96)),
            _tile(56, 9, 48, 36, INK),
            *(
                _tile(x - 22, 84, 44, 39, color)
                for x, color in ((26, BLUE), (80, TEAL), (134, GOLD))
            ),
            *(_line((x, 96), (x, 111), PAPER, 3) for x in (20, 31, 74, 85, 128, 139)),
        ]
    ).grouped("Parallel workers")


def strategies():
    return _drawing(
        [
            *(_line((19, y), (141, y), INK, 5) for y in (30, 70, 110)),
            _dot(52, 30, 15, BLUE),
            _dot(114, 70, 15, TEAL),
            _dot(78, 110, 15, GOLD),
        ]
    ).grouped("Strategies")


def metadata():
    return _drawing(
        [
            _tile(16, 15, 104, 90, BLUE, 7),
            _tile(28, 27, 104, 90, INK, 7),
            _tile(40, 39, 104, 90, MINT, 7),
            *(_dot(60, y, 6, c) for y, c in ((60, BLUE), (84, TEAL), (108, HONEY))),
            *(_line((78, y), (123, y)) for y in (60, 84, 108)),
        ]
    ).grouped("Metadata")
