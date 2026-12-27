import pytest

from deckkit.geometry import Bounds, OrientedBounds, PathGeometry, Point, Transform
from deckkit.spatial import proximity
from deckkit.units import pt


def box(x, y, w=10, h=10):
    return Bounds(pt(x), pt(y), pt(w), pt(h))


def path(*xy):
    return PathGeometry(tuple(Point(pt(x), pt(y)) for x, y in xy))


@pytest.mark.parametrize(
    "a,b,distance,overlap",
    [
        (box(0, 0), box(13, 14), 5, False),
        (box(0, 0), box(10, 0), 0, False),
        (box(0, 0), box(5, 5), 0, True),
        (box(0, 0), path((-1, 0), (11, 0)), 0, False),
        (box(0, 0), path((-1, -1), (11, -1)), 1, False),
        (box(0, 0), path((-1, 0), (5, 5), (11, 0)), 0, True),
        (box(0, 0), path((5, 5), (5, 5)), 0, True),
        (path((0, 0), (10, 10)), path((10, 0), (0, 10)), 0, True),
        (path((0, 0), (10, 10)), path((10, 10), (10, 40)), 0, False),
        (path((0, 0), (10, 10)), path((2, 2), (6, 6)), 0, True),
        (path((0, 0), (10, 0)), path((4, 3), (4, 4)), 3, False),
    ],
)
def test_proximity_is_symmetric(a, b, distance, overlap):
    for first, second in [(a, b), (b, a)]:
        result = proximity(first, second)
        assert result.overlaps is overlap
        assert result.distance.points == pytest.approx(distance)


def test_proximity_uses_oriented_boxes_and_slide_coordinates():
    turn = Transform(pt(31), pt(-74), 33)
    a, b = [OrientedBounds.from_local(box(x, 0), turn) for x in (0, 11)]
    assert a.bounds.intersection(b.bounds)
    assert proximity(a, b).distance.points == pytest.approx(1)
    other = OrientedBounds.from_local(box(8, 2), turn)
    hit = proximity(a, other)
    assert hit.overlaps and len(hit.intersection) == 4
    assert a.overlap_area(other) == pytest.approx(16)
    for vertex in hit.intersection:
        assert a.contains(vertex, inset=pt(-1e-7))
        assert other.contains(vertex, inset=pt(-1e-7))
    assert not proximity(a, path((-4, 0), (12, 0)).transformed(turn)).overlaps
