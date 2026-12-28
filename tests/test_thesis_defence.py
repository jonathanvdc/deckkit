"""The thesis example should remain a stand-alone, editable presentation."""

from collections import Counter
from math import isclose
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from pptx import Presentation

from deckkit import Compiler, Deck
from deckkit.backends import pptx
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
from examples.thesis_defence import check_builds, defence_deck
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
                graph = layout.graph()
                if step == 0:
                    assert graph.visible_elements.nodes == set("abcde")
                    assert len(graph.visible_elements.members) == 5
                    assert len(graph.visible_elements.edges) == 4
                else:
                    previous = slide.states[step - 1].inspect().layout.graph()
                    change = graph.changes_from(previous)
                    assert not change.retargeted
                    assert change.removed == GraphElements()
                    additions = {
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
                    marker = layout.find(key=f"slot-{edge.key}")
                    assert marker.visible == (step == 7)
                    if marker.visible:
                        assert marker.bounds.center == edge.source.point
                left, right = sorted(sums, key=lambda edge: edge.source.point.x)
                assert left.source.point.x < right.source.point.x
                assert left.target.point.x < right.target.point.x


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

    # Padding exposes an operator before the final sharing link appears.
    saturation = slide.compare(Extraction.CLASSES, Extraction.SATURATE)
    top = saturation.find(key="top")
    assert top.changed_anchors == ("pad",)
    pad = top.anchor("pad")
    assert pad.visibility_changed and pad.after.visible
    assert not pad.geometry_changed
    extraction = slide.compare(Extraction.SATURATE, Extraction.EXTRACT)
    sharing = extraction.find(key="shared-matvec", changed=ChangeKind.VISIBILITY)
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
            if isinstance(n, DrawableRectangle) and "key:commands:" in n.identity
        ]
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
        assert isclose(fill.height.points, 17 * 1.35 * (2 if step >= 3 else 1))
        note = state.inspect().layout.find(key="explanation").bounds
        (leader,) = [
            d
            for d in nodes
            if isinstance(d, DrawableConnector) and d.end_marker == "none"
        ]
        assert isclose(leader.geometry.route.length.points, 24)
        assert isclose((note.x - fill.x - fill.width).points, 24)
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
            assert elbow.y == tip.y == fill.center.y
            assert isclose((tip.x - fill.x - fill.width).points, 13)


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
        assert fit.selected_size == pt(14.8)
        assert listing_node.proposal.source("width").extent == pt(416)
        assert (
            "860 pt frame − (72 pt spacing + 372 pt Frame 'library-panel' in 'loops')"
            in listing_node.explain()
        )
        (limit,) = fit.limiting_constraints
        assert limit.axis == "height" and limit.variants[-1].value == "alternate"
        assert isclose(limit.required.points, 402.3) and limit.available == pt(400)
        assert limit.available_source == listing_node.proposal.source("height")
        assert limit.available_source.label == "frame"
        assert "2.3 pt over" in listing_node.explain()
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
        (listing,) = [
            d
            for d in state.drawable.walk()
            if isinstance(d, DrawableText) and "\n" in d.text
        ]
        (call,) = [
            d
            for d in state.drawable.walk()
            if isinstance(d, DrawableText) and d.text.startswith("saturate(")
        ]
        assert (
            call.text.rstrip() == "saturate(egraph, rules,"
            and call.bounds.width <= pt(372)
        )
        assert listing.text == source
        assert listing.bounds.height <= pt(400)

    for i, slide in enumerate(comparisons):
        layout = slide.initial.inspect().layout
        group = layout.find(key="comparison-listings")
        assert not group.constraints and isinstance(group.fit, FontFitDecision)
        summary = layout.explain(group)
        columns = layout.find(key="comparison-columns")
        assert isinstance(columns.decisions, GridDecisions)
        widths = columns.decisions.column_widths
        assert len(widths) == 3 and len(set(widths)) > 1
        assert isclose(sum(widths, pt(54)).points, 860)
        assert "nested measurement requests" in summary
        assert "FontParticipant 'Custom implementation'" in summary
        (limit,) = group.fit.limiting_constraints
        assert group.proposal.source("width").extent == pt(860)
        assert limit.available_source.label == "frame"
        assert limit.available_source.extent == limit.available
        assert (limit.axis, limit.available) == (
            ("width", pt(860)) if i < 2 else ("height", pt(400))
        )
        assert layout.lookup(limit.source) is columns
        listings = [
            d
            for d in slide.initial.drawable.walk()
            if isinstance(d, DrawableText) and "\n" in d.text
        ]
        headings = [
            d
            for d in slide.initial.drawable.walk()
            if isinstance(d, DrawableText)
            and d.text in {"CUSTOM IMPLEMENTATION", "TRADITIONAL LIBRARY", "FORESIGHT"}
        ]
        assert len(headings) == 3
        assert all(d.font_size == pt(15) for d in headings)
        assert len(listings) == 3
        assert len({d.font_size for d in listings}) == 1
        assert len({d.bounds.y for d in listings}) == 1
        assert group.decisions.font_size >= pt((15.4, 14.9, 14.9)[i])
        x = columns.bounds.x
        for heading, listing, width in zip(headings, listings, widths):
            assert heading.bounds.x == listing.bounds.x == x
            assert listing.bounds.width.points <= width.points + 1e-6
            assert heading.bounds.width <= width
            x += width + pt(27)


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
        rect = scene.drawing.find(within=highlight, drawable_type=DrawableRectangle)
        assert rect.bounds == highlight.bounds
        heights.append(rect.bounds.height.points)
    assert all(
        isclose(h, heights[0] * rows) for h, rows in zip(heights, (1, 1, 1, 2, 4, 2))
    )
    assert len(heights) == 6
    assert all(
        s.size == pt(17) for s in slide.states[-1].layout.font_samples(text_role="code")
    )


def test_data_steps_follow_the_agenda_and_code_versions():
    from examples.thesis_defence import listings, talk

    pages = list(defence_deck())
    for number, values in (
        (1, ["title", *talk.TOPICS]),
        (32, list(listings.LOOPS)),
        (33, list(listings.STRATEGIES)),
    ):
        page = pages[number - 1]
        timeline = page.timeline()
        states = [timeline.initial, *(step.state for step in timeline.subsequent)]
        assert [page.steps.current(state).value for state in states] == values


def test_defence_export(tmp_path):
    deck = defence_deck()
    path = tmp_path / "defence.pptx"
    report = deck.inspect()
    assert not report.diagnostics, report.diagnostics.summary()
    stability = check_builds(report)
    assert not stability, stability.summary()

    # In this deck every fixed-pitch glyph belongs to code or a symbol.
    # Check both directions, including inline spans, even if a future edit
    # accidentally removes a role. A role can subdivide a painted run.
    def glyphs(runs):
        return Counter(
            (run.identity.owner, char)
            for run in runs
            for char in run.text
            if not char.isspace()
        )

    for scene in report.scenes():
        samples = scene.layout.font_samples()
        code = scene.layout.font_samples(text_role="code")
        assert glyphs(code) == glyphs(
            run for run in samples if run.resolved.fixed_pitch
        ), (scene.location, scene.step)

    # Each dimension is attached to its own input, including in the shared circuit.
    for key in ("lowering", "invocation"):
        layout = report.slide(key).states[-1].layout
        for name, variable, size in (
            ("weights", "fWgt", 2),
            ("conv-weights", "cWgt", 3),
        ):
            weight = layout.find(key=name)
            assert weight.anchor("dimensions").visible
            assert [s.text for s in weight.font_samples(text_role="code")] == [variable]
            assert [s.text for s in weight.font_samples(text_role="math")] == [
                f"(64×{size}×{size})×64×T"
            ]
    equations = [
        eq
        for eq in report.slide("analyses").states[-1].layout.equations()
        if eq.text.startswith("=")
    ]
    assert len(equations) == 4 and len({d.bounds.x for d in equations}) == 1
    squares = [
        scene.layout.math("reuse").term("square").bounds
        for scene in report.slide("incremental").states
    ]
    # The square moves from the left of the identity to the right before
    # it expands into the original product on the final build.
    assert squares[2].x < squares[3].x and squares[2].y == squares[3].y
    assert squares[3].width < squares[4].width

    pptx.render(report.compiled, path, shape_names="identity")

    slides = Presentation(str(path)).slides
    from examples.thesis_defence.charts import SATURATION

    memory = slides[report.compiled.slide("memory").location.number - 1]
    (table,) = [s.table for s in memory.shapes if s.has_table]
    assert table.cell(1, 1).text == "40\u00a0MB"
    figure7 = slides[report.compiled.slide("engine-speedups").location.number - 1]
    # Logarithmic columns use editable vectors. Equal ratios must span equal distances.
    labels = {s.text: s for s in figure7.shapes if s.has_text_frame}
    assert {f"{value}×" for _, value in SATURATION} <= labels.keys()
    assert abs(labels["1×"].top + labels["100×"].top - 2 * labels["10×"].top) <= 2
    figure10 = slides[report.compiled.slide("incremental-time").location.number - 1]
    (plot,) = [g for g in figure10.shapes if hasattr(g, "shapes")]
    from examples.thesis_defence.charts import INCREMENTAL

    # The last two samples must survive the PowerPoint export. Verify all
    # vertices against the readings, independently of the renderer.
    labels = {s.text for s in plot.shapes if s.has_text_frame}
    assert {"Isolated", "Incremental", "900", "1000"} <= labels
    lines = [s for s in plot.shapes if s.element.xpath(".//a:path/a:lnTo")]
    assert len(lines) == len(INCREMENTAL)
    for line, (_, _, values) in zip(lines, INCREMENTAL):
        points = line.element.xpath(".//a:path/*/a:pt")
        assert len(points) == len(values)
        xs = [int(pt.get("x")) for pt in points]
        ys = [int(pt.get("y")) for pt in points]
        assert xs == sorted(set(xs))
        for y, actual in zip(ys, values):
            ratio = (max(ys) - y) / (max(ys) - min(ys))
            assert isclose(
                min(values) + ratio * (max(values) - min(values)), actual, abs_tol=0.01
            )
    assert len(slides) == 66
    for n, target in ((49, 56), (56, 49)):
        slide = slides[n - 1]
        actions = slide._element.xpath(
            ".//a:r[a:t='stencil2d']/a:rPr/a:hlinkClick/@r:id"
        )
        assert actions
        assert all(
            slide.part.related_part(rel) == slides[target - 1].part for rel in actions
        )
    destinations = {
        shape.text: shape.click_action.target_slide
        for shape in slides[0].shapes
        if shape.has_text_frame
    }
    for topic, n in (
        ("Introduction", 2),
        ("Equality saturation", 5),
        ("Latent idiom recognition", 8),
        ("Hardware sharing", 15),
        ("Programmable, parallel EqSat", 23),
        ("Conclusion", 29),
    ):
        assert destinations[topic] == slides[n - 1]
    for n, target in ((21, 1), (33, 5), (51, 23), (61, 8), (62, 15)):
        assert any(
            shape.click_action.target_slide == slides[target - 1]
            for shape in slides[n - 1].shapes
        )

    # Check the PowerPoint runs for listings, symbols, and identifiers in prose.
    for n, values in {
        9: {"dot(xs, ys) = reduce(+, map(*, zip(xs, ys)))"},
        10: {"build", "ifold"},
        13: {"ifold N", "xs@•", "fill(c) = build(N, λi. c)"},
        17: {"Conv", "MatVec", "Slide2D", "fWgt", "cWgt"},
        18: {"MatVec"},
        20: {"ConvSk", "MatVecSk", "Dot"},
        21: {"MatVecSk", "Padded MatVecSk", "cWgt"},
        25: {"mul 2", "2", "a", "c"},
        27: {"b"},
        43: {"pow", "v"},
        49: {"stencil2d"},
        50: {"findMatches", "computeUpdates"},
        51: {"pow + plus", "mul", "union"},
        53: {"withIterationLimit"},
        56: {"stencil2d"},
        60: {"axpy", "gemv", "memset", "transpose"},
        61: {"ifold N", "xs@•"},
        65: {"Conv", "MatVec", "Dot"},
        66: {"MatVecSk(C, D, …)"},
    }.items():
        runs = slides[n - 1]._element.xpath(".//a:r")
        found = {s: set() for s in values}
        for run in runs:
            if run.text in found:
                found[run.text].update(run.xpath("./a:rPr/a:latin/@typeface"))
        assert all(names == {"Source Code Pro"} for names in found.values()), (n, found)

    # The chart also contains a category tick with the same benchmark name.
    (note,) = [
        s
        for s in slides[56].shapes
        if s.has_text_frame and "The source prints" in s.text
    ]
    assert note._element.xpath(".//a:r[a:t='slim-2mm']/a:rPr/a:latin/@typeface") == [
        "Source Code Pro"
    ]
    assert sum(shape.has_table for shape in slides[59].shapes) == 1

    with ZipFile(path) as archive:
        assert not any(name.startswith("ppt/media/") for name in archive.namelist())
        for n in (13, 61):
            xml = ET.fromstring(archive.read(f"ppt/slides/slide{n}.xml"))
            indices = xml.findall(".//{*}rPr[@baseline='-25000']/{*}latin")
            assert len(indices) >= 4
            assert all(i.get("typeface") == "Source Code Pro" for i in indices)
        xml = ET.fromstring(archive.read("ppt/slides/slide43.xml"))
        squares = {
            part.find(".//{*}cNvPr").get("id")
            for part in xml.findall(".//{*}Choice")
            if part.find(".//{*}sSup/{*}sup//{*}t[.='2']") is not None
        }
        assert squares & {
            target.get("spid") for target in xml.findall(".//{*}animMotion//{*}spTgt")
        }
        clicks = [
            archive.read(f"ppt/slides/slide{i}.xml").count(b'nodeType="clickEffect"')
            for i in range(1, len(slides) + 1)
        ]
    assert clicks == [page.clicks for page in deck]
    assert sum(clicks) == 119

    # Series attachments and grouped callouts follow the corresponding trends.
    for slide, caption, click in (
        (3, "CPU performance", 1),
        (3, "2012", 2),
        (3, "AI training compute", 2),
        (30, "MULTICORE ERA", 1),
    ):
        (tag,) = [
            s
            for s in slides[slide - 1].shapes
            if s.has_text_frame and s.text == caption
        ]
        assert tag.name.endswith(f"#build-{click}")

    # The first two rewrite labels follow their arrows and remain editable.
    branches = list(slides[5].shapes)
    rotated = [shape for shape in branches if shape.rotation]
    assert [group.shapes[0].text for group in rotated] == ["pow n", "mul 2"]
    assert [
        len(shape.shapes) for shape in branches if "key:source-to-choice-" in shape.name
    ] == [2, 2]
    assert Counter(
        s.text for s in branches if s.has_text_frame and s.text in ("pow n", "mul 2")
    ) == {"pow n": 3, "mul 2": 1}

    # The feedback loop appears once, on the third click, behind the stages.
    cycle = list(slides[6].shapes)
    (feedback,) = [s for s in cycle if "key:feedback:" in s.name]
    assert feedback.name.endswith("#build-3")
    (caption_shape,) = [s for s in cycle if "key:repeat-caption:" in s.name]
    assert caption_shape.name.endswith("#build-3")
    assert caption_shape.text == "Repeat until saturation"
    assert cycle.index(feedback) < next(
        i
        for i, shape in enumerate(cycle)
        if shape.has_text_frame and shape.text == "Build e-graph"
    )

    # Extraction recolors the literal in place along the chosen path.
    ones = [s for s in slides[12].shapes if s.has_text_frame and s.text == "1"]
    assert [s.name.split("#build-")[-1] for s in ones] == ["1", "5"]
    assert len({(s.left, s.top) for s in ones}) == 1

    # Existing operators stay put when new alternatives appear.
    for number, labels in [
        (13, [("ifold N", 0), ("λa", 0), ("λi", 0)]),
        (20, [("ConvSk", 1), ("MatVecSk", 2), ("Dot", 3)]),
    ]:
        for name, click in labels:
            (node,) = [
                s
                for s in slides[number - 1].shapes
                if s.has_text_frame and s.text == name
            ]
            if click:
                assert node.name.endswith(f"#build-{click}")
            else:
                assert "#build-" not in node.name

    # Rewrites reveal branches without replacing the three long, guided links.
    for index in (24, 41):
        shapes = slides[index].shapes
        leaves = {
            s.text: s for s in shapes if s.has_text_frame and s.text in ("2", "v", "3")
        }
        b, d, e = leaves["2"], leaves["v"], leaves["3"]
        assert b.top == d.top == e.top
        assert b.left < d.left < e.left
        borders = [s for s in shapes if "key:boundary:" in s.name]
        assert len(borders) == (8 if index == 24 else 6)
        assert all(s.element.xpath(".//a:ln[@cap='rnd']/a:custDash") for s in borders)
        for key in ("a-to-b", "c-to-d", "c-to-e"):
            (link,) = [s for s in slides[index].shapes if f"key:{key}:" in s.name]
            assert "#build-" not in link.name
            assert len(link.element.xpath(".//a:path/a:lnTo")) == 5
    # The new operator reveals both edges and their endpoint dots together.
    for key in ("sum-left", "sum-right", "slot-sum-left", "slot-sum-right"):
        (part,) = [s for s in slides[24].shapes if f"key:{key}:" in s.name]
        assert part.name.endswith("#build-7")

    (shared,) = [s for s in slides[20].shapes if "key:shared-matvec:" in s.name]
    assert shared.name.endswith("#build-4")
    # One vertical run reaches the shared function from outside the graph.
    bends = shared.element.xpath(".//a:path/a:lnTo/a:pt/@x")
    assert bends[0] == bends[1]

    # Costs use graph-scoped labels anchored to the shared nodes.
    costs = [s for s in slides[41].shapes if "key:cost-" in s.name]
    assert [(s.text, s.name.split("#build-")[-1]) for s in costs] == [
        ("1", "2"),
        ("1", "2"),
        ("1", "2"),
        ("12", "3"),
        ("12", "4"),
        ("16", "5"),
    ]

    # All 9 horizontal and 8 vertical wires run behind the logic blocks.
    array = list(slides[15].shapes)
    wires = [i for i, shape in enumerate(array) if "key:wire-" in shape.name]
    assert len(wires) == 17
    names = {s.shape_id: s.name for s in array}
    for index in wires:
        shape = array[index]
        ends = shape.element.xpath(".//a:stCxn | .//a:endCxn")
        assert len(ends) == 2
        x, y, u, v = shape.name.split("key:wire-")[1].split(":")[0].split("-")
        assert f"key:logic-{x}-{y}:" in names[int(ends[0].get("id"))]
        assert f"key:logic-{u}-{v}:" in names[int(ends[1].get("id"))]
    (callout,) = [s for s in array if "key:route-callout:" in s.name]
    (wire,) = [s for s in array if "key:wire-3-1-3-2:" in s.name]
    assert wire.begin_y < callout.end_y < wire.end_y
    assert 0 < (callout.end_x - wire.end_x) / 12700 < 6
    assert max(wires) < next(
        i for i, shape in enumerate(array) if "key:logic-" in shape.name
    )
    # Each feedback or sharing arrow stays one open, editable path.
    for number, segments in [(7, [3]), (17, [3, 3]), (21, [4, 3])]:
        arrows = [
            shape.element
            for shape in slides[number - 1].shapes
            if (number != 7 or "key:feedback:" in shape.name)
            and shape.element.xpath(".//a:custGeom")
            and shape.element.xpath(".//a:tailEnd")
        ]
        assert [len(arrow.xpath(".//a:path/a:lnTo")) for arrow in arrows] == segments
        assert all(not arrow.xpath(".//a:close") for arrow in arrows)

    for number, expected in [(57, 0), (59, 1), (60, 1)]:
        assert sum(shape.has_table for shape in slides[number - 1].shapes) == expected

    # Figure 8 labels each line directly, including the close finishes.
    names = {name for name, _, _ in SCALING}
    (chart,) = [shape for shape in slides[55].shapes if hasattr(shape, "shapes")]
    labels = [
        shape for shape in chart.shapes if shape.has_text_frame and shape.text in names
    ]
    assert {label.text for label in labels} == names
    assert len({label.left for label in labels}) == 1
    ordered = sorted(labels, key=lambda label: label.top)
    assert all(a.top + a.height <= b.top for a, b in zip(ordered, ordered[1:]))

    # Figure 9 retains the source's missing results and off-scale values.
    texts = [s.text for s in slides[56].shapes if s.has_text_frame]
    assert texts.count("×") == 3
    assert {"Classic EqSat", "Isaria", "SymPy"} <= set(texts)
    assert {"0.63×", "0.79×", "1×", "1.26×", "1.58×"} <= set(texts)
    values = [
        "2.9",
        "3.2",
        "0.00023",
        "1.8",
        "0.17",
        "10.4",
        "0.076",
        "15.5",
        "0.26",
        "0.55",
        "0.052",
        "0.0043",
        "6.6",
        "0.27",
        "3.22*",
        "3.2",
        "3.6",
        "0.15",
    ]
    counts = Counter(texts)
    assert all(counts[text] == count for text, count in Counter(values).items())


def test_inserted_explanation_keeps_the_previous_graph_and_code_version(monkeypatch):
    from dataclasses import replace

    from deckkit.animation import StepEnum
    from examples.thesis_defence import talk

    deck = defence_deck()
    pages = list(deck)
    for number, after in ((25, talk.Matching.EXPAND_POW), (27, talk.Commands.SIMPLIFY)):
        page = pages[number - 1]
        original = Deck([page], theme=deck.theme).compile().slides[0]
        # Simulate inserting a member into the declaration in talk.py.
        names = [step.name for step in page.steps]
        i = after.index + 1
        names.insert(i, "EXPLAIN_MORE")
        extended = StepEnum(page.steps.__name__, names)
        if page.steps is talk.Commands:
            extended.version = talk.Commands.version
        monkeypatch.setattr(talk, page.steps.__name__, extended)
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
    assert members.extent == pt(32) and padding.extent == pt(10)
    assert height.extent == top.geometry.fitting_bounds.height == pt(42)
    assert {item.request.key for item in members.controlling} == {"matvec", "pad"}


def test_native_tables_share_extra_space_after_measuring_keyed_cells():
    from deckkit.views.semantic import Table

    deck = defence_deck()
    for number, width, controlling_row in [(59, 674, "Horner"), (60, 836, "slim-2mm")]:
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

    initial, simplified, batched = listings.COMMANDS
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
    assert not any(s.click_action.target_slide for s in slides[1].shapes)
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
        ["2004", "First x86\nmulticore CPUs"],
        ["2012", "MULTICORE ERA"],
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
            assert (later in labels) == (i >= click)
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
        "matching": {"power-input": 2, "operand": 10},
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
    for slide in (
        Deck([deck[8], deck.slide("programs")], theme=deck.theme).inspect().slides
    ):
        positions = []
        for scene in slide.states:
            arrows = scene.layout.find_all(tag="idiom-arrow")
            assert len(arrows) == 3
            positions.extend(a.bounds.x for a in arrows)
        assert len(set(positions)) == 1


def test_history_references_follow_the_selected_outline(tmp_path):
    deck = defence_deck()
    excerpt = Deck([deck.slide("workloads"), deck.slide("training")], theme=deck.theme)
    report = excerpt.inspect()
    assert not report.diagnostics
    for scene in report.slide(1).states:
        caption = scene.layout.find(tag="history-caption")
        value = "".join(sample.text for sample in caption.font_samples())
        assert "CPU performance / AI training compute (slide 2)" in value
    path = tmp_path / "subset.pptx"
    excerpt.write_pptx(path)
    intro, target = Presentation(path).slides
    clicks = intro._element.xpath(".//a:r/a:rPr/a:hlinkClick/@r:id")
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
