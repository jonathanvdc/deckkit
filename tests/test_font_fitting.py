import pytest

from deckkit.annotations import Anchor, Annotated, Label
from deckkit.drawables import DrawableRectangle, DrawableText
from deckkit.geometry import RelativePoint
from deckkit.units import pt
from deckkit.views import Code, FontSizeGroup, HStack, Rectangle, Text, Variants, VStack


def _text(compiler, view):
    (text,) = (
        node
        for node in compiler.compile_view(view).drawable.walk()
        if isinstance(node, DrawableText)
    )
    return text


def test_fit_font_uses_largest_size_in_range_and_preserves_overflow(compiler):
    code = Code("some expression")
    width = _text(compiler, code.fit_font(minimum=pt(15), maximum=pt(15))).bounds.width
    fitted = code.fit_font(minimum=pt(10), maximum=pt(20))
    assert _text(compiler, fitted).font_size == pt(20)
    assert _text(compiler, fitted.frame(width=width)).font_size == pt(15)
    small = _text(compiler, fitted.frame(width=pt(1)))
    assert small.font_size == pt(10)
    assert small.bounds.width > pt(1)


def test_fit_font_remeasures_wrapping_and_line_height(compiler):
    text = Text("hello world").font(size=pt(20), line_height=pt(30))
    width = _text(compiler, Text("world").font(size=pt(15))).bounds.width + pt(2)
    fitted = text.fit_font(minimum=pt(10), maximum=pt(20)).frame(
        width=width, height=pt(45)
    )
    actual = _text(compiler, fitted)
    assert actual.font_size == pt(15)
    assert actual.bounds.height == pt(45)


def test_fit_font_measures_all_variants_with_the_same_size(compiler):
    choices = {"short": Code("x"), "long": Code("long_name_here")}

    def font(selected):
        return _text(
            compiler,
            Variants(choices, selection=selected)
            .fit_font(minimum=pt(8), maximum=pt(24))
            .frame(width=pt(120)),
        ).font_size

    assert pt(8) < font("short") == font("long") < pt(24)


def test_fitted_code_forwards_range_geometry(compiler):
    code = Code("return answer").anchor("term", "answer")
    view = Annotated(
        code.fit_font(minimum=pt(8), maximum=pt(22)).key("code").frame(width=pt(100)),
        Label(
            Anchor.descendant("code", "term", RelativePoint.top_right),
            Rectangle().frame(width=pt(1), height=pt(1)),
            alignment=RelativePoint.top_left,
        ),
    )
    nodes = tuple(compiler.compile_view(view).drawable.walk())
    (mark,) = (n for n in nodes if isinstance(n, DrawableRectangle))
    (text,) = (n for n in nodes if isinstance(n, DrawableText))
    assert pt(8) < text.font_size < pt(22)
    assert mark.bounds.x == text.content_bounds.x + text.content_bounds.width
    assert mark.bounds.y == text.content_bounds.y


@pytest.mark.parametrize(("low", "high"), [(0, 10), (-1, 10), (14, 10)])
def test_fit_font_rejects_invalid_bounds(low, high):
    with pytest.raises(ValueError, match="minimum"):
        Text("a").fit_font(minimum=pt(low), maximum=pt(high))
    with pytest.raises(TypeError, match="Length"):
        Text("a").fit_font(minimum=low, maximum=pt(high))


def _sizes(compiler, view):
    return [
        d.font_size
        for d in compiler.compile_view(view).drawable.walk()
        if isinstance(d, DrawableText)
    ]


def test_group_fits_the_tightest_frame_and_respects_nested_scopes(compiler):
    a = Code("x").fit_font().frame(width=pt(120))
    b = Code("longer name").fit_font().frame(width=pt(120))
    fit = {"minimum": pt(8), "maximum": pt(26)}
    expected = _text(
        compiler, Code("longer name").fit_font(**fit).frame(width=pt(120))
    ).font_size
    assert pt(8) < expected < pt(26)
    group = FontSizeGroup(
        HStack(a, b, Text("title").fit_font(minimum=pt(14), maximum=pt(14))), **fit
    )
    assert _sizes(compiler, VStack(group, Text("caption").font(size=pt(11)))) == [
        expected,
        expected,
        pt(14),
        pt(11),
    ]


def test_group_accounts_for_height_and_fixed_spacing(compiler):
    line = Text("one").font(size=pt(20), line_height=pt(30))
    group = FontSizeGroup(
        VStack(line.fit_font(), line.fit_font(), spacing=pt(12)),
        minimum=pt(8),
        maximum=pt(20),
    )
    assert _sizes(compiler, group.frame(height=pt(54))) == [pt(14), pt(14)]


def test_group_fits_frames_inside_inactive_variants(compiler):
    choices = {s: Code(s).frame(width=pt(120)) for s in ("x", "longer name")}

    def size(selected):
        return _text(
            compiler,
            FontSizeGroup(
                Variants(choices, selection=selected).fit_font(),
                minimum=pt(8),
                maximum=pt(26),
            ),
        ).font_size

    assert pt(8) < size("x") == size("longer name") < pt(26)


def test_nonmonotone_alternatives_search_the_entire_range():
    from deckkit import Compiler
    from deckkit.themes import ClarityTheme
    from deckkit.views import ViewThatFits

    # At 14pt the first choice fits the stack's width but exceeds its height.
    # At 18.7pt only the compact choice fits, and it satisfies both dimensions.
    options = ViewThatFits(Code("\n".join(["abcdefghij"] * 5)), Code("12345678"))
    view = (
        VStack(options)
        .fit_font(minimum=pt(8), maximum=pt(20))
        .frame(width=pt(90), height=pt(65))
    )
    text = _text(Compiler(ClarityTheme()), view)
    assert text.text == "12345678"
    assert text.font_size == pt(18.7)


@pytest.mark.parametrize("trace", [False, True])
def test_nested_font_participants_preserve_nonmonotone_alternatives(trace):
    from deckkit import Compiler
    from deckkit.themes import ClarityTheme
    from deckkit.views import ViewThatFits

    # Both the smallest and largest offers overflow. The nested participant
    # can grow monotonically, but the first child's choice changes at 18 pt.
    alternatives = ViewThatFits(Code("\n".join(["abcdefghij"] * 5)), Code("12345678"))
    view = (
        VStack(alternatives, Code("x").fit_font(), spacing=pt(0))
        .fit_font(sizes=[pt(n) for n in (8, 14, 18, 20)])
        .frame(width=pt(90), height=pt(65))
    )
    scene = Compiler(ClarityTheme()).compile_view(view, inspect=True, trace=trace)
    assert not scene.layout.root.overflow
    assert [
        (d.text, d.font_size)
        for d in scene.drawable.walk()
        if isinstance(d, DrawableText)
    ] == [("12345678", pt(18)), ("x", pt(18))]


def test_custom_font_candidates_and_axes(compiler):
    line = Text("hello", flow="verbatim").font(size=pt(20), line_height=pt(40))

    def size(**kwargs):
        return _text(compiler, line.fit_font(**kwargs).frame(height=pt(35))).font_size

    assert size(sizes=[pt(12), pt(20), pt(16)]) == pt(16)
    assert size(minimum=pt(10), maximum=pt(19), step=pt(2)) == pt(16)
    assert size(minimum=pt(10), maximum=pt(17), step=pt(2)) == pt(17)
    assert size(sizes=[pt(20), pt(12)], axes="width") == pt(20)
    for options in (
        {"sizes": []},
        {"sizes": [pt(0)]},
        {"sizes": [pt(12)], "step": pt(2)},
        {"minimum": pt(10)},
        {"minimum": pt(10), "maximum": pt(20), "step": pt(0)},
        {"sizes": [pt(12)], "axes": "bad"},
    ):
        with pytest.raises(ValueError):
            line.fit_font(**options)


def test_participation_is_explicit_and_uses_nearest_group(compiler):
    title = Text("title").font(size=pt(32))
    view = FontSizeGroup(
        VStack(
            title,
            Code("outer").fit_font(),
            FontSizeGroup(VStack(title, Code("inner").fit_font()), sizes=[pt(14)]),
        ),
        sizes=[pt(12), pt(18)],
    )
    assert _sizes(compiler, view) == [pt(32), pt(18), pt(32), pt(14)]
    with pytest.raises(ValueError, match="enclosing FontSizeGroup"):
        compiler.compile_view(Text("orphan").fit_font())


def test_independent_inner_group_reuses_measurements(compiler, monkeypatch):
    from deckkit.layout.policies.primitives import TextLayout

    calls = 0
    measure = TextLayout.measure

    def counting(self, *args):
        nonlocal calls
        if self.styled_lines[0].spans[0].text == "inner":
            calls += 1
        return measure(self, *args)

    monkeypatch.setattr(TextLayout, "measure", counting)
    nested = Text("inner").fit_font(sizes=(pt(12),))
    group = FontSizeGroup(
        VStack(nested, Code("too long").fit_font()), sizes=(pt(10), pt(12), pt(14))
    )
    _sizes(compiler, group.frame(width=pt(5)))
    assert calls == 1


def test_fixed_panel_reuses_unmarked_heading_and_searches_monotone_code(
    compiler, monkeypatch
):
    from collections import Counter

    from deckkit.layout.policies.primitives import TextLayout

    calls = Counter()
    measure = TextLayout.measure

    def count(self, *args):
        calls[self.styled_lines[0].spans[0].text] += 1
        return measure(self, *args)

    monkeypatch.setattr(TextLayout, "measure", count)
    panel = VStack(Text("Title"), Code("expression").fit_font()).frame(width=pt(90))
    heading, listing = _sizes(
        compiler, FontSizeGroup(HStack(panel), minimum=pt(8), maximum=pt(30))
    )
    assert heading != listing and pt(8) < listing < pt(30)
    assert calls["Title"] == 1
    assert 1 < calls["expression"] <= 10


def test_reusable_candidate_sequences_are_immutable_and_include_exact_endpoints(
    compiler,
):
    from deckkit.views import FontSizeRange, FontSizeSet

    increments = FontSizeRange(pt(12), pt(13.1), pt(0.5))
    assert tuple(increments) == (pt(12), pt(12.5), pt(13), pt(13.1))
    assert increments[-1] == pt(13.1)
    assert increments[::-2] == (pt(13.1), pt(12.5))
    assert tuple(FontSizeRange(pt(12), pt(12.3))) == (
        pt(12),
        pt(12.1),
        pt(12.2),
        pt(12.3),
    )
    with pytest.raises(IndexError):
        _ = increments[4]
    sizes = [pt(17), pt(12), pt(17)]
    scale = FontSizeSet(sizes)
    sizes.clear()
    assert scale[:] == (pt(12), pt(17))
    for candidates in (increments, scale):
        grouped = FontSizeGroup(Text("grouped").fit_font(), sizes=candidates)
        assert grouped.sizes is candidates
        assert (
            _sizes(compiler, VStack(grouped, Code("single").fit_font(candidates)))
            == [candidates[-1]] * 2
        )


def test_empty_group_diagnostic_excludes_nested_independent_groups(compiler):
    with pytest.raises(TypeError, match="requires a View"):
        FontSizeGroup("title", sizes=[pt(12)])
    for view in (
        Text("unmarked"),
        VStack(Text("independent").fit_font(sizes=[pt(12)])),
    ):
        with pytest.raises(ValueError, match="no participants.*fit_font"):
            compiler.compile_view(FontSizeGroup(view, sizes=[pt(16)]))


@pytest.mark.parametrize("trace", [False, True])
def test_explicit_top_guides_can_make_intermediate_sizes_fit(compiler, trace):
    # A bottom-aligned line exports a top guide at y=30, 20, 10. Aligning
    # against y=20 gives row heights of 50, 40, 50, respectively.
    line = (
        Text("x", flow="verbatim")
        .font(size=pt(20), line_height=pt(20))
        .alignment_guide("top", lambda result: pt(0))
        .frame(height=pt(40), alignment=RelativePoint.bottom)
    )
    square = (
        Rectangle()
        .frame(width=pt(40), height=pt(40))
        .alignment_guide("top", lambda result: result.height / 2)
    )
    view = (
        HStack(line, square)
        .fit_font(sizes=[pt(10), pt(20), pt(30)])
        .key("fit")
        .frame(height=pt(42))
    )
    scene = compiler.compile_view(view, inspect=True, trace=trace)
    assert scene.layout.find(key="fit").decisions.font_size == pt(20)
    assert not scene.layout.root.overflow


def test_ordinary_top_alignment_keeps_binary_search(compiler):
    view = (
        HStack(Code("code"), Code("line"))
        .fit_font(minimum=pt(8), maximum=pt(30))
        .key("fit")
        .frame(width=pt(110))
    )
    assert (
        compiler.compile_view(view, trace=True).layout.find(key="fit").fit.strategy
        == "binary"
    )


def test_font_group_requires_an_actual_participant_under_opaque_layouts(compiler):
    from deckkit.graphs import Graph, TreeLayout
    from deckkit.layout import LayoutPlan
    from deckkit.views import LayoutView

    class Opaque(LayoutView):
        def resolve_layout(self, lookup):
            return self

        def measure(self, proposal, children, context):
            return LayoutPlan.wrapping(children[0].measure(proposal).place())

    def group(content):
        return FontSizeGroup(content, sizes=[pt(13)])

    for unmarked in (
        Opaque(Code("unchanged")),
        group(Opaque(Code("independent").fit_font())),
        Graph({"x": "abc"}, layout=TreeLayout()),
    ):
        with pytest.raises(ValueError, match="no participants"):
            compiler.compile_view(group(unmarked))
    assert _text(compiler, group(Opaque(Code("marked").fit_font()))).font_size == pt(13)
    assert _text(compiler, group(Opaque(Code("marked")).fit_font())).font_size == pt(13)


def test_unmarked_components_share_work_across_font_probes(compiler):
    from deckkit.graphs import Graph, TreeLayout
    from deckkit.views.semantic import Diff, Terminal

    for component in (
        Graph({"x": "abc"}, layout=TreeLayout()),
        Terminal("Ready"),
        Diff.from_text("a", "b"),
    ):
        view = FontSizeGroup(
            VStack(component.key("fixed"), Code("longer expression").fit_font()),
            sizes=[pt(10), pt(30)],
        ).frame(width=pt(150))
        scene = compiler.compile_view(view, trace=True).inspect()
        first, second = scene.trace.find_all(key="fixed")
        assert first.result is second.result
        assert all(
            not v.relevant for v in first.environment if v.name == "shared-font-size"
        )


@pytest.mark.parametrize("trace", [False, True])
def test_undeclared_policy_guides_require_conservative_search(compiler, trace):
    from deckkit.layout import (
        LayoutDependencies,
        LayoutExports,
        LayoutPlan,
        resolve_vertical_alignment,
    )
    from deckkit.views import LayoutView

    top = resolve_vertical_alignment("top")

    class Guide(LayoutView):
        dependencies = staticmethod(LayoutDependencies.preserving)
        offset = pt(0)

        def resolve_layout(self, lookup):
            return self

        def measure(self, proposal, children, context):
            child = children[0].measure(proposal)
            return LayoutPlan.box(
                child.width,
                child.height,
                (child.place(),),
                exports=LayoutExports(vertical_guides={top: self.offset}),
            )

    class Middle(Guide):
        offset = pt(20)

    line = Guide(
        Text("x", flow="verbatim").font(size=pt(20), line_height=pt(20))
    ).frame(height=pt(40), alignment=RelativePoint.bottom)
    square = Middle(Rectangle().frame(width=pt(40), height=pt(40)))
    view = (
        HStack(line, square)
        .fit_font(sizes=[pt(10), pt(20), pt(30)])
        .key("fit")
        .frame(height=pt(42))
    )
    scene = compiler.compile_view(view, inspect=True, trace=trace)
    assert scene.layout.find(key="fit").decisions.font_size == pt(20)
    assert not scene.layout.root.overflow

    class Broken(Guide):
        dependencies = staticmethod(LayoutDependencies.boxes)

    with pytest.raises(ValueError, match="simple box"):
        compiler.compile_view(Broken(Rectangle()))


@pytest.mark.parametrize("trace", [False, True])
def test_sibling_annotation_can_move_the_fitting_origin_across_a_frame_limit(
    compiler, trace
):
    def box(width):
        return Rectangle().frame(width=pt(width), height=pt(10))

    annotated = Annotated(
        box(5).key("a"),
        Label(Anchor("a", RelativePoint.right), box(55), alignment=RelativePoint.left),
    )
    line = Text("WW", flow="verbatim").font(size=pt(20), line_height=pt(20))
    inner = HStack(line, annotated, spacing=pt(0)).frame(width=pt(84))
    row = HStack(inner, box(20), spacing=pt(0))
    view = (
        row.fit_font(sizes=[pt(10), pt(20), pt(30)])
        .key("fit")
        .frame(width=pt(105), height=pt(25))
    )
    scene = compiler.compile_view(view, inspect=True, trace=trace)
    assert scene.layout.find(key="fit").decisions.font_size == pt(20)
    assert not scene.layout.root.overflow


def test_local_fit_monotonicity_alone_does_not_compose_across_siblings(compiler):
    from deckkit.layout import LayoutDependencies, LayoutPlan
    from deckkit.views import LayoutView

    class Badge(LayoutView):
        dependencies = staticmethod(LayoutDependencies.preserving)

        def resolve_layout(self, lookup):
            return self

        def measure(self, proposal, children, context):
            text = children[0].measure(proposal)
            allocation = LayoutPlan.box(pt(80), pt(40)).geometry.size
            return LayoutPlan.container(allocation, (text.place(x=text.height),))

    line = Text("X", flow="verbatim").font(size=pt(20), line_height=pt(20))
    box = Rectangle().frame(width=pt(30), height=pt(20))
    row = HStack(Badge(line), box, spacing=pt(0))
    view = (
        row.fit_font(sizes=[pt(10), pt(20), pt(30)])
        .key("fit")
        .frame(width=pt(95), height=pt(25))
    )
    scene = compiler.compile_view(view, inspect=True, trace=True)
    assert scene.layout.find(key="fit").decisions.font_size == pt(20)
    assert not scene.layout.root.overflow


def test_compressed_mixed_ascents_can_fit_above_an_overflowing_minimum():
    from deckkit import Compiler
    from deckkit.fonts import Font
    from deckkit.themes import ClarityTheme, SpanStyle, Typography

    text = (
        Text("AB", flow="verbatim")
        .font(Typography(Font("Source Code Pro"), pt(20), 0.8))
        .style("B", SpanStyle(font=Typography(Font("Source Sans 3"), pt(19), 0.8)))
    )
    view = (
        text.fit_font(minimum=pt(10.9), maximum=pt(11.2))
        .key("fit")
        .frame(height=pt(11.71))
    )
    node = (
        Compiler(ClarityTheme()).compile_view(view, trace=True).layout.find(key="fit")
    )
    assert node.fit.selected.fits and node.fit.selected.value == pt(11.1)


def test_unproven_measurer_cannot_skip_larger_sizes_that_fit():
    from deckkit import Compiler
    from deckkit.measurement import PillowMeasurer
    from deckkit.themes import ClarityTheme

    class Uneven(PillowMeasurer):
        def measure(self, text, face, size, *args, **kwargs):
            metrics = super().measure(text, face, size, *args, **kwargs)
            return metrics.with_line_height(pt(40 if size.points in (12, 20) else 16))

    compiler = Compiler(ClarityTheme(), measurer=Uneven())
    view = (
        Text("A", flow="verbatim")
        .fit_font(sizes=[pt(x) for x in (10, 12, 16, 20)])
        .frame(width=pt(100), height=pt(33))
    )
    assert _text(compiler, view).font_size == pt(16)


def test_small_positive_minimum_does_not_round_to_zero_pixels(compiler):
    view = (
        Text("one", flow="verbatim")
        .fit_font(minimum=pt(0.1), maximum=pt(20))
        .frame(width=pt(15))
    )
    assert _text(compiler, view).font_size > pt(0.1)
