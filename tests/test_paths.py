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


def test_segment_samples_keep_global_distance_and_segment_direction():
    path = PathGeometry((point(0, 0), point(10, 0), point(10, 20), point(30, 20)))
    assert path.sample(segment="longest").point == point(10, 10)
    assert path.sample(segment=-1, at=pt(-4)).point == point(26, 20)
    assert path.sample(segment=1, at=0.75).distance == pt(25)
    assert path.sample(segment=0, at=1).tangent == Vector(1, 0)
    assert path.sample(at=pt(10)).tangent == Vector(0, 1)
    assert path.sample(at=pt(-100)).point == point(0, 0)
    assert path.sample(at=pt(100), segment=-2).point == point(10, 20)
    for segment in (3, -4, True, "first"):
        with pytest.raises(ValueError, match="segment"):
            path.sample(segment=segment)


def test_bounds_distinguish_intersections_from_point_contacts():
    from deckkit.geometry import Bounds

    box = Bounds.enclosing((point(0, 0), point(2, 2)))
    a, b = point(-1, 1), point(1, -1)
    assert box.clip_interval(a, b) is None
    assert box.clip_interval(a, b, include_touch=True) == (0.5, 0.5)
    assert box.clip_interval(point(3, 1), point(-1, 1)) == (0.25, 0.75)
    assert box.overlap_area(box.translated(pt(1), pt(1))) == 1


def test_path_index_is_built_after_collapsing_duplicates():
    path = PathGeometry((point(1, 1), point(1, 1), point(1, 4), point(4, 4)))
    assert path.distances == (pt(0), pt(3), pt(6))
    assert path.longest == 0
    assert path.bounds.center == point(2.5, 2.5)
    assert path.sample(pt(3)).segment == 1


def test_transform_composes_local_to_parent_and_inverts():
    from deckkit.geometry import Transform

    shift = Transform(pt(10), pt(20))
    turn = Transform.rotation(90, point(10, 20))
    transform = shift.then(turn)
    assert transform.point(point(1, 2)) == point(8, 21)
    assert transform.vector(Vector(1, 0)) == Vector(0, 1)
    path = PathGeometry((point(1, 2), point(3, 4)))
    assert transform.inverse().path(transform.path(path)) == path
    assert transform.path(path).bounds == transform.bounds(path.bounds)


def test_cutout_union_preserves_route_and_remaining_bends():
    from deckkit.geometry import Bounds, ConnectorGeometry, OrientedBounds

    path = PathGeometry((point(0, 0), point(20, 0), point(20, 20)))
    holes = tuple(
        OrientedBounds(Bounds(pt(x), pt(-1), pt(5), pt(2)), 0) for x in (8, 5)
    )
    geometry = ConnectorGeometry.from_route(path, holes)
    left, right = geometry.visible_paths
    assert left.points == (point(0, 0), point(5, 0))
    assert right.points == (point(13, 0), point(20, 0), point(20, 20))
    assert geometry.route.sample(0.25).point == point(10, 0)


def test_rigid_motion_preserves_distance_and_longest_segment_ties():
    from deckkit.geometry import Transform

    path = PathGeometry((point(0, 0), point(100, 0), point(100, 100)))
    motion = Transform(pt(1.7), pt(13.2), 30)
    mapped = motion.path(path)
    assert mapped.distances == path.distances
    assert mapped.sample(segment="longest").segment == 0
    assert mapped.sample(at=pt(100)).segment == 1
    assert mapped.sample(at=pt(100)).point == motion.point(point(100, 0))
    assert mapped.translated(pt(91.71), pt(87.2)).lengths == path.lengths


def test_trim_walks_past_bends_and_keeps_only_the_remaining_vertices():
    path = PathGeometry((point(0, 0), point(3, 4), point(3, 10), point(7, 10)))
    assert path.trimmed(pt(0), pt(0)) is path
    assert path.trimmed(pt(6), pt(1)).points == (
        point(3, 5),
        point(3, 10),
        point(6, 10),
    )
    assert path.trimmed(pt(5), pt(4)).points == (point(3, 4), point(3, 10))
    assert path.trimmed(pt(12), pt(18)).points == (point(3, 5),) * 2
    with pytest.raises(ValueError, match="nonnegative"):
        path.trimmed(pt(-1), pt(0))


def test_oriented_bounds_retain_local_box_for_precise_line_clipping():
    from deckkit.geometry import Bounds, OrientedBounds, Transform

    box = Bounds(pt(-40), pt(-6), pt(80), pt(12))
    region = OrientedBounds.from_local(box, Transform(pt(100), pt(100), 45))
    assert region.bounds.center == point(100, 100)
    start, end = point(0, 20), point(180, 200)
    assert region.bounds.clip_interval(start, end) is not None
    assert region.interval(start, end) is None
    assert region.interval(point(0, 0), point(200, 200)) is not None


@pytest.mark.parametrize("angle", [0, 45, 72, 90, 165])
def test_rotated_overlap_is_symmetric_and_invariant_under_common_rotation(angle):
    from math import sqrt

    from deckkit.geometry import Bounds, OrientedBounds

    square = Bounds(pt(1000), pt(2000), pt(2), pt(2))
    a, b = OrientedBounds(square, angle), OrientedBounds(square, angle + 45)
    assert a.overlap_area(b) == pytest.approx(8 * (sqrt(2) - 1))
    assert b.overlap_area(a) == pytest.approx(a.overlap_area(b))
    assert a.overlap_area(a) == pytest.approx(4)


def test_rotated_label_does_not_occupy_its_enclosing_corners():
    from deckkit.geometry import Bounds, OrientedBounds

    label = OrientedBounds(Bounds(pt(-40), pt(-6), pt(80), pt(12)), 45)
    nearby = OrientedBounds(Bounds(pt(10), pt(-20), pt(8), pt(8)))
    assert label.bounds.overlap_area(nearby.bounds) > 0
    assert label.overlap_area(nearby) == nearby.overlap_area(label) == 0
