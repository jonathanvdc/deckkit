import pytest

from deckkit.constraints import (
    AlignX,
    AlignY,
    Below,
    Between,
    Pin,
    PositionConflict,
    Relation,
    RightOf,
    Term,
    solve_positions,
)
from deckkit.geometry import Bounds
from deckkit.units import pt


def box(w=10, h=20):
    return Bounds(pt(0), pt(0), pt(w), pt(h))


def test_solve_linear_relations_on_measured_box_edges():
    pin = Relation("x", (Term("a", at=1),), value=pt(40))
    after = Relation("x", (Term("b", at=0), Term("a", -1, at=1)), ">=", pt(10))
    prefer = Relation("x", (Term("b"),), value=pt(30), strength="strong")
    result = solve_positions({"a": box(), "b": box(40)}, [pin, after, prefer])
    assert result.centers["a"].x == pt(35)
    assert result.centers["b"].x == pt(70)
    (issue,) = result.unmet
    assert issue.constraint is prefer and issue.error == pt(40)


def test_conflicts_identify_only_participating_authored_declarations():
    start = Relation("x", (Term(0),))
    end = Relation("x", (Term(0),), ">=", pt(20))
    other = Relation("y", (Term(0),))
    with pytest.raises(PositionConflict) as error:
        solve_positions({0: box()}, [other, start, end])
    assert error.value.constraints == (start, end)


def test_reference_validation_and_empty_solutions():
    assert not solve_positions({}, []).centers
    with pytest.raises(ValueError, match="Unknown position target"):
        solve_positions({}, [Relation("x", (Term("oops"),))])
    with pytest.raises(ValueError, match="strength"):
        Relation("x", (Term("a"),), strength="stronger")
    with pytest.raises(ValueError, match="nonzero"):
        Term("a", 0)


def test_align_edges_pin_one_axis_and_space_from_measured_extent():
    result = solve_positions(
        {"a": box(), "b": box(40, 30), "c": box(10, 8)},
        [
            Pin("a", pt(30), pt(40)),
            RightOf("b", "a", gap=pt(20)),
            AlignY("a", "b", at=1),
            Below("c", "b", gap=pt(9), minimum=True),
            Pin("c", y=pt(80), strength="weak"),
            AlignX("b", "c", at=0),
        ],
    )
    assert result.centers["b"].x == pt(75)
    assert result.centers["b"].y == pt(35)
    assert result.centers["c"].x == pt(60)
    assert result.centers["c"].y == pt(80)
    assert not result.unmet


def test_branch_center_interpolates_other_centers():
    result = solve_positions(
        {i: box() for i in range(3)},
        [
            Pin(0, y=pt(20)),
            Pin(2, y=pt(100)),
            Between(1, 0, 2, axis="y", fraction=0.25),
            AlignX(0, 1, 2),
        ],
    )
    assert result.centers["1"].y == pt(40)


def test_conveniences_validate_author_inputs():
    with pytest.raises(ValueError, match="distinct"):
        AlignX(0, "0")
    with pytest.raises(ValueError, match="coordinate"):
        Pin(0)
    with pytest.raises(ValueError, match="fraction"):
        AlignY(1, 2, at=1.1)
    with pytest.raises(TypeError):
        Below(0, 1, gap=10)


def test_distribution_solves_for_equal_clearances_between_different_shapes():
    from deckkit.constraints import DistributeX, DistributeY

    boxes = {0: box(), 1: box(20), 2: box(30), 3: box(40)}
    dist = DistributeX(0, 1, 2, 3, minimum_gap=pt(10))
    result = solve_positions(
        boxes,
        [Pin(0, x=pt(5)), Pin(3, x=pt(140)), dist, DistributeY(0, 1, 2, 3, gap=pt(4))],
    )
    assert [c.x for c in result.centers.values()] == [pt(x) for x in (5, 40, 85, 140)]
    assert result.centers["3"].y - result.centers["0"].y == pt(72)
    with pytest.raises(PositionConflict) as problem:
        solve_positions(boxes, [Pin(0, x=pt(5)), Pin(3, x=pt(90)), dist])
    assert problem.value.constraints[-1] is dist


def test_relative_view_uses_intrinsic_sizes_and_hidden_reservations(compiler):
    from deckkit.views import ConstraintLayout, Rectangle

    layout = ConstraintLayout(
        {
            "a": Rectangle().frame(width=pt(10), height=pt(20)),
            "b": Rectangle().frame(width=pt(40), height=pt(30)).hidden(),
        },
        [RightOf("b", "a", gap=pt(25)), AlignY("a", "b")],
    )
    measured = compiler.compile_view(layout, inspect=True).layout
    a, b = measured.find(key="a"), measured.find(key="b")
    assert b.hidden and a.bounds.center.y == b.bounds.center.y
    assert b.bounds.x - a.bounds.x == pt(35)
    assert measured.root.bounds.width == pt(75)


def test_named_guide_is_a_measured_anchor_for_connectors(compiler):
    from deckkit.annotations import Anchor, Annotated, Connector
    from deckkit.views import ConstraintLayout, Rectangle

    diagram = ConstraintLayout(
        {"a": Rectangle().frame(width=pt(10), height=pt(10))},
        [Pin("a", pt(0), pt(0)), RightOf("exit", "a", gap=pt(20)), AlignY("exit", "a")],
        guides=["exit"],
    ).key("layout")
    view = Annotated(
        diagram,
        Connector(Anchor("a"), Anchor.descendant("layout", "exit"), key="arrow"),
    )
    layout = compiler.compile_view(view, inspect=True).layout
    assert layout.find(key="arrow").path.length == pt(25)
    assert layout.find(key="layout").bounds.width == pt(10)


def test_named_items_and_guides_cannot_shadow_each_other():
    from deckkit.views import ConstraintLayout

    with pytest.raises(ValueError, match="distinct"):
        ConstraintLayout({1: "one"}, [], guides=["1"])
    with pytest.raises(ValueError, match="Duplicate"):
        ConstraintLayout({1: "one", "1": "also one"}, [])


def test_inspection_can_report_relaxed_position_preferences():
    from deckkit import Deck
    from deckkit.inspection import check_positions
    from deckkit.views import ConstraintLayout, Slide

    content = ConstraintLayout(
        {"a": "label"}, [Pin("a", x=pt(80)), Pin("a", x=pt(65), strength="medium")]
    ).key("diagram")
    scene = Deck([Slide(content)]).inspect().slide(1).state()
    assert not scene.diagnostics
    (issue,) = scene.check(check_positions)
    assert issue.location.key == "diagram"
    assert issue.details.error == pt(15)
    assert issue.details.relation.strength == "medium"


def test_conflicts_consider_the_entire_failing_declaration():
    from deckkit.constraints import DistributeX

    first = AlignX("a", "c")
    second = AlignX("b", "c")
    dist = DistributeX("a", "b", "c", gap=pt(5))
    with pytest.raises(PositionConflict) as error:
        solve_positions({k: box() for k in "abc"}, [first, second, dist])
    assert error.value.constraints == (second, dist)


def test_origin_contributes_to_fit_before_a_container_recenters_content(compiler):
    from deckkit.views import ConstraintLayout, Rectangle, ViewThatFits

    pinned = ConstraintLayout(
        {"a": Rectangle().frame(width=pt(10), height=pt(10))}, [Pin("a", x=pt(100))]
    )

    def selected(width):
        view = ViewThatFits(
            pinned, Rectangle().frame(width=pt(10)).key("fallback"), axes="width"
        ).frame(width=pt(width))
        return compiler.compile_view(view, inspect=True).layout

    assert selected(105).find(key="a")
    assert selected(104).find(key="fallback")


def test_axis_specific_rules_are_immutable_and_small_coefficients_rejected():
    from dataclasses import FrozenInstanceError

    rule = RightOf("a", "b")
    with pytest.raises(FrozenInstanceError):
        rule.axis = "y"
    with pytest.raises(ValueError, match="1e-7"):
        Term(0, 1e-9)


def test_weak_authored_pin_outranks_input_positions_even_at_large_leverage():
    solution = solve_positions(
        {k: box() for k in "abc"},
        [
            Pin("a", x=pt(0)),
            Pin("b", x=pt(0.05), strength="weak"),
            Between("b", "a", "c", axis="x", fraction=0.0005),
        ],
    )
    assert not solution.unmet
    assert solution.centers["c"].x.points == pytest.approx(100)


def test_input_breaks_equal_cost_ties_without_freezing_individual_residuals():
    for pins in [(0, 100), (100, 0)]:
        initial = Bounds(pt(50), pt(0), pt(10), pt(10))
        rules = [Pin("a", x=pt(x), strength="weak") for x in pins]
        solved = solve_positions({"a": initial}, rules)
        assert solved.centers["a"].x == pt(55)
        assert sum((item.error for item in solved.unmet), pt(0)) == pt(100)


def test_soft_constraints_with_fractional_geometry_do_not_create_artificial_conflicts():
    result = solve_positions(
        {k: box() for k in "abc"},
        [
            RightOf("b", "a", pt(22.9), strength="strong"),
            Between("b", "a", "c", "x", 0.0005, "weak"),
            Between("a", "b", "c", "x", 0.9, "weak"),
        ],
    )
    assert result.unmet
    assert (result.centers["b"].x - result.centers["a"].x).points == pytest.approx(32.9)


def test_combined_weights_reject_near_cancellation_but_allow_constant_width():
    with pytest.raises(ValueError, match="finite weight"):
        solve_positions(
            {"a": box()},
            [Relation("x", (Term("a"), Term("a", -0.999999999)), value=pt(1e-7))],
        )
    assert not solve_positions(
        {"a": box()},
        [Relation("x", (Term("a", at=1), Term("a", -1, at=0)), value=pt(10))],
    ).unmet
    assert tuple(Between("a", "b", "c", "x", 0.9999999).relations())


def test_initial_coordinates_survive_when_stays_would_change_authored_optimum():
    result = solve_positions(
        {"a": box(), "b": box()},
        [Relation("x", (Term("a", 1e-7),), value=pt(1e-5), strength="weak")],
    )
    assert result.centers["a"].x.points == pytest.approx(100)
    assert result.centers["a"].y == box().center.y
    assert result.centers["b"] == box().center


def test_position_problem_shares_declarations_without_sharing_trial_state():
    from deckkit.constraints import PositionProblem

    calls = []
    pref = Pin("a", x=pt(100), strength="strong")

    class Custom:
        def relations(self):
            calls.append(True)
            return pref.relations()

    rule = Custom()
    problem = PositionProblem({"a": box()}, [rule])
    one = Pin("a", x=pt(10))
    two = Pin("a", x=pt(20))
    assert problem.try_solve([one, two]) is None
    assert problem.solve([one]).penalty > problem.solve([two]).penalty
    assert problem.solve().penalty == 0
    assert problem.solve([one]).unmet[0].constraint is rule
    assert problem.relations_for("x", required=False) == tuple(pref.relations())
    assert not problem.relations_for("x", required=True)
    assert not problem.relations_for("y")
    assert problem.targets("x") == {"a"}
    with pytest.raises(ValueError, match="axis"):
        problem.relations_for("z")
    with pytest.raises(PositionConflict) as error:
        problem.solve([one, two])
    assert error.value.constraints == (one, two)
    assert len(calls) == 1


def test_position_problem_ranks_trials_by_weighted_errors_before_reporting_tolerance():
    from deckkit.constraints import PositionProblem, Relation, Term

    problem = PositionProblem(
        {"a": box()},
        [
            Relation("x", (Term("a", 9e-7),), strength="strong"),
            Pin("a", x=pt(0.7), strength="weak"),
        ],
    )
    zero = problem.solve([Pin("a", x=pt(0))])
    one = problem.solve([Pin("a", x=pt(1))])
    assert zero.penalty < one.penalty
    assert one.penalty == pytest.approx(1.2)
    assert len(one.unmet) == 1


def test_rejected_placement_trial_cannot_mask_an_unknown_target():
    from deckkit.constraints import PositionProblem

    problem = PositionProblem({0: box()}, [Pin(0, x=pt(5))])
    with pytest.raises(ValueError, match="missing"):
        problem.try_solve([Pin(0, x=pt(6)), Pin("missing", x=pt(0))])


@pytest.mark.parametrize("op,sign", [("==", 1), (">=", -1), ("<=", 1)])
def test_trial_penalty_counts_small_scaled_violations_on_the_correct_side(op, sign):
    from deckkit.constraints import PositionProblem, Relation, Term

    problem = PositionProblem(
        {"a": box()}, [Relation("x", (Term("a", 9e-7),), op, strength="strong")]
    )
    result = problem.solve([Pin("a", x=pt(0.01 * sign))])
    assert result.penalty == pytest.approx(0.009)
    if op != "==":
        assert problem.solve([Pin("a", x=pt(-0.01 * sign))]).penalty == 0


def test_high_leverage_stays_preserve_optimum_and_independent_axis_ties():
    from deckkit.constraints import Relation, Term

    initial = Bounds(pt(0), pt(0), pt(10), pt(20))
    for x in (10, 100):
        solution = solve_positions(
            {"a": initial},
            [
                Relation("x", (Term("a", 1e-7),), value=pt(x * 1e-7), strength="weak"),
                Pin("a", y=pt(0), strength="weak"),
                Pin("a", y=pt(100), strength="weak"),
            ],
        )
        assert solution.centers["a"].x.points == pytest.approx(x)
        assert solution.centers["a"].y == pt(10)
        assert solution.penalty == pytest.approx(100)


def test_required_rows_with_small_coefficients_are_order_independent():
    from deckkit.constraints import PositionProblem, Relation, Term

    pin = Pin("a", x=pt(0.05))
    zero = Relation("x", (Term("a", 1e-7),))
    for rules in ([pin, zero], [zero, pin]):
        assert PositionProblem({"a": box()}, rules).try_solve() is None


def test_trial_penalty_is_independent_of_variable_allocation_order():
    from itertools import permutations

    from deckkit.constraints import Relation, Term

    rules = [
        Pin("a", x=pt(100)),
        Pin("b", x=pt(0.1)),
        Pin("c", x=pt(-100)),
        Relation(
            "x",
            (Term("a", 1e6), Term("b"), Term("c", 1e6)),
            value=pt(0.1),
            strength="strong",
        ),
    ]
    for keys in permutations("abc"):
        assert solve_positions({k: box() for k in keys}, rules).penalty == 0


def test_input_tie_breakers_ignore_large_unrelated_constant_costs():
    from deckkit.constraints import Relation, Term

    solution = solve_positions(
        {"a": box()},
        [
            Relation("x", (Term("a", 1e-7),), value=pt(1e-5), strength="weak"),
            Pin("a", y=pt(0)),
            Pin("a", y=pt(100), strength="strong"),
        ],
    )
    assert solution.centers["a"].x.points == pytest.approx(100)


def test_small_required_coefficients_still_matter_when_terms_cancel():
    from deckkit.constraints import Relation, Term

    box = Bounds(pt(0), pt(0), pt(10), pt(10))
    rule = Relation(
        "x", (Term("a", 1e-7, at=1), Term("a", -1e-7, at=0)), value=pt(10.05e-7)
    )
    with pytest.raises(PositionConflict):
        solve_positions({"a": box}, [rule])


def test_roundoff_on_a_strong_equation_does_not_reject_measured_tie_breakers():
    from deckkit.constraints import AlignY, Relation, Term

    bounds = {
        k: Bounds(pt(x - w / 2), pt(0), pt(w), pt(20))
        for k, x, w in (("a", 50, 60.4), ("b", 20, 40), ("c", 80, 40))
    }
    result = solve_positions(
        bounds,
        [
            Relation(
                "x", (Term("b"), Term("a", -1)), value=pt(-30.2), strength="strong"
            ),
            RightOf("c", "b", pt(20), minimum=True),
            AlignY("b", "c"),
        ],
    )
    assert all(p.y == pt(10) for p in result.centers.values())
    assert result.centers["b"].x.points == pytest.approx(19.8)
    assert result.penalty == 0


@pytest.mark.parametrize("scale", [1e-7, 1, 1e8])
def test_required_center_differences_are_independent_of_equation_units(scale):
    result = solve_positions(
        {"a": box(), "b": box()},
        [
            Pin("a", x=pt(107.1)),
            Pin("b", x=pt(137.2)),
            Relation(
                "x", (Term("b", scale), Term("a", -scale)), value=pt(30.1 * scale)
            ),
        ],
    )
    assert not result.unmet


def test_measured_offsets_merge_terms_reverse_comparisons_and_keep_strongest_required():
    from deckkit.constraints import PositionProblem

    rules = [
        RightOf("b", "a", pt(6), minimum=True),
        Relation("x", (Term("b", -2), Term("a"), Term("a")), "<=", pt(-46)),
        RightOf("b", "a", pt(100), strength="strong"),
        Below("b", "a", pt(5)),
        Pin("b", y=pt(10)),
    ]
    problem = PositionProblem({"a": box(), "b": box(20, 40)}, iter(rules))
    assert problem.minimum_offsets("x") == {("a", "b"): pt(23)}
    assert problem.minimum_offsets("y") == {("a", "b"): pt(35), ("b", "a"): pt(-35)}
    assert problem.relations_for("x") == tuple(
        r for rule in rules[:3] for r in rule.relations()
    )
    assert len(problem.relations_for("x", required=True)) == 2
    assert problem.targets("y", required=False) == frozenset()
    with pytest.raises(ValueError, match="axis"):
        problem.minimum_offsets("z")


@pytest.mark.parametrize("scale", [1, 1e8])
def test_required_rows_keep_common_units_after_cancellation_or_mixed_weights(scale):
    bounds = {key: box(19.4) for key in "abc"}
    width = Relation(
        "x",
        (Term("a", scale, at=0.8), Term("a", -scale, at=0.3)),
        value=pt(9.7 * scale),
    )
    center = Relation("x", (Term("a", scale), Term("b", scale), Term("c", -2 * scale)))
    pins = [Pin("a", x=pt(19)), Pin("b", x=pt(22.2)), Pin("c", x=pt(20.6))]
    assert not solve_positions(bounds, [*pins, width, center]).unmet


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("center", [5, 1000])
@pytest.mark.parametrize("weight", [100, 1000])
def test_normalization_cannot_erase_a_required_difference_during_elimination(
    reverse, center, weight
):
    from deckkit.constraints import PositionProblem

    rules = [
        Relation("x", (Term("a", weight), Term("b", -weight - 5e-7))),
        Relation("x", (Term("a", weight), Term("b", -weight))),
    ]
    if reverse:
        rules.reverse()
    origin = Bounds(pt(center - 5), pt(0), pt(10), pt(10))
    problem = PositionProblem({"a": origin, "b": origin}, rules)
    pin = Pin("a", x=pt(center))
    assert problem.try_solve([pin]) is None
    with pytest.raises(PositionConflict) as error:
        problem.solve([pin, Pin("a", y=pt(15))])
    assert error.value.constraints == (*rules, pin)
    result = problem.solve()
    assert all(point.x == pt(0) for point in result.centers.values())


def test_offsets_exclude_chains_and_almost_balanced_coefficients():
    from deckkit.constraints import PositionProblem

    rules = [
        RightOf("b", "a", minimum=True),
        RightOf("c", "b", minimum=True),
        Relation("x", (Term("a", -1), Term("d", 1.0000000001)), ">=", pt(20)),
    ]
    problem = PositionProblem({k: box() for k in "abcd"}, rules)
    assert problem.minimum_offsets("x") == {("a", "b"): pt(10), ("b", "c"): pt(10)}


@pytest.mark.parametrize(
    "axis,link", [("x", None), ("y", None), ("x", "weak"), ("x", "required")]
)
def test_solver_retries_are_local_to_connected_coordinates(axis, link):
    rules = [
        Relation("x", (Term("a", 100), Term("b", -100.0000005))),
        Relation("x", (Term("a", 100), Term("b", -100))),
        Pin("c", **{axis: pt(107.1)}),
        Pin("d", **{axis: pt(137.2)}),
        Relation(axis, (Term("d", 1e8), Term("c", -1e8)), value=pt(30.1e8)),
    ]
    if link:
        rules.append(RightOf("c", "b", minimum=True, strength=link))
    solved = solve_positions({k: box() for k in "abcd"}, rules)
    assert solved.centers["a"].x == solved.centers["b"].x == pt(0)
    assert getattr(solved.centers["c"], axis).points == pytest.approx(107.1)


@pytest.mark.parametrize("reverse", [True, False])
def test_soft_suggestion_cannot_turn_a_near_singular_equality_into_a_conflict(reverse):
    bounds = {k: Bounds(pt(-5), pt(0), pt(10), pt(20)) for k in "ab"}
    rules = [Relation("x", (Term("a"), Term("b", -1.000000001))), AlignX("a", "b")]
    if reverse:
        rules.reverse()
    prefer = Pin("a", x=pt(50), strength="weak")
    solved = solve_positions(bounds, [*rules, prefer])
    assert solved.centers["a"].x == solved.centers["b"].x == pt(0)
    assert solved.unmet[0].constraint == prefer
    assert solved.penalty == pytest.approx(50)


@pytest.mark.parametrize("strength", ["strong", "required"])
def test_cancelled_anchor_terms_do_not_loosen_the_remaining_equation(strength):
    from deckkit.constraints import PositionProblem

    problem = PositionProblem(
        {"a": box(), "b": box()},
        [
            Relation(
                "x",
                (Term("a", 1e8, at=1), Term("a", -1e8, at=1), Term("b", 1e-7)),
                strength=strength,
            ),
            Pin("b", x=pt(0.53), strength="weak"),
        ],
    )
    assert problem.solve([Pin("b", x=pt(0))]).penalty == pytest.approx(0.53)
    shifted = problem.try_solve([Pin("b", x=pt(1))])
    if strength == "required":
        assert shifted is None
    else:
        assert shifted.penalty == pytest.approx(0.57)


def test_position_inspection_projects_authored_relation_and_term_subclasses(compiler):
    from dataclasses import dataclass, field

    from deckkit.inspection import check_positions
    from deckkit.layout.policies import PositionDecisions
    from deckkit.views import ConstraintLayout

    @dataclass(frozen=True)
    class Weighted(Term):
        metadata: dict = field(default_factory=dict)

    @dataclass(frozen=True)
    class Rule(Relation):
        metadata: dict = field(default_factory=dict)

    @dataclass(frozen=True)
    class Custom(PositionDecisions):
        metadata: dict = field(default_factory=dict)

    rule = Rule(
        "x", (Weighted("a"),), value=pt(65), strength="medium", label="preferred center"
    )
    rules = [Pin("a", x=pt(80)), rule]
    solution = solve_positions({"a": box()}, rules)
    assert solution.unmet[0].relation is rule
    view = ConstraintLayout({"a": "label"}, rules)
    scene = compiler.compile_view(view, trace=True).inspect()
    findings = scene.check(check_positions)
    assert "preferred center" in findings.summary()
    expected = Relation(
        "x", (Term("a"),), value=pt(65), strength="medium", label="preferred center"
    )
    assert findings[0].details.relation == expected
    assert scene.layout.root.measurement.result.decisions.unmet[0].relation == expected
    assert type(Custom.from_violations(solution.unmet).detached()) is PositionDecisions


@pytest.mark.parametrize("additional", [True, False])
def test_position_problems_validate_the_extension_contract_at_expansion(additional):
    from deckkit.constraints import PositionProblem

    class OneRelation:
        def relations(self):
            return Relation("x", (Term("a"),))

    class Nested:
        def relations(self):
            yield Pin("a", x=pt(3))

    for rule, message in (
        (1, "position constraint with relations"),
        (OneRelation(), "OneRelation.*iterable of Relation"),
        (Nested(), "Nested.*yield Relation values, got Pin"),
    ):
        with pytest.raises(TypeError, match=message):
            problem = PositionProblem({"a": box()}, [] if additional else [rule])
            problem.solve([rule] if additional else [])


def test_relation_uses_plain_spellings_for_string_backed_constants():
    from enum import Enum

    class Style(str, Enum):
        MODE = "medium"

    class Unhashable(str):
        __hash__ = None

    relation = Relation(
        Unhashable("x"),
        (Term("a"),),
        Unhashable("=="),
        strength=Style.MODE,
        label=Unhashable("label"),
    )
    assert all(
        type(s) is str
        for s in (relation.axis, relation.op, relation.strength, relation.label)
    )
    assert relation.strength == "medium"
    assert hash(relation) == hash(
        Relation("x", (Term("a"),), strength="medium", label="label")
    )
