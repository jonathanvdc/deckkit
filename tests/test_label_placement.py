import pytest

from deckkit.annotations import Anchor, Annotated, Beside, Label
from deckkit.geometry import RelativePoint
from deckkit.units import pt
from deckkit.views import HStack, Rectangle


def rect(w=40, h=20):
    return Rectangle().frame(width=pt(w), height=pt(h))


def place(compiler, policy, *, hidden=False):
    return compiler.compile_view(
        Annotated(
            HStack(
                rect(40, 100).key("source"),
                rect().key("blocker").hidden(when=hidden),
                alignment="center",
                spacing=pt(10),
            ),
            Label(Anchor("source"), rect(), placement=policy, key="note"),
        ),
        inspect=True,
    ).layout


@pytest.mark.parametrize("hidden", [True, False])
def test_beside_checks_alternatives_and_reserves_hidden_siblings(compiler, hidden):
    layout = place(compiler, Beside(gap=pt(8)), hidden=hidden)
    note = layout.find(key="note").bounds
    source = layout.find(key="source").bounds
    assert note.x + note.width == source.x - pt(8)
    assert note.center.y == source.center.y


def test_beside_slides_to_keep_its_preferred_side(compiler):
    layout = place(compiler, Beside(gap=pt(4), allow_sliding=True))
    note = layout.find(key="note").bounds
    source = layout.find(key="source").bounds
    assert note.x == source.x + source.width + pt(4)
    assert abs((note.center.y - source.center.y).points) == 24
    assert not note.intersection(layout.find(key="blocker").bounds)


def test_beside_respects_restricted_sides_and_strict_fallback(compiler):
    with pytest.raises(ValueError, match="No clear placement"):
        place(compiler, Beside(alternatives=(), fallback="error"))
    with pytest.raises(ValueError, match="alignment"):
        Label(Anchor("a"), rect(), placement=Beside(), alignment=RelativePoint.top)
    with pytest.raises(ValueError, match="side"):
        Beside("unknown")
    with pytest.raises(ValueError, match="gap"):
        Beside(gap=pt(-1))


def test_priority_reserves_space_without_reordering_layers(compiler):
    def label(key, priority):
        return Label(
            Anchor("source"), rect(), placement=Beside(), key=key, priority=priority
        )

    diagram = Annotated(rect().key("source"), label("minor", 0), label("major", 10))
    layout = compiler.compile_view(diagram, inspect=True).layout
    assert [n.key for n in layout.root.children] == ["source", "minor", "major"]
    assert (
        layout.find(key="major").bounds.x
        > layout.find(key="source").bounds.x
        > layout.find(key="minor").bounds.x
    )


@pytest.mark.parametrize("has_leader", [True, False])
def test_label_can_participate_in_fitting(compiler, has_leader):
    from deckkit.canvas import Stroke
    from deckkit.views import ViewThatFits

    def result(include):
        view = Annotated(
            rect().key("source"),
            Label(
                Anchor("source"),
                rect(),
                placement=Beside(),
                key="note",
                contributes_to_fit=include,
                leader=Stroke() if has_leader else None,
            ),
        )
        return compiler.compile_view(
            ViewThatFits(view, rect().key("compact")).frame(width=pt(60)), inspect=True
        ).layout

    assert result(False).find(key="note")
    assert result(True).find(key="compact")


def test_automatic_fallback_can_be_inspected(compiler):
    from deckkit import Deck
    from deckkit.inspection import LayoutOverlay, check_placements
    from deckkit.views import Slide

    diagram = Annotated(
        rect().key("source"),
        *(
            Label(Anchor("source"), rect(), placement=Beside(alternatives=()), key=k)
            for k in ("one", "two")
        ),
    )
    scene = Deck([Slide(diagram)]).inspect().slide(1).state()
    (finding,) = scene.check(check_placements)
    assert finding.location.key == "two"
    assert finding.details.interference.area == 800
    assert 'data-diagnostic="placement-conflict"' in scene.render_svg(
        overlay=LayoutOverlay(checks=(check_placements,))
    )


@pytest.mark.parametrize("hidden", [False, True])
def test_leader_tracks_boundaries_and_visibility_without_needing_keys(compiler, hidden):
    from deckkit.canvas import Stroke

    diagram = Annotated(
        rect().key("source").hidden(when=hidden),
        Label(Anchor("source"), rect(), placement=Beside(gap=pt(18)), leader=Stroke()),
    )
    layout = compiler.compile_view(diagram, inspect=True).layout
    line, source, note = layout.root.children
    assert line.hidden == note.hidden == hidden
    assert line.path.length == pt(18)
    assert line.path.points[0] == source.bounds.point_at(RelativePoint.right)
    assert line.path.points[-1] == note.bounds.point_at(RelativePoint.left)


def test_graph_leaders_use_the_selected_member_port(compiler):
    from deckkit.canvas import Stroke
    from deckkit.graphs import Graph, NodeGroup, Port, TreeLayout

    graph = Graph(
        {"node": NodeGroup({"op": rect()})},
        layout=TreeLayout(),
        annotations=[
            Label(
                Port("node", "op"),
                rect(),
                placement=Beside("below", gap=pt(14)),
                leader=Stroke(),
            )
        ],
    )
    layout = compiler.compile_view(graph, inspect=True).layout
    (line,) = [n.path for n in layout.walk() if n.path]
    assert line.length == pt(14)


def test_route_along_label_border_counts_as_contact():
    from deckkit._label_placement import Obstacles
    from deckkit.geometry import Bounds, OrientedBounds, PathGeometry, Point

    route = PathGeometry((Point(pt(0), pt(20)), Point(pt(120), pt(20))))
    obstacles = Obstacles.collect([], [route])
    assert obstacles.score(OrientedBounds(Bounds(pt(20), pt(20), pt(80), pt(30)))).clear


def test_explicit_leader_attachment_is_preserved(compiler):
    from deckkit.canvas import Stroke

    diagram = Annotated(
        rect().key("source"),
        Label(
            Anchor("source", RelativePoint.right),
            rect(),
            placement=Beside("below"),
            leader=Stroke(),
        ),
    )
    line, source, _ = compiler.compile_view(diagram, inspect=True).layout.root.children
    assert line.path.points[0] == source.bounds.point_at(RelativePoint.right)


def test_sliding_can_use_narrow_openings(compiler):
    from deckkit.views import VStack

    wall = VStack(rect(40, 30), rect(40, 58), spacing=pt(12))
    diagram = Annotated(
        HStack(rect(40, 100).key("source"), wall, spacing=pt(4)),
        Label(
            Anchor("source"),
            rect(20, 10),
            key="note",
            placement=Beside(alternatives=(), allow_sliding=True, fallback="error"),
        ),
    )
    layout = compiler.compile_view(diagram, inspect=True).layout
    assert pt(30) <= layout.find(key="note").bounds.y <= pt(32)


def test_outside_label_gets_its_natural_width(compiler):
    diagram = Annotated(
        rect(10, 10).key("source"),
        Label(Anchor("source"), "A short note", key="note", placement=Beside()),
    )
    layout = compiler.compile_view(diagram, inspect=True).layout
    assert layout.find(key="note").bounds.width > pt(50)


def test_leader_is_part_of_automatic_scoring(compiler):
    from deckkit.canvas import Stroke

    diagram = Annotated(
        HStack(rect().key("source"), rect(20).key("block"), spacing=pt(10)),
        Label(
            Anchor("source"),
            rect(),
            placement=Beside(gap=pt(40), fallback="error"),
            key="note",
            leader=Stroke(),
        ),
    )
    layout = compiler.compile_view(diagram, inspect=True).layout
    assert layout.find(key="note").bounds.x < layout.find(key="source").bounds.x


def test_port_offset_moves_caption_without_detaching_the_leader(compiler):
    from deckkit.canvas import Stroke
    from deckkit.graphs import Graph, Port, TreeLayout

    graph = Graph(
        {"a": rect()},
        layout=TreeLayout(),
        annotations=[
            Label(
                Port("a", offset_x=pt(30)), rect(), placement=Beside(), leader=Stroke()
            )
        ],
    )
    layout = compiler.compile_view(graph, inspect=True).layout
    (leader,) = [n.path for n in layout.walk() if n.path]
    assert leader.length == pt(34)


def test_adjacent_box_is_not_exempt_when_leader_starts_on_its_border(compiler):
    from deckkit.canvas import Stroke

    diagram = Annotated(
        HStack(rect().key("source"), rect(20).key("block"), spacing=pt(0)),
        Label(
            Anchor("source", RelativePoint.right),
            rect(),
            placement=Beside(gap=pt(40), alternatives=(), fallback="error"),
            leader=Stroke(),
        ),
    )
    with pytest.raises(ValueError, match="No clear placement"):
        compiler.compile_view(diagram)


@pytest.mark.parametrize("split", [True, False])
def test_leader_conflict_is_independent_of_vertices(split):
    from deckkit._label_placement import Obstacles
    from deckkit.annotations import Endpoint
    from deckkit.geometry import Bounds, OrientedBounds, PathGeometry, Point

    def p(x, y):
        return Point(pt(x), pt(y))

    start = Endpoint(p(0, 0), Bounds(pt(0), pt(0), pt(0), pt(0)), RelativePoint.center)
    path = PathGeometry((p(15, -10), *([p(25, 0)] if split else []), p(35, 10)))
    obstacles = Obstacles.collect((), [path], leader=start)
    assert (
        obstacles.score(
            OrientedBounds(Bounds(pt(50), pt(-10), pt(20), pt(20)))
        ).crossings
        == 1
    )


def test_annotations_covering_content_still_reserve_their_geometry(compiler):
    content = HStack(rect().key("a"), rect(), spacing=pt(80)).key("base")
    view = Annotated(
        content,
        Label(Anchor("base"), rect(160), key="cover"),
        Label(Anchor("a"), rect(), key="note", placement=Beside(fallback="error")),
    )
    layout = compiler.compile_view(view, inspect=True).layout
    assert not layout.find(key="cover").bounds.intersection(
        layout.find(key="note").bounds
    )


def test_sole_target_is_an_obstacle_even_when_offsets_are_negative(compiler):
    view = Annotated(
        rect().key("a"),
        Label(
            Anchor("a", offset_x=pt(-15)),
            rect(),
            key="note",
            placement=Beside(fallback="error"),
        ),
    )
    layout = compiler.compile_view(view, inspect=True).layout
    assert not layout.find(key="a").bounds.intersection(layout.find(key="note").bounds)


def test_scoring_stops_at_the_first_clear_preference(monkeypatch):
    from deckkit._label_placement import Candidate, Obstacles, choose_position
    from deckkit.geometry import Bounds, OrientedBounds
    from deckkit.spatial import Interference

    def candidate(rank):
        return Candidate(
            OrientedBounds(Bounds(pt(rank), pt(0), pt(10), pt(10))), (rank,)
        )

    scored = []

    def score(self, region):
        scored.append(region)
        return Interference(0, 0, 0)

    monkeypatch.setattr(Obstacles, "score", score)
    choose_position(
        [candidate(1), candidate(0)], Obstacles((), ()), strict=True, description="test"
    )
    assert scored == [candidate(0).region]


@pytest.mark.parametrize("padding", [0, 20])
def test_inline_target_does_not_allow_placement_on_neighboring_prose(compiler, padding):
    from deckkit.views import Rectangle, Text

    source = (
        Text("focus content after")
        .anchor("word", "focus")
        .padding(pt(padding))
        .key("source")
    )
    label = Label(
        Anchor.descendant("source", "word"),
        Rectangle().frame(width=pt(25), height=pt(15)),
        placement=Beside("right", alternatives=(), fallback="error"),
    )
    with pytest.raises(ValueError, match="No clear placement"):
        compiler.compile_view(Annotated(source, label))
