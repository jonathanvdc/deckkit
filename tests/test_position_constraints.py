import pytest

from deckkit.constraints import PositionConflict, Relation, Term, solve_positions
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
