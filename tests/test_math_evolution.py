from deckkit.math import MathComparison, parse_math


def test_compare_outer_atoms_moves_and_keyed_edits():
    comparison = MathComparison(
        parse_math(r"\term{a}{x^2} + y z"),
        parse_math(r"z \term{a}{x^3} + y"),
    )
    changes = comparison.changes
    assert [(c.after.key, c.kinds) for c in changes] == [
        (None, {"moved"}),
        ("a", {"edited"}),
    ]
    assert changes[0].before.path == (3,)
    assert changes[0].after.path == (0,)


def test_never_guess_between_ambiguous_repeats_or_steal_a_keyed_term():
    comparison = MathComparison(parse_math("x x"), parse_math("x"))
    assert all(c.before is None or c.after is None for c in comparison.changes)
    comparison = MathComparison(parse_math(r"\term{a}{x}"), parse_math("x"))
    assert [c.kinds for c in comparison.changes] == [{"added"}, {"removed"}]


def test_comparison_keeps_whole_atoms_and_skips_spacing_commands():
    comparison = MathComparison(None, parse_math(r"\term{a}{x+y}\quad \frac{1}{2}"))
    assert [c.after.path for c in comparison.changes] == [(0,), (2,)]
    comparison = MathComparison(parse_math("a+b"), parse_math("a"))
    assert comparison.alignment[0].after.path == ()
    assert not comparison.alignment[0].kinds


def test_evolution_preserves_identity_across_reordering_edits_and_rebasing():
    from deckkit import Deck
    from deckkit.drawables import DrawableMath
    from deckkit.theme import Color
    from deckkit.views import Math, MathEvolution, Slide

    versions = MathEvolution(
        {
            0: r"\term{a/b}{x}+y^2",
            1: r"y^2+\term{a/b}{x^2}",
            2: Math("y^2").style("2", foreground=Color("#BF8833")),
        }
    )

    def parts(i):
        scene = Deck([Slide(versions.at(i).key("math"))]).compile().slides[0].initial
        return [d for d in scene.drawable.walk() if isinstance(d, DrawableMath)]

    assert versions.compare(2, since=0).before == versions.versions[0].expression
    a, plus, b = parts(0)
    b2, plus2, a2 = parts(1)
    (b3,) = parts(2)
    assert b.identity == b2.identity == b3.identity
    assert a.identity == a2.identity
    assert a.identity.endswith("/term:a%2Fb")
    assert plus.identity == plus2.identity
    assert b.geometry.root == b2.geometry.root == b3.geometry.root
    assert list(b3.ink())[-1][0] == "#BF8833"
    assert any("edited" in change.kinds for change in versions.compare(1).changes)


def test_equation_motion_has_reachable_shapes_for_all_terms(tmp_path):
    from xml.etree import ElementTree as ET
    from zipfile import ZipFile

    from deckkit import Deck
    from deckkit.animation import SlideTimeline
    from deckkit.views import MathEvolution, Slide

    versions = MathEvolution({0: "x + y^2", 1: "y^2 + x", 2: r"y^2 + \frac{1}{2}"})

    class Move(Slide):
        def timeline(self):
            return SlideTimeline.steps(3)

        def body(self, context):
            i = context.state["step"]
            return versions.at(i, reserve="both" if i else None).key("math")

    target = tmp_path / "motion.pptx"
    deck = Deck([Move()])
    deck.write_pptx(target)
    with ZipFile(target) as z:
        slide = ET.fromstring(z.read("ppt/slides/slide1.xml"))
    motions = slide.findall(".//{*}animMotion")
    assert len(motions) >= 2
    ids = {item.get("id") for item in slide.findall(".//{*}Choice//{*}cNvPr")}
    assert {t.get("spid") for t in slide.findall(".//{*}spTgt")} <= ids
    assert slide.find(".//{*}f") is not None


def test_stable_size_uses_each_versions_font_and_the_paragraph_math_style():
    from deckkit import Deck
    from deckkit.units import pt
    from deckkit.views import Math, MathEvolution, Slide, Text

    def frames(versions, inline=False):
        def content(i):
            view = versions.at(i, reserve="both").key("reserved")
            return Text.compose("X ", view, " end") if inline else view

        report = Deck([Slide(content(i)) for i in versions.versions]).inspect()
        return [s.layout.find(key="reserved").bounds for s in report.scenes()]

    large, regular = frames(MathEvolution({0: Math("x").font(size=pt(40)), 1: "abcde"}))
    assert large == regular
    versions = MathEvolution({0: r"\sum_{i=0}^n x_i", 1: "x"})
    first, second = frames(versions, inline=True)
    assert first == second
    assert first.height < frames(versions)[0].height


def test_focus_and_keyed_backgrounds_survive_removing_an_earlier_highlight():
    from deckkit import Deck
    from deckkit.drawables import DrawableRectangle
    from deckkit.views import Math, MathEvolution, Slide

    original = Math("x+y")
    versions = MathEvolution(
        {
            0: original.highlight("x", key="first").highlight("y", key="a/b"),
            1: original.highlight("y", key="a/b"),
        }
    )
    slides = Deck([Slide(versions.at(i, focus="+")) for i in (0, 1)]).compile().slides
    before, after = [
        [
            d.identity
            for d in s.initial.drawable.walk()
            if isinstance(d, DrawableRectangle)
        ]
        for s in slides
    ]
    assert before[1:] == after
    assert len(set(after)) == 2


def test_nary_motion_preserves_operands_local_colors_and_positions(tmp_path):
    from xml.etree import ElementTree as ET
    from zipfile import ZipFile

    from deckkit import Deck
    from deckkit.drawables import DrawableMath
    from deckkit.theme import Color
    from deckkit.views import Math, MathEvolution, Slide

    expr = Math(r"a=\sum_i(x_i + y_i)+b").style("y", foreground=Color("#C84212"))
    steps = MathEvolution({"one": expr})
    deck = Deck([Slide(expr), Slide(steps.at("one"))])

    def marks(scene):
        return [
            (
                color,
                (
                    m.index,
                    round(m.x + d.bounds.x.points, 6),
                    round(m.y + d.bounds.y.points, 6),
                ),
            )
            for d in scene.initial.drawable.walk()
            if isinstance(d, DrawableMath)
            for color, m in d.ink()
        ]

    before, after = deck.compile().slides
    assert marks(before) == marks(after)
    file = tmp_path / "nary.pptx"
    deck.write_pptx(file)
    with ZipFile(file) as z:
        for i in (1, 2):
            root = ET.fromstring(z.read(f"ppt/slides/slide{i}.xml"))
            body = root.find(".//{*}nary/{*}e")
            assert len(body.findall(".//{*}sSub")) == 2
            assert body.find(".//{*}srgbClr[@val='C84212']") is not None
            assert "".join(body.itertext()).endswith(")")


def test_roundoff_in_rebased_sum_coordinates_preserves_native_motion(tmp_path):
    from xml.etree import ElementTree as ET
    from zipfile import ZipFile

    from deckkit import Deck
    from deckkit.animation import SlideTimeline
    from deckkit.views import MathEvolution, Slide

    term = r"\sum_i(x_i+y_i)"
    versions = MathEvolution({0: "x+y+" + term, 1: term + "+x+y"})

    class Move(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            return versions.at(context.state["step"], reserve="both")

    file = tmp_path / "sum.pptx"
    Deck([Move()]).write_pptx(file)
    with ZipFile(file) as z:
        slide = ET.fromstring(z.read("ppt/slides/slide1.xml"))
    # Reordering can require a replacement at the new z position after
    # motion. The original editable sum must still animate to its new slot.
    sums = {
        s.find(".//{*}cNvPr").get("id")
        for s in slide.findall(".//{*}Choice")
        if s.find(".//{*}nary") is not None
    }
    assert sums & {t.get("spid") for t in slide.findall(".//{*}animMotion//{*}spTgt")}


def test_shared_equation_baseline_and_keyed_inline_slot():
    from deckkit import Deck
    from deckkit.math import parse_math
    from deckkit.views import HStack, Math, MathEvolution, Slide, Text

    steps = MathEvolution({"sum": r"\sum_i x_i", "term": "x_i"})
    report = Deck(
        [
            Slide(
                HStack(
                    Math("S=").key("sign"),
                    steps.at(i, reserve="height", vertical_alignment="first_baseline"),
                    alignment="first_baseline",
                )
            )
            for i in steps.versions
        ]
    ).inspect()
    assert len({s.layout.find(key="sign").bounds for s in report.scenes()}) == 1
    inline = Math(parse_math(r"\sum_i x_i")).as_inline(key="sum")
    assert not inline.view.display
    paragraph = Text.compose("Value ", inline).key("para")
    node = Deck([Slide(paragraph)]).inspect().slide(1).state().layout.find(key="para")
    assert node.anchor("sum").visible


def test_a_reserved_equation_is_still_one_authored_math_occurrence():
    from deckkit import Deck
    from deckkit.views import Math, MathEvolution, Slide

    versions = MathEvolution(
        {
            0: Math(r"\term{base}{x}").key("eq").tag("source"),
            1: Math("1+x").key("eq"),
        }
    )
    report = Deck(
        [
            Slide(versions.at(0, reserve=axes).key("eq").tag("shown"))
            for axes in (None, "both")
        ]
    ).inspect()
    for scene in report.scenes():
        (node,) = scene.layout.find_all(view_type=Math)
        assert node.key == "eq" and node.tags == {"source", "shown"}
        assert node.anchor("base").visible
        assert len(node.font_samples()) == 1


def test_named_highlights_keep_local_identities_without_repeating_the_anchor_key():
    from deckkit import Deck
    from deckkit.drawables import DrawableRectangle
    from deckkit.views import Math, MathEvolution, MathSelection, Slide

    x, y = MathSelection.term("first"), MathSelection.term("y/z")
    pair = Math(r"\term{first}{x}+\term{y/z}{y}")
    versions = MathEvolution(
        {
            0: pair.highlight(x).highlight(y).highlight(y),
            1: pair.highlight(y).highlight(y),
            2: Math(r"\term{y/z}{y}+\term{first}{x}").highlight("y"),
        }
    )
    before, after, moved = [
        [d.identity for d in scene.drawing.find_all(drawable_type=DrawableRectangle)]
        for scene in Deck([Slide(versions.at(i)) for i in versions.versions])
        .inspect()
        .scenes()
    ]
    assert len(set(before)) == 3
    assert before[1:] == after
    assert moved == after[:1]


def test_reservation_does_not_change_version_style_precedence():
    from deckkit import Deck
    from deckkit.drawables import DrawableMath
    from deckkit.themes import Color
    from deckkit.units import pt
    from deckkit.views import Math, MathEvolution, Slide

    red, green = Color("#AB0123"), Color("#01AB23")
    steps = MathEvolution(
        {0: Math("x").font(size=pt(10)).foreground_style(red), 1: "y"}
    )
    for axes in (None, "height", "width", "both"):
        deck = Deck(
            [
                Slide(
                    steps.at(i, reserve=axes).font(size=pt(30)).foreground_style(green)
                )
                for i in (0, 1)
            ]
        )
        x, y = [
            scene.drawing.find(drawable_type=DrawableMath)
            for scene in deck.inspect().scenes()
        ]
        assert (x.geometry.size, x.color) == (pt(10), red.hex)
        assert (y.geometry.size, y.color) == (pt(30), green.hex)


def test_toggling_reservation_preserves_native_motion_across_a_reorder(tmp_path):
    from xml.etree import ElementTree as ET
    from zipfile import ZipFile

    from deckkit import Deck
    from deckkit.animation import SlideTimeline
    from deckkit.views import MathEvolution, Slide

    versions = MathEvolution({0: r"\term{a}{x}+y^2", 1: r"y^2+\term{a}{x}"})

    class Reorder(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            step = context.state["step"]
            return versions.at(step, reserve="both" if step else None).key("eq")

    target = tmp_path / "reorder.pptx"
    Deck([Reorder()]).write_pptx(target)
    with ZipFile(target) as export:
        slide = ET.fromstring(export.read("ppt/slides/slide1.xml"))
    targets = slide.findall(".//{*}animMotion//{*}spTgt")
    assert len({node.get("spid") for node in targets}) == 3
    assert slide.find(".//{*}animEffect") is None
