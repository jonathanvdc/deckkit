"""Composing layout operations must give identical traced and plain geometry."""

import pytest

from deckkit.layout import LayoutDimension
from deckkit.units import pt


def test_dimension_operations_evaluate_once_with_optional_evidence():
    def evaluate(traced):
        w = LayoutDimension.fixed("width", pt(30), trace=traced)
        scaled = ((w + pt(4)) * 3 - pt(2)) / 2
        return scaled.clamped(maximum=pt(48))

    plain, traced = evaluate(False), evaluate(True)
    assert plain == traced and plain.value == pt(48)
    assert plain.source is None
    assert traced.source.inputs[0].extent == pt(50)
    assert traced.source.limits == (None, pt(48))
    assert not traced.source.controlling


def test_dimension_aggregations_keep_all_ties_and_validate_axes():
    widths = [
        LayoutDimension.fixed("width", pt(w), trace=True) for w in (10, 10, 20, 20)
    ]
    assert LayoutDimension.total("width", widths).value == pt(60)
    assert len(LayoutDimension.minimum("width", widths).source.controlling) == 2
    assert len(LayoutDimension.maximum("width", widths).source.controlling) == 2
    with pytest.raises(ValueError, match="axes"):
        LayoutDimension.maximum("height", widths)


def test_proposals_are_numeric_cache_keys_with_independent_origins(compiler):
    from deckkit.layout import LayoutPlan
    from deckkit.views import LayoutView, Rectangle

    class Policy:
        def measure(self, proposal, children, context):
            (child,) = children
            first = proposal.replacing(width=pt(150), label="outer").inset(
                pt(50), pt(0)
            )
            second = proposal.replacing(width=pt(100), label="inner")
            assert first == second and hash(first) == hash(second)
            child.measure(first)
            return LayoutPlan.wrapping(child.measure(second).place())

    class Custom(LayoutView):
        def resolve_layout(self, lookup):
            return Policy()

    scene = compiler.compile_view(
        Custom(Rectangle().key("child")), trace=True
    ).inspect()
    a, b = scene.trace.find_all(key="child")
    assert a.result is b.result
    placed = scene.layout.find(key="child")
    assert placed.measurement is b and placed.proposal.source("width").label == "inner"
    assert a.proposal.source("width").inputs[0].inputs[0].label == "outer"
    assert b.proposal.source("width").label == "inner"
    assert a.proposal.source("height").label == "canvas"
    assert a.result.sizing.width.operation == "proposal"
    assert a.sizing.width.operation == "clamp"
    assert b.sizing.width.label == placed.sizing.width.label == "inner"

    from deckkit.views import ViewThatFits

    choice = ViewThatFits(
        Rectangle().frame(width=pt(110)), Rectangle(), axes="width"
    ).key("choice")
    repeated = compiler.compile_view(
        Custom(choice.padding(pt(2)).key("parent")), trace=True
    ).inspect()
    assert repeated.layout.find(key="parent").measurement.cache_hit
    node = repeated.layout.find(key="choice")
    (cause,) = node.fit.limiting_constraints
    assert cause.available == pt(96) and cause.required == pt(110)
    assert cause.available_source.inputs[0].inputs[0].label == "inner"
    # The descendant was measured only during the first request.
    assert (
        node.measurement.proposal.source("width").inputs[0].inputs[0].operation
        == "clamp"
    )


def test_custom_layout_gets_padding_and_proposal_evidence_automatically(compiler):
    from deckkit.layout import LayoutPlan
    from deckkit.views import LayoutView, Rectangle

    class Pad:
        def measure(self, proposal, children, context):
            (child,) = children
            measured = child.measure(proposal.inset(pt(10), pt(4)))
            return LayoutPlan.wrapping(
                measured.place(pt(5), pt(2)),
                geometry=measured.geometry.padded(pt(10), pt(4)),
            )

    class Custom(LayoutView):
        def resolve_layout(self, lookup):
            return Pad()

    view = Custom(Rectangle().frame(width=pt(20), height=pt(6)).key("inside"))
    scene = compiler.compile_view(view, trace=True).inspect()
    width = scene.layout.root.sizing.width
    assert width.extent == pt(30) and width.inputs[0].request.key == "inside"
    assert width.inputs[1].label == "padding"
    assert (
        scene.layout.find(key="inside").proposal.source("width").inputs[0].operation
        == "difference"
    )
    assert compiler.compile_view(view, inspect=True).layout.root.sizing is None


def test_declarative_constraints_distinguish_offset_from_extent(compiler):
    from deckkit.layout import Contains, FitsWithin, LayoutPlan
    from deckkit.views import LayoutView, Rectangle

    class Policy:
        def measure(self, proposal, children, context):
            (child,) = children
            p = child.measure(proposal).place(pt(94), pt(-5))
            return LayoutPlan.box(
                proposal.fixed("width", pt(100), "strip"),
                pt(20),
                (p,),
                constraints=(FitsWithin(p.projected), Contains(p, "width")),
            )

    class Custom(LayoutView):
        def resolve_layout(self, lookup):
            return Policy()

    scene = compiler.compile_view(
        Custom(Rectangle().frame(width=pt(10), height=pt(10))), trace=True
    ).inspect()
    (failure,) = scene.layout.root.constraints
    assert failure.axis == "width" and failure.kind == "containment"
    assert failure.offset == pt(94)
    assert failure.available == pt(100)
    assert failure.limit.source.label == "strip"
    assert failure.demand.value == pt(10)
    assert failure.required == pt(10)
    assert scene.layout.root.overflow.width and not scene.layout.root.overflow.height


def test_fixed_and_clamped_offers_are_explained_from_the_parent(compiler):
    from deckkit.views import Text

    view = Text("a").key("inside").frame(max_width=pt(60)).frame(width=pt(90))
    child = compiler.compile_view(view, trace=True).layout.find(key="inside")
    offered = child.proposal.source("width")
    assert "60 pt frame (clamped from 90 pt frame)" in child.explain()
    assert offered.operation == "clamp" and offered.extent == pt(60)
    assert offered.inputs[0].extent == pt(90) and offered.inputs[0].label == "frame"


def test_flex_space_records_other_members_and_spacing(compiler):
    from deckkit.views import HStack, Rectangle

    fixed = Rectangle().frame(width=pt(80)).key("fixed")
    target = Rectangle().flex().key("flex")
    row = HStack(fixed, target, spacing=pt(10)).frame(width=pt(200))
    node = compiler.compile_view(row, trace=True).layout.find(key="flex")
    offer = node.proposal.source("width")
    assert offer.extent == pt(110)
    summary = node.explain()
    assert "200 pt frame − (10 pt spacing + 80 pt Frame 'fixed')" in summary

    def walk(c):
        yield c
        for child in c.inputs:
            yield from walk(child)

    assert any(c.request and c.request.key == "fixed" for c in walk(offer))
    assert any(c.label == "spacing" and c.extent == pt(10) for c in walk(offer))


def test_custom_selection_automatically_groups_ideal_and_actual_probes(compiler):
    from deckkit.layout.policies import select_first_fitting
    from deckkit.views import LayoutView, Rectangle, Text

    class Policy:
        def measure(self, proposal, children, context):
            return select_first_fitting(
                children, proposal, axes="width", measurement="ideal"
            ).wrapping()

    class Choice(LayoutView):
        def resolve_layout(self, lookup):
            return Policy()

    view = (
        Choice(Rectangle().frame(width=pt(200)), Text("ok"), Text("fallback"))
        .key("choice")
        .frame(width=pt(110))
    )
    traced = compiler.compile_view(view, trace=True).layout.find(key="choice")
    assert [len(c.probes) for c in traced.fit.candidates] == [1, 2]
    assert traced.fit.selected_alternative == traced.children[0].identity
    assert (
        compiler.compile_view(view, inspect=True).layout.find(key="choice").fit is None
    )


@pytest.mark.parametrize("monotone", [False, True])
def test_largest_fit_supports_non_font_proposals(compiler, monotone):
    from deckkit.inspection import LargestFitDecision
    from deckkit.layout.policies import (
        BinarySearch,
        DescendingSearch,
        select_largest_fitting,
    )
    from deckkit.views import LayoutView, Rectangle

    class Policy:
        def measure(self, proposal, children, context):
            return select_largest_fitting(
                [20, 40, 60, 80, 100],
                children[0],
                proposal,
                axes="width",
                propose=lambda w: proposal.replacing(width=pt(w)),
                strategy=BinarySearch() if monotone else DescendingSearch(),
            ).wrapping()

    class Scale(LayoutView):
        def resolve_layout(self, lookup):
            return Policy()

    view = Scale(Rectangle()).key("scale").frame(width=pt(65))
    node = compiler.compile_view(view, trace=True).layout.find(key="scale")
    assert isinstance(node.fit, LargestFitDecision)
    assert node.fit.selected.value == 60 and node.fit.limiting_candidate.value == 80
    (limit,) = node.fit.limiting_constraints
    assert limit.available == pt(65)
    assert limit.available_source.label == "frame"
    assert limit.path[0].extent == pt(80)
    assert limit.path[0].label == "fixed"
    assert limit.available_source.extent == pt(65)
    rejected = node.fit.limiting_candidate.outcome.request
    assert rejected.assess(node.proposal, "width").constraints[0].path[0].extent == pt(
        80
    )
    assert "Selected 60 using" in node.explain()
    assert (
        compiler.compile_view(view, inspect=True).layout.find(key="scale").geometry
        == node.geometry
    )


def test_selected_fallback_owns_the_cache_hit(compiler):
    from deckkit.layout.policies import select_largest_fitting
    from deckkit.views import LayoutView, Rectangle

    class Policy:
        def measure(self, proposal, children, context):
            return select_largest_fitting([1, 2], children[0], proposal).wrapping()

    class Custom(LayoutView):
        def resolve_layout(self, lookup):
            return Policy()

    view = (
        Custom(Rectangle().frame(width=pt(150)).key("child"))
        .key("choice")
        .frame(width=pt(90))
    )
    layout = compiler.compile_view(view, trace=True).layout
    selected = layout.find(key="choice").fit.selected.outcome.request
    assert selected.cache_hit
    assert layout.find(key="child").measurement is selected


def test_replacing_a_proposed_length_cannot_retain_unrelated_evidence(compiler):
    from dataclasses import replace

    from deckkit.layout import LayoutPlan
    from deckkit.views import LayoutView, Rectangle

    class Policy:
        def measure(self, proposal, children, context):
            child = children[0]
            return LayoutPlan.wrapping(
                child.measure(replace(proposal, width=pt(123))).place()
            )

    class Custom(LayoutView):
        def resolve_layout(self, lookup):
            return Policy()

    n = compiler.compile_view(Custom(Rectangle().key("child")), trace=True).layout.find(
        key="child"
    )
    assert n.sizing.width.extent == n.proposal.width.value == pt(123)
    assert n.sizing.height.label == "canvas"
    with pytest.raises(ValueError, match="must agree"):
        replace(n.proposal.width, value=pt(456))


def test_overlay_attribution_shares_probes_without_expanding_all_paths(compiler):
    from deckkit.views import Rectangle, ZStack

    view = Rectangle().key("leaf")
    for _ in range(20):
        view = ZStack(view)
    scene = compiler.compile_view(view, trace=True).inspect()
    assert len(scene.trace.requests) == 41
    width = scene.layout.root.sizing.width
    assert len(tuple(width.paths())) == 1
    assert "Width set by 960 pt Rectangle 'leaf'" in scene.layout.root.explain()
    oversized = (
        ZStack(Rectangle().frame(width=pt(200)).key("big"))
        .key("stack")
        .frame(width=pt(90))
    )
    node = compiler.compile_view(oversized, trace=True).layout.find(key="stack")
    assert len(node.constraints) == 1
    assert "needs 200 pt" in node.explain()
    assert node.explain().count("needs 200 pt") == 1
    assert node.constraints[0].source == node.find(key="big").identity


@pytest.mark.parametrize("trace", [False, True])
def test_live_and_detached_assessment_share_the_measured_origin(compiler, trace):
    from deckkit.layout import LayoutPlan, ProposedSize
    from deckkit.views import LayoutView, Rectangle

    observed = []
    limit = ProposedSize(width=pt(65))

    class Policy:
        def measure(self, proposal, children, context):
            child = children[0]
            measured = child.measure(proposal.replacing(width=pt(80), label="slot"))
            observed.append(measured.assess(limit))
            return LayoutPlan.wrapping(measured.place())

    class Custom(LayoutView):
        def resolve_layout(self, lookup):
            return Policy()

    n = compiler.compile_view(
        Custom(Rectangle().key("box")), inspect=True, trace=trace
    ).layout.find(key="box")
    (live,) = observed
    assert live.failures[0].path == ()
    assert live.constraints[0].owner == n.identity
    if trace:
        assert live.constraints == n.measurement.assess(limit).constraints
        assert live.constraints[0].path[0].label == "slot"


def test_allocation_and_fitting_keep_independent_origins(compiler):
    from deckkit.layout import LayoutGeometry, LayoutPlan
    from deckkit.views import LayoutView

    class Policy:
        def measure(self, proposal, children, context):
            natural = LayoutGeometry.box(
                proposal.fixed("width", pt(30), "content"), pt(20)
            )
            return LayoutPlan.box(
                proposal.fixed("width", pt(50), "slot"),
                pt(20),
                fitting_bounds=natural.fitting,
            )

    class Custom(LayoutView):
        def resolve_layout(self, lookup):
            return Policy()

    rects = compiler.compile_view(
        Custom().padding(pt(5)), trace=True
    ).layout.root.geometry
    assert rects.allocation.width.value == pt(60)
    assert rects.fitting.width.value == pt(40)
    assert rects.allocation.width.source.inputs[0].inputs[0].label == "slot"
    assert rects.fitting.width.source.inputs[0].inputs[0].label == "content"


@pytest.mark.parametrize("angle", [0, 45, 90, -30, 180])
def test_rectangles_project_and_combine_actual_edges(angle):
    from deckkit.geometry import Transform
    from deckkit.layout import LayoutRect, LayoutSize

    size = LayoutSize(
        LayoutDimension.fixed("width", pt(20), trace=True),
        LayoutDimension.fixed("height", pt(10), trace=True),
    )
    r = LayoutRect.box(size, pt(5), pt(10))
    transform = Transform(pt(95), pt(-4), angle)
    assert r.transformed(transform).bounds == transform.bounds(r.bounds)
    combined = LayoutRect.union([r, r.translated(pt(95), pt(0))])
    assert combined.width.value == pt(115)
    assert combined.width.source.operation == "difference"
    assert combined.width.source.inputs[0].operation == "maximum"


def test_container_does_not_assume_its_children_span_the_allocation(compiler):
    from deckkit.layout import LayoutGeometry, LayoutPlan
    from deckkit.views import LayoutView, Rectangle

    class Policy:
        def measure(self, proposal, children, context):
            child = children[0]
            placement = child.measure(proposal).place(pt(95), pt(0))
            size = LayoutGeometry.box(pt(100), pt(30)).size
            return LayoutPlan(LayoutGeometry.container(size, [placement]), (placement,))

    class Custom(LayoutView):
        def resolve_layout(self, lookup):
            return Policy()

    geometry = compiler.compile_view(
        Custom(Rectangle().frame(width=pt(20), height=pt(20))), trace=True
    ).layout.root.geometry
    assert geometry.fitting_bounds.x == pt(95)
    assert geometry.fitting_bounds.width == pt(20)


def test_candidate_container_does_not_determine_the_domain(compiler):
    from deckkit.inspection import LargestFitDecision
    from deckkit.layout.policies import select_largest_fitting
    from deckkit.views import FontSizeSet, LayoutView, Rectangle

    class Policy:
        def measure(self, proposal, children, context):
            return select_largest_fitting(
                FontSizeSet([pt(10), pt(20)]),
                children[0],
                proposal,
                propose=lambda width: proposal.replacing(width=width),
            ).wrapping()

    class Custom(LayoutView):
        def resolve_layout(self, lookup):
            return Policy()

    fit = compiler.compile_view(Custom(Rectangle()), trace=True).layout.root.fit
    assert type(fit) is LargestFitDecision
    assert fit.selected.outcome.phase == "proposed"


@pytest.mark.parametrize("custom", [False, True])
def test_opaque_candidates_and_inputs_never_keep_live_handles(compiler, custom):
    import gc
    import weakref
    from dataclasses import dataclass

    from deckkit.inspection import LargestFitDecision, OpaqueValue
    from deckkit.layout import MeasurementKey
    from deckkit.layout.policies import select_largest_fitting
    from deckkit.views import LayoutView, Rectangle

    refs = []
    key = MeasurementKey("opaque", object)

    @dataclass(frozen=True)
    class DomainDecision(LargestFitDecision):
        participants: tuple

    class Policy:
        def measure(self, proposal, children, context):
            refs.append(weakref.ref(children[0]))
            chosen = select_largest_fitting(
                children,
                children[0],
                proposal,
                environment=lambda obj: context.environment.with_value(key, obj),
                describe=(
                    lambda search: DomainDecision(
                        search.axes,
                        search.candidates,
                        search.selected_index,
                        search.strategy,
                        search.ranks,
                        tuple(children),
                    )
                )
                if custom
                else None,
            )
            assert chosen.value is children[0]
            return chosen.wrapping()

    class Custom(LayoutView):
        def resolve_layout(self, lookup):
            return Policy()

    n = compiler.compile_view(Custom(Rectangle()), trace=True).layout.root
    assert type(n.fit) is LargestFitDecision
    assert n.fit.ranks == (0,)
    selected = n.fit.selected
    assert isinstance(selected.value, OpaqueValue)
    assert selected.outcome.request.environment[0].value == selected.value
    gc.collect()
    assert refs[0]() is None


def test_fresh_proposal_has_local_origins_even_inside_a_wrapper(compiler):
    from deckkit.layout import LayoutPlan, ProposedSize
    from deckkit.views import LayoutView, Rectangle

    shared = ProposedSize(width=pt(123))

    class Policy:
        def measure(self, proposal, children, context):
            child = children[0]
            return LayoutPlan.wrapping(child.measure(shared).place())

    class Custom(LayoutView):
        def resolve_layout(self, lookup):
            return Policy()

    view = Custom(Rectangle().key("child"))
    for width in (900, 720):
        layout = compiler.compile_view(view.frame(width=pt(width)), trace=True).layout
        n = layout.find(view_type=Custom)
        assert n.sizing.width.extent == pt(123)
        assert n.sizing.width.label == "proposal"
        assert n.sizing.width is n.find(key="child").proposal.width.source
    assert "binding" not in vars(shared)


def test_rebuilding_plan_recomputes_constraints_and_exports(compiler):
    from dataclasses import replace

    from deckkit.layout import FIRST_BASELINE, Contains, LayoutPlan
    from deckkit.views import LayoutView, Text

    class Custom(LayoutView):
        def resolve_layout(self, lookup):
            return self

        def measure(self, proposal, children, context):
            (child,) = children
            p = child.measure(proposal).place()
            plan = LayoutPlan.box(
                pt(100), pt(60), (p,), constraints=(Contains(p),)
            ).forwarding(p)
            narrow = replace(plan, geometry=LayoutPlan.box(pt(50), pt(60)).geometry)
            owner = child.view_identity
            assert not narrow.violations
            result = narrow.resolve(owner)
            assert result.overflow.width and len(result.violations) == 1
            assert not replace(narrow, geometry=plan.geometry).resolve(owner).violations
            moved = replace(plan, placements=(replace(p, y=pt(40)),))
            moved = moved.resolve(owner)
            assert moved.overflow.height
            assert moved.vertical_guide(FIRST_BASELINE) == plan.resolve(
                owner
            ).vertical_guide(FIRST_BASELINE) + pt(40)
            with pytest.raises(ValueError, match="Missing placement"):
                replace(plan, placements=()).resolve(owner)
            return plan

    compiler.compile_view(Custom(Text("A").frame(width=pt(80), height=pt(40))))


@pytest.mark.parametrize("trace", [False, True])
def test_measurement_replacement_drops_stale_evidence_but_decoration_keeps_it(
    compiler, trace
):
    from dataclasses import replace

    from deckkit.layout import LayoutPlan
    from deckkit.views import LayoutView, Rectangle

    class Custom(LayoutView):
        def resolve_layout(self, lookup):
            return self

        def measure(self, proposal, children, context):
            child = children[0]
            offer = proposal.replacing(width=pt(100))
            original = child.measure(offer)
            assert original.fits(offer)
            larger = replace(
                original,
                result=LayoutPlan.box(pt(200), pt(20)).resolve(child.view_identity),
            )
            assert not larger.fits(offer) and not larger.assess(offer).fits
            assert larger._request is None
            from deckkit.identity import ViewIdentity

            with pytest.raises(ValueError, match="belong to its child"):
                replace(
                    original,
                    result=LayoutPlan.box(pt(1), pt(1)).resolve(
                        ViewIdentity.root("other")
                    ),
                )
            from deckkit.layout import PlacementDecoration

            p = original.place().decorated(PlacementDecoration(anchor_available=False))
            assert p.measurement is original
            assert p.result.exports.anchor_available and not p.exports.anchor_available
            assert p.resolve().anchors_available is False
            return LayoutPlan.wrapping(p)

    compiler.compile_view(Custom(Rectangle().frame(width=pt(80))), trace=trace)


@pytest.mark.parametrize("trace", [False, True])
def test_search_can_probe_overflowing_fallback_first(compiler, trace):
    from deckkit.layout import LayoutOverflow, LayoutPlan
    from deckkit.layout.policies import select_largest_fitting
    from deckkit.views import LayoutView

    calls = []

    class Ascending:
        name = "ascending"

        def select(self, count, fits):
            assert not fits(0)
            return max((i for i in range(count) if fits(i)), default=0)

    class Content(LayoutView):
        def resolve_layout(self, lookup):
            return self

        def measure(self, proposal, children, context):
            width = proposal.width.value
            calls.append(width)
            if width < pt(15):
                raise LayoutOverflow(proposal.width, proposal.fixed("width", pt(15)))
            return LayoutPlan.box(pt(15), pt(20))

    class Custom(LayoutView):
        def resolve_layout(self, lookup):
            return self

        def measure(self, proposal, children, context):
            return select_largest_fitting(
                widths,
                children[0],
                proposal,
                strategy=Ascending(),
                propose=lambda w: proposal.replacing(width=pt(w)),
            ).wrapping()

    widths = [10, 20]
    compiler.compile_view(Custom(Content()), trace=trace)
    assert calls == [pt(10), pt(20)]
    widths = [10, 12]
    with pytest.raises(LayoutOverflow, match="only 10 pt"):
        compiler.compile_view(Custom(Content()), trace=trace)


def test_custom_layout_can_declare_shared_widths(compiler):
    from deckkit.layout import LayoutPlan, SharedWidth, SharedWidthGroup
    from deckkit.views import LayoutView, Rectangle, VStack

    group = SharedWidthGroup()

    class Member(LayoutView):
        def resolve_layout(self, lookup):
            return self

        def relationships(self, children):
            return (SharedWidth(group, children[0]),)

        def measure(self, proposal, children, context):
            return LayoutPlan.box(context.shared_width(group), pt(10))

    def box(w):
        return Rectangle().frame(width=pt(w), height=pt(5))

    view = VStack(Member(box(30)), Member(box(60)))
    layout = compiler.compile_view(view, trace=True).layout
    assert [n.bounds.width for n in layout.find_all(view_type=Member)] == [pt(60)] * 2
    with pytest.raises(ValueError, match="Circular shared width"):
        compiler.compile_view(Member(Member(box(20))))


def test_interpolated_dimension_retains_offer_and_limits():
    def w(size):
        return LayoutDimension.fixed("width", pt(size), trace=True)

    result = w(10).interpolated(w(30), at=w(75), start=w(50), end=w(150))
    assert result.value == pt(15)
    assert result.source.factor == 0.25
    assert [i.extent for i in result.source.inputs] == list(
        map(pt, (10, 30, 75, 50, 150))
    )
    with pytest.raises(ValueError, match="increasing"):
        w(10).interpolated(w(30), at=w(75), start=w(50), end=w(50))


def test_wrapper_evaluates_constraints_once_with_current_allocation_and_placement(
    compiler,
):
    from deckkit.layout import LayoutPlan
    from deckkit.views import LayoutView, Rectangle

    calls = []

    class Custom(LayoutView):
        def resolve_layout(self, lookup):
            return self

        def measure(self, proposal, children, context):
            child = children[0]

            class Check:
                def evaluate(self, available, projected):
                    placed = projected(child.view_identity)
                    calls.append((available.width.value, placed.width.value))

            return LayoutPlan.wrapping(
                child.measure(proposal).place(), constraints=(Check(),)
            )

    compiler.compile_view(Custom(Rectangle().frame(width=pt(50))))
    assert calls == [(pt(50), pt(50))]


@pytest.mark.parametrize("trace", [False, True])
@pytest.mark.parametrize("embedded", [False, True])
def test_shared_dependencies_follow_siblings_through_wrappers(
    compiler, trace, embedded
):
    from deckkit.graphs import NodeGroup
    from deckkit.layout import (
        LayoutDependencies,
        LayoutPlan,
        MeasurementKey,
        SharedWidth,
        SharedWidthGroup,
    )
    from deckkit.layout.policies import SharedWidthLayout
    from deckkit.units import Length
    from deckkit.views import LayoutView, Rectangle

    group = SharedWidthGroup()
    size = MeasurementKey("marker", Length)
    unused = MeasurementKey("unrelated", Length)

    class Marker(LayoutView):
        def resolve_layout(self, lookup):
            return self

        def dependencies(self, children):
            return LayoutDependencies(frozenset({size}), frozenset({size}))

        def measure(self, proposal, children, context):
            return LayoutPlan.box(context.environment.get(size), pt(5))

    class Member(LayoutView):
        def resolve_layout(self, lookup):
            return SharedWidthLayout(group)

    class Reader(LayoutView):
        def resolve_layout(self, lookup):
            return self

        def dependencies(self, children):
            return LayoutDependencies(frozenset())

        def relationships(self, children):
            return (SharedWidth(group),)

        def measure(self, proposal, children, context):
            return LayoutPlan.box(context.shared_width(group), pt(5))

    class Probe(LayoutView):
        def resolve_layout(self, lookup):
            return self

        def measure(self, proposal, children, context):
            small = context.environment.with_value(size, pt(30))
            large = small.with_value(size, pt(60))
            for child in children:
                assert child.dependencies.reads(size)
                assert not child.dependencies.is_monotone(size)
                assert not child.dependencies.reads(unused)
                a = child.measure(proposal, environment=small)
                b = child.measure(proposal, environment=large)
                assert (a.width, b.width) == (pt(32), pt(62))
                assert (
                    child.measure(
                        proposal, environment=large.with_value(unused, pt(3))
                    ).result
                    is b.result
                )
            return LayoutPlan.wrapping(b.place())

    view = Probe(
        Reader().padding(pt(1)),
        Member(Rectangle().frame(width=pt(10))).padding(pt(1)),
        NodeGroup(
            {"marker": Marker()},
            layout=SharedWidthLayout(group),
            padding=pt(1),
            background=Rectangle(),
        )
        if embedded
        else Member(Marker()).padding(pt(1)),
    )
    compiler.compile_view(view, trace=trace)


def test_relationships_register_before_dependency_calculation(compiler):
    from deckkit.layout import (
        LayoutDependencies,
        LayoutPlan,
        SharedWidth,
        SharedWidthGroup,
    )
    from deckkit.views import LayoutView, Rectangle

    group = SharedWidthGroup()
    events = []

    class Member(LayoutView):
        def resolve_layout(self, lookup):
            return self

        def relationships(self, children):
            assert not children[0].traits.hidden
            events.append(("register", children[0].key))
            return (SharedWidth(group, children[0]),)

        def dependencies(self, children):
            assert not hasattr(children[0], "measure")
            assert children[0].traits is children[0].occurrence.traits
            events.append(("resolve", children[0].occurrence.key))
            return LayoutDependencies.combining(children)

        def measure(self, proposal, children, context):
            return LayoutPlan.box(context.shared_width(group), pt(10))

    from deckkit.views import VStack

    compiler.compile_view(
        VStack(Member(Rectangle().key("a")), Member(Rectangle().key("b")))
    )
    assert events == [
        ("register", "a"),
        ("register", "b"),
        ("resolve", "a"),
        ("resolve", "b"),
    ]


def test_layout_values_are_local_typed_and_forwarded_explicitly(compiler):
    from deckkit.layout import LayoutPlan, LayoutValueKey, LayoutValues
    from deckkit.views import LayoutView

    key = LayoutValueKey("count", int)
    other = LayoutValueKey("count", str)
    first = LayoutValues().with_value(key, 3)
    both = first.with_value(other, "x").with_value(key, 5)
    assert first.require(key) == 3 and first.get(other) is None
    assert both.require(key) == 5 and both.require(other) == "x"
    with pytest.raises(KeyError, match="count"):
        first.require(other)
    with pytest.raises(TypeError, match="count requires int"):
        first.with_value(key, "5")

    class Custom(LayoutView):
        def resolve_layout(self, lookup):
            return self

        def measure(self, proposal, children, context):
            if not children:
                return LayoutPlan.box(pt(2), pt(3), values=both)
            m = children[0].measure(proposal)
            assert m.values.require(key) == 5
            assert LayoutPlan.wrapping(m.place()).values.get(key) is None
            return LayoutPlan.wrapping(m.place(), values=m.values)

    compiler.compile_view(Custom(Custom(Custom())), trace=True)


@pytest.mark.parametrize("trace", [False, True])
@pytest.mark.parametrize("edit", ["copy", "presentation", "relabel"])
def test_measurement_copy_keeps_local_binding_but_drops_request(compiler, trace, edit):
    from dataclasses import replace

    from deckkit.layout import LayoutPlan
    from deckkit.views import LayoutView, Rectangle

    class Wrapper(LayoutView):
        def resolve_layout(self, lookup):
            return self

        def measure(self, proposal, children, context):
            slot = proposal.replacing(width=pt(100), label="slot")
            m = children[0].measure(slot)
            if edit == "presentation":
                copied = replace(m, result=replace(m.result, presentation_data="copy"))
            elif edit == "relabel":
                copied = replace(m, proposal=slot.replacing(width=pt(100), label="new"))
            else:
                copied = replace(m)
            assert copied.request is None
            assert copied.width == pt(100)
            assessment = copied.assess(proposal.replacing(width=pt(90)))
            assert not assessment.fits
            if trace:
                assert assessment.constraints[0].required_source.label == (
                    "new" if edit == "relabel" else "slot"
                )
            return LayoutPlan.wrapping(copied.place())

    scene = compiler.compile_view(
        Wrapper(Rectangle().key("inner")), inspect=True, trace=trace
    )
    inner = scene.layout.find(key="inner")
    assert inner.bounds.width == scene.layout.root.bounds.width == pt(100)
    assert inner.measurement is None
    if trace:
        assert "no linked measurement" in scene.layout.explain("inner")
        assert "no linked measurement" in inner.explain()
        assert "Width set by" in inner.explain()
        assert "nested measurement" not in scene.layout.explain("inner")
        assert inner.sizing.width.label == ("new" if edit == "relabel" else "slot")
        assert scene.layout.root.sizing.width is inner.sizing.width


@pytest.mark.parametrize("trace", [False, True])
def test_measurement_cannot_be_reassigned_a_different_offer(compiler, trace):
    from dataclasses import replace

    from deckkit.layout import LayoutPlan
    from deckkit.views import LayoutView, Rectangle

    class Wrapper(LayoutView):
        def resolve_layout(self, lookup):
            return self

        def measure(self, proposal, children, context):
            m = children[0].measure(proposal)
            with pytest.raises(ValueError, match="proposal"):
                replace(m, proposal=proposal.replacing(width=pt(20)))
            with pytest.raises(ValueError, match="proposal"):
                replace(m, proposal=None)
            return LayoutPlan.wrapping(m.place())

    compiler.compile_view(Wrapper(Rectangle()), trace=trace)


@pytest.mark.parametrize("trace", [False, True])
def test_published_measurement_values_follow_the_callers_offer(compiler, trace):
    from deckkit.layout import LayoutPlan, LayoutValueKey, LayoutValues
    from deckkit.views import LayoutView

    width = LayoutValueKey("width", LayoutDimension)

    class Publisher(LayoutView):
        def resolve_layout(self, lookup):
            return self

        def measure(self, proposal, children, context):
            return LayoutPlan.box(
                pt(1), pt(1), values=LayoutValues().with_value(width, proposal.width)
            )

    class Forward(LayoutView):
        def resolve_layout(self, lookup):
            return self

        def measure(self, proposal, children, context):
            (child,) = children
            a, b = (
                child.measure(proposal.replacing(width=pt(100), label=label))
                for label in ["first", "second"]
            )
            assert a.result is b.result
            if trace:
                assert a.values.require(width).source.label == "first"
                assert b.values.require(width).source.label == "second"
            return LayoutPlan.box(b.values.require(width), pt(10), (b.place(),))

    result = compiler.compile_view(
        Forward(Publisher()), trace=trace, inspect=True
    ).layout.root
    assert result.bounds.width == pt(100)
    if trace:
        assert result.sizing.width.label == "second"


def test_descendant_decoration_reprojects_forwarded_anchors(compiler):
    from deckkit.geometry import Bounds
    from deckkit.layout import LayoutPlan, LocalAnchor, PlacementDecoration
    from deckkit.views import LayoutView, Text

    class Edit(LayoutView):
        def resolve_layout(self, lookup):
            return self

        def measure(self, proposal, children, context):
            original = children[0].measure(proposal).place()
            source = next(
                p for p in original.resolve().walk() if p.occurrence.key == "text"
            )
            update = PlacementDecoration(
                anchors={
                    "word": LocalAnchor(Bounds(pt(8), pt(10), pt(13), pt(11))),
                    "new": LocalAnchor(Bounds(pt(6), pt(12), pt(2), pt(2))),
                }
            )
            changed = original.decorating_subtree({source.occurrence.identity: update})
            assert "new" not in original.exports.anchors
            return LayoutPlan.wrapping(changed)

    child = Text("word").anchor("word", "word").key("text").padding(pt(3)).rotation(90)
    layout = compiler.compile_view(Edit(child), inspect=True).layout
    for name in ("new", "word"):
        assert (
            layout.root.anchor(name).bounds
            == layout.find(key="text").anchor(name).bounds
        )


def test_placement_layers_freeze_edits_and_accumulate_paint_without_moving_anchors():
    from deckkit.geometry import Bounds, OrientedBounds
    from deckkit.identity import ViewIdentity
    from deckkit.layout import LayoutExports, LocalAnchor, PathCutouts, PlacementLayer

    identity = ViewIdentity.root("line")
    bounds = Bounds(pt(0), pt(0), pt(8), pt(5))
    cut = OrientedBounds(bounds, 0)
    exports = LayoutExports(anchors={"part": LocalAnchor(bounds)})
    edits = {identity: PathCutouts({"part": (cut,)})}
    layer = PlacementLayer(edits)
    edits.clear()
    assert not layer.changes_geometry
    decorated = layer.edits[identity].apply(exports)
    repeated = layer.edits[identity].apply(decorated)
    assert not exports.cutouts
    assert decorated.cutouts["part"] == (cut,)
    assert repeated.cutouts["part"] == (cut, cut)
    assert repeated.anchors == exports.anchors
    with pytest.raises(TypeError):
        layer.edits[identity] = None


def test_transposing_ideal_and_partial_offers_preserves_unbounded_dimensions():
    from deckkit.layout import ProposedSize

    ideal = ProposedSize()
    assert ideal.transposed() == ideal
    width = ProposedSize(width=pt(100), stack_axis="vertical")
    turned = width.transposed()
    assert turned == ProposedSize(height=pt(100), stack_axis="horizontal")
    assert turned.transposed() == width


def test_layout_keys_accept_numeric_widening_and_validate_on_write():
    from deckkit.layout import LayoutValues, MeasurementEnvironment, MeasurementKey
    from deckkit.layout.policies import FlexWeight
    from deckkit.views import Rectangle

    assert Rectangle().layout_preference(FlexWeight, 2) == Rectangle().flex(2)
    custom = MeasurementKey("ratio", float)
    for values, key in [
        (LayoutValues(), FlexWeight),
        (MeasurementEnvironment(), custom),
    ]:
        normalized = values.with_value(key, 2).get(key)
        assert type(normalized) is float and normalized == 2
        with pytest.raises(TypeError):
            values.with_value(key, True)
    for invalid in (-1, 0, float("inf"), float("nan")):
        with pytest.raises(ValueError, match="Flex weight"):
            Rectangle().layout_preference(FlexWeight, invalid)


def test_shared_width_inputs_do_not_import_sibling_scope_requirements():
    from deckkit.layout import LayoutDependencies, MeasurementKey

    size = MeasurementKey("size", int)
    own = LayoutDependencies.union()
    participant = own.reading(size, required=True)
    reader = own.including_width(participant)
    assert reader.reads(size) and size not in reader.required
    opaque = LayoutDependencies.union(LayoutDependencies(), participant)
    assert opaque.inputs is None and size in opaque.required
    scoped = opaque.providing(size)
    assert scoped.inputs is None and size not in scoped.required


@pytest.mark.parametrize("padding", [pt(0), pt(8)])
def test_embedding_a_plan_starts_a_new_output_boundary(padding):
    from deckkit.layout import LayoutPlan, LayoutRect, LayoutValueKey, LayoutValues

    slot = LayoutValueKey("slot", LayoutRect)
    count = LayoutValueKey("count", int)
    box = LayoutPlan.box(pt(10), pt(20)).geometry.allocation
    values = LayoutValues().with_value(slot, box).with_value(count, 1)
    plan = LayoutPlan.box(pt(10), pt(20), values=values, presentation_data="inner")
    embedded = plan.embedded(padding=padding)
    assert embedded.presentation_data is None
    assert embedded.values.get(slot) is None
    assert embedded.values.get(count) is None
    translated = values.require(slot).translated(padding, padding)
    forwarded = values.selecting(count).with_value(slot, translated)
    outer = plan.embedded(padding=padding, values=forwarded)
    assert outer.values.require(slot).bounds.x == padding
    assert outer.values.require(count) == 1
    assert plan.values.require(slot).bounds.x == pt(0)
    with pytest.raises(ValueError, match="padding"):
        plan.embedded(padding=pt(-1))


@pytest.mark.parametrize("trace", [False, True])
def test_lazy_selection_keeps_the_exact_candidate_it_measured(compiler, trace):
    from deckkit.layout.policies import select_largest_fitting
    from deckkit.views import LayoutView, Rectangle

    samples = []

    class Domain:
        def __len__(self):
            return 1000

        def __getitem__(self, index):
            value = object()
            samples.append((index, value))
            return value

    class Policy:
        def measure(self, proposal, children, context):
            seen = []

            def offer(value):
                seen.append(value)
                return proposal

            selection = select_largest_fitting(
                Domain(), children[0], proposal, propose=offer
            )
            assert samples == [(999, selection.value)]
            assert selection.value is seen[0]
            if trace:
                assert selection.decision.selected.value is selection.value
            return selection.wrapping()

    class Custom(LayoutView):
        def resolve_layout(self, lookup):
            return Policy()

    compiler.compile_view(Custom(Rectangle()), trace=trace)


@pytest.mark.parametrize("trace", [False, True])
def test_custom_probes_and_choices_do_not_retain_the_live_pass(compiler, trace):
    import gc
    import weakref
    from dataclasses import dataclass, replace

    from deckkit.inspection import MeasurementProbe
    from deckkit.layout import LayoutDecisions
    from deckkit.layout.policies import select_largest_fitting
    from deckkit.views import LayoutView, Rectangle

    @dataclass(frozen=True)
    class Probe(MeasurementProbe):
        participant: object

    @dataclass(frozen=True)
    class Choices(LayoutDecisions):
        participant: object = None

    refs = []

    class Policy:
        def measure(self, proposal, children, context):
            child = children[0]
            refs.append(weakref.ref(child))

            def describe(search):
                candidate = search.selected
                p = candidate.outcome
                probe = Probe(p.phase, p.request, p.assessment, child)
                return replace(
                    search, candidates=(replace(candidate, probes=(probe,)),)
                )

            return select_largest_fitting(
                [1], child, proposal, describe=describe
            ).wrapping(decisions=Choices(variant="wide", participant=child))

    class Custom(LayoutView):
        def resolve_layout(self, lookup):
            return Policy()

    node = compiler.compile_view(
        Custom(Rectangle()), inspect=True, trace=trace
    ).layout.root
    assert node.decisions == LayoutDecisions(variant="wide")
    if trace:
        assert type(node.fit.selected.outcome) is MeasurementProbe
        assert node.measurement.result.decisions == node.decisions
    gc.collect()
    assert refs[0]() is None
