"""Build comparisons operate on final placements in one logical slide."""

import pytest

from deckkit import Deck
from deckkit.animation import SlideTimeline
from deckkit.units import pt
from deckkit.views import HStack, Rectangle, Slide, Text, VStack


def builds(*views):
    class Example(Slide):
        def timeline(self):
            return SlideTimeline.steps(len(views))

        def body(self, context):
            return views[context.state["step"]]

    return Deck([Example()]).inspect().slide(1)


def test_shared_index_tracks_actual_parent_of_keyed_occurrences(compiler):
    child = Text("hello").key("label")
    views = [VStack(HStack(child), HStack()), VStack(HStack(), HStack(child))]
    first, second = [compiler.compile_view(v, inspect=True) for v in views]
    before = first.layout.find(key="label")
    after = second.layout.lookup(before.identity)
    assert first.layout.parent(first.layout.root) is None
    left = first.layout.parent(before)
    right = second.layout.parent(after)
    assert left.identity != right.identity
    with pytest.raises(ValueError, match="selected scene"):
        second.layout.parent(before)
    (change,) = [c for c in compiler.changes(first, second) if c.kind == "reparent"]
    assert (change.before, change.after) == (str(left.identity), str(right.identity))


def test_reconciliation_matches_by_type_even_for_same_serialized_name(compiler):
    def make_type():
        class Label(Text):
            pass

        return Label

    before, after = [
        compiler.compile_view(make_type()("hello").key("same")) for _ in range(2)
    ]
    assert {change.kind for change in compiler.changes(before, after)} == {
        "insert",
        "remove",
    }


def test_compare_separates_ancestor_motion_from_local_motion():
    def stack(x, y):
        return (
            HStack(Text("word").key("inner").offset(y=pt(y)))
            .key("outer")
            .offset(x=pt(x))
        )

    slide = builds(stack(0, 0), stack(20, 0), stack(20, 5))
    first, second = slide.comparisons()
    inner = first.before.layout.find(key="inner")
    child = first.lookup(inner.identity)
    assert child.moved and child.inherited_movement and not child.moved_locally
    assert child.displacement.x == pt(20)
    assert second.lookup(inner.identity).moved_locally
    assert slide.compare(2, 0).lookup(inner.identity).displacement.y == pt(-5)
    assert not slide.compare(0, 0).moved
    with pytest.raises(IndexError):
        slide.compare(0, -1)
    with pytest.raises(ValueError, match="tolerance"):
        slide.compare(0, 2, tolerance=pt(-1))


def test_visibility_reparenting_resizing_and_replacement_are_independent():
    child = Text("word").key("child")
    a = VStack(
        HStack(child),
        HStack(),
        Text("old").key("x"),
        Rectangle().frame(width=pt(10)).key("frame"),
    )
    b = VStack(
        HStack(),
        HStack(child.hidden()),
        Rectangle().key("x"),
        Rectangle().frame(width=pt(11)).key("frame"),
    )
    slide = builds(a, b)
    diff = slide.compare(0, 1)
    assert [p.after.key for p in diff.reparented] == ["child"]
    assert [p.after.key for p in diff.visibility_changed] == ["child"]
    assert any(p.after.key == "child" for p in diff.visible_bounds_changed)
    assert [p.key for p in diff.removed] == ["x"]
    assert [p.key for p in diff.inserted] == ["x"]
    assert any(p.before.key == "frame" for p in diff.resized)
    assert (
        not slide.compare(0, 1, tolerance=pt(1))
        .lookup(diff.before.layout.find(key="frame").identity)
        .resized
    )


def test_comparison_uses_scopes_and_local_allocation_under_rotation():
    from deckkit.animation import StepEnum
    from deckkit.views import Variants

    class Stage(StepEnum):
        FIRST = "one"
        LAST = "two"

    def columns(angle):
        return HStack(
            *(
                Variants({0: Text(k).key(0)}, selection=0)
                .key(k)
                .rotation(angle if k == "a" else 0)
                for k in ("a", "b")
            )
        )

    diff = builds(columns(0), columns(90)).compare(Stage.FIRST, Stage.LAST)
    a, b = diff.before.layout.find_all(key=0)
    match = diff.lookup(a.identity)
    assert match.rotated and match.bounds_changed and not match.resized
    assert not diff.lookup(b.identity).rotated
    assert not diff.inserted and not diff.removed


def test_selected_keys_and_fitted_sizes_are_final_decisions():
    from deckkit.views import Code, Variants, ViewThatFits

    def view(key, width):
        return VStack(
            Variants({"A": "same", "B": "same"}, selection=key, reserve=None).key(
                "variant"
            ),
            ViewThatFits(
                Rectangle().frame(width=pt(130)),
                Rectangle().frame(width=pt(20)),
                axes="width",
            ).key("choice"),
            Code("0123456789").fit_font(sizes=[pt(10), pt(24)]).key("fit"),
        ).frame(width=pt(width))

    diff = builds(view("A", 190), view("B", 95)).compare(0, 1)
    assert {p.before.key for p in diff.selection_changed} == {"variant", "choice"}
    assert diff.before.layout.find(key="variant").selection == ("A",)
    assert diff.after.layout.find(key="variant").selection == ("B",)
    for scene in (diff.before, diff.after):
        choice = scene.layout.find(key="choice")
        assert choice.selection == (choice.children[0].identity,)
    (fit,) = [p for p in diff.font_size_changed if p.before.key == "fit"]
    assert fit.before.fitted_font_size == pt(24)
    assert fit.after.fitted_font_size == pt(10)


def test_route_changes_are_independent_of_attachment_changes():
    from deckkit.annotations import Anchor, Annotated, Connector, Polyline
    from deckkit.geometry import RelativePoint, Point

    def diagram(x, gap):
        boxes = HStack(
            *(
                Rectangle().frame(width=pt(40), height=pt(20)).key(name)
                for name in ("a", "b")
            ),
            spacing=pt(gap),
        )
        return Annotated(
            boxes,
            Connector(
                Anchor("a", RelativePoint.bottom),
                Anchor("b", RelativePoint.bottom),
                key="edge",
                route=Polyline(Point(pt(x), pt(40))),
            ),
        )

    slide = builds(diagram(50, 40), diagram(70, 40), diagram(70, 60))
    reroute, move = slide.comparisons()
    (edge,) = reroute.routes_changed
    assert edge.before.key == "edge" and not edge.bounds_changed
    assert not reroute.attachments_changed
    (end,) = move.attachments_changed
    assert end.route_changed and end.changed_anchors == ("end",)
    assert move.anchors_changed == (end,)
