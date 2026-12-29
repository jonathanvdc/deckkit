"""The thesis example should remain a stand-alone, editable presentation."""

from math import isclose

from pptx import Presentation

from deckkit import Compiler, Deck
from deckkit.drawables import (
    DrawableConnector,
    DrawableRectangle,
    DrawableText,
)
from deckkit.graphs import GraphElements
from deckkit.inspection import (
    AlternativeFitDecision,
    ChangeKind,
    FontFitDecision,
    LayoutSelector,
    minimum_edge_clearance,
    valid_attachments,
)
from deckkit.layout.policies import GridDecisions
from deckkit.units import pt
from deckkit.views import Variants
from examples.thesis_defence import defence_deck
from examples.thesis_defence.charts import SCALING
from examples.thesis_defence.circuits import Extraction


def test_egraph_arrows_leave_operators_and_enter_classes():
    numbers = [13, 21, 25, 26, 27, 34, 42, 43, 44, 45, 61]
    deck = defence_deck()
    pages = list(deck)
    report = Deck([pages[n - 1] for n in numbers], theme=deck.theme).inspect()
    assert not report.diagnostics, report.diagnostics.summary()
    issues = report.check(
        valid_attachments(require_boundary=True), minimum_edge_clearance()
    )
    assert not issues, issues.summary()
    return_tracks = set()
    for number, slide in zip(numbers, report.compiled.slides):
        for step, state in enumerate(slide.states):
            if (number == 21 and step < 2) or (number == 61 and step < 3):
                continue
            layout = state.inspect().layout
            graphs = layout.graphs()
            assert graphs
            for graph in graphs:
                arrows = graph.find_edges(tag="operand", hidden=False)
                if not graph.visible_elements.nodes:
                    assert not arrows
                    assert (number == 25 and step < 3) or (
                        number in (44, 45) and step == 0
                    )
                    continue
                assert arrows and arrows == graph.find_edges(hidden=False)
                for edge in arrows:
                    assert edge.source.port.member is not None
                    assert edge.target.port.member is None
                    assert edge.source.anchor.visible and edge.target.anchor.visible
                for node in graph.nodes.values():
                    for member in node.anchors.values():
                        if member.visible:
                            assert node.anchor().region.encloses(member.region)
            if number == 61:
                spine = [
                    layout.graph().edge(k).path
                    for k in ("fold-to-lambda", "lambda-to-index", "index-to-add")
                ]
                assert len({p.x for path in spine for p in path.points}) == 1
            if number == 13:
                graph = layout.graph()
                feedback = graph.edge("reuse-load")
                points = feedback.path.points
                assert points[1].x > points[0].x
                assert feedback.target.port.node == "load"
                if step >= 1:
                    load = graph.node("load").anchor().bounds
                    assert max(p.x for p in points) > load.x + load.width
                    assert min(p.y for p in points) < load.y
                    index = graph.edge("index-array")
                    if index.placement.visible:
                        _, enter, leave, _ = index.path.points
                        assert enter.x == leave.x
                        return_tracks.add(enter.x)
                        assert len(return_tracks) == 1
            if number == 25:
                before = layout.find(key="before").graph()
                assert before.visible_elements.nodes == set("abcde")
                assert len(before.visible_elements.members) == 5
                assert len(before.visible_elements.edges) == 4
                after = layout.find(key="after")
                graph = after.graph()
                assert layout.find(key="apply").visible == (step >= 3)
                if step == 0:
                    assert graph.visible_elements == GraphElements()
                else:
                    previous = (
                        slide.states[step - 1]
                        .inspect()
                        .layout.find(key="after")
                        .graph()
                    )
                    change = graph.changes_from(previous)
                    assert not change.retargeted
                    assert change.removed == GraphElements()
                    additions = {
                        3: before.visible_elements,
                        5: GraphElements(
                            nodes=["f"],
                            members=[("c", "times"), ("f", "pow")],
                            edges=["c-to-f", "f-to-d", "f-to-b", "mul-to-d"],
                        ),
                        7: GraphElements(
                            members=[("a", "plus")],
                            edges=["sum-left", "sum-right"],
                        ),
                    }
                    assert change.added == additions.get(step, GraphElements())
                sums = [graph.edge(k) for k in ("sum-left", "sum-right")]
                for edge in sums:
                    assert (edge.source.port.node, edge.source.port.member) == (
                        "a",
                        "plus",
                    )
                    assert edge.target.port.node == "c"
                    marker = after.find(key=f"slot-{edge.key}")
                    assert marker.visible == (step == 7)
                    if marker.visible:
                        assert marker.bounds.center == edge.source.point
                left, right = sorted(sums, key=lambda edge: edge.source.point.x)
                assert left.source.point.x < right.source.point.x
                assert left.target.point.x < right.target.point.x


def test_fold_indexing_uses_one_bound_index_for_both_arrays():
    def children(graph, node, member):
        edges = graph.find_edges(
            hidden=False,
            where=lambda edge: (
                (edge.source.port.node, edge.source.port.member) == (node, member)
            ),
        )
        return {edge.target.port.node for edge in edges}

    deck = defence_deck()
    report = Deck(
        [deck.slide("fold"), deck.slide("ingredients")], theme=deck.theme
    ).inspect()
    for slide in report.slides:
        for state in slide.states:
            for graph in state.layout.graphs():
                if not graph.visible_elements.nodes:
                    continue

                assert children(graph, "fold", "fold") == {"zero", "lambda"}
                assert children(graph, "load", "index") == {"xs", "i"}
                if "array" in graph.visible_elements.nodes:
                    assert children(graph, "one", "index") == {"array", "i"}
                if ("fold", "dot") in graph.visible_elements.members:
                    assert children(graph, "fold", "dot") == {"xs", "array"}


def test_extraction_chain_stays_aligned_across_builds():
    deck = defence_deck()
    slide = (
        Compiler(deck.theme)
        .compile_slide(deck[20], slide_number=21, inspect=True)
        .inspect()
    )
    assert len(slide.states) == 5
    for scene in slide.states:
        # Hidden links reserve space at both ends of the weight arrow.
        weight_node = scene.layout.find(key="top-to-f")
        weight = scene.drawing.find(within=weight_node, drawable_type=DrawableConnector)
        assert scene.owner(weight) is weight_node
        assert weight_node.path.points == weight.points
        chain = [
            scene.layout.find(key=name).path
            for name in ("top-to-flatten", "flatten-to-conv", "conv-to-c")
        ]
        assert len({p.x for link in chain for p in link.points}) == 1

    # The padding rule introduces the whole alternative, including sharing.
    saturation = slide.compare(Extraction.CLASSES, Extraction.SATURATE)
    top = saturation.find(key="top")
    assert top.changed_anchors == ("pad",)
    pad = top.anchor("pad")
    assert pad.visibility_changed and pad.after.visible
    assert not pad.geometry_changed
    extraction = slide.compare(Extraction.SATURATE, Extraction.EXTRACT)
    sharing = saturation.find(key="shared-matvec", changed=ChangeKind.VISIBILITY)
    assert not extraction.find_all(changed=ChangeKind.VISIBILITY, key="shared-matvec")
    assert sharing.after.visible
    assert not sharing.targets_changed
    for diff in slide.comparisons():
        assert not diff.find_all(changed=ChangeKind.ROUTE)
        assert not diff.find_all(changed=ChangeKind.ATTACHMENT)


def test_callouts_follow_selected_commands_and_api_calls():
    deck = defence_deck()
    pages = list(deck)
    commands, api = (
        Deck([pages[26], pages[36]], theme=deck.theme).compile(inspect=True).slides
    )
    for step, state in enumerate(commands.states[1:], 1):
        nodes = list(state.drawable.walk())
        fills = [
            n.bounds
            for n in nodes
            if isinstance(n, DrawableRectangle)
            and "key:commands:" in n.identity
            and n.fill_opacity
        ]
        if step == 4:
            # The last click transfers the focus from the commands to the result.
            assert not fills
            assert len(state.inspect().layout.graph().visible_elements.members) == 8
            continue
        (fill,) = fills
        (listing,) = [
            n.bounds
            for n in nodes
            if n.identity.endswith("key:commands:deckkit.views.code.Code")
        ]
        if step == 2:
            assert fill.width < listing.width
        else:
            assert fill.x == listing.x
            assert fill.width == listing.width
        assert isclose(fill.height.points, 19 * 1.2 * (2 if step >= 3 else 1))
        note = state.inspect().layout.find(key="explanation").bounds
        (leader,) = [
            d
            for d in nodes
            if isinstance(d, DrawableConnector) and d.end_marker == "none"
        ]
        tip, end = leader.points
        assert isclose((listing.x - tip.x).points, 8)
        assert isclose((tip.x - end.x).points, 28)
        assert isclose((note.x + note.width).points, end.x.points)
        assert isclose(tip.y.points, fill.center.y.points)
        assert isclose(note.center.y.points, fill.center.y.points)

    for step, state in enumerate(api.states):
        nodes = list(state.drawable.walk())
        arrows = [n for n in nodes if isinstance(n, DrawableConnector)]
        fills = [
            n.bounds
            for n in nodes
            if isinstance(n, DrawableRectangle) and "key:loop:" in n.identity
        ]
        assert len(arrows) == len(fills) == min(step, 2)
        for arrow, fill in zip(arrows, fills):
            # A horizontal approach keeps the arrow clear of the source row above.
            elbow, tip = arrow.points[-2:]
            assert elbow.y == tip.y
            assert isclose(tip.y.points, fill.center.y.points)
            assert isclose((tip.x - fill.x - fill.width).points, 13)


def test_sharing_follows_the_two_calls_and_the_padded_expression():
    deck = defence_deck()
    lowering, invocation, approach, tiling = (
        Deck(
            [
                deck.slide(key)
                for key in ("lowering", "invocation", "approach", "tiling")
            ],
            theme=deck.theme,
        )
        .inspect()
        .slides
    )

    # Each implementation moves directly up into its reserved space.
    expanded = lowering.states[-1].layout
    for click, scene in enumerate(invocation.states):
        for key in ("input", "flatten"):
            assert expanded.find(key=key).bounds == scene.layout.find(key=key).bounds
        for source, target in (
            ("Slide2D", "Slide2D"),
            ("lower-call", "conv"),
            ("Pad", "Pad"),
            ("pad-call", "matvec"),
        ):
            before = expanded.find(key=source).bounds
            after = scene.layout.find(key=target).bounds
            assert (before.x, before.width) == (after.x, after.width)
            assert before.y > after.y
        for call in ("lower", "pad"):
            for direction in ("invoke", "return"):
                wire = scene.layout.find(key=f"{direction}-{call}")
                assert wire.visible == (click == 1)
                if wire.visible:
                    arrow = scene.drawing.find(
                        within=wire, drawable_type=DrawableConnector
                    )
                    assert (arrow.start_marker == "arrow") == (direction == "return")
                    assert (arrow.end_marker == "arrow") == (direction == "invoke")

    # Two clicks explain saturation before the shared code appears.
    for click, scene in enumerate(approach.states):
        for step, keys in enumerate(
            (
                ("DSL",),
                ("SKELETON", "abstraction"),
                ("SATURATION", "components"),
                ("transformations",),
                ("decision",),
                ("SHARING",),
                ("SYNTHESIS",),
            ),
            1,
        ):
            for key in keys:
                assert scene.layout.find(key=key).visible == (click >= step)

    for click, scene in enumerate(tiling.states):
        link = scene.layout.find(key="shared-implementation")
        assert link.visible == (click == 3)
        if link.visible:
            top, bottom = (
                scene.layout.find(key=k).anchors["inner"].bounds
                for k in ("padded", "convolution")
            )
            start, *_, end = link.path.points
            assert isclose(start.x.points, top.center.x.points)
            assert isclose(end.x.points, bottom.center.x.points)
            assert isclose((start.y - top.y - top.height).points, 5)
            assert isclose((bottom.y - end.y).points, 5)


def test_chart_reveals_keep_existing_marks_and_ticks_in_place():
    deck = defence_deck()
    report = Deck([deck[i - 1] for i in (22, 28, 48, 49)], theme=deck.theme).inspect()
    for slide, counts in zip(
        report.slides[:3], ((0, 4, 8), (0, 15, 16), (0, 12, 16, 20))
    ):
        previous = {}
        assert len(slide.states) == len(counts)
        for scene, count in zip(slide.states, counts):
            bars = {
                rect.identity.split("key:series:")[-1]: rect.bounds
                for rect in scene.drawing.find_all(drawable_type=DrawableRectangle)
                if "key:series:" in rect.identity
            }
            assert len(bars) == count
            assert previous.items() <= bars.items()
            previous = bars

    for click, scene in enumerate(report.slides[1].states):
        assert scene.layout.find(key="geometric-mean").visible == (click == 2)
    for click, scene in enumerate(report.slides[2].states):
        for reveal, mode in enumerate(("sequential", "parallel"), 2):
            assert bool(scene.drawing.find_all(text=f"Foresight, {mode}")) == (
                click >= reveal
            )

    opening, curves = report.slides[3].states
    assert opening.layout.find(key="component-key").visible
    assert not curves.layout.find_all(key="component-key")
    for name, _, _ in SCALING:
        (entry,) = opening.drawing.find_all(text=name)
        (endpoint,) = curves.drawing.find_all(text=name)
        # Each series moves vertically from its legend group to its endpoint.
        assert isclose(entry.bounds.x.points, endpoint.bounds.x.points)
    for tick in ("1", "8", "1×", "4×"):
        assert (
            opening.drawing.find(text=tick).bounds
            == curves.drawing.find(text=tick).bounds
        )


def test_metadata_separates_the_graph_from_its_side_table_before_observation():
    deck = defence_deck()
    report = Deck([deck[43], deck[44]], theme=deck.theme).inspect()
    for slide in report.slides:
        for click, scene in enumerate(slide.states):
            graph = scene.layout.find(key="annotated").graph()
            bare = scene.layout.find(key="bare").graph()
            assert graph.visible_elements.nodes
            assert scene.layout.find(key="separate").visible == (click >= 1)
            if click == 0:
                assert bare.visible_elements == GraphElements()
            else:
                assert bare.visible_elements == graph.visible_elements
            assert scene.layout.find(key="side-table").visible == (click >= 2)
            assert scene.layout.find(key="observer").visible == (click >= 3)

    # Both the square and the exponent are marked done. Check their actual
    # class letters too, since a transposition would leave the table unchanged.
    final = report.slides[-1].states[-1]
    for key in ("annotated", "bare"):
        diagram = final.layout.find(key=key)
        for name, letter in (
            ("cube", "a"),
            ("three", "b"),
            ("two", "c"),
            ("v", "d"),
            ("square", "e"),
        ):
            node = diagram.find(key=name)
            assert final.drawing.find(within=node, text=letter)


def test_rendered_text_stays_aligned_inside_reserved_slots():
    # A fixed wrapper can still contain moving text. Check the final drawing too.
    deck = defence_deck()
    labels = {
        12: ("Dot product", "Squared vector norm", "Array sum"),
        27: ("SSA INSTRUCTIONS",),
        32: ("LIBRARY INTERFACE", "def my_saturate("),
        38: ("egraph' = strategy(",),
    }
    report = Deck([deck[i - 1] for i in labels], theme=deck.theme).inspect()

    def origin(scene, prefix):
        run = scene.drawing.find(
            drawable_type=DrawableText, where=lambda d: d.text.startswith(prefix)
        )
        return run.bounds.x, run.bounds.y

    for slide, prefixes in zip(report.slides, labels.values()):
        for prefix in prefixes:
            expected = origin(slide.state(), prefix)
            for diff in slide.comparisons():
                assert origin(diff.after, prefix) == expected, prefix


def test_fitted_code_comparisons_keep_their_columns_and_builds():
    deck = defence_deck()
    pages = list(deck)
    loops, *comparisons = (
        Deck([pages[31], *pages[38:41]], theme=deck.theme).compile(trace=True).slides
    )

    from examples.thesis_defence import listings as sources

    captions = {
        "stable": "Rewrite until stable",
        "timeout": "Add timeout and backoff",
        "rebase": "Rebase after extraction",
        "alternate": "Alternate two sets of rules",
    }
    # The selected caption and program advance together. The library call stays fixed.
    listing = LayoutSelector(key="loop-listing")
    for opening in loops.states:
        scene = opening.inspect()
        listing_node = scene.layout.find(key="loop-listing")
        assert not listing_node.constraints
        fit = listing_node.fit
        assert isinstance(fit, FontFitDecision)
        assert scene.trace.requests_for(listing_node) == (listing_node.measurement,)
        call_fit = scene.layout.find(key="library-layout").fit
        arguments = scene.layout.find(key="library-call").anchors
        first = arguments["graph"].bounds
        second = arguments["condition"].bounds
        assert isclose(first.x.points, second.x.points)
        assert first.y < second.y
        assert isinstance(call_fit, AlternativeFitDecision)
        assert (
            call_fit.measurement == "ideal"
            and call_fit.selected.outcome.phase == "fallback"
        )
        assert fit.selected_size == pt(17.3)
        assert listing_node.proposal.source("width").extent == pt(416)
        assert (
            "860 pt frame − (24 pt spacing + 420 pt Frame 'library-panel' in 'loops')"
            in listing_node.explain()
        )
        (limit,) = fit.limiting_constraints
        assert limit.axis == "width" and limit.variants[-1].value == "alternate"
        assert isclose(limit.required.points, 417.6) and limit.available == pt(416)
        assert limit.available_source == listing_node.proposal.source("width")
        assert "1.6 pt over" in listing_node.explain()
    for diff in loops.inspect().comparisons():
        program = diff.within(listing).find(changed=ChangeKind.VARIANT)
        caption = diff.find(key="loop-caption", changed=ChangeKind.VARIANT)
        assert caption.after.decisions.variant == program.after.decisions.variant
        assert len(diff.find_all(changed=ChangeKind.VARIANT)) == 2
        assert not diff.find(key="library-layout").alternatives_changed
        assert not diff.find(listing).fitted_font_size_changed
    assert len(loops.states) == len(sources.LOOPS)
    for state, (key, source) in zip(loops.states, sources.LOOPS.items()):
        assert [
            d.text
            for d in state.drawable.walk()
            if isinstance(d, DrawableText) and d.text in captions.values()
        ] == [captions[key]]
        # A change of emphasis can split a source line into several runs.
        scene = state.inspect()
        listing_node = scene.layout.find(key="loop-listing")
        lines = {}
        for run in scene.drawing.find_all(
            within=listing_node, drawable_type=DrawableText
        ):
            y = run.bounds.y
            if y not in lines:
                assert run.bounds.x == listing_node.bounds.x
                lines[y] = ""
            lines[y] += run.text
        (call,) = [
            d
            for d in state.drawable.walk()
            if isinstance(d, DrawableText) and d.text.startswith("saturate(")
        ]
        assert (
            call.text.rstrip() == "saturate(egraph, rules,"
            and call.bounds.width <= pt(420)
        )
        assert "\n".join(lines.values()) == source
        assert listing_node.bounds.height <= pt(400)

    reference = None
    assert len(comparisons) == 3
    for key, slide in zip(("vanilla", "backoff", "rebase"), comparisons):
        layout = slide.initial.inspect().layout
        group = layout.find(key="comparison-listings")
        assert not group.constraints and isinstance(group.fit, FontFitDecision)
        summary = layout.explain(group)
        columns = layout.find(key="comparison-columns")
        assert isinstance(columns.decisions, GridDecisions)
        widths = columns.decisions.column_widths
        assert len(widths) == 3 and len(set(widths)) > 1
        assert isclose(sum(widths, pt(44)).points, 860)
        assert "nested measurement requests" in summary
        assert "FontParticipant 'Custom implementation'" in summary
        (limit,) = group.fit.limiting_constraints
        assert group.proposal.source("width").extent == pt(860)
        assert limit.available_source.label == "frame"
        assert limit.available_source.extent == limit.available
        assert (limit.axis, limit.available) == ("width", pt(860))
        assert layout.lookup(limit.source) is columns
        listings = layout.find_all(view_type=Variants)
        assert len(listings) == 3
        assert all(n.decisions.variant == key for n in listings)
        slots = tuple(n.bounds for n in listings)
        if reference is None:
            reference = slots
        assert slots == reference
        headings = [
            d
            for d in slide.initial.drawable.walk()
            if isinstance(d, DrawableText)
            and d.text in {"CUSTOM IMPLEMENTATION", "TRADITIONAL LIBRARY", "FORESIGHT"}
        ]
        assert len(headings) == 3
        assert all(d.font_size == pt(15) for d in headings)
        assert {s.size for s in layout.font_samples(text_role="code")} == {pt(16)}
        assert len({d.bounds.y for d in listings}) == 1
        assert group.decisions.font_size == pt(16)
        x = columns.bounds.x
        for heading, listing, width in zip(headings, listings, widths):
            assert heading.bounds.x == listing.bounds.x == x
            assert listing.bounds.width.points <= width.points + 1e-6
            assert heading.bounds.width <= width
            x += width + pt(22)


def test_strategy_band_moves_while_the_panel_stays_fixed():
    deck = defence_deck()
    slide = Deck([deck[32]], theme=deck.theme).inspect().slide(1)
    band = LayoutSelector(key="change")
    assert any(diff.find(band).moved for diff in slide.comparisons())
    header = slide.state().drawing.find(text="COMPOSE THE STRATEGY").bounds
    heights = []
    panel = slide.state().layout.find(key="strategy-panel").bounds
    for scene in slide.states:
        assert scene.layout.find(key="strategy-panel").bounds == panel
        assert scene.drawing.find(text="COMPOSE THE STRATEGY").bounds == header
        highlight = scene.layout.find(band)
        stripe, rect = sorted(
            scene.drawing.find_all(within=highlight, drawable_type=DrawableRectangle),
            key=lambda shape: shape.bounds.width,
        )
        assert rect.bounds == highlight.bounds
        assert stripe.bounds.y == rect.bounds.y
        assert stripe.bounds.height == rect.bounds.height
        assert stripe.bounds.x + stripe.bounds.width < rect.bounds.x
        heights.append(rect.bounds.height.points)
    assert all(
        isclose(h, heights[0] * rows) for h, rows in zip(heights, (1, 1, 1, 2, 4, 4))
    )
    assert len(heights) == 6
    assert all(
        s.size == pt(19)
        for s in slide.states[-1].layout.font_samples(
            key="strategy-panel", text_role="code"
        )
    )


def test_data_steps_follow_the_agenda_and_code_versions():
    from examples.thesis_defence import chapters, listings

    pages = list(defence_deck())
    for number, values in (
        (1, ["title", *chapters.TOPICS]),
        (32, list(listings.LOOPS)),
        (33, list(listings.STRATEGIES)),
    ):
        page = pages[number - 1]
        timeline = page.timeline()
        states = [timeline.initial, *(step.state for step in timeline.subsequent)]
        assert [page.steps.current(state).value for state in states] == values


def test_inserted_explanation_keeps_the_previous_graph_and_code_version(monkeypatch):
    from dataclasses import replace

    from deckkit.animation import StepEnum
    from examples.thesis_defence import rewriting

    deck = defence_deck()
    pages = list(deck)
    for number, after in (
        (25, rewriting.Matching.EXPAND_POW),
        (27, rewriting.Commands.SIMPLIFY),
    ):
        page = pages[number - 1]
        original = Deck([page], theme=deck.theme).compile().slides[0]
        # Simulate inserting a member into the declaration in rewriting.py.
        names = [step.name for step in page.steps]
        i = after.index + 1
        names.insert(i, "EXPLAIN_MORE")
        extended = StepEnum(page.steps.__name__, names)
        if page.steps is rewriting.Commands:
            extended.version = rewriting.Commands.version
        monkeypatch.setattr(rewriting, page.steps.__name__, extended)
        updated = replace(page, steps=extended).key(page.slide_key)
        edited = Deck([updated], theme=deck.theme).compile().slides[0]
        assert len(edited.states) == len(original.states) + 1

        # Ignore the slide number when comparing the two timelines.
        def content(scene):
            return [
                node
                for node in scene.drawable.walk()
                if isinstance(
                    node, (DrawableText, DrawableConnector, DrawableRectangle)
                )
                and not (isinstance(node, DrawableText) and node.is_slide_number)
            ]

        assert content(edited.states[i]) == content(edited.states[i - 1])
        assert [content(state) for state in original.states] == [
            content(state) for j, state in enumerate(edited.states) if j != i
        ]


def test_top_eclass_explains_members_and_padding_independently():
    deck = defence_deck()
    scene = (
        Compiler(deck.theme)
        .compile_slide(deck[20], slide_number=21, trace=True)
        .inspect()
        .state()
    )
    graph = scene.layout.find(key="extraction-graph")
    assert graph.measurement.result.summary.owner == graph.identity
    assert graph.measurement.assess(graph.proposal).fits
    assert graph.sizing.width.extent == graph.geometry.fitting_bounds.width
    assert graph.sizing.height.extent == graph.geometry.fitting_bounds.height
    assert graph.sizing.width.extent < graph.bounds.width
    assert graph.sizing.height.extent < graph.bounds.height
    top = graph.find(key="top")
    height = top.sizing.height
    members, padding = height.inputs
    # Each operator now includes its matrix dimensions in the same box.
    assert members.extent == pt(50) and padding.extent == pt(10)
    assert height.extent == top.geometry.fitting_bounds.height == pt(60)
    assert {item.request.key for item in members.controlling} == {"matvec", "pad"}


def test_native_tables_share_extra_space_after_measuring_keyed_cells():
    from deckkit.views.semantic import Table

    deck = defence_deck()
    for number, width, controlling_row in [(59, 748, "Horner"), (60, 860, "slim-2mm")]:
        scene = (
            Compiler(deck.theme)
            .compile_slide(deck[number - 1], slide_number=number, trace=True)
            .inspect()
            .state()
        )
        assert not scene.diagnostics
        table = scene.layout.find(view_type=Table, key="results-table")
        assert isclose(table.bounds.width.points, width)
        explanation = table.explain().split("Height set")[0]
        assert explanation.count(f"'Kernel' in 'row:{controlling_row}'") == 1
        columns = table.sizing.width.inputs
        shares = [
            term.extent
            for column in columns
            for term in column.inputs
            if term.label == "extra width"
        ]
        assert len(shares) == len(columns) == (3 if number == 59 else 4)
        assert shares[0] > pt(0)
        weights = (1, 1, 1) if number == 59 else (0.85, 1.55, 1.7, 0.8)
        assert all(
            isclose(share.points / weight, shares[0].points / weights[0])
            for share, weight in zip(shares, weights)
        )
        assert isclose(sum(column.extent.points for column in columns), width)


def test_command_selections_come_from_line_changes_and_inline_edits():
    from examples.thesis_defence import listings

    initial, simplified, batched = (
        listings.INITIAL,
        listings.ANNOTATED,
        listings.BATCHED,
    )
    assert initial.source.resolve(listings.REMOVED_ADD).lines == (2, 2)
    assert (
        simplified.text[listings.REUSED_CLASS.start : listings.REUSED_CLASS.end] == "b"
    )
    assert batched.source.resolve(listings.INDEPENDENT_ADDS).lines == (2, 3)
    first, last = batched.source.resolve(listings.INDEPENDENT_ADDS).lines
    assert [row.key for row in batched.lines[first - 1 : last]] == ["%1", "%3"]


def test_every_page_has_a_stable_address_and_notes_follow_the_section():
    deck = defence_deck().with_notes({"extraction": "Discuss extraction"})
    assert len({p.slide_key for p in deck if p.slide_key}) == 66
    assert len(deck.outline.sections) == 8
    assert deck.slide("extraction") is deck[20]
    assert (
        deck.section("skeleshare").slide("extraction").speaker_notes
        == "Discuss extraction"
    )
    slide = deck[20:21].compile().slide("extraction")
    assert slide.notes == "Discuss extraction"
    assert all(
        any(
            isinstance(node, DrawableText) and node.text == "SkeleShare"
            for node in state.drawable.walk()
        )
        for state in slide.states
    )


def test_selection_pane_names_and_links_survive_exporting_a_chapter(tmp_path):
    path = tmp_path / "chapter.pptx"
    defence_deck().section("liar").write_pptx(path)
    slides = Presentation(path).slides
    # Check the nested illustrations as well as the top-level text.
    assert not slides[1]._element.xpath(".//a:hlinkClick")
    assert {"Chapter number", "LIAR publication"} <= {s.name for s in slides[0].shapes}
    assert {"Section navigation", "Slide title"} <= {s.name for s in slides[1].shapes}


def test_schematic_trends_keep_years_at_shared_bends():
    deck = defence_deck()
    report = Deck(
        [deck.slide("workloads"), deck.slide("cpu-history")], theme=deck.theme
    ).inspect()
    assert not report.diagnostics
    for slide, always, later, click in zip(
        report.compiled.slides,
        ["2004", "POWER4"],
        [{"2012"}, {"MULTICORE ERA", "First x86\nmulticore CPUs"}],
        [2, 1],
    ):
        positions = []
        for i, state in enumerate(slide.states):
            labels = {
                n.text: n.bounds
                for n in state.drawable.walk()
                if isinstance(n, DrawableText)
            }
            positions.append(labels[always])
            assert later.intersection(labels) == (later if i >= click else set())
        assert len(set(positions)) == 1


def test_inline_font_audit_catches_caption_code_after_a_theme_override():
    from deckkit.inspection import require_font
    from deckkit.themes import CodeFont
    from examples.thesis_defence.style import SANS

    deck = defence_deck()
    slide = deck.slide("component-scaling").with_token(CodeFont, SANS)
    report = Deck([slide], theme=deck.theme).inspect()
    violations = report.check(require_font(text_role="code", fixed_pitch=True))
    assert {v.details.text for v in violations} == {"stencil2d"}


def test_blas_call_snippets_are_whole_identifiers_even_when_repeated():
    from examples.thesis_defence.figures import calls

    label = calls("2 × gemm + 1 × gemm + 3 × sgemm + 1 × cblas_dgemm")
    scene = Compiler(defence_deck().theme).compile_view(label, inspect=True)
    assert [s.text for s in scene.layout.font_samples(text_role="code")] == [
        "gemm",
        "gemm",
        "sgemm",
        "cblas_dgemm",
    ]


def test_invalid_preview_requests_do_not_replace_existing_files(tmp_path, monkeypatch):
    import pytest

    from examples.thesis_defence.__main__ import main

    def fail(*args, **kwargs):
        raise AssertionError(
            "invalid slide and step arguments should fail before inspection"
        )

    monkeypatch.setattr(Deck, "inspect", fail)
    output = tmp_path / "presentation.pptx"
    preview = output.with_suffix(".comparison.svg")
    preview.write_text("previous", encoding="utf-8")
    for tail in (
        ["--overlay", "unknown", "0"],
        ["--overlay", "matching", "-1"],
        ["--explain", "27", "bad", "title"],
    ):
        with pytest.raises(SystemExit) as error:
            main(["--output", str(output), "--compare", "matching", "0", "1", *tail])
        assert error.value.code == 2
        assert preview.read_text(encoding="utf-8") == "previous"
        assert not output.exists()


def test_preview_can_select_a_timed_build_and_a_hidden_placement(
    tmp_path, monkeypatch, capsys
):
    from deckkit.animation import AfterPrevious, SlideTimeline, TimelineStep
    from deckkit.context import State
    from deckkit.inspection import Diagnostics
    from deckkit.views import Slide, Text
    from examples.thesis_defence import __main__ as cli

    class Timed(Slide):
        def timeline(self):
            return SlideTimeline(
                State(step=0), (TimelineStep(State(step=1), AfterPrevious()),)
            )

        def body(self, context):
            return Text("Reserved").key("target").hidden()

    monkeypatch.setattr(cli, "defence_deck", lambda: Deck([Timed()]))
    monkeypatch.setattr(cli, "check_builds", lambda report: Diagnostics(()))
    output = tmp_path / "timed.pptx"
    cli.main(["--output", str(output), "--explain", "1", "1", "target"])
    assert "Hidden in this build." in capsys.readouterr().out
    assert 'data-layer="bounds"' in output.with_suffix(".fit.svg").read_text(
        encoding="utf-8"
    )


def test_semantic_checks_cover_the_intended_diagram_elements():
    deck = defence_deck()
    cases = {
        "phase-order": {"rewrite-item": 13},
        "programs": {"idiom": 3},
        "loop-api": {"api-callout": 2},
        "matching": {"power-input": 4, "operand": 20},
        "analyses": {"cost": 6, "operand": 10},
        "extraction": {"original-route": 4},
    }
    report = Deck([deck.slide(k) for k in cases], theme=deck.theme).inspect()
    for key, expected in cases.items():
        for scene in report.slide(key).states:
            for tag, count in expected.items():
                assert len(scene.layout.find_all(tag=tag)) == count


def test_idiom_results_align_across_hidden_rows_and_rewrites():
    deck = defence_deck()
    report = Deck(
        [deck.slide("recognition"), deck.slide("programs")], theme=deck.theme
    ).inspect()
    rows = []
    assert len(report.slides) == 2
    for slide, matches in zip(report.slides, [[0, 0, 1, 1, 1, 1, 1, 1, 3], [1, 2]]):
        assert len(slide.states) == len(matches)
        for scene, count in zip(slide.states, matches):
            arrows = scene.layout.find_all(tag="idiom-arrow")
            assert sum(a.visible for a in arrows) == count
            assert len(arrows) == 3
            assert len({a.bounds.x for a in arrows}) == 1
            rows.append(tuple(a.bounds for a in arrows))
    assert len(set(rows)) == 1


def test_history_references_follow_the_selected_outline(tmp_path):
    deck = defence_deck()
    excerpt = Deck([deck.slide("workloads"), deck.slide("training")], theme=deck.theme)
    report = excerpt.inspect()
    assert not report.diagnostics
    for scene in report.slide(1).states:
        caption = scene.layout.find(tag="history-caption")
        value = "".join(sample.text for sample in caption.font_samples())
        assert "CPU performance" in value
        assert ("AI training compute (slide 2)" in value) == (scene.step == 2)
    path = tmp_path / "subset.pptx"
    excerpt.write_pptx(path)
    intro, target = Presentation(path).slides
    clicks = intro._element.xpath(".//p:cNvPr/a:hlinkClick/@r:id")
    assert clicks and all(intro.part.related_part(r) == target.part for r in clicks)


def test_transformation_comparison_reflows_for_a_narrow_inset():
    from deckkit.views import Slide

    deck = defence_deck()
    comparison = deck.slide("transformations").draw
    inset = Slide(comparison.frame(width=pt(550), height=pt(190)))
    report = Deck([inset], theme=deck.theme).inspect(trace=True)
    assert not report.diagnostics
    grid = report.slide(1).state().layout.find(key="comparison-columns")
    assert grid.decisions.initial_height > pt(190) >= grid.bounds.height
    assert grid.decisions.initial_widths != grid.decisions.column_widths
    assert "Redistributed" in grid.explain()


def test_incremental_versions_match_visible_changes_across_the_layout_switch():
    from examples.thesis_defence.diagrams import POWER_VERSIONS, Incremental

    deck = defence_deck()
    slide = deck.slide("incremental")
    report = Deck([slide], theme=deck.theme).inspect().slide(1)
    previous = None
    for step in Incremental:
        graph = report.state(step).layout.graph("power-graph")
        pointer = report.state(step).layout.find(key="previous-class")
        assert pointer.visible == (step is Incremental.QUESTION)
        if pointer.visible:
            two = graph.node("two").anchor().bounds
            tip = pointer.path.points[-1]
            assert tip.x == two.center.x
            assert pt(0) < tip.y - two.y - two.height < pt(10)
        if step in POWER_VERSIONS.versions:
            changes = POWER_VERSIONS.compare(step).changes
            if previous is None:
                assert graph.visible_elements == changes.added
            else:
                assert graph.changes_from(previous) == changes
        else:
            assert graph.visible_elements == previous.visible_elements
        previous = graph
    assert POWER_VERSIONS.compare(Incremental.CUBE).changes.added.nodes == {
        "cube",
        "three",
    }
