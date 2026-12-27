"""Build comparisons operate on final placements in one logical slide."""

import pytest

from deckkit import Deck
from deckkit.animation import SlideTimeline
from deckkit.inspection import ChangeKind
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
    assert (change.before, change.after) == (left.identity, right.identity)


def test_reconciliation_matches_by_type_even_for_same_serialized_name(compiler):
    def make_type():
        class Label(Text):
            pass

        return Label

    before, after = [
        compiler.compile_view(make_type()(s).key("same")) for s in ("a", "much wider")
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
    assert child.displacement().x == pt(20)
    assert second.lookup(inner.identity).moved_locally
    assert slide.compare(2, 0).lookup(inner.identity).displacement().y == pt(-5)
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
    assert [p.after.key for p in diff.find_all(changed=ChangeKind.PARENT)] == ["child"]
    assert [p.after.key for p in diff.find_all(changed=ChangeKind.VISIBILITY)] == [
        "child"
    ]
    assert any(
        p.after.key == "child" for p in diff.find_all(changed=ChangeKind.VISIBLE_BOUNDS)
    )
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
    assert [p.identity for p in diff.find_all(key="0")] == [a.identity, b.identity]
    assert diff.find(key=0, scope=b.scope).identity == b.identity
    assert not diff.find_all(key=0, scope=b.scope, where=lambda p: p.rotated)
    match = diff.lookup(a.identity)
    assert match.rotated and match.bounds_changed() and not match.resized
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

    slide = builds(view("A", 190), view("B", 95))
    diff = slide.compare(0, 1)
    assert {
        p.before.key for p in diff.find_all(where=lambda p: p.selection_changed)
    } == {"variant", "choice"}
    assert diff.before.layout.find(key="variant").decisions.variant == "A"
    assert diff.after.layout.find(key="variant").decisions.variant == "B"
    for scene in (diff.before, diff.after):
        choice = scene.layout.find(key="choice")
        assert choice.decisions.alternatives == (choice.children[0].identity,)
    (fit,) = [
        p
        for p in diff.find_all(changed=ChangeKind.FITTED_FONT_SIZE)
        if p.before.key == "fit"
    ]
    assert fit.before.decisions.font_size == pt(24)
    assert fit.after.decisions.font_size == pt(10)
    from deckkit.inspection import stable_fitted_font_size

    (size,) = slide.check(stable_fitted_font_size(key="fit"))
    assert size.details.before == pt(24)


def test_route_changes_are_independent_of_attachment_changes():
    from deckkit.annotations import Anchor, Annotated, Connector, Polyline
    from deckkit.geometry import Point, RelativePoint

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
    (edge,) = reroute.find_all(changed=ChangeKind.ROUTE)
    assert edge.before.key == "edge" and not edge.bounds_changed()
    assert not reroute.find_all(changed=ChangeKind.ATTACHMENT)
    svg = reroute.render_svg(root="edge")
    assert 'data-layer="before-path"' in svg and 'data-layer="after-path"' in svg
    (end,) = move.find_all(changed=ChangeKind.ATTACHMENT)
    assert end.route_changed and end.changed_anchors == ("end",)
    assert move.find_all(changed=ChangeKind.ANCHOR) == (end,)
    from deckkit.inspection import ComparisonOverlay

    svg = move.within("edge").render_svg(overlay=ComparisonOverlay(attachments=True))
    assert 'data-layer="attachment-movement"' in svg and 'data-anchor="end"' in svg
    assert ">end</text>" not in svg
    annotated = move.within("edge").render_svg(
        overlay=ComparisonOverlay(attachments=True, captions=True)
    )
    assert ">end (" in annotated

    from deckkit.inspection import stable_anchor, stable_path

    paths = slide.check(stable_path(key="edge"))
    assert [d.location.step for d in paths] == [1, 2]
    assert len(paths.grouped()) == 2
    (anchor,) = slide.check(stable_anchor("end", key="edge")).grouped()
    assert anchor.steps == (2,)


def test_stability_compares_to_first_step_and_groups_drift():
    from deckkit.inspection import DiagnosticCode, stable_bounds, stable_position

    slide = builds(*(Text("a").key("x").offset(x=pt(x)) for x in (0, 1, 2, 2)))
    assert all(not diff.moved for diff in slide.comparisons(tolerance=pt(1)))
    findings = slide.check(
        stable_position(key="x", tolerance=pt(1)),
        stable_bounds(key="x", tolerance=pt(2)),
    )
    (group,) = findings.grouped()
    assert group.steps == (2, 3)
    assert group.first.code == DiagnosticCode.UNSTABLE_POSITION
    evidence = group.first.details
    assert evidence.baseline_step == 0
    assert evidence.after.x - evidence.before.x == pt(2)


def test_stability_requires_an_unambiguous_baseline_and_tracks_identity():
    from deckkit.inspection import stable_bounds, stable_path
    from deckkit.views import Variants

    view = HStack(
        *(Variants({0: Text(k).key("x")}, selection=0).key(k) for k in ("l", "r"))
    )
    slide = builds(view, view)
    with pytest.raises(LookupError, match="found 2"):
        slide.check(stable_bounds(key="x"))
    scope = slide.state().layout.find(key="l").find(key="x").scope
    assert not slide.check(stable_bounds(key="x", scope=scope))
    with pytest.raises(LookupError, match="found 0"):
        slide.check(stable_bounds(key="typo"))
    with pytest.raises(LookupError, match="No Path"):
        slide.check(stable_path(key="l"))
    replacement = builds(Text("a").key("x"), Rectangle().key("x"))
    (missing,) = replacement.check(stable_bounds(key="x"))
    assert missing.location.step == 1 and missing.location.key == "x"
    assert missing.details.after is None


def test_deck_checks_keep_baselines_per_slide_and_mix_with_scene_rules():
    from deckkit.inspection import SlideCheck, check_layout, stable_font_size

    class Label(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            return Text("hello").font(size=pt(20 + context.state["step"])).key("label")

    calls = []

    def record(slide):
        calls.append(slide.location.number)
        return ()

    report = Deck([Label(), Label()]).inspect()
    findings = report.check(
        check_layout, SlideCheck(record), stable_font_size(key="label")
    )
    assert calls == [1, 2]
    assert [(d.location.slide, d.location.step) for d in findings] == [(1, 1), (2, 1)]
    assert findings[0].details.after[0].size == pt(21)


def test_comparison_overlay_is_directional_and_scoped(tmp_path):
    from xml.etree import ElementTree

    from deckkit.inspection import ComparisonOverlay

    def scene(x):
        return VStack(
            Text("one").key("a").offset(x=pt(x)), Text("two").key("b").offset(x=pt(-x))
        )

    slide = builds(scene(0), scene(40))
    diff = slide.compare(0, 1)
    a = diff.before.layout.find(key="a")
    path = diff.write_svg(tmp_path / "diff.svg", root=a)
    assert path.read_text() == diff.render_svg(root="a")
    xml = ElementTree.parse(path)
    (group,) = xml.findall(".//*[@data-deckkit-overlay]/*[@data-identity]")
    assert group.attrib["data-identity"] == str(a.identity)
    before, after, move = group
    assert "stroke-dasharray" in before.attrib
    assert float(after.attrib["x"]) - float(before.attrib["x"]) == pytest.approx(40)
    assert move.attrib["marker-end"] == "url(#deckkit-displacement)"
    start, end = move.attrib["points"].split()
    assert [start, end] == [
        f"{item.attrib['x']},{item.attrib['y']}" for item in (before, after)
    ]
    reverse = ElementTree.fromstring(slide.compare(1, 0).render_svg(root=a))
    arrow = reverse.find(".//*[@data-layer='movement']")
    assert arrow.attrib["points"].split() == [end, start]
    assert not ComparisonOverlay(bounds=False, movement=False).build(diff)
    with pytest.raises(LookupError):
        diff.render_svg(root="missing")
    with pytest.raises(ValueError):
        diff.render_svg(root=builds(scene(0)).state().layout.find(key="a"))


def test_comparison_overlay_shows_only_the_present_side():
    from deckkit.inspection import ComparisonOverlay

    a = Text("x").key("x")
    diff = builds(
        VStack(a, Text("gone").key("gone")), VStack(a.hidden(), Rectangle().key("new"))
    ).compare(0, 1)
    for key, layer in [("x", "concealed"), ("gone", "removed"), ("new", "inserted")]:
        (group,) = ComparisonOverlay().build(diff, root=key)
        assert [mark.layer for mark in group.marks] == [layer]


def test_layout_selector_reuse_and_composition():
    from deckkit.inspection import LayoutSelector

    title = LayoutSelector(key="a", view_type=Text)
    scene = builds(VStack(Text("hello").key("a"))).state()
    assert scene.layout.find(title) is scene.layout.root.find(title)
    assert scene.layout.find_all(title) == (scene.layout.find(key="a"),)
    with pytest.raises(TypeError, match="either"):
        scene.layout.find(title, key="a")


def test_none_is_a_valid_variant_key():
    from deckkit.views import Variants

    view = Variants({None: "none"}, selection=None).key("slot")
    slot = builds(view).state().layout.find(key="slot")
    assert slot.decisions.has_variant and slot.decisions.variant is None
    assert not slot.children[0].decisions.has_variant


def test_cancelled_motion_keeps_both_displacement_components():
    from deckkit.geometry import RelativePoint

    def moved(x):
        return VStack(Text("A").key("child").offset(x=pt(-x))).offset(x=pt(x))

    diff = builds(moved(0), moved(20)).compare(0, 1)
    pair = diff.lookup(diff.before.layout.find(key="child").identity)
    assert not pair.moved and pair.inherited_movement and pair.moved_locally
    assert pair.inherited_displacement.x == pt(20)
    assert pair.local_displacement.x == pt(-20)
    assert pair.displacement(RelativePoint.center, space="parent").x == pt(-20)
    assert not pair.bounds_changed(space="local")
    assert pair.bounds_changed(space="parent")
    assert pair.after.position(RelativePoint.center) == pair.after.bounds.center


def test_reparenting_has_no_common_local_displacement():
    child = Text("text").key("x")
    d = builds(
        VStack(HStack(child), HStack()), VStack(HStack(), HStack(child))
    ).compare(0, 1)
    pair = d.lookup(d.before.layout.find(key="x").identity)
    assert pair.local_displacement is pair.inherited_displacement is None
    with pytest.raises(ValueError, match="different parents"):
        pair.displacement(space="parent")


def test_connector_visibility_geometry_and_logical_targets_are_independent():
    from deckkit.annotations import Anchor, Annotated, Connector
    from deckkit.views import ZStack

    def diagram(target, hide):
        def box(key):
            return Rectangle().frame(width=pt(40), height=pt(30)).key(key)

        nodes = HStack(ZStack(box("a").hidden(when=hide), box("b")), box("c"))
        return Annotated(nodes, Connector(Anchor(target), Anchor("c"), key="link"))

    reveal, retarget = builds(
        diagram("a", True), diagram("a", False), diagram("b", False)
    ).comparisons()
    link = reveal.before.layout.find(key="link").identity
    p = reveal.lookup(link)
    assert p.anchor("start").visibility_changed
    assert not p.attachments_changed and not p.targets_changed and not p.route_changed
    p = retarget.lookup(link)
    assert p.targets_changed and not p.attachments_changed and not p.route_changed
    assert p.after.exports.targets.start == retarget.after.layout.find(key="b").identity


def test_comparison_queries_scope_matches_and_both_sides_of_a_replacement():
    from deckkit.inspection import LayoutSelector

    def scene(child, x):
        return VStack(
            HStack(child, Text("a").key("caption").offset(x=pt(x))).key("panel"),
            Text("B").key("other"),
        )

    diff = builds(
        scene(Text("old").key("slot"), 0), scene(Rectangle().key("slot"), 10)
    ).compare(0, 1)
    panel = diff.within("panel")
    assert panel.find(LayoutSelector(key="caption")) is diff.find(key="caption")
    assert not panel.find_all(key="other")
    assert panel.find(key="caption") in diff.find_all(
        view_type=Text, changed=ChangeKind.POSITION, within="panel"
    )
    assert panel.changed
    slot = diff.within("slot")
    assert len(slot.removed) == len(slot.inserted) == 1
    assert not slot.matched
    with pytest.raises(LookupError):
        slot.lookup(diff.find(key="caption").identity)


def test_check_scopes_run_in_requested_order():
    from deckkit.inspection import SceneCheck, SlideCheck

    calls = []

    @SceneCheck
    def per_scene(scene):
        calls.append(scene.step)
        return ()

    @SlideCheck
    def per_slide(slide):
        calls.append("all")
        return ()

    slide = builds(Text("A"), Text("B"))
    assert not slide.check(per_slide, per_scene)
    assert calls == ["all", 0, 1]


def test_rendered_size_comparison_follows_text_owners():
    from deckkit.inspection import distinct_font_sizes

    def panel(a, b):
        return VStack(
            Text("A").font(size=pt(a)).key("a"), Text("B").font(size=pt(b)).key("b")
        ).key("panel")

    diff = builds(panel(14, 28), panel(28, 14)).compare(0, 1)
    assert {p.after.key for p in diff.find_all(changed=ChangeKind.FONT_SIZE)} == {
        "a",
        "b",
    }
    assert not diff.find_all(changed=ChangeKind.FITTED_FONT_SIZE)
    p = diff.find(key="panel")
    assert (
        distinct_font_sizes(p.before)
        == distinct_font_sizes(p.after)
        == (pt(14), pt(28))
    )


def test_stability_selects_an_inclusive_window_and_first_eligible_build():
    from deckkit.animation import StepEnum
    from deckkit.inspection import stable_position

    class Phase(StepEnum):
        OPEN = 0
        FIRST = 1
        NEXT = 2
        LAST = 3

    def view(x, hidden=False):
        return VStack(Text("A").key("item").offset(x=pt(x)).hidden(when=hidden))

    s = builds(VStack(), view(10, True), view(20), view(21))
    (issue,) = s.check(stable_position(key="item", when="visible"))
    assert (issue.details.baseline_step, issue.location.step) == (2, 3)
    assert len(s.check(stable_position(key="item", when="present"))) == 2
    (issue,) = s.check(
        stable_position(key="item", from_step=Phase.FIRST, through_step=Phase.NEXT)
    )
    assert (issue.details.baseline_step, issue.location.step) == (1, 2)
    with pytest.raises(ValueError, match="through_step"):
        s.check(stable_position(key="item", from_step=3, through_step=2))


def test_custom_stability_and_multi_selection_keep_independent_baselines():
    from deckkit.inspection import LayoutSelector, for_each, stable, stable_position

    def row(x):
        return HStack(Text("A").key("a"), Text("B").key("b").offset(x=pt(x)))

    s = builds(row(0), row(20))
    (issue,) = s.check(
        for_each(
            LayoutSelector(view_type=Text),
            stable_position(),
            stable(measure=lambda n: n.bounds.width, tolerance=pt(1)),
        )
    )
    assert issue.location.key == "b"
    assert not s.check(stable(key="a", measure=lambda n: n.decisions.has_variant))
    assert len(s.check(stable(key="b", measure=lambda n: [n.bounds.x])).grouped()) == 1


def test_font_stability_distinguishes_per_owner_and_aggregate():
    from deckkit.inspection import distinct_font_sizes, stable, stable_font_size

    def row(a, b):
        return HStack(
            Text("A").key("a").font(size=pt(a)), Text("B").key("b").font(size=pt(b))
        ).key("panel")

    s = builds(row(14, 28), row(28, 14))
    assert len(s.check(stable_font_size(key="panel"))) == 1
    assert not s.check(stable(key="panel", measure=distinct_font_sizes))


def test_diagnostics_distinguish_missing_measurements_replacements_and_drift():
    from deckkit.inspection import StabilityFailure, stable_bounds, stable_position

    item = Text("x").key("label")
    slide = builds(
        VStack(item), VStack(item.hidden()), VStack(), VStack(Rectangle().key("label"))
    )
    findings = slide.check(stable_bounds(key="label", kind="visible"))
    assert [f.details.reason for f in findings] == [
        StabilityFailure.MISSING_MEASUREMENT,
        StabilityFailure.MISSING_PLACEMENT,
        StabilityFailure.CHANGED_IDENTITY,
    ]
    assert (
        findings[-1].details.replacement
        == slide.state(3).layout.find(key="label").identity
    )
    s = builds(item.offset(x=pt(0)), item.offset(x=pt(12), y=pt(-4)))
    summary = s.check(stable_position(key="label", tolerance=pt(0.5))).summary()
    assert "12 pt right and 4 pt up" in summary and "0.5 pt" in summary


def test_overlay_can_isolate_local_movement_and_annotate_displacements():
    from deckkit.inspection import ComparisonOverlay

    def stack(x):
        return HStack(Text("A").key("inner")).key("outer").offset(x=pt(x))

    diff = builds(stack(0), stack(20)).compare(0, 1)
    overlay = ComparisonOverlay(
        bounds=False,
        inherited=False,
        captions=True,
        kinds=frozenset([ChangeKind.POSITION]),
    )
    assert not overlay.build(diff.within("inner"))
    (group,) = overlay.build(diff.within("outer"))
    assert group.marks[0].caption == "(+20, +0) pt"
    assert not ComparisonOverlay(kinds=frozenset([ChangeKind.ROTATION])).build(diff)


def test_parent_relative_stability_flags_coordinate_system_changes():
    from deckkit.inspection import StabilityFailure, stable_position

    child = Text("text").key("x")
    slide = builds(VStack(HStack(child), HStack()), VStack(HStack(), HStack(child)))
    (issue,) = slide.check(stable_position(key="x", space="parent"))
    assert issue.details.reason is StabilityFailure.CHANGED_PARENT
    assert not slide.check(stable_position(key="x", space="local"))


def test_rich_text_compares_corresponding_runs_with_equal_size_sets():
    from deckkit.fonts import Font
    from deckkit.inspection import stable_font_size
    from deckkit.themes import DesignToken, SpanStyle, Typography
    from deckkit.views import TextLine, TextSpan

    def span(size):
        token = DesignToken[Typography](
            f"size-{size}", lambda _: Typography(Font("Source Sans 3"), pt(size))
        )
        return TextSpan("word", style=SpanStyle(font=token))

    def word(a, b):
        return Text(TextLine(span(a), span(b))).key("mixed")

    slide = builds(word(11, 21), word(21, 11))
    pair = slide.compare(0, 1).find(key="mixed")
    assert len(pair.before.fonts) == 2 and pair.font_size_changed
    assert "11 pt to 21 pt" in slide.check(stable_font_size(key="mixed")).summary()


def test_comparison_scopes_compose_before_resolving_ambiguous_keys():
    from deckkit.inspection import LayoutSelector
    from deckkit.views import Variants

    def scene(delta):
        def panel(name):
            child = Text(name).offset(x=pt(delta)).key("shared")
            return Variants({1: child}, selection=1).key(name)

        return VStack(panel("left"), panel("right"))

    diff = builds(scene(0), scene(20)).compare(0, 1)
    with pytest.raises(LookupError, match="found 2"):
        diff.within("shared")
    left = diff.within("left")
    nested = left.within("shared")
    right = diff.within("right").find(key="shared")
    expected = left.find(key="shared")
    assert nested.find(key="shared") is expected
    assert left.find(key="shared", within=LayoutSelector(key="shared")) is expected
    assert left.render_svg(root="shared") == nested.render_svg()
    for outside in ("right", right.identity, right.before, right.after):
        with pytest.raises(LookupError):
            left.within(outside)


def test_layout_drawing_and_svg_queries_accept_the_same_roots():
    from deckkit.inspection import LayoutSelector

    panel = VStack(Text("inside")).key("panel")
    slide = builds(
        HStack(panel, Text("outside")), HStack(panel.offset(x=pt(10)), Text("outside"))
    )
    diff = slide.compare(0, 1)
    scene = diff.after
    node = scene.layout.find(key="panel")
    for root in (node, node.identity, "panel", LayoutSelector(key="panel")):
        assert scene.layout.subtree(root) is node
        assert scene.layout.find(identity=node.identity) is node
        assert not scene.drawing.find_all(text="outside", within=root)
        assert scene.drawing.find(text="inside", within=root)
        assert scene.render_svg(root=root) == scene.render_svg(root=node)
        assert diff.render_svg(root=root) == diff.render_svg(root=node)
    with pytest.raises(ValueError, match="selected scene"):
        scene.drawing.find_all(within=diff.before.layout.find(key="panel"))


def test_zero_tolerance_self_comparison_under_nested_rotations():
    slide = builds(
        Text("Hello")
        .key("label")
        .rotation(38)
        .offset(x=pt(101.34), y=pt(67.341))
        .rotation(12.5)
    )
    assert not slide.compare(0, 0, tolerance=pt(0)).changed


def test_custom_geometry_can_be_absent_with_a_tolerance():
    from deckkit.inspection import stable

    label = Text("Label").key("x")
    slide = builds(label.hidden(), label.hidden(), label)
    (finding,) = slide.check(
        stable(key="x", measure=lambda n: n.visible_bounds, tolerance=pt(1))
    )
    assert finding.location.step == 2
    assert "became available" in finding.message
    assert (
        len(
            slide.check(
                stable(
                    key="x",
                    measure=lambda n: (n.visible_bounds, n.bounds),
                    tolerance=pt(1),
                )
            )
        )
        == 1
    )


def test_plural_stability_checks_skip_unrelated_slides():
    from deckkit.inspection import LayoutSelector, for_each, stable_font_size

    class Label(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            return Text("Size").font(size=pt(20 + context.state["step"]))

    class Plain(Slide):
        def body(self, context):
            return Rectangle()

    report = Deck([Plain(), Label()]).inspect()
    (finding,) = report.check(
        for_each(LayoutSelector(view_type=Text), stable_font_size())
    )
    assert finding.location.slide == 2


def test_overlay_shows_changed_anchor_vertices_even_with_equal_bounds():
    from deckkit.canvas import CanvasScene
    from deckkit.geometry import PathGeometry, Point
    from deckkit.inspection import ComparisonOverlay
    from deckkit.views import Canvas

    def route(x):
        return PathGeometry(
            (Point(pt(0), pt(0)), Point(pt(x), pt(90)), Point(pt(100), pt(0)))
        )

    def plot(x):
        return Canvas(lambda *_: CanvasScene(anchors={"route": route(x)})).key("plot")

    diff = builds(plot(10), plot(90)).compare(0, 1)
    (group,) = ComparisonOverlay(anchors=True).build(diff, root="plot")
    assert [m.shape for m in group.marks if m.anchor == "route"] == [
        route(10),
        route(90),
    ]


def test_overlay_omits_hidden_forwarded_anchor_movement():
    from deckkit.canvas import CanvasScene
    from deckkit.geometry import Bounds
    from deckkit.inspection import ComparisonOverlay
    from deckkit.views import Canvas

    def view(x):
        return (
            Canvas(
                lambda *_: CanvasScene(
                    anchors={"box": Bounds(pt(x), pt(20), pt(30), pt(10))}
                )
            )
            .hidden()
            .padding(pt(1))
            .key("outer")
        )

    diff = builds(view(10), view(20)).compare(0, 1)

    def arrows(hidden):
        groups = ComparisonOverlay(anchors=True, hidden=hidden).build(
            diff, root="outer"
        )
        return [m for g in groups for m in g.marks if m.layer == "anchor-movement"]

    assert not arrows(False)
    assert arrows(True)


def test_stability_summary_identifies_owners_of_repeated_local_keys():
    from deckkit.inspection import LayoutSelector, for_each, stable_position
    from deckkit.views import Variants

    def view(x):
        return HStack(
            *(
                Variants({0: Text(k).key("label").offset(x=pt(x))}, selection=0).key(k)
                for k in ("left", "right")
            )
        )

    slide = builds(view(0), view(10))
    lines = (
        slide.check(for_each(LayoutSelector(key="label"), stable_position()))
        .summary()
        .splitlines()
    )
    assert len(lines) == 2
    assert "'left'" in lines[0] and "'right'" in lines[1]


def test_size_diagnostics_ignore_what_the_components_say():
    from deckkit.inspection import stable_font_size

    slide = builds(
        *(
            Text(s).font(size=pt(size)).key("source")
            for s, size in [("a", 10), ("b", 12), ("c", 12)]
        )
    )
    for tolerance in (pt(0), None):
        findings = slide.check(stable_font_size(key="source", tolerance=tolerance))
        assert len(findings) == 2
        assert len(findings.grouped()) == 1
        assert not slide.check(
            stable_font_size(key="source", from_step=1, tolerance=tolerance)
        )


def test_custom_font_metrics_preserve_rich_evidence_and_mixed_tuple_types():
    from deckkit.inspection import stable

    slide = builds(
        *(
            Text("fixed").font(family=family, size=pt(15)).key("txt")
            for family in ("Source Sans 3", "Source Code Pro")
        )
    )
    for tolerance in (pt(0), None):
        assert slide.check(
            stable(key="txt", measure=lambda n: n.font_samples(), tolerance=tolerance)
        )
        mixed = stable(
            key="txt",
            measure=lambda n: (n.font_samples()[0], n.bounds.width),
            tolerance=tolerance,
        )
        (finding,) = slide.check(mixed)
        assert "changed from Source Sans 3 to Source Code Pro" in finding.message


def test_change_counts_respect_scope_direction_and_tolerance():
    def row(width, hidden):
        bar = Rectangle().frame(width=pt(width))
        return HStack(
            (bar.hidden() if hidden else bar).key("bar"),
            Text("x").key("label"),
        )

    slide = builds(row(20, False), row(21, True))
    for diff in (
        slide.compare(0, 1),
        slide.compare(1, 0),
        slide.compare(1, 1),
        slide.compare(0, 1, tolerance=pt(1)),
    ):
        for selection in (diff, diff.within("bar")):
            counts = selection.change_counts
            assert tuple(counts) == tuple(ChangeKind)
            assert all(
                total == len(selection.find_all(changed=kind))
                for kind, total in counts.items()
            )
    assert slide.compare(0, 1).within("bar").change_counts[ChangeKind.VISIBILITY]


def test_summary_describes_matched_changes_and_replacement_separately():
    slide = builds(
        HStack(Text("body").key("change"), Text("fixed").key("keep")),
        HStack(Rectangle().key("change"), Text("fixed").key("keep").hidden()),
    )
    diff = slide.compare(0, 1)
    assert "Slide 1, step 0 → step 1" in diff.summary()
    assert "1 inserted, 1 removed." in diff.within("change").summary()
    assert "Visibility changed on 1 placement." in diff.within("keep").summary()
    assert "1 matched, 1 changed." in diff.within("keep").summary()
    assert "matched" not in diff.within("change").summary()
    assert "Visibility" not in slide.compare(1, 1).summary()
    assert "step 1 → step 0" in slide.compare(1, 0).summary()


def test_comparison_addresses_include_keys_and_distinguish_different_slides():
    from deckkit.inspection import BuildComparison

    class Setup(Slide):
        pass

    class Results(Slide):
        pass

    def scene(page):
        return Deck([page(Text("value")).key("header")]).inspect().slide(1).state()

    start, end = scene(Setup), scene(Results)
    summary = BuildComparison.between(start, end).summary()
    assert (
        "Slide 1 ['header'] (Setup), step 0 → Slide 1 ['header'] (Results), step 0"
        in summary
    )
    assert (
        "Slide 1 ['header'], step 0 → step 0"
        in BuildComparison.between(start, start).summary()
    )


def test_comparison_distinguishes_identical_addresses_in_different_sections():
    from deckkit import Section
    from deckkit.inspection import BuildComparison

    def scene(name):
        return (
            Deck([Section(name, [Slide(Text("value")).key("title")])])
            .inspect()
            .slide(1)
            .state()
        )

    summary = BuildComparison.between(scene("A"), scene("B")).summary()
    assert summary.index("section 1 ('A')") < summary.index("section 1 ('B')")
