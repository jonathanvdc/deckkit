"""Inspection must observe the existing layout pass without repeating measurements."""

import gc
import weakref
from dataclasses import FrozenInstanceError

import pytest

from deckkit import Deck
from deckkit.backends import svg
from deckkit.layout import ChildRole, LayoutPlan, ProposedSize
from deckkit.units import pt
from deckkit.views import LayoutView, Rectangle, Slide, Text, ViewThatFits


def test_tracing_is_per_build_opt_in_and_detached(compiler):
    calls = []
    handles = []

    class Policy:
        def measure(self, proposal, children, context):
            calls.append(proposal)
            (child,) = children
            handles.append(weakref.ref(child))
            child.measure(ProposedSize())
            a = child.measure(proposal)
            hit = child.measure(proposal)
            assert hit is not a and hit.result is a.result
            return LayoutPlan.wrapping(a.place())

    class Probe(LayoutView):
        def resolve_layout(self, lookup):
            return Policy()

    view = Probe(Text("memoized").key("label"))
    plain = compiler.compile_view(view, inspect=True)
    assert plain.inspect().trace is None
    scene = compiler.compile_view(view, trace=True).inspect()
    assert len(calls) == 2
    assert svg.render(plain.drawable) == svg.render(scene.drawing.root)
    trace = scene.trace
    root = scene.layout.root.measurement
    ideal, actual, hit = trace.children(root)
    assert trace.find_all(key="label") == (ideal, actual, hit)
    assert scene.layout.find(key="label").measurement is actual
    assert ideal.proposal == ProposedSize()
    assert trace.find(cache_hit=True).cached_from == actual.index
    assert hit.result is actual.result and not trace.children(hit)
    from deckkit.inspection import MeasurementStats

    assert trace.stats == MeasurementStats(4, 1)
    assert trace.descendant_stats(root) == MeasurementStats(3, 1)
    assert trace.descendant_stats(root).computations == 2
    assert trace.descendant_stats(hit) == MeasurementStats(0, 0)
    assert "3 nested measurement requests with 1 cache hit." in scene.layout.explain()
    assert "0 nested measurement requests with 0 cache hits." in scene.layout.explain(
        "label"
    )
    assert plain.layout.explain("label") == plain.layout.find(key="label").explain()
    with pytest.raises(ValueError, match="selected scene"):
        scene.layout.explain(plain.layout.root)
    with pytest.raises(FrozenInstanceError):
        actual.index = 99
    gc.collect()
    assert all(ref() is None for ref in handles)
    assert compiler.compile_view(view).layout is None
    assert compiler.compile_view(view, inspect=True).inspect().trace is None


def test_rejected_attempts_are_queryable_outside_placed_tree():
    trial = ViewThatFits(
        Rectangle().frame(width=pt(120)).key("wide"),
        Text("short").key("small"),
        axes="width",
    ).frame(width=pt(80))
    report = Deck([Slide(trial), Slide(trial)]).inspect(trace=True)
    first, second = report.scenes()
    assert not first.layout.find_all(key="wide")
    wide = first.trace.find(key="wide", role=ChildRole.ALTERNATIVE)
    assert wide.result.geometry.bounds.width == pt(120)
    assert first.trace.find(key="small").index > wide.index
    with pytest.raises(ValueError, match="belong"):
        second.trace.children(wide)


def test_proposal_and_inner_constraints_have_distinct_owners(compiler):
    view = (
        Rectangle()
        .frame(width=pt(130), height=pt(20))
        .key("child")
        .frame(width=pt(100))
        .key("frame")
        .rotation(90)
    )
    scene = compiler.compile_view(view, trace=True).inspect()
    frame = scene.layout.find(key="frame")
    child = scene.layout.find(key="child")
    (outer,) = child.measurement.constraints
    assert outer.kind == "extent" and outer.axis == "width"
    (cause,) = frame.measurement.constraints
    assert cause.kind == "extent"
    assert cause.owner == frame.identity and cause.source == child.identity
    assert (cause.required, cause.available) == (pt(130), pt(100))
    root = scene.layout.root.measurement
    assert not root.constraints_for(root.proposal, "width")
    (rotated,) = root.constraints_for(root.proposal, "height")
    assert rotated.axis == "width" and rotated.contribution.height
    assert rotated.available_source.extent == pt(100)
    assert rotated.available_source.label == "frame"
    assert rotated.path[0].extent == pt(130)


def test_decorations_do_not_contribute_constraints(compiler):
    oversized = Rectangle().frame(width=pt(70)).frame(width=pt(20)).key("decoration")
    layout = compiler.compile_view(Text("A").background(oversized), trace=True).layout
    assert layout.find(key="decoration").measurement.result.violations
    assert not layout.root.measurement.result.violations


def test_ideal_and_placement_probes_use_the_original_constraint(compiler):
    choice = ViewThatFits(
        Rectangle().frame(width=pt(150)).key("a"),
        Text("ok").key("b"),
        Text("unused"),
        measurement="ideal",
        axes="width",
    ).key("choice")
    scene = compiler.compile_view(choice.frame(width=pt(90)), trace=True).inspect()
    fit = scene.layout.find(key="choice").fit
    from deckkit.inspection import AlternativeFitDecision

    assert isinstance(fit, AlternativeFitDecision)
    first, second = fit.candidates
    assert [p.phase for p in second.probes] == ["ideal", "proposed"]
    assert (
        first.outcome.request.proposal.width is None
        and not first.outcome.request.constraints
    )
    assert first.constraints[0].available == pt(90) and first.constraints[
        0
    ].required == pt(150)
    assert not first.fits and second.fits and fit.selected is second
    assert fit.selected_alternative == scene.layout.find(key="b").identity
    assert fit.limiting_constraints == first.constraints
    summary = scene.layout.find(key="choice").explain()
    assert "Frame 'a' (ideal) rejected" in summary
    assert "(ideal → proposed) selected" in summary
    assert "needs 150 pt of width, 90 pt available" in summary
    assert not scene.diagnostics


def test_fallback_can_be_selected_despite_overflow(compiler):
    trial = ViewThatFits(
        *(Rectangle().frame(width=pt(w)) for w in (130, 110)), axes="width"
    ).key("choice")
    fit = (
        compiler.compile_view(trial.frame(width=pt(90)), trace=True)
        .layout.find(key="choice")
        .fit
    )
    assert fit.selected.outcome.phase == "fallback" and not fit.selected.fits
    assert fit.limiting_constraints[0].required == pt(110)


def test_caught_overflow_is_evidence_not_a_final_diagnostic(compiler):
    from deckkit.layout import LayoutOverflow

    class Fail:
        def measure(self, proposal, children, context):
            raise LayoutOverflow(
                proposal.fixed("width", pt(40)), proposal.fixed("width", pt(65))
            )

    class Rigid(LayoutView):
        def resolve_layout(self, lookup):
            return Fail()

    view = ViewThatFits(Rigid().key("rigid").padding(pt(2)), Text("OK"))
    scene = compiler.compile_view(view, trace=True).inspect()
    fit = scene.layout.root.fit
    (rejected,) = fit.rejected
    assert rejected.outcome.request.result.violations[0].required == pt(65)
    (failure,) = fit.limiting_constraints
    assert failure.source == scene.trace.find(key="rigid").identity
    assert failure.kind == "exception"
    assert not scene.diagnostics


def test_font_search_explains_only_tested_sizes_and_real_limiting_step():
    from deckkit.views import Code

    view = (
        Code("0123456789")
        .fit_font(minimum=pt(10), maximum=pt(24), step=pt(1))
        .key("listing")
        .frame(width=pt(95))
    )
    scene = Deck([Slide(view)]).inspect(trace=True).slide(1).state()
    node = scene.layout.find(key="listing")
    fit = node.fit
    assert fit.sizes.minimum == pt(10) and fit.sizes.maximum == pt(24)
    assert fit.selected_size == node.decisions.font_size == pt(15)
    assert fit.strategy == "binary"
    assert len(fit.candidates) < 15
    assert tuple(c.outcome.request for c in fit.candidates) == scene.trace.children(
        node.measurement
    )
    assert fit.limiting_axes.width and not fit.limiting_axes.height
    (limit,) = fit.limiting_constraints
    assert limit.required.points == pytest.approx(96)
    assert limit.available == pt(95)
    assert not scene.diagnostics


def test_failed_minimum_is_selected_and_explained(compiler):
    from deckkit.views import Code

    view = (
        Code("0123456789")
        .fit_font(sizes=[pt(10), pt(18)])
        .key("listing")
        .frame(width=pt(30))
    )
    scene = compiler.compile_view(view, trace=True).inspect()
    fit = scene.layout.find(key="listing").fit
    assert not fit.selected.fits
    assert fit.selected_size == pt(10)
    assert fit.limiting_constraints == fit.selected.constraints
    assert scene.diagnostics


def test_reservation_keeps_variant_keys_and_tied_contributors(compiler):
    from deckkit.views import Variants

    def box(w, h):
        return Rectangle().frame(width=pt(w), height=pt(h))

    view = (
        Variants(
            {None: box(10, 30), "wide": box(40, 10), "both": box(40, 30)},
            selection=None,
        )
        .key("slot")
        .frame(width=pt(20))
    )
    scene = compiler.compile_view(view, trace=True).inspect()
    m = scene.layout.find(key="slot").measurement
    assert [s.variants for s in m.result.sizing.width.controlling] == [
        ("wide",),
        ("both",),
    ]
    assert [s.variants for s in m.result.sizing.height.controlling] == [
        (None,),
        ("both",),
    ]
    assert {c.variants for c in m.constraints} == {("wide",), ("both",)}
    assert all(scene.layout.get(c.source) is None for c in m.constraints)


def test_font_limit_tracks_unplaced_variant_across_participant_wrapper():
    from deckkit.views import Code, Variants

    slot = Variants({"short": Code("a"), "long": Code("0123456789")}, selection="short")
    view = slot.fit_font(sizes=[pt(10), pt(18)]).key("fit").frame(width=pt(90))
    scene = Deck([Slide(view)]).inspect(trace=True).slide(1).state()
    (limit,) = scene.layout.find(key="fit").fit.limiting_constraints
    assert limit.variants == ("long",)
    assert limit.path[-1].request.role is ChildRole.REFERENCE
    assert limit.source == limit.path[-1].request.identity


def test_group_limit_identifies_each_tied_stack_member():
    from deckkit.views import Code, FontSizeGroup, HStack, VStack

    def column(key, source):
        return VStack(Text("title"), Code(source).fit_font().key(key)).frame(
            width=pt(95)
        )

    group = FontSizeGroup(
        HStack(
            column("left", "0123456789"),
            column("middle", "ABC"),
            column("right", "9876543210"),
        ),
        sizes=[pt(15), pt(16)],
    ).key("group")
    scene = Deck([Slide(group)]).inspect(trace=True).slide(1).state()
    node = scene.layout.find(key="group")
    assert node.measurement.result.decisions == node.decisions
    assert node.fit.selected_size == pt(15)
    assert [
        scene.layout.lookup(c.source).key for c in node.fit.limiting_constraints
    ] == ["left", "right"]
    summary = scene.layout.explain(node)
    assert "2 candidates" in summary and "probes." in summary
    assert summary.count("local width limit of 95 pt") == 2
    assert summary == scene.layout.explain("group")


def test_explanations_show_the_real_limit_without_recompiling():
    from deckkit.views import Code, Variants

    slot = Variants({"short": Code("a"), "long": Code("0123456789")}, selection="short")
    deck = Deck(
        [Slide(slot.fit_font(sizes=[pt(10), pt(18)]).key("fit").frame(width=pt(90)))]
    )
    plain = deck.inspect().slide(1).state().layout.find(key="fit")
    assert "Font size 10 pt" in plain.explain() and "trace=True" in plain.explain()
    assert plain.constraints == ()
    node = deck.inspect(trace=True).slide(1).state().layout.find(key="fit")
    assert node.fit.limiting_candidate.value == pt(18)
    assert not node.constraints and node.fit.limiting_constraints
    assert "Selected 10 pt using binary" in node.explain()
    assert (
        "At 18 pt, variant 'long' needs 108 pt of width, 90 pt available"
        in node.explain()
    )
    assert "Selected variant 'short'" in node.find(view_type=Variants).explain()


def test_constraint_overlay_scopes_rejected_trials_to_real_placements():
    from deckkit.inspection import LayoutOverlay
    from deckkit.views import Code, HStack

    def listing(key):
        return (
            Code("0123456789")
            .fit_font(sizes=[pt(10), pt(18)])
            .key(key)
            .frame(width=pt(90))
        )

    deck = Deck([Slide(HStack(listing("left"), listing("right")))])
    overlay = LayoutOverlay(bounds=False, constraints=True)
    with pytest.raises(ValueError, match="trace=True"):
        deck.inspect().slide(1).state().render_svg(overlay=overlay)
    scene = deck.inspect(trace=True).slide(1).state()
    left = scene.layout.find(key="left")
    assert len(overlay.build(scene)) == 2
    document = scene.render_svg(root=left, overlay=overlay)
    assert document.count('data-layer="constraint"') == 1
    assert "18 pt · width 108 / 90 pt" in document
    assert 'data-layer="constraint"' not in scene.render_svg()
    assert not LayoutOverlay(bounds=False, constraints=True, max_depth=0).build(scene)


def test_inner_frame_in_inactive_variant_preserves_its_key_and_reserved_axes():
    from deckkit.inspection import LayoutOverlay
    from deckkit.views import Code, Variants

    slot = Variants(
        {
            "short": Code("a"),
            "long": Code("0123456789").frame(width=pt(90), height=pt(10)),
        },
        selection="short",
        reserve="width",
    )
    view = slot.fit_font(sizes=[pt(10), pt(18)]).key("fit")
    scene = Deck([Slide(view)]).inspect(trace=True).slide(1).state()
    fit = scene.layout.find(key="fit").fit
    assert fit.selected_size == pt(10) and fit.selected.fits
    (constraint,) = fit.limiting_constraints
    assert constraint.axis == "width" and constraint.kind == "extent"
    assert constraint.variants == ("long",)
    assert scene.layout.get(constraint.owner) is None
    assert "variant 'long'" in scene.render_svg(overlay=LayoutOverlay(constraints=True))


def test_descending_font_search_preserves_probes_across_nested_alternatives():
    from deckkit.views import Code, VStack

    options = ViewThatFits(Code("\n".join(["abcdefghij"] * 5)), Code("12345678"))
    view = (
        VStack(options)
        .fit_font(sizes=[pt(12), pt(18), pt(20)])
        .key("fit")
        .frame(width=pt(90), height=pt(65))
    )
    scene = Deck([Slide(view)]).inspect(trace=True).slide(1).state()
    fit = scene.layout.find(key="fit").fit
    assert fit.strategy == "descending"
    assert [c.value for c in fit.candidates] == [pt(20), pt(18)]
    assert fit.selected_size == pt(18)
    assert (
        scene.layout.find(view_type=ViewThatFits).fit.selected.outcome.phase
        == "fallback"
    )


def test_axis_sets_and_off_axis_measurement_failure():
    from deckkit.views import AxisSet, Grid

    width = AxisSet(width=True)
    height = width.rotated(90)
    assert (width | height) == AxisSet.of("both")
    assert not width & height
    choice = (
        ViewThatFits(Grid(Text("hi"), columns=(pt(120),)), Text("ok"), axes=height)
        .key("choice")
        .frame(width=pt(90))
    )
    node = (
        Deck([Slide(choice)])
        .inspect(trace=True)
        .slide(1)
        .state()
        .layout.find(key="choice")
    )
    assert node.fit.limiting_axes == width


def test_assessment_preserves_containment_geometry(compiler):
    view = (
        Rectangle()
        .frame(width=pt(10), height=pt(10))
        .position(x=pt(99), y=pt(10))
        .key("placed")
        .frame(width=pt(100))
    )
    node = compiler.compile_view(view, trace=True).layout.find(key="placed")
    assessment = node.measurement.assess(node.proposal)
    assert not assessment.fits and assessment.limiting_axes.width
    (failure,) = assessment.constraints
    assert failure.kind == "containment"
    assert failure.offset == pt(94) and failure.required_bounds.width == pt(10)
    plan = LayoutPlan.box(pt(120), pt(10)).resolve(node.identity).summary
    assert not plan.assess(node.proposal).fits and not plan.fits(node.proposal)


def test_indexed_request_paths_and_detached_font_inputs():
    from deckkit.views import Code

    view = (
        Code("0123456789")
        .key("code")
        .fit_font(sizes=[pt(10), pt(18)])
        .key("fit")
        .frame(width=pt(90))
    )
    scene = Deck([Slide(view)]).inspect(trace=True).slide(1).state()
    trace = scene.trace
    root = scene.layout.root.measurement
    assert trace.parent(root) is None
    assert trace.descendants(root) == trace.requests[1:]
    code = scene.layout.find(key="code")
    probes = trace.requests_for(code)
    assert len(probes) == 2 and probes == trace.requests_for(code.identity)
    assert [
        next(e.value for e in r.environment if e.name == "font-size") for r in probes
    ] == [pt(18), pt(10)]
    assert all(r in trace.children(trace.parent(r)) for r in probes)


def test_delegated_choice_can_add_placements_without_changing_trace_semantics(compiler):
    from dataclasses import replace

    from deckkit.layout.policies.modifiers import ViewThatFitsLayout

    class Policy:
        def measure(self, proposal, children, context):
            body = ViewThatFitsLayout("width", "proposed").measure(
                proposal, children[:2], context
            )
            badge = children[2]
            extra = badge.measure(proposal).place(contributes_to_fit=False)
            return replace(body, placements=(*body.placements, extra))

    class Decorated(LayoutView):
        def resolve_layout(self, lookup):
            return Policy()

    view = Decorated(Text("OK"), Text("short"), Text("badge"))
    plain = compiler.compile_view(view)
    traced = compiler.compile_view(view, trace=True)
    assert svg.render(plain.drawable) == svg.render(traced.drawable)
    assert len(traced.layout.root.children) == 2
    assert len(traced.layout.root.fit.candidates) == 1


def test_ideal_and_actual_cache_hit_retain_distinct_probes(compiler):
    from deckkit.views import VStack

    choice = ViewThatFits(
        Text("ok"), Text("other"), measurement="ideal", axes="height"
    ).key("choice")
    scene = compiler.compile_view(VStack(choice), trace=True).inspect()
    first, second = scene.layout.find(key="choice").fit.selected.probes
    assert first.request is not second.request
    assert second.request.cache_hit and first.request.result is second.request.result


def test_font_decision_preserves_discrete_domain():
    from deckkit.inspection import FontFitDecision
    from deckkit.views import Code, FontSizeSet

    sizes = FontSizeSet([pt(10), pt(12), pt(17)])
    scene = (
        Deck(
            [
                Slide(
                    Code("0123456789")
                    .fit_font(sizes=sizes)
                    .key("fit")
                    .frame(width=pt(90))
                )
            ]
        )
        .inspect(trace=True)
        .slide(1)
        .state()
    )
    fit = scene.layout.find(key="fit").fit
    assert isinstance(fit, FontFitDecision)
    assert fit.sizes is sizes and fit.selected_size == pt(12)


def test_size_derivation_keeps_maximum_ties_and_additive_terms():
    from deckkit.layout import LayoutDimension

    widths = tuple(
        LayoutDimension.fixed("width", pt(w), trace=True) for w in (10, 20, 20)
    )
    widest = LayoutDimension.maximum("width", widths)
    assert widest.source.controlling == tuple(w.source for w in widths[1:])
    total = widest.adding(pt(6), "padding").source
    assert total.extent == pt(26) and total.inputs[1].label == "padding"
    assert len(tuple(total.paths())) == 2


def test_nested_reservations_through_stack_keep_the_entire_variant_path():
    from deckkit.views import Code, Variants, VStack

    inner = Variants(
        {"short": Code("a"), "long": Code("0123456789")}, selection="short"
    )
    outer = Variants({"a": Code("a"), "nested": VStack(inner)}, selection="a")
    view = outer.fit_font(sizes=[pt(10), pt(18)]).key("fit").frame(width=pt(90))
    node = (
        Deck([Slide(view)]).inspect(trace=True).slide(1).state().layout.find(key="fit")
    )
    (cause,) = node.fit.limiting_constraints
    assert cause.variants == ("nested", "long")
    assert "variant 'nested' / variant 'long'" in node.explain()


def test_background_and_padding_preserve_inactive_variant_and_add_their_own_terms():
    from deckkit.views import Code, Variants

    content = Variants(
        {"short": Code("x"), "long": Code("0123456789")}, selection="short"
    )
    view = (
        content.background(Rectangle())
        .padding(pt(5))
        .fit_font(sizes=[pt(10), pt(18)])
        .key("fit")
        .frame(width=pt(90))
    )
    node = (
        Deck([Slide(view)]).inspect(trace=True).slide(1).state().layout.find(key="fit")
    )
    (cause,) = node.fit.limiting_constraints
    assert cause.variants == ("long",) and cause.required.points == pytest.approx(118)
    assert cause.path[0].inputs[1].label == "padding"
    assert cause.path[0].inputs[1].extent == pt(10)


def test_frames_and_rotation_record_explicit_operations(compiler):
    view = (
        Rectangle()
        .frame(width=pt(20), height=pt(10))
        .key("fixed")
        .frame(min_width=pt(40))
        .key("clamp")
        .rotation(90)
        .key("rotated")
    )
    layout = compiler.compile_view(view, trace=True).layout
    assert layout.find(key="fixed").measurement.result.sizing.width.operation == "fixed"
    clamped = layout.find(key="clamp").measurement.result.sizing.width
    assert (
        clamped.operation == "clamp"
        and clamped.extent == pt(40)
        and not clamped.controlling
    )
    rotated = layout.find(key="rotated").measurement.result.sizing.height
    assert rotated.operation == "transform" and rotated.inputs[0].axis == "width"


def test_compound_group_padding_is_not_charged_to_its_members(compiler):
    from deckkit.graphs import NodeGroup

    def box(height):
        return Rectangle().frame(width=pt(10), height=pt(height))

    group = NodeGroup({"a": box(20), "b": box(20)}, padding=pt(5)).key("group")
    node = compiler.compile_view(group.frame(height=pt(25)), trace=True).layout.find(
        key="group"
    )
    height = node.measurement.result.sizing.height
    maximum, padding = height.inputs
    assert height.extent == pt(30)
    assert maximum.extent == pt(20) and padding.extent == pt(10)
    assert {c.request.key for c in maximum.controlling} == {"a", "b"}
    assert all(c.required == pt(30) for c in node.measurement.constraints)


def test_shared_marker_columns_reference_the_same_maximum(compiler):
    from deckkit.layout.policies import SharedWidthLayout
    from deckkit.views.semantic import ItemList

    scene = compiler.compile_view(
        ItemList("one", "two", "three", ordered=True), trace=True
    ).inspect()
    markers = scene.layout.find_all(layout_type=SharedWidthLayout)
    widths = [n.measurement.result.sizing.width for n in markers]
    assert len(widths) == 3 and all(w is widths[0] for w in widths)
    assert widths[0].operation == "maximum" and len(widths[0].inputs) == 3


def test_selected_geometry_and_selection_limit_have_independent_constraints(compiler):
    def box(w, h):
        return Rectangle().frame(width=pt(w), height=pt(h))

    choice = ViewThatFits(box(130, 10), box(40, 110), Text("other"), axes="width").key(
        "choice"
    )
    node = compiler.compile_view(
        choice.frame(width=pt(100), height=pt(90)), trace=True
    ).layout.find(key="choice")
    (current,) = node.constraints
    (limit,) = node.fit.limiting_constraints
    assert current.axis == "height" and current.required == pt(110)
    assert limit.axis == "width" and limit.required == pt(130)
    assert "110 pt of height" in node.explain() and "130 pt of width" in node.explain()


@pytest.mark.parametrize(("x", "edge"), [(99, "right"), (1, "left")])
def test_containment_descriptions_and_overlays_share_the_actual_excess(
    compiler, x, edge
):
    from deckkit.inspection import LayoutOverlay

    view = (
        Rectangle()
        .frame(width=pt(10), height=pt(10))
        .position(x=pt(x), y=pt(12))
        .key("placed")
        .frame(width=pt(100))
    )
    scene = compiler.compile_view(view, trace=True).inspect()
    node = scene.layout.find(key="placed")
    assert (
        f"{edge} edge" in node.explain()
        and "exceeds the frame by 4 pt" in node.explain()
    )
    doc = scene.render_svg(
        root=node, overlay=LayoutOverlay(bounds=False, constraints=True)
    )
    assert f"{edge} edge +4 pt" in doc and 'data-layer="constraint-edge"' in doc
    assert "width 10 / 100" not in doc


def test_custom_policy_can_record_explicit_choices_with_intervening_measurements(
    compiler,
):
    from deckkit.inspection import FitDecision, FitSearch

    class Policy:
        def measure(self, proposal, children, context):
            child, extra = children
            search = FitSearch[str](proposal, "width") if context.tracing else None
            child.measure(proposal)
            extra.measure(ProposedSize())
            chosen = child.measure(
                proposal,
                observe=search.observe("normal", "proposed") if search else None,
            )
            fit = FitDecision(search.axes, search.candidates, 0) if search else None
            return LayoutPlan.wrapping(chosen.place(), fit=fit)

    class Custom(LayoutView):
        def resolve_layout(self, lookup):
            return Policy()

    scene = compiler.compile_view(
        Custom(Text("content"), Text("unused")), trace=True
    ).inspect()
    decision = scene.layout.root.fit
    assert "Selected 'normal' on width" in scene.layout.explain()
    assert decision.selected.value == "normal"
    assert decision.selected.outcome.request is scene.trace.find(cache_hit=True)
    assert (
        scene.trace.requests_for(scene.layout.root.children[0])[-1]
        is decision.selected.outcome.request
    )


def test_unreserved_variant_keeps_the_selected_key_in_nested_sizing():
    from deckkit.views import Code, Variants

    choice = Variants(
        {None: Code("0123456789"), "other": Code("x")}, selection=None, reserve=None
    )
    view = choice.fit_font(sizes=[pt(10), pt(18)]).key("fit").frame(width=pt(90))
    node = (
        Deck([Slide(view)]).inspect(trace=True).slide(1).state().layout.find(key="fit")
    )
    assert node.fit.limiting_constraints[0].variants == (None,)


def test_failed_grid_probe_retains_nested_offer_and_track_sources(compiler):
    from deckkit.views import Grid, GridRow

    def box(w, key):
        return Rectangle().frame(width=pt(w), height=pt(10)).key(key)

    grid = Grid(GridRow(box(60, "left"), box(40, "right")), horizontal_spacing=pt(5))
    view = (
        ViewThatFits(grid.padding(pt(2)), Text("fallback"), axes="width")
        .key("choice")
        .frame(width=pt(104))
    )
    node = compiler.compile_view(view, trace=True).layout.find(key="choice")
    (cause,) = node.fit.limiting_constraints
    assert cause.kind == "exception" and cause.available == pt(100)
    assert cause.available_source.inputs[0].inputs[0].label == "frame"
    assert cause.required == pt(105)
    summary = node.explain()
    assert "left" in summary and "right" in summary and "5 pt spacing" in summary


@pytest.mark.parametrize("trace", [False, True])
def test_overflow_inside_group_background_binds_to_local_offer(compiler, trace):
    from deckkit.graphs import NodeGroup
    from deckkit.views import Grid

    trial = NodeGroup(
        {"tag": Rectangle().frame(width=pt(50), height=pt(20))},
        background=Grid("hi", columns=(pt(100),)),
    )
    view = (
        ViewThatFits(trial, Text("OK").key("ok"), axes="width")
        .key("choice")
        .frame(width=pt(90))
    )
    scene = compiler.compile_view(view, inspect=True, trace=trace).inspect()
    assert scene.layout.find(key="ok").visible
    if trace:
        (failure,) = scene.layout.find(key="choice").fit.limiting_constraints
        assert failure.available == failure.available_source.extent == pt(50)
        assert failure.required == pt(100)


def test_caught_overflow_leaves_reusable_proposal_free_of_trace_state(compiler):
    from deckkit.views import Grid

    slot = ProposedSize(width=pt(50))

    class Slot(LayoutView):
        def resolve_layout(self, lookup):
            return self

        def measure(self, proposal, children, context):
            return LayoutPlan.wrapping(children[0].measure(slot).place())

    trial = Slot(Grid("hi", columns=(pt(100),)))
    choice = ViewThatFits(trial, Text("OK"), axes="width").key("choice")
    for width in (pt(90), pt(140)):
        node = compiler.compile_view(choice.frame(width=width), trace=True).layout.find(
            key="choice"
        )
        assert node.fit.limiting_constraints[0].available == pt(50)
    assert "binding" not in vars(slot)


@pytest.mark.parametrize("trace", [False, True])
@pytest.mark.parametrize("pad", [0, 6])
def test_group_preserves_member_policy_constraints(compiler, trace, pad):
    from deckkit.graphs import NodeGroup
    from deckkit.layout.policies import FrameLayout
    from deckkit.layout.specifications import FrameSpec

    trial = NodeGroup(
        {"tag": Rectangle().frame(width=pt(90), height=pt(20))},
        layout=FrameLayout(FrameSpec(width=pt(30))),
        padding=pt(pad),
    )
    view = (
        ViewThatFits(trial, Text("OK").key("ok"), axes="width")
        .key("choice")
        .frame(width=pt(60))
    )
    layout = compiler.compile_view(view, inspect=True, trace=trace).layout
    assert layout.find(key="ok").visible
    if trace:
        (failure,) = [
            f
            for f in layout.find(key="choice").fit.limiting_constraints
            if f.available == pt(30)
        ]
        assert failure.required == pt(90)
        assert failure.transform.x == failure.transform.y == pt(pad)


@pytest.mark.parametrize("reserve", [None, "both"])
def test_exception_during_variant_measurement_reports_the_branch(compiler, reserve):
    from deckkit.views import Grid, Variants

    chosen = None if reserve is None else "short"
    inner = Variants(
        {"short": Text("OK"), None: Grid("hi", columns=(pt(100),))},
        selection=chosen,
        reserve=reserve,
    )
    outer = Variants({"selected": inner}, selection="selected")
    view = (
        ViewThatFits(outer, Text("OK"), axes="width", measurement="proposed")
        .key("fit")
        .frame(width=pt(90))
    )
    node = compiler.compile_view(view, trace=True).layout.find(key="fit")
    (failure,) = node.fit.limiting_constraints
    assert failure.kind == "exception" and failure.variants == ("selected", None)


def test_combined_dimensions_only_name_a_common_variant(compiler):
    from deckkit.views import HStack, Variants

    def box(w, h):
        return Rectangle().frame(width=pt(w), height=pt(h))

    def failure(candidate):
        view = (
            ViewThatFits(candidate, Text("OK"), axes="width")
            .key("choice")
            .frame(width=pt(90))
        )
        node = compiler.compile_view(view, trace=True).layout.find(key="choice")
        (cause,) = node.fit.limiting_constraints
        assert cause.path[-1].operation == "sum"
        return cause

    square = Variants({"small": box(10, 10), "large": box(120, 120)}, selection="small")
    split = Variants({"wide": box(120, 10), "tall": box(10, 120)}, selection="wide")
    assert failure(square.rotation(45)).variants == ("large",)
    assert failure(split.rotation(45)).variants == ()
    # Same spelling in unrelated occurrences must not imply the same branch.
    assert failure(HStack(square, square)).variants == ()


@pytest.mark.parametrize(
    ("angle", "axis"), [(90, "height"), (180, "width"), (45, "both")]
)
def test_failed_probe_keeps_local_comparison_and_rotates_its_contribution(
    compiler, angle, axis
):
    from deckkit.layout import AxisSet
    from deckkit.views import Canvas

    def render(context, size):
        size.require(width=pt(180), reason="Wide plot")
        return ()

    view = ViewThatFits(Canvas(render).key("panel").rotation(angle), "ok").key("choice")
    scene = compiler.compile_view(
        view.frame(width=pt(120), height=pt(100)), trace=True
    ).inspect()
    fit = scene.layout.find(key="choice").fit
    (failure,) = fit.limiting_constraints
    expected = AxisSet.of(axis)
    assert fit.limiting_axes == failure.contribution == expected
    assert fit.rejected[0].outcome.request.result.overflow == expected
    assert scene.trace.find(key="panel").result.overflow == AxisSet.of("width")
    assert failure.axis == "width" and failure.required == pt(180)
    assert failure.required_source.label == "Wide plot"
    assert failure.reason == "Wide plot"
    explanation = scene.layout.find(key="choice").explain()
    assert "Wide plot" in explanation
    if angle == 90:
        assert "limits height" in explanation
        assert "enclosing offer" not in explanation
        assert "Measurement failed" in explanation
    if angle == 45:
        assert "limits width and height" in explanation
    assert failure.available == pt(100 if angle == 90 else 120)


@pytest.mark.parametrize("trace", [False, True])
def test_repeated_rejected_grid_probes_are_cached(compiler, trace):
    from deckkit.views import Canvas, Grid, fr

    calls = []

    def render(context, size):
        calls.append(size)
        size.require(width=pt(10))
        return ()

    view = Canvas(render)
    for _ in range(7):
        view = Grid(view, columns=(fr(1),))
    scene = compiler.compile_view(view.frame(width=pt(100)), trace=trace)
    # Unspecified, explicit zero and final column width are distinct proposals.
    assert [size.width for size in calls] == [pt(0), pt(0), pt(100)]
    if trace:
        assert len(scene.inspect().trace.requests) < 100


def test_rejected_cache_hits_rebind_local_comparisons_and_raise_fresh_errors(compiler):
    from deckkit.layout import LayoutOverflow
    from deckkit.views import Canvas

    calls = []
    caught = []

    def render(context, size):
        calls.append(size)
        size.require(width=pt(200))
        return ()

    class Probe(LayoutView):
        def resolve_layout(self, lookup):
            return self

        def measure(self, proposal, children, context):
            for label in ("first", "second"):
                offer = proposal.replacing(width=proposal.fixed("width", pt(60), label))
                try:
                    children[0].measure(offer)
                except LayoutOverflow as error:
                    caught.append(error)
            return LayoutPlan.box(pt(0), pt(0))

    scene = compiler.compile_view(
        Probe(Canvas(render).key("panel")), trace=True
    ).inspect()
    first, second = scene.trace.find_all(key="panel")
    assert len(calls) == 1 and caught[0] is not caught[1]
    assert second.cache_hit and second.result is first.result
    assert [r.constraints[0].available_source.label for r in (first, second)] == [
        "first",
        "second",
    ]
    assert [e.rejection.limit.width.source.label for e in caught] == ["first", "second"]


def test_rejected_inner_canvas_keeps_its_local_offer(compiler):
    from deckkit.canvas import CanvasSize
    from deckkit.views import Canvas

    def panel(context, size):
        slot = CanvasSize(size.width / 2, size.height)
        slot.require(width=pt(80), reason="Panel heading")
        return ()

    view = (
        ViewThatFits(Canvas(panel), "ok")
        .key("choice")
        .frame(width=pt(120), height=pt(70))
    )
    choice = compiler.compile_view(view, trace=True).layout.find(key="choice")
    (failure,) = choice.fit.limiting_constraints
    assert failure.available == pt(60) and failure.required == pt(80)
    assert failure.available_source.label == "local canvas"


def test_rejected_probe_is_a_value_and_can_become_a_required_measurement(compiler):
    from deckkit.layout import LayoutOverflow, LayoutRejection
    from deckkit.views import Canvas

    def draw(context, size):
        size.require(height=pt(90))
        return ()

    class Parent(LayoutView):
        def resolve_layout(self, lookup):
            return self

        def measure(self, proposal, children, context):
            (child,) = children
            offer = proposal.replacing(height=pt(30))
            rejection = child.probe(offer)
            assert isinstance(rejection, LayoutRejection)
            assert rejection.required == (None, pt(90))
            assert rejection.exception() is not rejection.exception()
            with pytest.raises(LayoutOverflow) as caught:
                child.measure(offer)
            assert caught.value.rejection == rejection
            return LayoutPlan.box(pt(1), pt(1))

    compiler.compile_view(Parent(Canvas(draw)), trace=True)


def test_stack_preserves_fitting_evidence_at_equal_allocation(compiler):
    from deckkit.layout import LayoutRect, LayoutSize
    from deckkit.views import HStack

    class Content(LayoutView):
        def resolve_layout(self, lookup):
            return self

        def measure(self, proposal, children, context):
            height = proposal.fixed("height", pt(12))
            fit = LayoutRect.box(
                LayoutSize(proposal.fixed("width", pt(80), "needed"), height)
            )
            return LayoutPlan.box(
                proposal.fixed("width", pt(80), "allocated"), height, fitting_bounds=fit
            )

    view = ViewThatFits(HStack(Content()), "x").key("choice").frame(width=pt(50))
    node = compiler.compile_view(view, trace=True).layout.find(key="choice")
    (failure,) = node.fit.limiting_constraints
    assert "needed" in [s.label for s in failure.path]


def test_trace_stats_count_actual_descendants_across_reused_plans(compiler):
    from deckkit.inspection import MeasurementStats, MeasurementTrace
    from deckkit.views import VStack, ZStack

    view = ZStack(
        Rectangle(),
        VStack(ViewThatFits(Text("one"), Text("other")).key("choice")).key("stack"),
    )
    scene = compiler.compile_view(view, trace=True).inspect()
    trace = scene.trace
    stack = scene.layout.find(key="stack").measurement
    choice = scene.layout.find(key="choice").measurement
    assert stack.cache_hit and trace.children(trace.requests[stack.cached_from])
    assert trace.parent(choice).index == stack.cached_from
    assert f"Reused measurement #{stack.cached_from}" in scene.layout.explain("stack")
    assert f"Measurement #{choice.index} issued" in scene.layout.explain("choice")
    assert (
        f"reused measurement #{stack.cached_from} at request #{stack.index}"
        in scene.layout.explain("choice")
    )
    with pytest.raises(TypeError, match="request"):
        trace.descendant_stats(None)
    for r in trace.requests:
        children = trace.descendants(r)
        assert trace.descendant_stats(r) == MeasurementStats(
            len(children), sum(c.cache_hit for c in children)
        )
    foreign = compiler.compile_view(view, trace=True).inspect().trace.requests[0]
    with pytest.raises(ValueError, match="belong"):
        trace.descendant_stats(foreign)
    assert MeasurementTrace(()).stats == MeasurementStats(0, 0)


def test_tied_variant_names_keep_distinct_fit_contributors():
    from deckkit.views import Code, FontSizeGroup, HStack, Variants

    def column(key):
        return (
            Variants(
                {"short": Code("a"), "long": Code("0123456789")}, selection="short"
            )
            .fit_font()
            .key(key)
            .frame(width=pt(95))
        )

    view = FontSizeGroup(
        HStack(column("left"), column("right")), sizes=[pt(15), pt(16)]
    ).key("group")
    layout = Deck([Slide(view)]).inspect(trace=True).slide(1).state().layout
    explanation = layout.explain("group")
    assert explanation.count("local width limit of 95 pt") == 2
    for key in ("left", "right"):
        assert f"Variant source is FontParticipant '{key}'" in explanation


def test_enclosing_frame_owns_padded_fit_limit():
    from deckkit.views import Code, FontSizeGroup

    child = Code("0123456789").fit_font().key("item").padding(pt(2)).frame(width=pt(99))
    view = FontSizeGroup(child, sizes=[pt(15), pt(16)]).key("group")
    layout = Deck([Slide(view)]).inspect(trace=True).slide(1).state().layout
    assert layout.find(key="item").proposal.length("width") == pt(95)
    explanation = layout.explain("group")
    assert "Frame [0] in 'group' has a local width limit of 99 pt" in explanation
    assert "'item' has a local width limit of 99 pt" not in explanation


def test_unlinked_child_still_reports_an_enclosing_cached_placement(compiler):
    from dataclasses import replace

    from deckkit.views import ZStack

    class Wrapper(LayoutView):
        def resolve_layout(self, lookup):
            return self

        def measure(self, proposal, children, context):
            return LayoutPlan.wrapping(replace(children[0].measure(proposal)).place())

    view = ZStack(Rectangle(), Wrapper(Rectangle().key("inner")).key("wrapper"))
    layout = compiler.compile_view(view, trace=True).layout
    summary = layout.explain("inner")
    assert "reused measurement" in summary
    assert "no linked measurement" in summary
    assert "nested measurement" not in summary


def test_unlinked_child_with_unconstrained_proposal_already_has_tracing(compiler):
    from dataclasses import replace

    class Wrapper(LayoutView):
        def resolve_layout(self, lookup):
            return self

        def measure(self, proposal, children, context):
            return LayoutPlan.wrapping(
                replace(children[0].measure(ProposedSize())).place()
            )

    class Plain(LayoutView):
        def resolve_layout(self, lookup):
            return self

        def measure(self, proposal, children, context):
            return LayoutPlan.box(pt(90), pt(40))

    view = Wrapper(Plain().key("inner"))
    node = compiler.compile_view(view, trace=True).layout.find(key="inner")
    assert node.sizing is None
    assert node.proposal.traced
    assert "no linked measurement" in node.explain()


def test_projected_fit_attributes_the_width_to_rotation_and_the_edge_to_its_frame(
    compiler,
):
    def explain(child, axis):
        v = ViewThatFits(child.rotation(90), "ok", axes=axis).key("choice")
        return compiler.compile_view(
            v.frame(width=pt(100), height=pt(100)), trace=True
        ).layout.explain("choice")

    tall = Rectangle().frame(width=pt(20), height=pt(120)).key("tall")
    text = explain(tall, "width")
    assert "Rotation [alternative:0] needs 120 pt of width" in text
    assert "projected height of 120 pt Frame 'tall'" in text
    target = Rectangle().frame(width=pt(10), height=pt(10)).key("target")
    text = explain(target.position(x=pt(99), y=pt(10)).key("holder"), "height")
    assert "right edge at 104 pt exceeds the frame by 4 pt in Placed 'holder'" in text
    assert "limits height" in text


def test_padded_fit_keeps_both_tied_variant_names(compiler):
    from deckkit.views import Variants

    child = (
        Variants(
            {
                key: Rectangle().frame(width=pt(w))
                for key, w in (("tiny", 20), ("large", 110), ("other", 110))
            },
            selection="tiny",
        )
        .key("var")
        .padding(pt(3))
    )
    v = ViewThatFits(child, "ok", axes="width").key("choice").frame(width=pt(100))
    text = compiler.compile_view(v, trace=True).layout.explain("choice")
    assert "6 pt padding for variant 'large'" in text
    assert "6 pt padding for variant 'other'" in text


@pytest.mark.parametrize("limit", [50, 100])
def test_selected_overflow_is_reported_once_even_with_custom_trial_limit(
    compiler, limit
):
    from deckkit.fitting import select_first_fitting

    class Narrow(LayoutView):
        def resolve_layout(self, lookup):
            return self

        def measure(self, proposal, children, context):
            return select_first_fitting(
                children, proposal.replacing(width=pt(50)), axes="width"
            ).wrapping()

    view = Narrow(Rectangle().frame(width=pt(90)), Rectangle().frame(width=pt(80))).key(
        "selection"
    )
    scene = compiler.compile_view(view.frame(width=pt(limit)), trace=True).inspect()
    explanation = scene.layout.explain("selection")
    assert "selected with overflow" in explanation
    assert explanation.count("80 pt of width, 50 pt available") == 1


def test_ambiguous_choices_and_hidden_placements_are_explicit(compiler):
    def frame(width):
        return Rectangle().frame(width=pt(width)).key("same")

    view = ViewThatFits(frame(120), frame(90), "fallback", axes="width").key("choice")
    layout = compiler.compile_view(
        view.hidden().frame(width=pt(100)), trace=True
    ).layout
    text = layout.explain("choice")
    assert "Hidden in this build." in text
    assert "#1 Frame 'same' (proposed) rejected" in text
    assert "#2 Frame 'same' (proposed) selected" in text
    assert "Selected #2 Frame 'same'" in text


def test_tied_keyed_sources_include_their_enclosing_keys():
    from deckkit.views import Code, FontSizeGroup, Variants, VStack

    def column(key):
        return (
            Variants(
                {
                    "short": Code("a").key("item"),
                    "long": Code("0123456789").key("item"),
                },
                selection="short",
            )
            .fit_font()
            .key(key)
        )

    group = FontSizeGroup(
        VStack(column("left"), column("right")), sizes=[pt(15), pt(16)]
    ).key("group")
    layout = (
        Deck([Slide(group.frame(width=pt(95)))])
        .inspect(trace=True)
        .slide(1)
        .state()
        .layout
    )
    explanation = layout.explain("group")
    for name in ("left", "right"):
        assert f"Variant source is Code 'item' in '{name}'" in explanation
