from dataclasses import FrozenInstanceError

import pytest

from deckkit import Deck
from deckkit.animation import SlideTimeline
from deckkit.backends import svg
from deckkit.geometry import Bounds
from deckkit.inspection import LayoutSnapshot
from deckkit.layout import ChildRole, ProposedSize
from deckkit.units import pt
from deckkit.views import Code, HStack, Rectangle, Slide, Text, Variants, ViewThatFits


class Reveal(Slide):
    def timeline(self):
        return SlideTimeline.steps(2)

    def body(self, context):
        return HStack(Text("Now").key("label")).hidden(when=context.state["step"] == 0)


def test_snapshots_are_opt_in_and_do_not_change_compilation(compiler):
    deck = Deck([Reveal()])
    normal = deck.compile()
    inspected = deck.compile(inspect=True)
    for a, b in zip(normal.slides[0].states, inspected.slides[0].states):
        assert a.layout is None
        assert isinstance(b.layout, LayoutSnapshot)
        assert svg.render(a.drawable) == svg.render(b.drawable)
        assert compiler.changes(a, b) == ()
    slide = compiler.compile_slide(Reveal(), inspect=True)
    assert [list(s.layout.walk())[-1].visible for s in slide.states] == [False, True]
    assert all(s.layout is None for s in compiler.compile_slide(Reveal()).states)
    assert compiler.compile_view(Text("x")).layout is None


def test_snapshot_records_final_placements_only(compiler):
    view = ViewThatFits(
        Rectangle().frame(width=pt(200)).key("rejected"),
        Variants(
            {"a": Text("A").key("value"), "b": Text("B").key("reference")},
            selection="a",
        ).key("chosen"),
        "fallback",
    ).frame(width=pt(90))
    snapshot = compiler.compile_view(view, inspect=True).layout
    assert snapshot.canvas == Bounds(pt(0), pt(0), pt(960), pt(540))
    assert snapshot.root.proposal == ProposedSize(pt(960), pt(540))
    nodes = [n for n in snapshot.walk() if n.key]
    assert [n.key for n in nodes] == ["chosen", "value"]
    assert nodes[0].role is ChildRole.ALTERNATIVE
    assert nodes[0].proposal.width.value == pt(90)
    with pytest.raises(FrozenInstanceError):
        nodes[0].key = "changed"


def test_measurement_probes_unchanged_and_no_handles_retained(compiler, monkeypatch):
    import gc
    import weakref

    from deckkit.layout import _drawing
    from deckkit.layout.policies.primitives import TextLayout

    calls = []
    handles = []
    measure = TextLayout.measure
    draw = _drawing.draw

    def count(self, proposal, children, context):
        calls.append(proposal)
        return measure(self, proposal, children, context)

    def remember(resolved, *args, **kwargs):
        handles.append(weakref.ref(resolved.placement.child))
        return draw(resolved, *args, **kwargs)

    monkeypatch.setattr(TextLayout, "measure", count)
    monkeypatch.setattr(_drawing, "draw", remember)
    view = (
        Code("long expression")
        .fit_font(minimum=pt(9), maximum=pt(24))
        .frame(width=pt(130))
    )
    compiler.compile_view(view)
    expected = calls[:]
    calls.clear()
    scene = compiler.compile_view(view, inspect=True)
    assert len(expected) > 1 and calls == expected
    gc.collect()
    assert scene.layout and handles and all(handle() is None for handle in handles)


def test_scoped_lookup_and_drawing_queries():
    from deckkit.layout.policies import TextLayout
    from deckkit.views import LayoutView

    class Columns(Slide):
        def body(self, context):
            return HStack(
                *(
                    Variants({0: Text(label).key(0)}, selection=0).key(label)
                    for label in ("A", "B")
                )
            )

    report = Deck([Columns(), Reveal()]).inspect()
    scene = report.slide(1).state(0)
    from deckkit.layout import Layout

    a, b = scene.layout.find_all(key=0)
    assert scene.layout.find_all(layout_type=Layout) == tuple(scene.layout.walk())
    assert scene.layout.find(where=lambda n: n is b) is b
    assert not scene.drawing.find_all(within=a, text="B")
    assert (
        scene.drawing.find(within=b, where=lambda d: d.identity == str(b.identity)).text
        == "B"
    )
    assert scene.layout.find(key="A").find(key=0) is a
    assert scene.layout.find(key="0", scope=b.scope) is b
    assert scene.layout.lookup(b.identity) is b
    assert scene.layout.find_all(view_type=Text, layout_type=TextLayout) == (a, b)
    assert len(scene.layout.find_all(view_type=LayoutView)) >= 3
    assert scene.drawing.find(text="B").identity == str(b.identity)
    assert report.slide(2).state().layout.find(key="label").hidden
    assert not report.slide(2).state().drawing.find_all(text="Now")
    assert report.slide(2).state(1).drawing.find(text="Now")
    assert len(tuple(report.scenes())) == 3
    assert report.compiled.inspect().slide(1).state().layout is scene.layout
    with pytest.raises(LookupError, match="found 2"):
        scene.layout.find(key=0)
    with pytest.raises(LookupError, match="found 0"):
        scene.layout.find(key="absent")
    with pytest.raises(IndexError):
        report.slide(0)
    with pytest.raises(IndexError):
        report.slide(1).state(-1)
    with pytest.raises(TypeError):
        report.slide(True)
    with pytest.raises(ValueError, match="inspect=True"):
        Deck([Reveal()]).compile().inspect()


def test_rotated_anchor_and_baseline_coordinates(compiler):
    from deckkit.layout import FIRST_BASELINE

    view = Text("word").anchor("term", "word").key("text").rotation(90).padding(pt(8))
    node = compiler.compile_view(view, inspect=True).layout.find(key="text")
    assert node.bounds.x == pt(8)
    assert node.bounds.width == node.geometry.bounds.height
    assert node.anchor("term").bounds == node.transform.bounds(
        node.exports.anchors["term"].bounds
    )
    left, right = node.guide(FIRST_BASELINE)
    assert left.x == right.x and left.y < right.y


def test_local_overflow_is_distinct_from_rotated_and_propagated_overflow(compiler):
    from deckkit.layout import AxisSet

    view = (
        Rectangle()
        .frame(width=pt(80), height=pt(20))
        .frame(width=pt(40))
        .key("constraint")
        .padding(pt(4))
        .rotation(90)
        .key("wrapper")
    )
    layout = compiler.compile_view(view, inspect=True).layout
    constraint = layout.find(key="constraint")
    wrapper = layout.find(key="wrapper")
    assert constraint.local_overflow == AxisSet(width=True)
    assert wrapper.overflow == AxisSet(height=True)
    assert layout.find(local_overflow=True) is constraint
    assert [n.identity for n in layout.walk() if n.local_overflow] == [
        constraint.identity
    ]
    nested = compiler.compile_view(view.frame(height=pt(10)), inspect=True).layout
    assert len([n for n in nested.walk() if n.local_overflow]) == 2


class TooWide(Slide):
    def timeline(self):
        return SlideTimeline.steps(3)

    def body(self, context):
        return (
            Rectangle()
            .frame(width=pt(100), height=pt(10))
            .frame(width=pt(50))
            .key("box")
            .padding(pt(30))
            .hidden(when=context.state["step"] == 1)
        )


def test_diagnostics_are_local_scoped_and_grouped_across_steps():
    from deckkit.inspection import DiagnosticCode, Severity

    report = Deck([TooWide(), TooWide()]).inspect()
    assert not report.diagnostics.errors
    assert len(report.diagnostics.warnings) == 4
    slide = report.slide(2)
    assert not slide.state(1).diagnostics
    assert slide.state(1).layout.find(key="box").local_overflow.width
    assert (
        report.diagnostics.filter(slide=2, code=DiagnosticCode.LAYOUT_OVERFLOW)
        == slide.diagnostics
    )
    assert (
        report.diagnostics.filter(step=0, severity=Severity.WARNING, slide=2)
        == slide.state().diagnostics
    )
    (d,) = slide.state().diagnostics.warnings
    assert d.location.slide == 2 and d.location.step == 0 and d.location.key == "box"
    assert d.location.identity == slide.state().layout.find(key="box").identity
    violation = d.details.violation
    assert violation.axes.width and not violation.axes.height
    assert violation.required.width == pt(100)
    assert violation.available.width == pt(50)
    assert [g.steps for g in report.diagnostics.grouped()] == [(0, 2), (0, 2)]
    assert "Slide 2 (steps 0, 2)" in report.diagnostics.summary()
    assert "layout-overflow" in report.diagnostics.summary()
    assert "100 × 10 pt" in report.diagnostics.summary()


def test_boundary_checks_follow_visible_artwork_and_composed_rotations():
    from deckkit.inspection import DiagnosticCode

    class Outside(Slide):
        def body(self, context):
            return HStack(
                Rectangle()
                .key("paint")
                .frame(width=pt(20), height=pt(10))
                .offset(x=pt(2000))
                .rotation(90),
                Text("silent").offset(x=pt(-2000)).opacity(0),
                Rectangle(fill_opacity=0).frame(width=pt(50)).offset(y=pt(-2000)),
                Text("hidden").hidden().offset(y=pt(-2000)),
            )

    scene = Deck([Outside()]).inspect().slide(1).state()
    (d,) = scene.diagnostics
    assert d.code == DiagnosticCode.OUT_OF_BOUNDS
    assert d.details.axes.height and not d.details.axes.width
    assert d.details.canvas == scene.layout.canvas
    node = scene.layout.find(key="paint")
    assert d.details.bounds == node.bounds
    assert d.location.identity == node.identity
    assert d.location.drawable_identity == str(node.identity)


def _overlay(xml):
    from xml.etree import ElementTree

    layer = ElementTree.fromstring(xml)[-1]
    assert layer.get("data-deckkit-overlay") == "layout"
    return layer


def test_svg_overlay_is_separate_scoped_and_deterministic(tmp_path):
    from deckkit.inspection import LayoutOverlay

    report = Deck([TooWide(), Reveal()]).inspect()
    scene = report.slide(1).state()
    box = scene.layout.find(key="box")
    normal = svg.render(scene.drawing.root)
    overlay = LayoutOverlay(fitting_bounds=True, keys=True, max_depth=0)
    output = report.write_svg(
        tmp_path / "overlay.svg", slide=1, root="box", overlay=overlay
    )
    xml = output.read_text(encoding="utf-8")
    assert xml == scene.render_svg(root=box, overlay=overlay)
    assert xml == scene.render_svg(root=box.identity, overlay=overlay)
    layout, warning = _overlay(xml)
    assert layout.get("data-identity") == str(box.identity)
    assert [element.get("data-layer") for element in layout] == [
        "bounds",
        "fitting-bounds",
        None,
    ]
    assert layout[-1].text == "box"
    assert warning.get("data-diagnostic") == "layout-overflow"
    assert warning[-1].get("data-layer") == "excess"
    assert warning[-1].get("width") == "25"
    assert not len(
        _overlay(
            scene.render_svg(overlay=LayoutOverlay(bounds=False, diagnostics=False))
        )
    )
    assert svg.render(scene.drawing.root) == normal
    assert "data-deckkit-overlay" not in normal
    with pytest.raises(ValueError, match="selected scene"):
        report.slide(1).state(1).render_svg(root=box)
    with pytest.raises(ValueError, match="max_depth"):
        LayoutOverlay(max_depth=-1)
    hidden = report.slide(2).state()
    assert not len(_overlay(hidden.render_svg(root="label")))
    assert len(
        _overlay(hidden.render_svg(root="label", overlay=LayoutOverlay(hidden=True)))
    )


def test_svg_uses_local_anchors_and_baselines_inside_rotated_group():
    from deckkit.inspection import LayoutOverlay
    from deckkit.layout import FIRST_BASELINE

    class Label(Slide):
        def body(self, context):
            return Text("word").anchor("a&b", "word").key("<text>").rotation(90)

    scene = Deck([Label()]).inspect().slide(1).state()
    label = scene.layout.find(key="<text>")
    overlay = LayoutOverlay(anchors=True, baselines=True, keys=True)
    (group,) = _overlay(scene.render_svg(root=label, overlay=overlay))
    assert "rotate(90)" in group.get("transform")
    assert group[-1].text == "<text>"
    assert group.find("./*[@data-anchor='a&b']") is not None
    baseline = group.find("./*[@data-layer='baseline']")
    assert baseline.get("points").startswith(
        f"0,{label.exports.vertical_guides[FIRST_BASELINE].points:g} "
    )


def test_evidence_survives_rotation_and_measurement_only_references():
    wide = Rectangle().frame(width=pt(100), height=pt(10))
    constrained = wide.frame(width=pt(50), height=pt(95)).key("frame")
    view = constrained.rotation(45).padding(pt(80))
    scene = Deck([Slide(view)]).inspect().slide(1).state()
    (violation,) = scene.layout.find(key="frame").violations
    assert violation.required.width == pt(100)
    assert violation.available.width == pt(50)
    assert len(scene.diagnostics.warnings) == 1
    from deckkit.inspection import LayoutOverlay

    overlay = LayoutOverlay(bounds=False)
    (group,) = overlay.build(scene)
    assert group.transform.angle == 45
    assert [m.shape.width for m in group.marks if m.layer == "excess"] == [
        pt(25),
        pt(25),
    ]
    assert "rotate(45)" in _overlay(scene.render_svg(overlay=overlay))[0].get(
        "transform"
    )
    view = Text("x").reserve_size(constrained.rotation(90), axes="height").key("slot")
    scene = Deck([Slide(view)]).inspect().slide(1).state()
    assert not scene.layout.find_all(key="frame")
    (ref,) = scene.layout.find(key="slot").violations
    assert "key:frame:" in str(ref.source)
    assert ref.axes.width and ref.overflow.height
    assert ref.required == violation.required
    assert ref.transform.angle == 90


def test_resolved_anchors_distinguish_unavailable_and_hidden_geometry(compiler):
    from deckkit.layout import LayoutExports, LayoutPlan, LocalAnchor
    from deckkit.views import LayoutView

    class Unavailable(LayoutView):
        def resolve_layout(self, lookup):
            return self

        def measure(self, proposal, children, context):
            (child,) = children
            size = child.measure(proposal)
            return LayoutPlan.box(
                size.width,
                size.height,
                (size.place(),),
                exports=LayoutExports(
                    anchors={"unused": LocalAnchor(size.result.bounds)},
                    anchor_available=False,
                ),
            )

    view = Text("word").anchor("term", "word").key("word")
    snapshot = compiler.compile_view(Unavailable(view), inspect=True).layout
    assert not snapshot.root.anchors
    assert snapshot.find(key="word").anchor("term") is None

    from deckkit.annotations import Anchor, Annotated, Label
    from deckkit.views import Rectangle

    wrapper = (
        Unavailable(view)
        .frame(width=pt(100))
        .padding(pt(2))
        .rotation(90)
        .background(Rectangle())
    )
    annotated = Annotated(
        wrapper.key("box"),
        Label(Anchor.descendant("box", "unused"), Text("label"), key="badge"),
    )
    scene = compiler.compile_view(annotated, inspect=True)
    assert scene.layout.find(key="box").anchor("unused") is None
    assert not scene.layout.find(key="badge").visible
    hidden = compiler.compile_view(view.hidden(), inspect=True).layout.find(key="word")
    assert not hidden.anchor("term").visible
    assert hidden.visible_bounds is None


def test_generated_artwork_inherits_typed_ownership():
    scene = (
        Deck([Slide(Text("one two").highlight("one").key("words").rotation(90))])
        .inspect()
        .slide(1)
        .state()
    )
    # A background-only highlight leaves the entire line shaped together.
    run = scene.drawing.find(text="one two")
    assert scene.owner(run) is scene.layout.find(key="words")
    assert scene.owner(scene.drawing.root) is None
    with pytest.raises(LookupError):
        scene.owner(Deck([Slide("other")]).inspect().slide(1).state().drawing.root)


def test_standalone_reports_keep_compiler_locations_and_allow_repackaging(compiler):
    from deckkit import CompiledDeck

    view = compiler.compile_view(Text("A").key("a"), slide_number=7, inspect=True)
    assert view.inspect().layout.find(key="a").visible
    assert view.inspect().location.number == 7
    slide = compiler.compile_slide(TooWide(), slide_number=12, inspect=True)
    assert slide.inspect().location.number == 12
    assert slide.states[2].inspect().step == 2
    assert slide.inspect().state(2).diagnostics.warnings[0].location.slide == 12
    assert CompiledDeck.from_views(view).inspect().slide(1).location.number == 1
    with pytest.raises(ValueError, match="inspect=True"):
        compiler.compile_slide(Reveal()).inspect()


def test_composable_checks_accept_custom_codes_and_unhashable_evidence():
    from deckkit.inspection import Diagnostic, Severity, check_layout, minimum_font_size

    report = Deck([Reveal()]).inspect()

    def check(scene):
        yield Diagnostic(
            "review",
            Severity.ERROR,
            scene.at(scene.layout.find(key="label")),
            "Needs review",
            {"step": scene.step},
        )

    issues = report.check(check_layout, check, minimum_font_size(pt(80)))
    assert [d.code for d in issues] == ["review", "review", "small-font"]
    from deckkit.inspection import DiagnosticError

    assert issues.errors.grouped()[0].steps == (0, 1)
    assert issues.errors.filter(slide=1).filter(step=0) == issues[:1]
    assert issues.filter(where=lambda d: d.code == "review") == issues.errors
    issues.warnings.raise_for_errors()
    with pytest.raises(DiagnosticError) as error:
        issues.raise_for_errors()
    assert error.value.diagnostics == issues.errors
    assert issues[0].fingerprint == issues[1].fingerprint
    assert issues[-1].details.actual < pt(80)
    assert issues[-1].location.drawable_identity == str(issues[-1].location.identity)
    assert not report.diagnostics


def test_reference_axes_follow_fitting_through_nested_rotations(compiler):
    ref = (
        Rectangle()
        .frame(width=pt(60), height=pt(10))
        .frame(width=pt(20))
        .rotation(45)
        .rotation(-45)
    )
    view = Text("short").reserve_size(ref, axes="height").key("slot")
    slot = compiler.compile_view(view, inspect=True).layout.find(key="slot")
    (issue,) = slot.violations
    assert issue.transform.angle == 0
    assert issue.axes.width and not issue.axes.height
    assert slot.local_overflow.height and not slot.local_overflow.width


def test_custom_layout_can_report_multiple_constraints(compiler):
    from deckkit.layout import AxisSet, LayoutPlan, LayoutViolation
    from deckkit.views import LayoutView

    class Strip(LayoutView):
        def resolve_layout(self, lookup):
            return self

        def measure(self, proposal, children, context):
            from deckkit.layout import LayoutRect

            slot = Bounds(pt(0), pt(0), pt(20), pt(30))
            placements = tuple(c.measure(proposal).place() for c in children)
            violations = tuple(
                LayoutViolation(
                    AxisSet(width=True),
                    LayoutRect.from_bounds(slot),
                    p.projected,
                    p.child.view_identity,
                )
                for p in placements
                if p.fitting_bounds.width > slot.width
            )
            return LayoutPlan.box(
                slot.width, slot.height, placements, violations=violations
            )

    view = Strip(
        *(Rectangle().frame(width=pt(30), height=pt(20)).key(i) for i in range(2))
    )
    scene = compiler.compile_view(view, inspect=True).inspect()
    assert len(scene.diagnostics.grouped()) == 2
    assert [d.details.violation.source for d in scene.diagnostics] == [
        scene.layout.find(key=i).identity for i in range(2)
    ]


@pytest.mark.parametrize("trace", [False, True])
def test_rotated_sizing_reference_warns_only_on_contributing_local_axes(
    compiler, trace
):
    from deckkit.inspection import LayoutOverlay
    from deckkit.layout import AxisSet

    broken = (
        Rectangle()
        .frame(width=pt(120), height=pt(150))
        .frame(width=pt(80), height=pt(90))
        .key("broken")
        .rotation(90)
    )
    view = (
        Variants(
            {"small": Rectangle().frame(width=pt(10), height=pt(10)), "large": broken},
            selection="small",
            reserve="width",
        )
        .key("slot")
        .padding(pt(16))
    )
    scene = compiler.compile_view(view, inspect=True, trace=trace).inspect()
    (warning,) = scene.diagnostics.warnings
    violation = warning.details.violation
    assert violation.axes == AxisSet(width=True, height=True)
    assert violation.contributing_axes == AxisSet(height=True)
    assert violation.overflow == AxisSet(width=True)
    assert warning.message.startswith("height ")
    (group,) = LayoutOverlay(bounds=False).build(scene)
    assert group.transform.angle == 90
    # The two ignored horizontal excesses must not be shaded.
    assert [m.shape.height for m in group.marks if m.layer == "excess"] == [
        pt(30),
        pt(30),
    ]

    if trace:
        (constraints,) = LayoutOverlay(
            bounds=False, diagnostics=False, constraints=True
        ).build(scene)
        slot = scene.layout.find(key="slot")
        assert constraints.identity == slot.identity
        assert not scene.layout.root.local_constraints
        assert scene.layout.root.constraints
        (cause,) = slot.local_constraints
        assert cause.axis == "height" and cause.contribution.width
        assert [m.caption for m in constraints.marks if m.caption] == [
            "height 150 / 90 pt · variant 'large'"
        ]


def test_constraint_overlay_projects_edge_of_unplaced_reference(compiler):
    from deckkit.inspection import LayoutOverlay

    ref = (
        Rectangle()
        .frame(width=pt(10), height=pt(10))
        .position(x=pt(99), y=pt(10))
        .frame(width=pt(100), height=pt(20))
        .rotation(90)
    )
    view = (
        Rectangle()
        .frame(width=pt(10), height=pt(10))
        .reserve_size(ref, axes="height")
        .key("slot")
    )
    scene = compiler.compile_view(view, trace=True).inspect()
    (group,) = LayoutOverlay(bounds=False, diagnostics=False, constraints=True).build(
        scene
    )
    (edge,) = [mark.shape for mark in group.marks if mark.layer == "constraint-edge"]
    assert edge.bounds.width == pt(10)
    assert edge.bounds.height == pt(0)


def test_overlay_preserves_original_anchor_under_canceling_rotations(compiler):
    from deckkit.canvas import CanvasScene
    from deckkit.inspection import LayoutOverlay
    from deckkit.views import Canvas

    area = Bounds(pt(10), pt(20), pt(30), pt(10))
    view = (
        Canvas(lambda *_: CanvasScene(anchors={"box": area}))
        .frame(width=pt(100), height=pt(100))
        .rotation(45)
        .key("outer")
        .rotation(-45)
    )
    scene = compiler.compile_view(view, inspect=True).inspect()
    outer = scene.layout.find(key="outer")
    overlay = LayoutOverlay(bounds=False, anchors=True, max_depth=0, diagnostics=False)
    (group,) = overlay.build(scene, root=outer)
    (box,) = (m for m in group.marks if m.anchor == "box")
    assert box.shape == area
    assert (
        box.transform.then(group.transform).bounds(box.shape)
        == outer.anchor("box").bounds
    )
    (svg_group,) = _overlay(scene.render_svg(root=outer, overlay=overlay))
    assert "rotate(45)" in svg_group.find("./*[@data-anchor='box']/*").get("transform")
