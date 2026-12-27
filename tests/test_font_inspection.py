import pytest

from deckkit import Deck
from deckkit.inspection import LayoutSelector
from deckkit.views import Code, Slide, Text, VStack


def test_resolved_font_runs_are_scoped_visible_and_not_duplicated():
    deck = Deck(
        [
            Slide(
                VStack(
                    Text("Title"),
                    Code("print(42)").key("listing"),
                    Code("hidden").hidden(),
                    Text("    "),
                )
            )
        ]
    )
    scene = deck.inspect().slide(1).state()
    samples = scene.layout.font_samples()
    assert [sample.text for sample in samples] == ["Title", "print(42)"]
    selected = scene.layout.font_samples(view_type=Code)
    (sample,) = selected
    assert sample.resolved.fixed_pitch
    assert sample.resolved.family == sample.requested.family == "Source Code Pro"
    assert scene.layout.font_samples(LayoutSelector()) == samples
    assert scene.layout.find(key="listing").font_samples() == selected
    assert scene.at(sample).drawable_identity == sample.identity.component
    with pytest.raises(ValueError, match="belong"):
        deck.inspect().slide(1).state().at(sample)


def test_font_requirements_apply_in_every_selected_subtree():
    from deckkit.fonts import Font
    from deckkit.inspection import minimum_font_size, require_font
    from deckkit.themes import CodeTextStyle, Typography
    from deckkit.units import pt

    mono = Code("var")
    wrong = Code("oops").with_token(
        CodeTextStyle, Typography(Font("Source Sans 3"), pt(9))
    )
    scene = (
        Deck([Slide(VStack(Text("Caption"), mono, wrong))]).inspect().slide(1).state()
    )
    font = require_font(family="source code pro", fixed_pitch=True, view_type=Code)
    size = minimum_font_size(pt(11), LayoutSelector(view_type=Code))
    issue, small = scene.check(font, size)
    assert issue.code == "unexpected-font" and issue.details.text == "oops"
    assert issue.details.resolved.fixed_pitch is False
    assert issue.location == small.location and small.details.actual == pt(9)
    assert not scene.check(require_font(fixed_pitch=False, key="unused"))


def test_empty_or_ambiguous_font_checks_fail_at_declaration():
    from deckkit.inspection import require_font

    with pytest.raises(ValueError, match="Specify"):
        require_font()
    with pytest.raises(TypeError, match="either"):
        require_font(LayoutSelector(), family="Face", key="title")


def test_semantic_roles_identify_code_even_if_the_face_matches_prose():
    from deckkit.inspection import minimum_font_size, require_font
    from deckkit.themes import SpanStyle
    from deckkit.units import pt
    from deckkit.views import TextLine, TextSpan

    label = Text(
        TextLine("a", TextSpan("a", SpanStyle(text_role="code"))), flow="verbatim"
    ).key("claim")
    scene = (
        Deck(
            [
                Slide(
                    VStack(
                        label,
                        Text("x", text_role="code").opacity(0),
                        Code("hidden").hidden(),
                    )
                )
            ]
        )
        .inspect()
        .slide(1)
        .state()
    )
    (run,) = scene.layout.font_samples()
    assert run.text == "aa"
    (sample,) = scene.layout.font_samples(text_role="code")
    assert sample.text == "a" and sample.text_role == "code"
    assert scene.layout.font_samples(key="claim", text_role="code") == (sample,)
    assert scene.layout.font_samples(text_role="caption") == ()
    assert scene.at(sample).drawable_identity == sample.identity.component
    font, size = scene.check(
        require_font(text_role="code", fixed_pitch=True),
        minimum_font_size(pt(100), text_role="code"),
    )
    assert font.details is sample and size.location == font.location
    with pytest.raises(ValueError, match="role"):
        require_font(text_role="", family="Source Code Pro")
    with pytest.raises(ValueError, match="role"):
        scene.layout.font_samples(text_role=1)


@pytest.mark.parametrize("animated", [True, False])
def test_measured_roles_include_shifted_and_blank_indents_but_exclude_decorations(
    animated,
):
    from deckkit.fonts import Font
    from deckkit.inspection import require_font
    from deckkit.themes import SpanStyle
    from deckkit.views import TextRange

    view = (
        Code("\t  x\n  ", animate_lines=animated)
        .style(TextRange(0, 3), SpanStyle(face=Font("Source Sans 3")))
        .decorate("x", Text("Caption"))
    )
    scene = Deck([Slide(view)]).inspect().slide(1).state()
    samples = scene.layout.font_samples(text_role="code")
    assert [s.text for s in samples] == [" " * 6, "x", "  "]
    (issue,) = scene.check(require_font(text_role="code", fixed_pitch=True))
    assert issue.details is samples[0]


def test_role_fragments_after_fallback_include_only_the_affected_glyphs():
    from deckkit.fonts import Font
    from deckkit.inspection import require_font
    from deckkit.themes import CodeFont, SpanStyle

    view = (
        Text("before xƁ after")
        .font(fallback_fonts=(Font("Source Sans 3"),))
        .style("xƁ", SpanStyle(face=CodeFont, text_role="code"))
    )
    scene = Deck([Slide(view)]).inspect().slide(1).state()
    samples = scene.layout.font_samples(text_role="code")
    assert [s.text for s in samples] == ["x", "Ɓ"]
    (issue,) = scene.check(require_font(text_role="code", fixed_pitch=True))
    assert issue.details is samples[1]


def test_semantic_boundaries_do_not_create_visual_changes(compiler):
    from deckkit.animation import Animation, SlideTimeline
    from deckkit.themes import SpanStyle

    class Caption(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            label = Text("office").highlight("office")
            if context.state["step"]:
                label = label.style("ffi", SpanStyle(text_role="word"))
            return label.animation(Animation.smooth())

    compiled = compiler.compile_slide(Caption(), inspect=True)
    assert not compiled.animation.builds[0].effects
    a, b = compiled.states
    assert not a.layout.font_samples(text_role="word")
    assert [s.text for s in b.layout.font_samples(text_role="word")] == ["ffi"]


def test_code_roles_cover_highlighted_diff_sources_and_commands_not_gutters_or_prompts():
    from deckkit.views.semantic import Diff, Terminal, TerminalCommand

    diff = Diff.from_text("a()", "b()", language="python")
    session = Terminal(TerminalCommand("cd src\nls"), "result")
    scene = Deck([Slide(VStack(diff, session))]).inspect().slide(1).state()
    assert (
        "".join(s.text for s in scene.layout.font_samples(text_role="code"))
        == "a()b()cd srcls"
    )


def test_role_checks_identify_distinct_expectations_in_summary():
    from deckkit.inspection import require_font
    from deckkit.themes import SpanStyle

    view = Text("yesno", text_role="old").style("no", SpanStyle(text_role="new"))
    report = Deck([Slide(view)]).inspect()
    summary = report.check(
        *(require_font(text_role=role, fixed_pitch=True) for role in ("old", "new"))
    ).summary()
    assert "role 'old'" in summary and "role 'new'" in summary


def test_role_audit_keeps_proportional_separators_at_native_cell_wraps():
    from deckkit.fonts import Font
    from deckkit.inspection import require_font
    from deckkit.themes import CodeFont, SpanStyle
    from deckkit.units import pt
    from deckkit.views.semantic import Table, TableColumn

    label = (
        Text("hello gemm", text_role="code")
        .font(face=CodeFont)
        .style(" ", SpanStyle(face=Font("Source Sans 3")))
    )
    for width in [116, 240]:
        table = Table(
            ["x"],
            columns=[TableColumn("ID", str, width=pt(width), cell=lambda _: label)],
            pptx="native",
        )
        scene = Deck([Slide(table)]).inspect().slide(1).state()
        (issue,) = scene.check(require_font(text_role="code", fixed_pitch=True))
        assert issue.details.text == " "
        assert (
            "".join(s.text for s in scene.layout.font_samples(text_role="code"))
            == "hello gemm"
        )
