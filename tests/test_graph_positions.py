import pytest

from deckkit.constraints import AlignX, AlignY, Below, Pin, PositionConflict, RightOf
from deckkit.drawables import DrawableRectangle
from deckkit.geometry import Bounds, Point
from deckkit.graphs import Edge, Graph, GraphLayoutContext, NodeGeometry, RelativeLayout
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
    rules = [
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
