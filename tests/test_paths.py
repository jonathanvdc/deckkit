import pytest

from deckkit.geometry import PathGeometry, Point, Vector
from deckkit.units import pt


def point(x, y):
    return Point(pt(x), pt(y))


def test_path_sample_tracks_distance_and_direction():
    path = PathGeometry((point(0, 0), point(3, 4), point(3, 4), point(-12, 4)))
    assert path.length == pt(20)
    assert path.sample(0.125).point == point(1.5, 2)
    assert path.sample(0).tangent == Vector(0.6, 0.8)
    assert path.sample(0).normal == Vector(-0.8, 0.6)
    bend = path.sample(0.25)
    assert bend.segment == 1
    assert bend.tangent == Vector(-1, 0)
    assert path.sample().distance == pt(10)
    assert path.sample().point == point(-2, 4)
    assert path.sample(1).point == point(-12, 4)


def test_collapsed_path_has_a_stable_direction():
    path = PathGeometry((point(2, 3),) * 3)
    assert path.length == pt(0)
    assert path.sample().point == point(2, 3)
    assert path.sample().tangent == Vector(1, 0)


def test_path_validates_vertices_and_positions():
    with pytest.raises(ValueError, match="two"):
        PathGeometry((point(0, 0),))
    path = PathGeometry((point(0, 0), point(2, 2)))
    for at in (-0.1, 1.1, float("nan")):
        with pytest.raises(ValueError, match="fraction"):
            path.sample(at)
