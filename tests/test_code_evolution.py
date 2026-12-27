from collections.abc import Iterable

import pytest
from pptx import Presentation
from pptx.oxml.ns import qn

from deckkit import CompiledDeck
from deckkit.animation import AfterPrevious, EffectKind, SlideTimeline, TimelineStep
from deckkit.backends import pptx
from deckkit.drawables import DrawableRectangle, DrawableText
from deckkit.units import pt
from deckkit.views import Code, CodeEvolution, CodeLine, CodeMark, Slide, State
from deckkit.views.semantic import Terminal


def _roles(line: CodeLine) -> set[str]:
    return {mark.role for mark in line.marks}


def _text(lines: Iterable[CodeLine]) -> list[str]:
    return ["".join(span.text for span in line.spans) for line in lines]


def test_prepares_insertions_edits_reordering_and_indentation():
    evolution = CodeEvolution.from_text(
        (
            "initial",
            "items = load()\nresult = transform(items, limit=10)\nsave(result)\nfinish()",
        ),
        (
            "guarded",
            "items = load()\nif items:\n    result = transform(items, limit=25)\n    finish()\n    save(result)",
        ),
    )
    before = evolution.at("initial").lines
    after = evolution.at("guarded", focus=3).lines
    assert [line.key for line in before] == [after[i].key for i in (0, 2, 4, 3)]
    assert [_roles(line) for line in after] == [
        set(),
        {"added"},
        {"edited", "focus"},
        set(),
        set(),
    ]
    cleared = evolution.at("guarded", focus=5, show_changes=False).lines
    assert [line.key for line in after] == [line.key for line in cleared]
    assert [_roles(line) for line in cleared] == [set(), set(), set(), set(), {"focus"}]
    assert after[2].marks[-1] == cleared[4].marks[-1]


def test_repeated_lines_use_local_anchors_and_explicit_keys_handle_rewrites():
    evolution = CodeEvolution(
        (
            "before",
            (
                CodeLine("begin()"),
                CodeLine("log()"),
                CodeLine("middle()"),
                CodeLine("log()"),
                CodeLine("end()"),
                CodeLine("close()", key="last"),
            ),
        ),
        (
            "after",
            (
                CodeLine("begin()"),
                CodeLine("log()"),
                CodeLine("middle()"),
                CodeLine("log()"),
                CodeLine("log()"),
                CodeLine("end()"),
                CodeLine("write_report()", key="last"),
            ),
        ),
    )
    old = evolution.at("before").lines
    new = evolution.at("after").lines
    assert old[1].key == new[1].key
    assert old[3].key not in {new[3].key, new[4].key}
    assert old[5].key == new[6].key
    assert _roles(new[6]) == {"edited"}


def test_complete_source_is_highlighted_and_empty_versions_are_supported():
    evolution = CodeEvolution.from_text(
        ("empty", ""),
        ("source", 'value = """\nmultiline\n"""\n'),
        language="python",
    )
    assert _text(evolution.at("empty").lines) == [""]
    after = evolution.at("source").lines
    assert _text(after) == ['value = """', "multiline", '"""', ""]
    assert after[1].spans[0].token == "literal.string.double"
    with pytest.raises(ValueError, match="one-based"):
        evolution.at("empty", focus=1)


def test_layered_marks_keep_contiguous_bands_independent_of_row_marks(compiler):
    focus = CodeMark("focus", "current")
    view = Code(
        CodeLine("first", marks=(focus,)),
        CodeLine("second", marks=(CodeMark("added", "new"), focus)),
    )
    bands = [
        node
        for node in compiler.compile_view(view).drawable.walk()
        if isinstance(node, DrawableRectangle)
    ]
    assert len(bands) == 2
    outline = next(band for band in bands if band.stroke_width > pt(0))
    fill = next(band for band in bands if band.stroke_width == pt(0))
    assert outline.bounds.y < fill.bounds.y
    assert (
        outline.bounds.y + outline.bounds.height == fill.bounds.y + fill.bounds.height
    )


@pytest.mark.parametrize("axes", [None, "both"])
def test_evolution_exports_motion_and_independent_band_fades(compiler, tmp_path, axes):
    evolution = CodeEvolution.from_text(
        (
            "initial",
            "items = load()\nresult = transform(items, limit=10)\nsave(result)",
        ),
        (
            "guarded",
            "items = load()\nif items:\n    result = transform(items, limit=25)\n    save(result)",
        ),
    )

    class Demo(Slide):
        def timeline(self):
            return SlideTimeline(
                State(version="initial", focus=1, changes=False),
                (
                    TimelineStep(State(version="guarded", focus=3, changes=True)),
                    TimelineStep(
                        State(version="guarded", focus=3, changes=False),
                        trigger=AfterPrevious(delay=1.0),
                    ),
                    TimelineStep(State(version="guarded", focus=4, changes=False)),
                ),
            )

        def body(self, context):
            return Terminal(
                evolution.at(
                    context.state["version"],
                    focus=context.state["focus"],
                    show_changes=context.state["changes"],
                    axes=axes,
                ),
                width=pt(500),
                height=pt(180),
            ).style(chrome="none")

    slide = compiler.compile_slide(Demo())
    edits, clear, follow = (build.effects for build in slide.animation.builds)
    slide_text = next(
        effect
        for effect in edits
        if effect.kind is EffectKind.MOVE
        and isinstance(effect.after.drawable, DrawableText)
        and effect.after.drawable.text == "save(result)"
    )
    assert slide_text.after.bounds.x > slide_text.before.bounds.x
    assert slide_text.after.bounds.y > slide_text.before.bounds.y
    assert any(effect.kind is EffectKind.CHANGE for effect in edits)
    assert len(clear) == 2 and all(effect.kind is EffectKind.REMOVE for effect in clear)
    assert all(
        isinstance(effect.before.drawable, DrawableRectangle) for effect in clear
    )
    (motion,) = follow
    assert motion.kind is EffectKind.MOVE and "focus" in motion.identity

    output = tmp_path / "evolution.pptx"
    pptx.render(CompiledDeck((slide,)), output)
    exported = Presentation(output).slides[0]
    paths = exported.element.xpath(".//p:animMotion")
    targets = [path.find(".//" + qn("p:spTgt")).get("spid") for path in paths]
    assert len(paths) == 3
    assert len(set(targets)) == 2
    assert exported.element.xpath(".//p:animEffect[@filter='fade']")
    assert any(
        shape.has_text_frame and shape.text == "save(result)"
        for shape in exported.shapes
    )


def test_documents_are_reusable_in_listings_diffs_and_evolution():
    from deckkit.views import CodeDocument, CodeSelection
    from deckkit.views.semantic import Diff

    first = CodeDocument((CodeLine("before", key="operation"),))
    second = CodeDocument((CodeLine("after", key="operation"),))
    changed = CodeEvolution(("a", first), ("b", second)).at("b")
    assert changed.source.resolve(CodeSelection.line("operation")).lines == (1, 1)
    assert (
        Diff.from_documents(first, second).hunks[0].lines[1].content is second.lines[0]
    )
    source = "x\r\ny\r\n"
    assert CodeEvolution.from_text(("v", source)).at("v").text == Code(source).text


def test_focus_tracks_a_named_line_or_a_subexpression(compiler):
    from deckkit.views import CodeSelection

    versions = CodeEvolution(
        ("before", (CodeLine("return x", key="answer"),)),
        ("after", (CodeLine("log()"), CodeLine("    return x", key="answer"))),
    )
    for version, row in [("before", 0), ("after", 1)]:
        code = versions.at(version, focus=CodeSelection.line("answer"))
        assert "focus" in _roles(code.lines[row])
        focused = versions.at(
            version, focus=CodeSelection.within("answer", "x"), show_changes=False
        )
        (outline,) = [
            n
            for n in compiler.compile_view(focused).drawable.walk()
            if isinstance(n, DrawableRectangle)
        ]
        assert outline.stroke and outline.bounds.width < pt(20)


def test_evolution_reserves_independent_maxima_for_styled_listings(compiler):
    from deckkit.fonts import Font
    from deckkit.geometry import RelativePoint
    from deckkit.themes import CodeTextStyle, Typography

    versions = CodeEvolution.from_text(
        ("empty", ""),
        ("short", "x"),
        ("tall", "a\nb\nc"),
        ("wide", "    a much wider line"),
    )

    def measure(version, **kwargs):
        code = versions.at(version, **kwargs).with_token(
            CodeTextStyle,
            Typography(Font("Source Code Pro"), pt(14), line_height=pt(20)),
        )
        return compiler.compile_view(code).drawable.children[0]

    wide = measure("wide").bounds.width
    tall = measure("tall").bounds.height
    for name in ("empty", "short", "tall", "wide"):
        reserved = measure(name, axes="both").bounds
        assert reserved.width == wide and reserved.height == tall
    single = measure("short")
    assert single.bounds.width < wide and single.bounds.height < tall
    assert measure("short", axes="height").bounds.width == single.bounds.width
    assert measure("short", axes="width").bounds.height == single.bounds.height
    aligned = measure("short", axes="both", alignment=RelativePoint.bottom_right)
    (text,) = (d for d in aligned.walk() if isinstance(d, DrawableText))
    assert text.bounds.x + text.bounds.width == wide
    assert text.bounds.y + text.bounds.height == tall
    with pytest.raises(ValueError, match="axes"):
        versions.at("short", axes="smallest")
    with pytest.raises(TypeError, match="alignment"):
        versions.at("short", axes="both", alignment="top")


@pytest.mark.parametrize("axes", ["width", "both"])
def test_focus_band_spans_reserved_listing_even_when_right_aligned(compiler, axes):
    from deckkit.geometry import RelativePoint

    versions = CodeEvolution.from_text(("short", "x"), ("long", "longer listing\nx"))
    listing = versions.at(
        "short", axes=axes, alignment=RelativePoint.bottom_right, focus=1
    )
    root = compiler.compile_view(listing).drawable.children[0]
    (band,) = [d.bounds for d in root.walk() if isinstance(d, DrawableRectangle)]
    (text,) = [d.bounds for d in root.walk() if isinstance(d, DrawableText)]
    assert band.x == root.bounds.x < text.x
    assert band.width == root.bounds.width > text.width
    assert band.y == text.y
    assert band.height == text.height


def test_authored_mark_keys_cannot_collide_with_generated_bands(compiler):
    versions = CodeEvolution(
        ("a", [CodeLine("x", key="k")]),
        (
            "b",
            [
                CodeLine(
                    "y",
                    key="k",
                    marks=(
                        CodeMark("edited", "evolution:1:k"),
                        CodeMark("focus", "evolution:focus"),
                    ),
                )
            ],
        ),
    )
    before, after = (versions.at(v, focus=1) for v in ("a", "b"))
    assert before.lines[0].marks[-1] == after.lines[0].marks[-1]
    assert len(set(after.lines[0].marks)) == 4
    compiler.compile_view(after)


def test_version_formatting_measures_all_wrapped_peers_once():
    from deckkit import Compiler
    from deckkit.themes import ClarityTheme

    compiler = Compiler(ClarityTheme())
    versions = CodeEvolution.from_text(("short", "x"), ("long", "f(first, second)"))
    applied = []

    def layout(name, formatting):
        applied.append(name)
        return (
            formatting.soft_breaks("second", align_after="(")
            if name == "long"
            else formatting
        )

    formatted = versions.formatted(layout)

    def measure(name, axes=None):
        listing = formatted.at(name, axes=axes, focus=1).frame(width=pt(130))
        inspected = compiler.compile_view(listing, inspect=True)
        return inspected.layout.find(view_type=Code).bounds

    left, right = measure("short", "both"), measure("long", "both")
    assert left.width == right.width <= pt(130)
    assert (
        measure("short").height < measure("long").height == left.height == right.height
    )
    assert applied == ["short", "long"]
    assert versions.changes("long") == formatted.changes("long")


def test_evolution_reserves_space_for_version_specific_range_typography(compiler):
    from deckkit.fonts import Font
    from deckkit.themes import SpanStyle, Typography

    versions = CodeEvolution.from_text(("before", "x"), ("after", "y"))
    style = SpanStyle(font=Typography(Font("Source Code Pro"), pt(64)))
    formatted = versions.formatted(
        lambda name, listing: listing.style("y", style) if name == "after" else listing
    )

    def size(versions, name):
        return (
            compiler.compile_view(versions.at(name, axes="both"))
            .drawable.children[0]
            .bounds.width
        )

    assert (
        size(formatted, "before") == size(formatted, "after") > size(versions, "before")
    )
    with pytest.raises(TypeError, match="before"):
        versions.formatted(lambda name, listing: None)
    with pytest.raises(TypeError, match="CodeFormat"):
        versions.formatted(lambda name, listing: Code("new"))


def test_formatting_preserves_document_identity_and_reports_the_failing_version():
    from deckkit.views import CodeDocument, CodeFormat

    versions = CodeEvolution.from_text(("one", "print(x)"), ("two", "print(y)"))
    with pytest.raises(ValueError, match="two.*'x'"):
        versions.formatted(lambda _, fmt: fmt.soft_breaks("x"))
    with pytest.raises(TypeError, match="one.*SpanStyle") as problem:
        versions.formatted(lambda _, fmt: fmt.style("print", None))
    assert isinstance(problem.value.__cause__, TypeError)
    with pytest.raises(ValueError, match="one.*document"):
        versions.formatted(lambda _, fmt: CodeFormat(CodeDocument.from_text("z")))
    with pytest.raises(TypeError, match="CodeDocument"):
        CodeFormat("x")


def test_formatted_code_reuses_resolved_selections_and_keeps_line_keys(compiler):
    from deckkit.themes import SpanStyle
    from deckkit.views import CodeDocument, CodeFormat, CodeSelection

    doc = CodeDocument((CodeLine("return one + two", key="result"),))
    style = SpanStyle(text_role="value")
    versions = (
        CodeEvolution(("only", doc))
        .formatted(lambda _, fmt: fmt.soft_breaks("two"))
        .formatted(
            lambda _, fmt: fmt.style(CodeSelection.within("result", "one"), style)
        )
    )
    single = CodeFormat(doc).soft_breaks("two").style("one", style)
    for view in (versions.at("only", focus="one"), Code(single)):
        assert view.lines[0].key == "result"
        inspected = compiler.compile_view(view, inspect=True)
        assert [s.text for s in inspected.layout.font_samples(text_role="value")] == [
            "one"
        ]
