import pytest

from deckkit.constraints import AlignX, AlignY, Below, Pin, PositionConflict, RightOf
from deckkit.drawables import DrawableRectangle
from deckkit.geometry import Bounds, Point
from deckkit.graphs import (
    Align,
    Edge,
    Graph,
    GraphLayoutContext,
    LayeredLayout,
    LayoutEdge,
    NodeGeometry,
    RelativeLayout,
)
from deckkit.layout import ProposedSize
from deckkit.units import pt
from deckkit.views import Rectangle


def _box(w=40, h=20):
    return Rectangle().frame(width=pt(w), height=pt(h))


def _context(keys):
    box = Bounds(pt(0), pt(0), pt(40), pt(20))
    return GraphLayoutContext(
        {key: NodeGeometry(box, box, box) for key in keys}, (), ProposedSize()
    )


def test_relative_graph_uses_measured_dimensions_and_accepts_cycles(compiler):
    from deckkit.constraints import PositionConstraint

    rules: list[PositionConstraint] = [
        AlignY("a", "b"),
        RightOf("b", "a", pt(25)),
        AlignX("a", "c"),
        Below("c", "a", pt(30)),
    ]
    graph = Graph(
        {"a": _box(), "b": _box(80), "c": _box(20, 30)},
        [Edge("a", "b"), Edge("b", "c"), Edge("c", "a")],
        layout=RelativeLayout(rules),
    )
    rules.clear()
    scene = compiler.compile_view(graph)
    a, b, c = [
        n.bounds for n in scene.drawable.walk() if isinstance(n, DrawableRectangle)
    ]
    assert a.center.y == b.center.y and b.x == a.x + a.width + pt(25)
    assert a.center.x == c.center.x and c.y == a.y + a.height + pt(30)


def test_relative_graph_reports_preferences_through_position_checks(compiler):
    from deckkit.inspection import check_positions

    prefer = Pin("a", x=pt(40), strength="strong")
    layout = RelativeLayout([Pin("a", x=pt(20)), prefer])
    result = layout.layout(_context(["a"]))
    assert result.centers["a"] == Point(pt(20), pt(10))
    assert result.unmet[0].constraint is prefer
    graph = Graph({"a": _box()}, [], layout=layout).key("review")
    compiled = compiler.compile_view(graph, inspect=True)
    (issue,) = check_positions(compiled.inspect())
    assert issue.location.key == "review" and issue.details.error == pt(20)
    assert (
        issue.location.identity == compiled.inspect().layout.find(key="review").identity
    )
    assert "20 pt" in issue.message


def test_relative_layout_explains_infeasible_or_mistyped_rules():
    context = _context(["a", "b"])
    rules = [RightOf("b", "a", pt(15)), AlignX("a", "b")]
    with pytest.raises(PositionConflict) as conflict:
        RelativeLayout(rules).layout(context)
    assert conflict.value.constraints == tuple(rules)
    with pytest.raises(TypeError, match="position constraints"):
        RelativeLayout([1])
    with pytest.raises(ValueError, match="unknown|Unknown"):
        RelativeLayout([AlignY("b", "absent")]).layout(context)


def test_position_rules_and_result_evidence_are_snapshotted():
    from deckkit.graphs import GraphLayoutResult

    layout = RelativeLayout(Pin(k, x=pt(20)) for k in ("a", "b"))
    assert layout.layout(_context("ab")) == layout.layout(_context("ab"))
    with pytest.raises(TypeError, match="PreferenceViolation"):
        GraphLayoutResult({}, unmet=[Pin("a", x=pt(20))])


@pytest.mark.parametrize("direction", ["up", "down", "left", "right"])
def test_pinned_layer_carries_long_edge_bends_and_preserves_spacing(direction):
    from dataclasses import replace

    context = replace(
        _context("abc"),
        edges=(
            LayoutEdge("ab", "a", "b"),
            LayoutEdge("bc", "b", "c"),
            LayoutEdge("ac", "a", "c"),
        ),
    )
    pin = Pin("b", x=pt(-120), y=pt(180))
    result = LayeredLayout(direction, constraints=[pin]).layout(context)
    a, b, c = (result.centers[k] for k in "abc")
    assert b == Point(pt(-120), pt(180))
    start, end = result.waypoints["ac"]
    if direction in ("up", "down"):
        assert start.x == end.x and abs((start.x - b.x).points) >= 40
        assert {start.y, end.y} == {b.y - pt(10), b.y + pt(10)}
        path = (a.y, start.y, end.y, c.y)
    else:
        assert start.y == end.y and abs((start.y - b.y).points) >= 30
        assert {start.x, end.x} == {b.x - pt(20), b.x + pt(20)}
        path = (a.x, start.x, end.x, c.x)
    assert sorted(path, reverse=direction in ("up", "left")) == list(path)


def test_partial_positions_respect_hard_alignment_and_preference_evidence():
    from dataclasses import replace

    context = replace(_context("abc"), edges=(LayoutEdge("ab", "a", "b"),))
    pref = Pin("b", x=pt(20), strength="strong")
    result = LayeredLayout(
        constraints=[Align("a", "b"), Pin("a", x=pt(180)), pref]
    ).layout(context)
    assert result.centers["a"].x == result.centers["b"].x == pt(180)
    assert result.unmet[0].constraint is pref
    assert result.unmet[0].error == pt(160)
    assert abs((result.centers["c"].x - pt(180)).points) >= 60
    with pytest.raises(PositionConflict):
        LayeredLayout(constraints=[Pin("b", y=pt(50)), Pin("a", y=pt(10))]).layout(
            context
        )


def test_required_pins_and_directional_gaps_inform_sibling_order():
    from deckkit.geometry import RelativePoint

    layout = LayeredLayout(
        constraints=[
            Pin("b", x=pt(20), anchor=RelativePoint.left),
            Pin("a", x=pt(100)),
            RightOf("b", "c", gap=pt(25)),
        ]
    )
    centers = layout.layout(_context("abc")).centers
    assert [centers[key].x for key in "abc"] == [pt(100), pt(40), pt(-25)]
    result = LayeredLayout("left", constraints=[Below("a", "b", gap=pt(30))]).layout(
        _context("ab")
    )
    assert result.centers["a"].y - result.centers["b"].y == pt(50)


def test_relative_layout_spaces_reserved_boxes_even_for_unavailable_nodes():
    small = Bounds(pt(0), pt(0), pt(20), pt(20))
    large = Bounds(pt(0), pt(0), pt(120), pt(20))
    context = GraphLayoutContext(
        {
            "wide": NodeGeometry(large, small, small),
            "hidden": NodeGeometry(small, None, small, available=False),
        },
        (),
        ProposedSize(),
    )
    result = RelativeLayout([RightOf("hidden", "wide", gap=pt(11))]).layout(context)
    assert result.centers["hidden"].x - result.centers["wide"].x == pt(81)


def test_custom_layout_cannot_report_required_or_negative_preference_errors():
    from deckkit.constraints import PreferenceViolation
    from deckkit.graphs import GraphLayoutResult

    pin = Pin("a", x=pt(5))
    weak = Pin("a", x=pt(5), strength="weak")
    with pytest.raises(ValueError, match="required"):
        PreferenceViolation(pin, next(pin.relations()), pt(3))
    with pytest.raises(ValueError, match="positive"):
        PreferenceViolation(weak, next(weak.relations()), pt(-2))
    violations = [PreferenceViolation(weak, next(weak.relations()), pt(2))]
    result = GraphLayoutResult({}, unmet=violations)
    violations.clear()
    assert result.unmet[0].error == pt(2)


@pytest.mark.parametrize(
    "direction,side,axis,offset",
    [("down", "right", "x", 20), ("left", "bottom", "y", 10)],
)
def test_preferred_port_alignment_can_yield_to_required_pins(
    direction, side, axis, offset
):
    from dataclasses import replace

    from deckkit.graphs import Port

    context = replace(_context("ab"), edges=(LayoutEdge("ab", "a", "b"),))
    rule = Align(Port("a", side=side), "b", strength="medium")
    result = LayeredLayout(direction, constraints=[rule]).layout(context)
    assert not result.unmet
    assert getattr(result.centers["b"], axis) - getattr(
        result.centers["a"], axis
    ) == pt(offset)
    pins = [Pin(k, **{axis: pt(35)}) for k in "ab"]
    result = LayeredLayout(direction, constraints=[rule, *pins]).layout(context)
    (unmet,) = result.unmet
    assert unmet.error == pt(offset) and unmet.relation.strength == "medium"
    assert unmet.relation.axis == axis


def _guided_context(width):
    nodes = dict(_context("ABCabz").nodes)
    box = Bounds(pt(0), pt(0), pt(width), pt(20))
    nodes["C"] = NodeGeometry(box, box, box)
    edges = tuple(LayoutEdge(pair, *pair) for pair in ("Aa", "Bz", "Cb", "az"))
    return GraphLayoutContext(nodes, edges, ProposedSize())


def test_shrinking_a_layer_reclaims_slack_without_compressing_guide_clearances():
    result = LayeredLayout(constraints=[RightOf("b", "a", gap=pt(40))]).layout(
        _guided_context(160)
    )
    for bend in result.waypoints["Bz"]:
        for key in "ab":
            assert abs((bend.x - result.centers[key].x).points) >= 40 - 1e-8


@pytest.mark.parametrize("direction,axis", [("up", "y"), ("left", "x")])
def test_reverse_layers_keep_their_direction_at_zero_projected_separation(
    direction, axis
):
    empty = Bounds(pt(0), pt(0), pt(0), pt(0))
    context = GraphLayoutContext(
        {k: NodeGeometry(empty, empty, empty) for k in "ab"},
        (LayoutEdge("ab", "a", "b"),),
        ProposedSize(),
    )
    layout = LayeredLayout(
        direction,
        layer_spacing=pt(0),
        constraints=[Pin("a", **{axis: pt(20)}), Pin("b", **{axis: pt(0)})],
    )
    layout.layout(context)


def test_sibling_order_can_change_to_fit_pins_even_when_declarations_disagree():
    pins = [Pin("a", x=pt(20)), Pin("c", x=pt(80))]
    result = LayeredLayout(constraints=pins).layout(_context("abc"))
    assert result.centers["b"].x not in {pt(20), pt(80)}
    with pytest.raises(PositionConflict):
        LayeredLayout(ordering="declared", constraints=pins).layout(_context("abc"))


def test_equivalent_relations_recover_the_same_legal_order():
    from deckkit.constraints import DistributeX

    rule = RightOf("a", "b", gap=pt(20))
    for constraint in (rule, *rule.relations(), DistributeX("b", "a", gap=pt(20))):
        centers = LayeredLayout(constraints=[constraint]).layout(_context("ab")).centers
        assert centers["a"].x - centers["b"].x == pt(60)


def test_recovery_can_relocate_a_guide_outside_a_pinned_interval():
    result = LayeredLayout(constraints=[RightOf("b", "a", gap=pt(20))]).layout(
        _guided_context(40)
    )
    assert result.centers["b"].x - result.centers["a"].x == pt(60)
    for bend in result.waypoints["Bz"]:
        for key in "ab":
            assert abs((bend.x - result.centers[key].x).points) >= 40


def test_preferred_ports_can_reorder_siblings_unless_order_is_explicit():
    from dataclasses import replace

    from deckkit.graphs import Port

    rules = [
        Align(Port("p", offset_x=pt(-30)), "b", strength="strong"),
        Align(Port("p", offset_x=pt(30)), "a", strength="strong"),
    ]
    context = replace(
        _context("pab"), edges=(LayoutEdge("pa", "p", "a"), LayoutEdge("pb", "p", "b"))
    )
    result = LayeredLayout(constraints=rules).layout(context)
    assert not result.unmet
    assert result.centers["b"].x < result.centers["a"].x
    assert LayeredLayout(ordering="declared", constraints=rules).layout(context).unmet


def test_tied_soft_preferences_do_not_search_all_sibling_permutations(monkeypatch):
    from deckkit.constraints import PositionProblem

    calls = 0
    original = PositionProblem.try_solve

    def count(*args, **kwargs):
        nonlocal calls
        calls += 1
        assert calls <= 3
        return original(*args, **kwargs)

    monkeypatch.setattr(PositionProblem, "try_solve", count)
    keys = "abcdefgh"
    result = LayeredLayout(
        constraints=[Pin(k, x=pt(0), strength="weak") for k in keys]
    ).layout(_context(keys))
    assert result.unmet and len(result.centers) == len(keys)


def test_measured_alignment_preserves_port_names_and_original_declarations():
    from deckkit.graphs import MeasuredAlignment, Port
    from deckkit.layout import LocalAnchor

    node = _context("a").nodes["a"]
    from dataclasses import replace

    parent = replace(
        node, members={k: LocalAnchor(node.reserved) for k in ("start", "end")}
    )
    context = GraphLayoutContext(
        {"a": parent, "b": node}, (LayoutEdge("ab", "a", "b"),), ProposedSize()
    )
    rules = [
        Align(Port("a", key, side="right"), "b", strength="weak")
        for key in ("start", "end")
    ]
    pins = [Pin("a", x=pt(10)), Pin("b", x=pt(10))]
    result = LayeredLayout(constraints=[*pins, *rules]).layout(context)
    for issue, rule in zip(result.unmet, rules):
        assert isinstance(issue.constraint, MeasuredAlignment)
        assert issue.constraint.source is rule
    assert len({i.relation.label for i in result.unmet}) == 2
    hard = Align(Port("a", "start", side="right"), "b")
    with pytest.raises(PositionConflict) as conflict:
        LayeredLayout(constraints=[*pins, hard]).layout(context)
    assert any(
        isinstance(c, MeasuredAlignment) and c.source is hard
        for c in conflict.value.constraints
    )


def test_tiny_spacing_conflict_reports_a_position_conflict():
    with pytest.raises(PositionConflict):
        LayeredLayout(constraints=[RightOf("b", "a", pt(20 - 1e-7))]).layout(
            _context("ab")
        )


def test_measured_alignment_requires_known_nodes_and_identifies_port_offsets():
    from deckkit.graphs import MeasuredAlignment, Port

    context = _context("ab")
    with pytest.raises(ValueError, match="unknown"):
        MeasuredAlignment(context, Align("a", "missing"), vertical=True)
    labels = {
        next(
            iter(
                MeasuredAlignment(
                    context, Align(Port("a", side=side), "b"), vertical=True
                ).relations()
            )
        ).label
        for side in ("left", "right")
    }
    assert len(labels) == 2


def test_unrelated_free_siblings_do_not_block_feasible_port_preferences():
    from dataclasses import replace

    from deckkit.graphs import Port

    box = Bounds(pt(0), pt(0), pt(120), pt(20))
    context = replace(
        _context("abc"),
        nodes={"p": NodeGeometry(box, box, box), **_context("abc").nodes},
        edges=tuple(LayoutEdge("p" + k, "p", k) for k in "abc"),
    )
    layout = LayeredLayout(
        constraints=[
            Align(Port("p", side="left"), "a", strength="strong"),
            Align("p", "c", strength="strong"),
        ]
    )
    result = layout.layout(context)
    assert not result.unmet


def test_irrelevant_order_is_omitted_from_conflicting_pins(monkeypatch):
    from deckkit.constraints import PositionProblem

    calls = 0
    original = PositionProblem.try_solve

    def count(*args, **kwargs):
        nonlocal calls
        calls += 1
        assert calls <= 8
        return original(*args, **kwargs)

    monkeypatch.setattr(PositionProblem, "try_solve", count)
    pins = [Pin("h", x=pt(1000)), Pin("i", x=pt(1030))]
    opposite = RightOf("a", "b", pt(20))
    with pytest.raises(PositionConflict) as conflict:
        LayeredLayout(constraints=[*pins, opposite]).layout(_context("abcdefghi"))
    assert all(pin in conflict.value.constraints for pin in pins)
    assert opposite not in conflict.value.constraints


def test_reordered_siblings_do_not_displace_a_distant_guide():
    context = _guided_context(40)
    context = GraphLayoutContext(
        {**context.nodes, **_context("xy").nodes},
        (*context.edges, LayoutEdge("zx", "z", "x"), LayoutEdge("zy", "z", "y")),
        ProposedSize(),
    )
    baseline = LayeredLayout().layout(context)
    changed = LayeredLayout(constraints=[RightOf("x", "y", pt(20))]).layout(context)
    assert baseline.waypoints == changed.waypoints


def test_incremental_layout_uses_common_keys_and_can_preserve_only_one_axis():
    from deckkit.graphs import GraphLayoutResult, KeepPositions

    prior = GraphLayoutResult(
        {"gone": Point(pt(10), pt(0)), "a": Point(pt(160), pt(80))}
    )
    pref = KeepPositions(prior, axis="x")
    layout = LayeredLayout(constraints=[pref])
    result = layout.layout(_context("ab"))
    assert result.centers["a"].x == pt(160)
    assert result.centers["a"].y != pt(80)
    assert not result.unmet
    moved = RelativeLayout([pref, Pin("a", x=pt(60))]).layout(_context("ab"))
    assert moved.unmet[0].error == pt(100)
    assert prior.centers["a"].x == pt(160)


def test_reference_layout_is_measured_on_the_selected_induced_subgraph():
    from dataclasses import replace

    from deckkit.graphs import KeepPositions

    base = LayeredLayout(constraints=[Pin("a", x=pt(15), y=pt(90))])
    edges = (LayoutEdge("ca", "c", "a"), LayoutEdge("ab", "a", "b"))
    context = replace(_context("cab"), edges=edges)
    later = LayeredLayout(
        constraints=[KeepPositions(base, "a", "b", strength="required")]
    )
    expected = base.layout(replace(_context("ab"), edges=edges[1:]))
    assert later.layout(context).centers == {
        "c": Point(pt(20), pt(10)),
        **expected.centers,
    }
    assert later.layout(context) == later.layout(context)


def test_explicit_reference_keys_are_checked_on_both_sides():
    from deckkit.graphs import GraphLayoutResult, KeepPositions

    reference = GraphLayoutResult({0: Point(pt(0), pt(0))})
    with pytest.raises(ValueError, match="distinct"):
        KeepPositions(reference, "0", 0)
    for key in ("absent", "a"):
        with pytest.raises(ValueError, match="Unknown|Missing"):
            RelativeLayout([KeepPositions(reference, key)]).layout(_context("a"))


def test_soft_reference_collisions_are_free_during_hard_feasibility_search(monkeypatch):
    from deckkit.constraints import PositionProblem
    from deckkit.graphs import GraphLayoutResult, KeepPositions

    prior = GraphLayoutResult(
        {k: Point(pt(i * 50), pt(10)) for i, k in enumerate("abcdef")}
    )
    calls = 0
    original = PositionProblem.try_solve

    def count(*args, **kwargs):
        nonlocal calls
        calls += 1
        assert calls <= 8
        return original(*args, **kwargs)

    monkeypatch.setattr(PositionProblem, "try_solve", count)
    layout = LayeredLayout(
        constraints=[KeepPositions(prior), Pin("x", x=pt(900)), Pin("y", x=pt(930))]
    )
    with pytest.raises(PositionConflict):
        layout.layout(_context("abcdefxy"))


def test_explicit_reference_order_survives_a_new_declaration_order():
    from deckkit.graphs import KeepPositions

    base = LayeredLayout()
    layout = RelativeLayout([KeepPositions(base, "a", "b")])
    result = layout.layout(_context("bac"))
    assert result.centers["a"].x < result.centers["b"].x
    moved = RelativeLayout([KeepPositions(base, "a", "b"), Pin("a", x=pt(0))]).layout(
        _context("ba")
    )
    assert moved.unmet[0].relation.label == "previous center of 'a'"


def test_recovery_tries_the_previous_order_before_relaxing_flexible_nodes():
    from deckkit.graphs import KeepPositions

    prior = LayeredLayout().layout(_context("cba"))
    layout = LayeredLayout(
        constraints=[KeepPositions(prior), Pin("a", x=pt(140)), Pin("b", x=pt(80))]
    )
    assert layout.layout(_context("abc")).centers == prior.centers


def test_live_reference_validates_waypoints_against_the_induced_subgraph():
    from deckkit.graphs import GraphLayoutResult, KeepPositions

    class Stale:
        def layout(self, context):
            return GraphLayoutResult({"a": Point(pt(10), pt(20))}, {"old-edge": []})

    with pytest.raises(ValueError, match="unknown edges"):
        RelativeLayout([KeepPositions(Stale(), "a")]).layout(_context("ab"))


def test_disjoint_reference_does_not_trigger_refinement_or_change_guides():
    from dataclasses import replace

    from deckkit.graphs import GraphLayoutResult, KeepPositions

    edges = tuple(LayoutEdge(p, *p) for p in ("ab", "ae", "bc", "ce", "de"))
    context = replace(_context("abcde"), edges=edges)
    base = LayeredLayout(constraints=[Align("a", "b")])
    extra = KeepPositions(GraphLayoutResult({}))
    assert replace(base, constraints=(*base.constraints, extra)).layout(
        context
    ) == base.layout(context)


@pytest.mark.parametrize("a,b", [("a", "b"), ("b", "c")])
def test_incremental_positions_win_ties_with_a_new_sibling(a, b):
    from deckkit.graphs import KeepPositions, LayerOrder

    prior = LayeredLayout().layout(_context("ac"))
    layout = LayeredLayout(constraints=[KeepPositions(prior), LayerOrder(a, b)])
    assert not layout.layout(_context("abc")).unmet


@pytest.mark.parametrize("middle", [False, True])
def test_hard_conflict_is_found_before_exploring_unrelated_preference_orders(
    monkeypatch,
    middle,
):
    from deckkit.constraints import PositionProblem, Relation, Term
    from deckkit.graphs import KeepPositions

    keys = "abcdef"
    prior = LayeredLayout(node_spacing=pt(10)).layout(_context(keys))
    rules = [Relation("x", (Term(k),), ">=") for k in keys]
    if middle:
        rules.extend(
            [Relation("x", (Term("z"),), ">="), Pin("z", x=pt(915), strength="strong")]
        )
    layout = LayeredLayout(
        constraints=[
            KeepPositions(prior),
            *rules,
            Pin("x", x=pt(900)),
            Pin("y", x=pt(930)),
        ]
    )
    calls = 0
    original = PositionProblem.try_solve

    def count(*args, **kwargs):
        nonlocal calls
        calls += 1
        assert calls <= 20
        return original(*args, **kwargs)

    monkeypatch.setattr(PositionProblem, "try_solve", count)
    with pytest.raises(PositionConflict):
        layout.layout(_context(keys + ("xzy" if middle else "xy")))


@pytest.mark.parametrize("direction", ["down", "up", "right", "left"])
def test_no_op_refinement_preserves_all_guide_tracks(direction):
    from dataclasses import replace

    from deckkit.graphs import KeepPositions

    pairs = ("BF", "BD", "AB", "BC", "EF", "CE", "AF")
    edges = tuple(LayoutEdge(p, *p) for p in pairs)
    context = replace(_context("ABCDEF"), edges=edges)
    layout = LayeredLayout(direction)
    baseline = layout.layout(context)
    a = baseline.centers["A"]
    pin = Pin("A", y=a.y) if direction in ("down", "up") else Pin("A", x=a.x)
    for rule in [pin, KeepPositions(baseline)]:
        actual = replace(layout, constraints=(rule,)).layout(context)
        assert actual.centers == baseline.centers
        assert actual.waypoints == baseline.waypoints


@pytest.mark.parametrize("direction,pitch", [("down", 60), ("left", 40)])
@pytest.mark.parametrize("order", ["layer", "separation", "custom"])
def test_overfull_interval_is_rejected_independently_of_occupant_order(
    monkeypatch, direction, pitch, order
):
    from deckkit.constraints import PositionProblem
    from deckkit.graphs import LayerOrder

    calls = 0
    original = PositionProblem.try_solve

    def count(*args, **kwargs):
        nonlocal calls
        calls += 1
        assert calls <= 3
        return original(*args, **kwargs)

    monkeypatch.setattr(PositionProblem, "try_solve", count)
    axis = "x" if direction == "down" else "y"
    inside = "abcdef"

    after = RightOf if axis == "x" else Below

    class Custom:
        def relations(self):
            for k in inside:
                yield from after(k, "X", pt(20), minimum=True).relations()
                yield from after("Y", k, pt(20), minimum=True).relations()

    if order == "custom":
        rules = [Custom()]
    elif order == "layer":
        rules = [LayerOrder("X", k, "Y") for k in inside]
    else:
        rules = [
            after(b, a, pt(20), minimum=True)
            for k in inside
            for a, b in (("X", k), (k, "Y"))
        ]

    def layers(distance):
        return LayeredLayout(
            direction,
            constraints=[
                Pin("X", **{axis: pt(0)}),
                Pin("Y", **{axis: pt(distance)}),
                *rules,
            ],
        )

    context = _context("X" + inside + "Y")
    with pytest.raises(PositionConflict, match="layer capacity.*'a'.*'f'"):
        layers(pitch * 7 - 1).layout(context)
    calls = 0
    assert not layers(pitch * 7).layout(context).unmet


@pytest.mark.parametrize("direction", ["down", "left"])
def test_new_siblings_can_break_ties_differently_in_independent_rows(direction):
    from dataclasses import replace

    from deckkit.graphs import KeepPositions, LayerOrder

    def graph(keys, pairs):
        return replace(
            _context(keys), edges=tuple(LayoutEdge(pair, *pair) for pair in pairs)
        )

    prior = LayeredLayout(direction).layout(graph("acdf", ("ad", "cf")))
    policy = LayeredLayout(
        direction,
        constraints=[KeepPositions(prior), LayerOrder("a", "b"), LayerOrder("e", "f")],
    )
    result = policy.layout(graph("abcdef", ("ad", "be", "cf")))
    assert not result.unmet
    assert all(result.centers[k] == p for k, p in prior.centers.items())


def test_sub_point_solver_residuals_do_not_break_a_shared_track():
    from dataclasses import replace

    context = _fractional_context(
        "ABCDE", 40.1, ("AB", "AC", "AD", "AE", "BC", "CD", "CE")
    )
    policy = LayeredLayout()
    before = policy.layout(context)
    after = replace(policy, constraints=(Pin("A", y=before.centers["A"].y),)).layout(
        context
    )
    assert len(before.waypoints["AD"]) == 2
    assert after.waypoints == before.waypoints


def _fractional_context(keys, width, pairs=()):
    box = Bounds(pt(0), pt(0), pt(width), pt(20))
    return GraphLayoutContext(
        {k: NodeGeometry(box, box, box) for k in keys},
        tuple(LayoutEdge(p, *p) for p in pairs),
        ProposedSize(),
    )


def test_soft_position_ties_ignore_fractional_center_roundoff():
    from deckkit.graphs import KeepPositions, LayerOrder

    prior = LayeredLayout().layout(_fractional_context("df", 40.1))
    policy = LayeredLayout(constraints=[KeepPositions(prior), LayerOrder("e", "f")])
    result = policy.layout(_fractional_context("def", 40.1))
    assert not result.unmet
    assert result.centers["e"].x < result.centers["d"].x


@pytest.mark.parametrize("width", [40, 40.1, 40.2])
def test_expanding_a_tight_guide_does_not_magnify_roundoff(width):
    from deckkit.units import matches

    context = _fractional_context("ABabz", width, ("Aa", "Az", "Bb", "az"))
    layout = LayeredLayout(constraints=[RightOf("b", "a", pt(140))])
    result = layout.layout(context)
    mid = (result.centers["a"].x + result.centers["b"].x) / 2
    assert all(matches(p.x, mid) for p in result.waypoints["Az"])


def test_soft_ties_cannot_hide_a_feasible_order_of_nearby_point_nodes():
    rules = [Pin(k, x=pt(i * 4e-7)) for i, k in enumerate("abc")]
    layout = LayeredLayout(
        node_spacing=pt(0), constraints=[*rules, Pin("b", x=pt(4e-7), strength="weak")]
    )
    points = layout.layout(_fractional_context("cba", 0)).centers
    assert points["a"].x < points["b"].x < points["c"].x


@pytest.mark.parametrize("offset", [0, 30, 150.2])
def test_translating_tightly_packed_fractional_pins_preserves_the_free_slot(offset):
    from deckkit.units import matches

    layout = LayeredLayout(
        constraints=[Pin("c", x=pt(offset)), Pin("a", x=pt(offset + 120.2))]
    )
    points = layout.layout(_fractional_context("abc", 40.1)).centers
    assert matches(points["b"].x, pt(offset + 60.1))


def test_nearly_fitting_a_slot_still_permits_hard_recovery():
    layout = LayeredLayout(
        constraints=[Pin("c", x=pt(30)), Pin("a", x=pt(150.2 - 1e-7))]
    )
    points = layout.layout(_fractional_context("abc", 40.1)).centers
    assert points["b"].x < points["c"].x or points["b"].x > points["a"].x


def test_an_order_with_redundant_pairs_needs_no_interval_capacity_checks():
    from deckkit.graphs._ordering import RowPrecedence

    keys = list(map(str, range(100)))
    pairs = [(a, b) for step in (1, 2) for a, b in zip(keys, keys[step:])]
    for extra in ([], [("0", "z")], [("x", "y")]):
        assert not list(RowPrecedence(pairs + extra).branching_intervals())
    fork = RowPrecedence([*pairs, ("0", "z"), ("z", "99")])
    assert list(fork.branching_intervals()) == [("0", "99", set(keys[1:-1]) | {"z"})]


def test_soft_ties_can_improve_a_feasible_hard_fallback():
    from deckkit.graphs import KeepPositions, LayerOrder

    prior = LayeredLayout().layout(
        _fractional_context("acdfgi", 40, ("ad", "cf", "dg", "fi"))
    )
    context = _fractional_context("abcdefghi", 40, ("ad", "be", "cf", "dg", "eh", "fi"))
    rules = [
        KeepPositions(prior),
        LayerOrder("a", "b"),
        LayerOrder("e", "f"),
        LayerOrder("h", "i"),
        *(Pin(k, x=prior.centers[k].x) for k in "acdf"),
    ]
    result = LayeredLayout(constraints=rules).layout(context)
    assert not result.unmet


@pytest.mark.parametrize("strength", ["strong", "medium", "weak"])
def test_order_search_compares_weighted_cost_below_reporting_threshold(strength):
    from deckkit.constraints import Relation, Term
    from deckkit.graphs import LayerOrder

    layout = LayeredLayout(
        node_spacing=pt(1),
        constraints=[
            LayerOrder("e", "f"),
            Pin("f", x=pt(5)),
            Relation("x", (Term("d", 1e-7),), strength=strength),
        ],
    )
    result = layout.layout(_fractional_context("efd", 4))
    assert result.centers["d"].x == pt(0)


def _limit_trials(monkeypatch):
    from deckkit.constraints import PositionProblem

    calls = 0
    original = PositionProblem.try_solve

    def count(*args, **kwargs):
        nonlocal calls
        calls += 1
        assert calls <= 5
        return original(*args, **kwargs)

    monkeypatch.setattr(PositionProblem, "try_solve", count)


@pytest.mark.parametrize(
    "scale,distance", [(2, 60), (0.5, 60), (1, 0), (1, 70), (1, 49.9)]
)
@pytest.mark.parametrize("other_layer", [False, True])
def test_capacity_uses_measured_offsets_and_end_margins(
    monkeypatch, scale, distance, other_layer
):
    from deckkit.constraints import Relation, Term
    from deckkit.graphs import LayerGap, SameLayer

    if other_layer and distance == 0:
        # A zero offset across layers permits the two centers to coincide.
        distance = 1
    _limit_trials(monkeypatch)
    inside = "abcdef"
    width = 5 * 60 + 2 * (distance if other_layer else max(distance, 60))
    rules = [
        Pin("X", x=pt(0)),
        Pin("Y", x=pt(width - 1)),
        *(
            Relation("x", (Term(a, -scale), Term(b, scale)), ">=", pt(distance * scale))
            for k in inside
            for a, b in [("X", k), (k, "Y")]
        ),
    ]
    if other_layer:
        rules.extend([SameLayer(*inside), LayerGap("X", "a", minimum=1)])
    with pytest.raises(PositionConflict, match="layer capacity"):
        LayeredLayout(constraints=rules).layout(_context("X" + inside + "Y"))


@pytest.mark.parametrize("keys", ["ac", "abc", "acb"])
def test_zero_width_aligned_siblings_reject_coincident_centers_in_any_order(keys):
    layout = LayeredLayout(node_spacing=pt(0), constraints=[Align("a", "c")])
    with pytest.raises(ValueError, match="different layers"):
        layout.layout(_fractional_context(keys, 0))


@pytest.mark.parametrize("widen_first,minimum", [(True, 312), (False, 430)])
def test_capacity_uses_distinct_nodes_at_the_two_ends(
    monkeypatch, widen_first, minimum
):
    from deckkit.constraints import Relation, Term
    from deckkit.graphs import LayerGap, SameLayer

    _limit_trials(monkeypatch)
    inside = "abcdef"
    context = _context("X" + inside + "Y")
    rules = [Pin("X", x=pt(0))]
    if widen_first:
        from dataclasses import replace

        wide = Bounds(pt(0), pt(0), pt(60), pt(20))
        context = replace(
            context, nodes={**context.nodes, "a": NodeGeometry(wide, wide, wide)}
        )
        rules.extend([SameLayer(*inside), LayerGap("X", "a", minimum=1)])
    for k in inside:
        for a, b in (("X", k), (k, "Y")):
            if widen_first:
                rules.append(Relation("x", (Term(b), Term(a, -1)), ">=", pt(1)))
            else:
                rules.append(RightOf(b, a, pt(20 if k == "a" else 30), minimum=True))
    with pytest.raises(PositionConflict, match="layer capacity"):
        LayeredLayout(constraints=[*rules, Pin("Y", x=pt(minimum - 1))]).layout(context)
    LayeredLayout(constraints=[*rules, Pin("Y", x=pt(minimum))]).layout(context)
