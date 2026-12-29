"""Check the exported slide show, including transitions and editable shapes."""

from collections import Counter
from math import isclose
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest
from pptx import Presentation

from deckkit.backends import pptx
from examples.thesis_defence import check_builds, defence_deck
from examples.thesis_defence.charts import INCREMENTAL, RUNTIME, SATURATION, SCALING
from examples.thesis_defence.history import TRAINING
from examples.thesis_defence.style import INK, RED


@pytest.fixture(scope="module")
def defence_path(tmp_path_factory):
    # Render once. Keep the file for the native checks and release the full
    # inspection before loading the presentation again.
    path = tmp_path_factory.mktemp("defence") / "defence.pptx"
    report = defence_deck().inspect()
    assert not report.diagnostics, report.diagnostics.summary()
    stability = check_builds(report)
    assert not stability, stability.summary()
    _check_code_fonts(report)
    _check_dimensions(report)
    _check_equations(report)
    _check_continuity(report)
    pptx.render(report.compiled, path, shape_names="identity")
    return path


@pytest.fixture(scope="module")
def slides(defence_path):
    """Use the one-based slide numbers from the original presentation."""
    return dict(enumerate(Presentation(defence_path).slides, 1))


def _check_code_fonts(report):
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


def _check_continuity(report):
    """Follow the same printed elements across slide boundaries."""

    def last(key):
        return report.slide(key).states[-1]

    for heading in ("Dot product", "Squared vector norm", "Array sum"):
        before = last("recognition").drawing.find(text=heading).bounds
        assert last("programs").drawing.find(text=heading).bounds == before

    subjects = [
        scene.layout.find(key="before").graph()
        for key in ("matching", "parallel", "command-order", "parallel-matching")
        for scene in report.slide(key).states
    ]
    # The dotted outlines can grow. Check the individual e-nodes inside them.
    for name, member in (
        ("a", "times"),
        ("b", "two"),
        ("c", "pow"),
        ("d", "var"),
        ("e", "three"),
    ):
        positions = [g.node(name).anchors[member].bounds for g in subjects]
        assert all(position == positions[0] for position in positions)

    interface = last("metadata-api").layout.find(key="metadata-listing")
    for state in report.slide("attach").states:
        assert state.layout.find(key="metadata-listing").bounds == interface.bounds

    listing = last("parallel").layout.find(key="commands").bounds
    for state in report.slide("command-order").states:
        assert state.layout.find(key="commands").bounds == listing


def _check_dimensions(report):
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


def _check_equations(report):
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


def test_defence_export(defence_path):
    with ZipFile(defence_path) as archive:
        assert not any(name.startswith("ppt/media/") for name in archive.namelist())
        clicks = [
            archive.read(f"ppt/slides/slide{i}.xml").count(b'nodeType="clickEffect"')
            for i in range(1, 66 + 1)
        ]
    assert clicks == [page.clicks for page in defence_deck()]
    assert sum(clicks) == 119


def test_export_keeps_binder_subscripts(defence_path):
    with ZipFile(defence_path) as archive:
        for n in (13, 61):
            xml = ET.fromstring(archive.read(f"ppt/slides/slide{n}.xml"))
            indices = xml.findall(".//{*}rPr[@baseline='-25000']/{*}latin")
            assert len(indices) >= 4
            assert all(i.get("typeface") == "Source Code Pro" for i in indices)


def test_export_keeps_square_motion(defence_path):
    with ZipFile(defence_path) as archive:
        xml = ET.fromstring(archive.read("ppt/slides/slide43.xml"))
        squares = {
            part.find(".//{*}cNvPr").get("id")
            for part in xml.findall(".//{*}Choice")
            if part.find(".//{*}sSup/{*}sup//{*}t[.='2']") is not None
        }
        assert squares & {
            target.get("spid") for target in xml.findall(".//{*}animMotion//{*}spTgt")
        }


def test_exported_navigation(slides):
    assert len(slides) == 66

    # Keep hyperlinks off the artwork so a normal click on it advances
    # the deck. Shape links also keep the theme's type and text color.
    def links(number):
        def shapes(container):
            for shape in container.shapes:
                if hasattr(shape, "shapes"):
                    yield from shapes(shape)
                else:
                    yield shape

        slide = slides[number]
        assert not slide._element.xpath(".//a:rPr/a:hlinkClick")
        return {
            shape.text: shape.click_action.target_slide
            for shape in shapes(slide)
            if shape.click_action.target_slide is not None
        }

    for n, target in ((49, 56), (56, 49)):
        assert links(n)["stencil2d"] == slides[target]
    for n, title in (
        (5, "Equality saturation"),
        (8, "LIAR"),
        (15, "SkeleShare"),
        (23, "Foresight"),
    ):
        assert links(n) == {title: slides[1]}
    for n, targets in (
        (10, {"Minimalist IR": 11, "Rewrite rules": 13, "Equality saturation": 7}),
        (19, {"Skeleton IR": 20, "Sharing extractor": 21, "Equality saturation": 7}),
        (24, {"Strategies": 33, "Parallelism": 25, "Generalized metadata": 44}),
    ):
        assert len(slides[n]._element.xpath(".//a:hlinkClick")) == 4
        captions = links(n)
        for title, target in targets.items():
            assert captions[title] == slides[target]
    destinations = links(1)
    for topic, n in (
        ("Introduction", 2),
        ("Equality saturation", 5),
        ("Latent idiom recognition", 8),
        ("Hardware sharing", 15),
        ("Programmable, parallel\nequality saturation", 23),
        ("Conclusion", 29),
    ):
        assert destinations[topic] == slides[n]
    for n, target in ((21, 1), (33, 5), (51, 23), (61, 8), (62, 15)):
        assert slides[target] in links(n).values()


def test_exported_monospaced_identifiers(slides):
    # Check the PowerPoint runs for listings, symbols, and identifiers in prose.
    for n, values in {
        9: {"dot(xs, ys) = reduce(+, map(*, zip(xs, ys)))"},
        10: {"build", "ifold"},
        13: {"ifold N", "@", "xs", "•", "fill(c) = build(N, λi. c)"},
        17: {"Conv", "MatVec", "Slide2D", "fWgt", "cWgt"},
        18: {"MatVec"},
        20: {"ConvSk", "MatVecSk", "Dot"},
        21: {"MatVecSk", "Padded MatVecSk", "cWgt"},
        25: {'"mul 2" @ a', '"pow n" @ c', "2", "a", "c"},
        27: {"b"},
        43: {"pow", "v"},
        49: {"stencil2d"},
        50: {"matchAndCompress", "apply", "findMatches", "computeUpdates"},
        51: {"pow", "plus", "mul"},
        53: {"withIterationLimit"},
        56: {"stencil2d"},
        59: {"Horner", "20mm", "40mm", "80mm"},
        60: {"axpy", "gemv", "gemm", "memset", "transpose", "slim-2mm"},
        61: {"ifold N", "@", "xs", "•"},
        65: {"Conv", "MatVec", "Dot"},
        66: {"MatVecSk(C, D, …)"},
    }.items():
        runs = slides[n]._element.xpath(".//a:r")
        found = {s: set() for s in values}
        for run in runs:
            if run.text in found:
                found[run.text].update(run.xpath("./a:rPr/a:latin/@typeface"))
        assert all(names == {"Source Code Pro"} for names in found.values()), (n, found)

    # The chart also contains a category tick with the same benchmark name.
    (note,) = [
        s
        for s in slides[57].shapes
        if s.has_text_frame and "The source prints" in s.text
    ]
    assert note._element.xpath(".//a:r[a:t='slim-2mm']/a:rPr/a:latin/@typeface") == [
        "Source Code Pro"
    ]


def test_exported_history_cues(slides):
    # Give the first trend a name immediately, before the curve flattens.
    (cpu,) = [
        s for s in slides[3].shapes if s.has_text_frame and s.text == "CPU performance"
    ]
    assert "#build-" not in cpu.name

    # Series attachments and grouped callouts follow the corresponding trends.
    for slide, caption, click in (
        (3, "2012", 2),
        (3, "AI training compute", 2),
        (30, "MULTICORE ERA", 1),
    ):
        (tag,) = [
            s for s in slides[slide].shapes if s.has_text_frame and s.text == caption
        ]
        assert tag.name.endswith(f"#build-{click}")


def test_exported_rotated_rewrite_labels(slides):
    # The first two rewrite labels follow their arrows and remain editable.
    branches = list(slides[6].shapes)
    rotated = [shape for shape in branches if shape.rotation]
    assert [group.shapes[0].text for group in rotated] == ["pow n", "mul 2"]
    # The first branch gains a red copy on the final click. Both versions
    # interrupt the line around the same rotated label.
    paths = [s for s in branches if "key:source-to-choice-" in s.name]
    assert [len(s.shapes) for s in paths] == [2, 2, 2]
    assert sum(s.name.endswith("#build-3") for s in paths) == 1
    assert Counter(
        s.text for s in branches if s.has_text_frame and s.text in ("pow n", "mul 2")
    ) == {"pow n": 3, "mul 2": 1}


def test_exported_repeat_arrow_layer_and_caption(slides):
    # The feedback loop appears once, on the third click, behind the stages.
    cycle = list(slides[7].shapes)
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


def test_exported_operator_reveals(slides):
    # Extraction recolors the literal in place along the chosen path.
    ones = [s for s in slides[13].shapes if s.has_text_frame and s.text == "1"]
    assert [s.name.split("#build-")[-1] for s in ones] == ["1", "5"]
    assert len({(s.left, s.top) for s in ones}) == 1

    # Existing operators stay put when new alternatives appear.
    for number, labels in [
        (13, [("ifold N", 0), ("λa", 0), ("λi", 0)]),
        (20, [("ConvSk", 1), ("MatVecSk", 2), ("Dot", 3)]),
    ]:
        for name, click in labels:
            (node,) = [
                s for s in slides[number].shapes if s.has_text_frame and s.text == name
            ]
            if click:
                assert node.name.endswith(f"#build-{click}")
            else:
                assert "#build-" not in node.name


def test_exported_class_outlines_and_operand_slots(slides):
    # Rewrites reveal branches without replacing the three long, guided links.
    for number in (25, 42):
        shapes = slides[number].shapes
        leaves = {
            s.text: s for s in shapes if s.has_text_frame and s.text in ("2", "v", "3")
        }
        b, d, e = leaves["2"], leaves["v"], leaves["3"]
        assert b.top == d.top == e.top
        assert b.left < d.left < e.left
        borders = [s for s in shapes if "key:boundary:" in s.name]
        assert len(borders) == (13 if number == 25 else 6)
        assert all(s.element.xpath(".//a:ln[@cap='rnd']/a:custDash") for s in borders)
        for key in ("a-to-b", "c-to-d", "c-to-e"):
            links = [s for s in slides[number].shapes if f"key:{key}:" in s.name]
            assert len(links) == (2 if number == 25 else 1)
            assert "#build-" not in links[0].name
            if number == 25:
                assert links[1].name.endswith("#build-3")
            for link in links:
                assert len(link.element.xpath(".//a:path/a:lnTo")) == 5
    # The new operator reveals both edges and their endpoint dots together.
    for key in ("sum-left", "sum-right", "slot-sum-left", "slot-sum-right"):
        (part,) = [s for s in slides[25].shapes if f"key:{key}:" in s.name]
        assert part.name.endswith("#build-7")


def test_paper_batches_only_the_adds(slides):
    # The paper prints the unions separately, in a different order to slide 27.
    slide = slides[51]
    text = [shape for shape in slide.shapes if shape.has_text_frame]
    unions = [shape for shape in text if shape.text.startswith("union %")]
    last_column = max(shape.left for shape in unions)
    assert [
        shape.text
        for shape in sorted(unions, key=lambda shape: shape.top)
        if shape.left == last_column
    ] == ["union %2, c", "union %3, a"]
    assert all("third batch" not in shape.text for shape in text)

    # The dependency stays vertical. The independent add joins the first batch.
    def positions(name):
        return sorted((shape.left, shape.top) for shape in text if shape.text == name)

    power, multiply, add = map(positions, ("pow", "mul", "plus"))
    assert len(power) == len(multiply) == len(add) == 2
    for (x, y), (u, v) in zip(power, multiply):
        assert x == u and y < v
    assert add[0][1] == multiply[0][1]
    assert add[1][1] == power[1][1]
    # Dotted frames surround class references in all three code listings.
    assert len(slide._element.xpath(".//a:ln[@cap='rnd']/a:custDash")) == 6 + 8 + 7


def test_exported_shared_circuit_route(slides):
    # The third click adds a valid padded alternative. The fourth selects
    # it, emphasizing the same connection in red without rerouting it.
    links = [s for s in slides[21].shapes if "key:shared-matvec:" in s.name]
    assert [s.name.split("#build-")[-1] for s in links] == ["3", "4"]
    for shared in links:
        bends = shared.element.xpath(".//a:path/a:lnTo/a:pt/@x")
        assert bends[0] == bends[1]


def test_exported_cost_updates(slides):
    # A cost first appears in red, then returns to ink at the same position.

    for key, value, click in (
        ("b", "1", 2),
        ("d", "1", 2),
        ("e", "1", 2),
        ("f", "12", 3),
        ("c", "12", 4),
        ("a", "16", 5),
    ):
        active, settled = [s for s in slides[42].shapes if f"key:cost-{key}:" in s.name]
        assert active.text == settled.text == value
        assert (active.left, active.top) == (settled.left, settled.top)
        for part, color, cue in ((active, RED, click), (settled, INK, click + 1)):
            assert part.name.endswith(f"#build-{cue}")
            assert set(part.element.xpath(".//a:srgbClr/@val")) == {color.to_hex()[1:]}


def test_exported_logic_block_connections(slides):
    # Seven wires between six blocks, plus ten I/O pins around the fabric.
    array = list(slides[16].shapes)
    wires = [i for i, shape in enumerate(array) if "key:wire-" in shape.name]
    assert len(wires) == 17
    names = {s.shape_id: s.name for s in array}
    assert sum(s.has_text_frame and s.text == "Logic" for s in array) == 6
    terminals = Counter()
    for index in wires:
        wire = array[index]
        ends = wire.element.xpath(".//a:stCxn | .//a:endCxn")
        assert len(ends) == 2
        start, end = [
            names[int(side.get("id"))].rsplit("key:", 1)[-1].split(":")[0]
            for side in ends
        ]
        assert f"key:wire-{start}-{end}:" in wire.name
        terminals.update([start, end])
    assert sorted(terminals.values()) == [1] * 10 + [4] * 6
    (callout,) = [s for s in array if "key:route-callout:" in s.name]
    (wire,) = [s for s in array if "key:wire-logic-1-1-logic-2-1:" in s.name]
    assert wire.begin_x < callout.end_x < wire.end_x
    assert 0 < (callout.end_y - wire.end_y) / 12700 < 6
    assert max(wires) < next(
        i for i, shape in enumerate(array) if "key:logic-" in shape.name
    )


def test_exported_routed_arrows(slides):
    # Each feedback or sharing arrow stays one open, editable path.
    for number, segments in [(7, [3]), (17, [3, 3]), (21, [4, 3, 3])]:
        arrows = [
            shape.element
            for shape in slides[number].shapes
            if (number != 7 or "key:feedback:" in shape.name)
            and shape.element.xpath(".//a:custGeom")
            and shape.element.xpath(".//a:tailEnd")
        ]
        assert [len(arrow.xpath(".//a:path/a:lnTo")) for arrow in arrows] == segments
        assert all(not arrow.xpath(".//a:close") for arrow in arrows)


def test_exported_training_labels(slides):
    # The dense cluster at the end of the AI chart must retain all the
    # named systems, even when automatic placement cannot fit every label.

    training = slides[31]
    systems = {run.system for run in TRAINING if run.system}
    tags = [s for s in training.shapes if s.has_text_frame and s.text in systems]
    assert {s.text for s in tags} == systems
    for i, a in enumerate(tags):
        for b in tags[i + 1 :]:
            assert (
                a.left + a.width <= b.left
                or b.left + b.width <= a.left
                or a.top + a.height <= b.top
                or b.top + b.height <= a.top
            ), (a.text, b.text)


def test_exported_logarithmic_bars(slides):
    figure7 = slides[55]
    # Logarithmic columns use editable vectors. Equal ratios must span equal distances.
    labels = {s.text: s for s in figure7.shapes if s.has_text_frame}
    for number, data, spec in (
        (14, RUNTIME, ".2f"),
        (28, SATURATION, "g"),
        (55, SATURATION, "g"),
    ):
        slide = slides[number]
        printed = Counter(s.text for s in slide.shapes if s.has_text_frame)
        # Count repeated measurements too. Each kernel gets its own value.
        expected = Counter(
            f"{v:g}×" if kernel == "geomean" else format(v, spec) for kernel, v in data
        )
        missing = expected - printed
        assert not missing, (number, missing)
    assert abs(labels["1×"].top + labels["100×"].top - 2 * labels["10×"].top) <= 2


def test_exported_direct_line_labels(slides):
    # Figure 8 labels each line directly, including the close finishes.
    names = {name for name, _, _ in SCALING}
    (chart,) = [shape for shape in slides[56].shapes if hasattr(shape, "shapes")]
    labels = [
        shape for shape in chart.shapes if shape.has_text_frame and shape.text in names
    ]
    assert {label.text for label in labels} == names
    assert len({label.left for label in labels}) == 1
    ordered = sorted(labels, key=lambda label: label.top)
    assert all(a.top + a.height <= b.top for a, b in zip(ordered, ordered[1:]))


def test_exported_missing_and_clipped_values(slides):
    # Figure 9 retains the source's missing results and off-scale values.
    texts = [s.text for s in slides[57].shapes if s.has_text_frame]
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


def test_exported_incremental_measurements(slides):
    figure10 = slides[58]
    (plot,) = [g for g in figure10.shapes if hasattr(g, "shapes")]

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


def test_exported_tables(slides):
    memory = slides[59]
    (table,) = [s.table for s in memory.shapes if s.has_table]
    assert table.cell(1, 1).text == "40\u00a0MB"
    for number, expected in [(57, 0), (59, 1), (60, 1)]:
        assert sum(shape.has_table for shape in slides[number].shapes) == expected
