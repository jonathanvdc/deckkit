import pytest

from deckkit import Deck
from deckkit.inspection import require_font
from deckkit.themes import CodeFont, SpanStyle
from deckkit.units import pt
from deckkit.views import Slide, Text, TextBoundary, TextLine, TextSpan


def test_compose_normalizes_adjacent_breaks_and_preserves_empty_lines():
    text = Text.compose("\r", "\n", TextBoundary("start"), TextSpan.code("x"), "\r\n\n")
    assert text.text == "\nx\n\n"
    assert text.source.boundary("start") == 1
    assert text.lines == (
        TextLine(""),
        TextLine(TextBoundary("start"), TextSpan.code("x")),
        TextLine(""),
        TextLine(""),
    )
    assert Text.compose() == Text("")
    with pytest.raises(TypeError, match="TextLine"):
        Text.compose("unsupported ", Text("view"))


def test_code_fragment_inherits_size_and_uses_complete_code_face_for_audit():
    part = TextSpan.code("map", SpanStyle(italic=True))
    prose = Text.compose("A map calls ", part, " twice").font(
        size=pt(23), weight="bold"
    )
    report = Deck([Slide(prose)]).inspect()
    scene = report.slide(1).state()
    assert not report.check(require_font(text_role="code", fixed_pitch=True))
    (code,) = scene.layout.font_samples(text_role="code")
    assert code.text == "map"
    assert code.size == pt(23)
    assert code.requested.weight == "regular"
    assert code.requested.italic
    assert part.style.face is CodeFont
    assert part.style.text_role == "code"


def test_composed_paragraph_wraps_and_styles_across_fragments(compiler):
    paragraph = Text.compose("one ", TextSpan.code("two"), " three").highlight(
        "two three"
    )
    reference = Text(TextLine("one ", TextSpan.code("two"), " three")).highlight(
        "two three"
    )

    def measure(view):
        return (
            compiler.compile_view(view.frame(width=pt(100)), inspect=True)
            .inspect()
            .layout.find(view_type=Text)
        )

    assert measure(paragraph).bounds == measure(reference).bounds
    assert measure(paragraph).font_samples() == measure(reference).font_samples()


def test_key_selects_one_repeated_fragment_even_after_restyling(compiler):
    from deckkit.views import TextRange

    part = TextSpan.code("map", key="call")
    text = Text.compose("map\r\nmap ", part).highlight(TextRange(8, 9))
    expected = (
        Text(TextLine("map"), TextLine("map ", TextSpan.code("map")))
        .anchor("call", TextRange(8, 11))
        .highlight(TextRange(8, 9))
    )

    def call(view):
        return (
            compiler.compile_view(view, inspect=True)
            .inspect()
            .layout.root.anchor("call")
        )

    assert call(text) is not None
    assert call(text) == call(expected)
    assert call(Text(TextLine(part))) is not None
    with pytest.raises(ValueError, match="Duplicate text anchor"):
        text.anchor("call", TextRange(0, 3))


def test_span_keys_respect_source_boundaries():
    with pytest.raises(ValueError, match="Duplicate text anchor"):
        Text.compose(TextSpan("x", key="k"), "\n", TextSpan.code("y", key="k"))
    with pytest.raises(ValueError, match="grapheme"):
        Text.compose(TextSpan("e", key="k"), "\u0301")
    with pytest.raises(ValueError, match="nonempty"):
        TextSpan("", key="k")


@pytest.mark.parametrize("native_table", [False, True])
def test_inline_links_target_only_the_intended_glyphs_in_svg_and_pptx(
    tmp_path, native_table
):
    from xml.etree import ElementTree

    from pptx import Presentation
    from pptx.oxml.ns import qn

    from deckkit.views.semantic import Table, TableColumn

    fragment = TextSpan.code("map").link_to("details", tooltip="Go to details")
    label = Text.compose(
        "See ", fragment, " or ", TextSpan("skip").link_to("missing", optional=True)
    )
    if native_table:
        label_text = label
        label = Table(
            ["map"],
            columns=[TableColumn("Call", str, cell=lambda value: label_text)],
            pptx="native",
        )
    else:
        label = label.style("map", SpanStyle(weight="bold"))
    deck = Deck([Slide(label), Slide("Details").key("details")])
    path = tmp_path / "inline.pptx"
    deck.write_pptx(path)
    intro, details = Presentation(path).slides
    (shape,) = intro.shapes
    frame = shape.table.cell(1, 0).text_frame if native_table else shape.text_frame
    runs = [r for paragraph in frame.paragraphs for r in paragraph.runs]
    links = [(r.text, e) for r in runs for e in r._r.iter(qn("a:hlinkClick"))]
    ((text, link),) = links
    assert text == "map"
    assert link.get("tooltip") == "Go to details"
    assert link.get("action") == "ppaction://hlinksldjump"
    assert intro.part.related_part(link.get(qn("r:id"))) is details.part
    root = ElementTree.parse(deck.write_svgs(tmp_path / "svg")[0])
    (anchor,) = root.findall(".//{*}a")
    assert "".join(anchor.find(".//{*}text").itertext()) == "map"


def test_link_boundary_preserves_shaping_and_is_not_merged_by_glyph_paint():
    from deckkit.drawables import DrawableText

    content = Text.compose("one ", TextSpan("two").link_to("next"), " three").key("t")
    plain = Text("one two three").key("t")
    scene, reference = (
        Deck([Slide(content), Slide(plain).key("next")]).inspect().scenes()
    )
    assert scene.layout.find(key="t").bounds == reference.layout.find(key="t").bounds
    runs = list(scene.drawing.find_all(drawable_type=DrawableText))
    assert [r.text for r in runs if r.metadata.link] == ["two"]


@pytest.mark.parametrize("suffix", ["", " more"])
def test_visual_run_projection_drops_actions_without_changing_export(suffix):
    from deckkit.drawables import DrawableRichText

    paragraph = Text.compose(TextSpan("read").link_to("next"), suffix)
    scene = (
        Deck([Slide(paragraph), Slide("details").key("next")])
        .inspect()
        .slide(1)
        .state()
    )
    (line,) = scene.drawing.find(drawable_type=DrawableRichText).metrics.lines
    assert all(run.link is None for run in line.paint_runs())
    assert [run.text for run in line.glyph_runs() if run.link] == ["read"]


def test_dynamic_fields_resolve_before_wrapping_and_keep_occurrence_order(tmp_path):
    from pptx import Presentation

    from deckkit.variables import Counter, slide_count

    figures = Counter()
    later = figures.occurrence("figure")
    see = Text.compose(
        "See ",
        later.inline(format=lambda x: f"Fig. {x}"),
        " on the last of ",
        slide_count.inline(final=True),
        " slides.",
    )
    deck = Deck([Slide(see), Slide(later.anchor("Plot"))])
    output = tmp_path / "field.pptx"
    deck.write_pptx(output)
    assert (
        Presentation(output).slides[0].shapes[0].text
        == "See Fig. 1 on the last of 2 slides."
    )


def test_inline_citations_share_numbering_with_standalone_views_and_bibliography(
    tmp_path,
):
    from pptx import Presentation

    from deckkit.citations import Citations, Reference

    sources = Citations({"a": Reference("Alpha"), "b": Reference("Beta")})
    claim = Text.compose(
        "First ",
        sources.inline("b", locator="p. 4"),
        " then ",
        sources.inline("a", style=SpanStyle(weight="bold")),
        " and ",
        sources.inline("b"),
        ".",
    )
    deck = Deck([Slide(claim), Slide(sources.cite("a")), Slide(sources.bibliography())])
    path = tmp_path / "citations.pptx"
    deck.write_pptx(path)
    first, second, last = Presentation(path).slides
    assert first.shapes[0].text == "First [1, p. 4] then [2] and [1]."
    assert second.shapes[0].text == "[2]"
    assert [s.text for s in last.shapes] == ["[1] Beta", "[2] Alpha"]


@pytest.mark.parametrize("move", [False, True])
def test_inline_retargeting_preserves_motion_and_swaps_jump(tmp_path, move):
    from pptx import Presentation
    from pptx.oxml.ns import qn

    from deckkit.animation import Animation, SlideTimeline

    class Moving(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            step = context.state["step"]
            return (
                Text.compose("See ", TextSpan("more").link_to("b" if step else "a"))
                .offset(x=pt(100 * step if move else 0))
                .animation(Animation.smooth(delay=0.125))
            )

    path = tmp_path / "motion.pptx"
    Deck([Moving(), Slide("A").key("a"), Slide("B").key("b")]).write_pptx(path)
    intro, a, b = Presentation(path).slides
    assert [
        intro.part.related_part(link.get(qn("r:id")))
        for link in intro._element.iter(qn("a:hlinkClick"))
    ] == [a.part, b.part]
    assert bool(intro._element.xpath(".//p:animMotion")) == move


def test_linked_spans_cannot_split_graphemes():
    with pytest.raises(ValueError, match="grapheme"):
        Text.compose("e", TextSpan("\u0301").link_to("x"))
    with pytest.raises(ValueError, match="grapheme"):
        Text.compose(TextSpan("e").link_to("x"), "\u0301")


def test_multiline_styled_fields_keep_one_paragraph():
    from deckkit.variables import Variable

    field = Variable(initial="A\r\nB").inline(style=SpanStyle(text_role="field"))
    scene = Deck([Slide(Text.compose("See ", field, "."))]).inspect().slide(1).state()
    assert [run.text for run in scene.layout.font_samples(text_role="field")] == [
        "A",
        "B",
    ]


@pytest.mark.parametrize("following_field", [True, False])
def test_styled_fields_normalize_crlf_across_fragments(following_field):
    from deckkit.views import InlineField

    prefix = InlineField(lambda c: "foo\r", SpanStyle())
    suffix = InlineField(lambda c: "\nbar", SpanStyle()) if following_field else "\nbar"
    paragraph = Text.compose(prefix, suffix)
    builds = Deck([Slide(paragraph), Slide(Text("foo\nbar"))]).inspect().scenes()
    first, second = builds
    assert [s.text for s in first.layout.font_samples()] == ["foo\nbar"]
    assert (
        first.drawing.find(text="foo\nbar").bounds
        == second.drawing.find(text="foo\nbar").bounds
    )


@pytest.mark.parametrize("change", ["split", "add", "remove", "resize", "paint"])
@pytest.mark.parametrize("move", [False, True])
def test_link_ranges_do_not_change_text_appearance(tmp_path, change, move):
    from pptx import Presentation

    from deckkit.animation import Animation, SlideTimeline

    class Moving(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            step = context.state["step"]
            one, two = TextSpan("one"), TextSpan("two")
            if change in ("add", "remove"):
                if bool(step) == (change == "add"):
                    two = two.link_to("a")
            elif change == "resize":
                if step:
                    one, two = TextSpan("on"), TextSpan("etwo")
                one, two = one.link_to("a"), two.link_to("b")
            else:
                if change == "paint" and step:
                    one = TextSpan("one", SpanStyle(weight="bold"))
                one, two = one.link_to("a"), two.link_to("b" if step else "a")
            return (
                Text.compose(one, two)
                .offset(x=pt(100 * step if move else 0))
                .animation(Animation.smooth(delay=0.125))
            )

    path = tmp_path / "actions.pptx"
    deck = Deck([Moving(), Slide("A").key("a"), Slide("B").key("b")])
    if change == "paint":
        with pytest.raises(ValueError, match="Visual content changed"):
            deck.write_pptx(path)
        return
    deck.write_pptx(path)
    intro = Presentation(path).slides[0]
    linked = [
        r.xpath("./a:t/text()")[0]
        for r in intro._element.xpath(".//a:r[a:rPr/a:hlinkClick]")
    ]
    assert (
        linked
        == {
            "add": ["two"],
            "remove": ["two"],
            "split": ["onetwo", "one", "two"],
            "resize": ["one", "two", "on", "etwo"],
        }[change]
    )
    assert bool(intro._element.xpath(".//p:animMotion")) == move


def test_keyed_spans_share_source_coordinates_with_style_and_inspection():
    from deckkit.views import TextRange, TextSelection

    selected = TextSelection.span("call")
    text = Text.compose("map\r", "\n", TextSpan.code("map", key="call"), " map")
    assert text.source.resolve(selected).ranges == (TextRange(4, 7),)
    highlighted = text.highlight(selected).style(
        TextRange(5, 6), SpanStyle(weight="bold")
    )
    scene = Deck([Slide(highlighted)]).inspect().slide(1).state()
    from deckkit.drawables import DrawableRichText

    source = scene.drawing.find(drawable_type=DrawableRichText).metadata.text_source
    assert source.index.resolve(selected) == text.source.resolve(selected)
    assert scene.layout.find(view_type=Text).anchor("call") is not None
    with pytest.raises(ValueError, match="Unknown text span"):
        text.highlight(TextSelection.span("missing"))


@pytest.mark.parametrize(
    "width,expected", [(500, "The root comes first"), (170, "Root first")]
)
def test_inline_references_in_alternatives_share_one_citation(width, expected):
    from deckkit.citations import Citations, Reference
    from deckkit.views import ViewThatFits

    works = Citations({"tree": Reference("Drawing trees")})
    citation = works.cite("tree", locator="p. 7")
    adaptive = citation.occurrence.anchor(
        ViewThatFits(
            Text.compose("The root comes first ", citation.inline_reference()),
            Text.compose("Root first ", citation.inline_reference()),
            measurement="ideal",
            axes="width",
        )
    )
    deck = Deck([Slide(adaptive.frame(width=pt(width))), Slide(works.bibliography())])
    first, second = deck.inspect().scenes()
    assert first.drawing.find(text=expected + " [1, p. 7]")
    assert second.drawing.find(text="[1] Drawing trees")


def test_linked_inline_fields_keep_registration_and_multiline_text(tmp_path):
    from xml.etree import ElementTree

    from pptx import Presentation
    from pptx.oxml.ns import qn

    from deckkit.citations import Citations, Reference
    from deckkit.variables import Variable

    works = Citations({"tree": Reference("Drawing trees")})
    item = Variable(initial="figure\r\n1").inline(style=SpanStyle(weight="bold"))
    label = Text.compose(
        "See ", item.link_to("figure"), " in ", works.inline("tree").link_to("refs")
    )
    deck = Deck(
        [
            Slide(label),
            Slide("Tree").key("figure"),
            Slide(works.bibliography()).key("refs"),
        ]
    )
    path = tmp_path / "fields.pptx"
    deck.write_pptx(path)
    intro, figure, refs = Presentation(path).slides
    assert intro._element.xpath(".//a:r[a:rPr/a:hlinkClick]/a:t/text()") == [
        "figure",
        "1",
        "[1]",
    ]
    assert [
        intro.part.related_part(link.get(qn("r:id")))
        for link in intro._element.iter(qn("a:hlinkClick"))
    ] == [figure.part, figure.part, refs.part]
    assert "Drawing trees" in "".join(refs._element.xpath(".//a:t/text()"))
    root = ElementTree.parse(deck.write_svgs(tmp_path / "svg")[0])
    assert [
        "".join(a.find(".//{*}text").itertext()) for a in root.findall(".//{*}a")
    ] == ["figure", "1", "[1]"]


@pytest.mark.parametrize("native", [True, False])
def test_inline_links_override_inherited_destinations_even_when_optional(
    tmp_path, native
):
    from xml.etree import ElementTree

    from pptx import Presentation

    from deckkit.views.semantic import Table, TableColumn

    value = Text.compose(
        "See ",
        TextSpan("map").link_to("details"),
        TextSpan(" omitted").link_to("missing", optional=True),
    )
    label = (
        Table(
            [0], columns=[TableColumn("Call", str, cell=lambda _: value)], pptx="native"
        )
        if native
        else value.highlight("omitted")
    )
    deck = Deck(
        [
            Slide(label.link_to("default")),
            Slide("Default").key("default"),
            Slide("Details").key("details"),
        ]
    )
    path = tmp_path / "inherited.pptx"
    deck.write_pptx(path)
    intro, default, details = Presentation(path).slides
    assert not intro._element.xpath(".//p:cNvPr/a:hlinkClick")
    expected = ([("Call", default)] if native else []) + [
        ("See ", default),
        ("map", details),
    ]
    assert [
        (
            r.xpath("./a:t/text()")[0],
            intro.part.related_part(r.xpath("./a:rPr/a:hlinkClick/@r:id")[0]),
        )
        for r in intro._element.xpath(".//a:r[a:rPr/a:hlinkClick]")
    ] == [(s, t.part) for s, t in expected]
    root = ElementTree.parse(deck.write_svgs(tmp_path / "svg")[0])
    assert [a.find(".//{*}text").text for a in root.findall(".//{*}a")] == [
        s for s, t in expected
    ]


@pytest.mark.parametrize("native", [False, True])
def test_fully_overridden_missing_paragraph_destinations_are_never_resolved(
    tmp_path, native
):
    from deckkit.views.semantic import Table, TableColumn

    text = Text.compose(TextSpan("See").link_to("next"))
    label = (
        Table([0], columns=[TableColumn(text, str, cell=lambda _: text)], pptx="native")
        if native
        else text.highlight("See")
    )
    deck = Deck([Slide(label.link_to("missing")), Slide("Details").key("next")])
    deck.write_svgs(tmp_path / "svg")
    deck.write_pptx(tmp_path / "override.pptx")


def test_zero_width_fragments_allow_crlf_normalization_and_preserve_offsets():
    text = Text.compose("a\r", TextBoundary("next"), TextSpan(""), "", "\nb")
    assert text.text == "a\nb"
    assert text.source.boundary("next") == 2
    assert Text.compose("a\r", TextSpan("b"), "\nc").text == "a\nb\nc"
    assert Text.compose("\r", "\r", "\n", "\n").text == "\n\n\n"


@pytest.mark.parametrize("deferred", [True, False])
def test_static_and_computed_paragraphs_validate_before_rendering(deferred):
    from deckkit.views import InlineField

    part = (
        InlineField(lambda c: pytest.fail("unexpected evaluation")) if deferred else "x"
    )
    with pytest.raises(ValueError, match="flow"):
        Text.compose(part, flow="any")
    with pytest.raises(TypeError, match="LinearGradient"):
        Text.compose(part, fill="red")
    with pytest.raises(ValueError, match="text role"):
        Text.compose(part, text_role="")
    with pytest.raises(TypeError, match="InlineField"):
        Text.compose(part, Text("nested"))
    paragraph = Text.compose(part)
    with pytest.raises(ValueError, match="nonempty"):
        paragraph.highlight("x", key="")
    with pytest.raises(ValueError, match="nonempty"):
        paragraph.anchor("", "x")


def test_deferred_edits_apply_to_resolved_source_and_preserve_occurrences(tmp_path):
    from pptx import Presentation

    from deckkit.citations import Citations, Reference
    from deckkit.drawables import DrawableRichText
    from deckkit.variables import slide_count
    from deckkit.views import SelectableText, TextSelection

    papers = Citations({"trees": Reference("Drawing trees")})
    target = TextSelection.span("function")
    citation = TextSelection.between("cite", "end")
    paragraph = (
        Text.compose(
            "Slide ",
            slide_count.inline(),
            " calls ",
            TextSpan.code("map", key="function"),
            " ",
            TextBoundary("cite"),
            papers.inline("trees").link_to("refs"),
            TextBoundary("end"),
        )
        .key("body")
        .tag("claim")
    )
    assert isinstance(paragraph, SelectableText)
    styled = (
        paragraph.anchor("label", citation)
        .style(target, SpanStyle(weight="bold"))
        .highlight(citation, key="mark")
    )
    deck = Deck(
        [*(Slide(styled) for _ in range(10)), Slide(papers.bibliography()).key("refs")]
    )
    report = deck.inspect()
    for n in (1, 10):
        scene = report.slide(n).state()
        subject = scene.layout.find(key="body")
        assert subject.tags == {"claim"}
        assert subject.anchor("function").bounds.x < subject.anchor("label").bounds.x
        assert subject.anchor("label") == subject.anchor("mark")
        source = scene.drawing.find(drawable_type=DrawableRichText).metadata.text_source
        assert source.index.text == f"Slide {n} calls map [1]"
        (code,) = subject.font_samples(text_role="code")
        assert code.requested.weight == "bold"
    assert report.slide(11).state().drawing.find(text="[1] Drawing trees")
    plain = Deck([Slide(paragraph), Slide("References").key("refs")]).inspect()
    assert plain.slide(1).state().layout.find(key="body").anchor("label") is None
    output = tmp_path / "range.pptx"
    deck.write_pptx(output)
    intro = Presentation(output).slides[0]
    assert intro._element.xpath(".//a:r[a:rPr/a:hlinkClick]/a:t/text()") == ["[1]"]


def test_deferred_edits_validate_selections_against_completed_builds():
    from deckkit.variables import slide_count

    content = Text.compose("Slide ", slide_count.inline()).highlight("1")
    Deck([Slide(content)]).inspect()
    with pytest.raises(ValueError, match="1"):
        Deck([Slide(content), Slide(content)]).inspect()


def test_resolving_fields_preserves_the_authored_paragraph_type_and_motion(tmp_path):
    from pptx import Presentation

    from deckkit.animation import Animation, SlideTimeline
    from deckkit.variables import Variable

    value = Variable(initial="hello")

    class Caption(Text):
        pass

    class Moving(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            step = context.state["step"]
            return (
                Caption.compose(value.inline() if step else "hello")
                .key("word")
                .offset(x=pt(30 * step))
                .animation(Animation.smooth())
            )

    deck = Deck([Moving()])
    start, end = [
        s.layout.find(key="word", view_type=Caption) for s in deck.inspect().scenes()
    ]
    assert start.identity == end.identity
    assert end.bounds.x - start.bounds.x == pt(30)
    path = tmp_path / "field-motion.pptx"
    deck.write_pptx(path)
    (intro,) = Presentation(path).slides
    assert intro._element.xpath(".//p:animMotion")
