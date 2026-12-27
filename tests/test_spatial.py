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
        (box(0, 0), box(5, 5, 0, 0), 0, False),
        (box(0, 0), box(-20, 5, 40, 0), 0, False),
        (path((0, 0), (10, 10)), box(5, 0, 0, 20), 0, False),
        (box(0, 0), box(13, 14), 5, False),
        (box(0, 0), box(10, 0), 0, False),
        (box(0, 0), box(5, 5), 0, True),
        (box(0, 0), path((-1, 0), (11, 0)), 0, False),
        (box(0, 0), path((-1, -1), (11, -1)), 1, False),
        (box(0, 0), path((-1, 0), (5, 5), (11, 0)), 0, True),
        (box(0, 0), path((5, 5), (5, 5)), 0, True),
        (path((0, 0), (10, 0)), path((0, 1), (5, 0), (10, 1)), 0, True),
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


def _scene(hidden=False):
    from deckkit import Deck
    from deckkit.views import Rectangle, Slide, ZStack

    def square(key, x):
        return (
            Rectangle()
            .frame(width=pt(10), height=pt(10))
            .key(key)
            .hidden(when=hidden and key == "b")
            .position(x=pt(x), y=pt(40))
        )

    return (
        Deck(
            [
                Slide(
                    ZStack(square("a", 40), square("b", 46), square("c", 59)).key(
                        "scope"
                    )
                )
            ]
        )
        .inspect()
        .slide(1)
        .state()
    )


def test_selectors_respect_order_exclusions_and_hidden_views():
    from deckkit.inspection import (
        LayoutSelector,
        minimum_clearance,
        no_overlap,
        spatial_pairs,
    )

    scene = _scene()
    keys = LayoutSelector(where=lambda n: n.key in ("a", "b", "c"))
    pairs = list(spatial_pairs(scene.layout, keys, within="scope"))
    assert [(p.first.key, p.second.key) for p in pairs] == [
        ("a", "b"),
        ("a", "c"),
        ("b", "c"),
    ]
    assert len(list(spatial_pairs(scene.layout, keys, "b"))) == 2
    assert len(scene.check(no_overlap(keys))) == 1
    assert not scene.check(no_overlap(keys, exclude=lambda a, b: b.key == "b"))
    assert not scene.check(minimum_clearance("b", "c", pt(3)))
    (finding,) = scene.check(minimum_clearance("b", "c", pt(4)))
    assert finding.details.proximity.distance == pt(3)
    assert finding.details.other == scene.layout.find(key="c").identity
    hidden = _scene(True)
    assert not hidden.check(no_overlap(keys))
    assert len(hidden.check(no_overlap(keys, include_hidden=True))) == 1


def test_crossing_rules_measure_route_instead_of_path_bounds():
    from deckkit import Deck
    from deckkit.annotations import Annotated, Connector
    from deckkit.inspection import no_crossings
    from deckkit.views import Rectangle, Slide, ZStack

    def square(key, x, y):
        return (
            Rectangle()
            .frame(width=pt(10), height=pt(10))
            .key(key)
            .position(x=pt(x), y=pt(y))
        )

    scene = (
        Deck(
            [
                Slide(
                    Annotated(
                        ZStack(
                            square("a", 10, 10),
                            square("b", 90, 90),
                            square("hit", 50, 50),
                            square("miss", 12, 77),
                        ),
                        Connector("a", "b", key="edge"),
                    )
                )
            ]
        )
        .inspect()
        .slide(1)
        .state()
    )
    (finding,) = scene.check(no_crossings("edge", "hit"))
    assert len(finding.details.proximity.intersection) == 2
    assert not scene.check(no_crossings("edge", "miss"))
    assert not scene.check(no_crossings("a", "a"))


def test_spatial_warnings_show_actual_intersection_and_gap_on_request():
    from deckkit.inspection import LayoutOverlay, minimum_clearance, no_overlap

    scene = _scene()
    overlay = LayoutOverlay(
        bounds=False, checks=(no_overlap("a", "b"), minimum_clearance("b", "c", pt(4)))
    )
    shared, gap = overlay.build(scene)
    (area,) = shared.marks
    assert area.shape.bounds.width == pt(4)
    assert gap.marks[0].shape.length == pt(3)
    svg = scene.render_svg(overlay=overlay)
    assert 'data-layer="overlap"' in svg and 'data-layer="clearance-path"' in svg
    assert 'data-layer="overlap"' not in scene.render_svg()
    assert not scene.diagnostics


@pytest.mark.parametrize("angle", [0, 10, 30, 67, 90, 135, 210])
def test_crossings_are_invariant_under_rigid_motion_and_reversal(angle):
    turn = Transform(pt(31), pt(-74), angle)
    a = path((0, 0), (10, 0)).transformed(turn)
    for b, size in [
        (path((8, 0), (2, 0)), 2),
        (path((5, 0), (5, 5)), 0),
        (path((10, 0), (10, 5)), 0),
        (path((5, -1), (5, 1)), 1),
        (path((2, 0.01), (8, 0.01)), 0),
    ]:
        other = b.transformed(turn)
        for first, second in [(a, other), (other, a)]:
            assert len(proximity(first, second).intersection) == size


@pytest.mark.parametrize("a,b", [("a", "b"), ("b", "a")])
def test_overlay_requires_both_participants_in_scope(a, b):
    from deckkit.inspection import LayoutOverlay, no_overlap

    pair = no_overlap(a, b, include_hidden=True)
    overlay = LayoutOverlay(bounds=False, checks=(pair,))
    assert not overlay.build(_scene(), root="a")
    assert not overlay.build(_scene(True))
    assert (
        len(
            LayoutOverlay(bounds=False, hidden=True, checks=(pair,)).build(_scene(True))
        )
        == 1
    )


@pytest.mark.parametrize("angle", [0, 68, 83, 90, 270, 327])
def test_contact_and_zero_area_are_symmetric(angle):
    turn = Transform(pt(500), pt(200), angle)
    for a, b in [
        (box(0, 5, 10, 0), box(5, 0, 0, 10)),
        (box(100.2, 0, 25.5, 10), box(125.7, 0, 25.5, 10)),
        (box(0, 0, 600, 300), box(0, 300, 600, 300)),
    ]:
        left, right = (OrientedBounds.from_local(r, turn) for r in (a, b))
        for first, second in [(left, right), (right, left)]:
            result = proximity(first, second)
            assert not result.overlaps
            assert result.distance.points == pytest.approx(0, abs=1e-8)
