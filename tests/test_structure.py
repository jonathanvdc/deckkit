import pytest

from deckkit import Deck
from deckkit.views import Slide


def test_keys_do_not_depend_on_slide_order_or_labels():
    first, last = Slide("A").key("start"), Slide("B").key("1")
    deck = Deck([first, last])
    assert deck.slide(1) is first
    assert deck.slide("1") is last
    assert deck[::-1].slide("start") is first
    assert deck[::-1].outline.slide("start").number == 2
    with pytest.raises(KeyError, match="missing"):
        deck[:1].slide("missing")


def test_slide_keys_must_be_nonempty_and_unique(compiler):
    with pytest.raises(ValueError, match="nonempty"):
        compiler.compile_slide(Slide("x").key(" "))
    with pytest.raises(ValueError, match="nonempty"):
        Deck([Slide("title").key("  ")])
    with pytest.raises(ValueError, match="Duplicate slide key"):
        Deck([Slide("a").key(1), Slide("b").key("1")])


def test_compiled_and_inspected_locations_follow_reordered_slides(compiler):
    from deckkit import CompiledDeck
    from deckkit.animation import SlideTimeline

    class Animated(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

    compiled = compiler.compile_deck(
        Deck([Animated("Walk").key("walk"), Slide("End").key("end")]), inspect=True
    )
    assert compiled.slide("walk").location == compiled.slide(1).states[-1].location
    assert compiled.inspect().slide("end").state().location.key == "end"
    expanded = compiled.expanding_steps()
    assert expanded.slide("end").location.number == 3
    assert expanded.slide("walk") is expanded.slide(1)
    assert expanded.slide(2).location.key is None
    assert expanded.slide(2).initial.step == 0
    reverse = CompiledDeck(reversed(compiled.slides))
    assert reverse.slide("walk").states[-1].location.number == 2
    assert compiled.slide("walk").location.number == 1


def test_export_accepts_keys_and_reports_the_physical_slide_on_error(tmp_path):
    deck = Deck([Slide("one"), Slide("two").key("target")])
    path = deck.write_svg(tmp_path / "target.svg", slide="target")
    assert "two" in path.read_text()
    with pytest.raises(IndexError, match="step 1 is out of range for slide 2"):
        deck.write_svg(path, slide="target", step=1)
    with pytest.raises(KeyError, match="missing"):
        deck.write_svg(path, slide="missing")


def test_sections_survive_reversal_partial_slices_and_expansion():
    from deckkit import Section
    from deckkit.animation import SlideTimeline

    class Animated(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

    deck = Deck(
        [
            Slide("Cover"),
            Section("Intro", [Animated("a").key("a"), Slide("b")], key="intro"),
            Section("Intro", [Slide("c")], key="closer"),
        ]
    )
    assert deck.outline.slide(1).section is None
    assert deck.outline.section("intro").slide_numbers == range(2, 4)
    assert deck.section("intro")[0] is deck.slide("a")
    assert deck[2:].outline.section("intro").slide_count == 1
    assert deck[::-1].outline.section("intro").number == 2
    assert deck.compile().outline == deck.outline
    expanded = deck.compile().expanding_steps()
    assert expanded.outline.section("intro").slide_numbers == range(2, 5)
    assert expanded.outline.section("closer").first_slide == 5


def test_empty_or_ambiguous_sections_are_rejected():
    from deckkit import Section

    with pytest.raises(ValueError, match="at least one"):
        Section("No slides", [])
    section = Section("S", [Slide("X")], key="s")
    with pytest.raises(ValueError, match="Duplicate section key"):
        Deck([section, section])


def test_authors_can_read_current_location_and_outline_without_leaking_state(compiler):
    from deckkit import Section
    from deckkit.drawables import DrawableText
    from deckkit.structure import CurrentOutline, CurrentSlide
    from deckkit.views import SectionNumber, Text, VStack
    from deckkit.views.slides import SectionSlide

    class Heading(Slide):
        def body(self, context):
            location = context.environment[CurrentSlide]
            outline = context.environment[CurrentOutline]
            return VStack(
                SectionNumber(),
                Text(
                    f"{location.number} of {len(outline.locations) if outline else '?'}"
                ),
            )

    def labels(view):
        return [n.text for n in view.drawable.walk() if isinstance(n, DrawableText)]

    deck = Deck(
        [
            Section("A", [SectionSlide("A"), Heading()]),
            Section("B", [Heading()]),
            Heading(),
        ]
    )
    compiled = compiler.compile_deck(deck)
    assert labels(compiled.slide(2).initial) == ["1", "2 of 4"]
    assert labels(compiled.slide(3).initial) == ["2", "3 of 4"]
    assert labels(compiled.slide(4).initial) == ["4 of 4"]
    assert labels(compiler.compile_view(Heading(), slide_number=7)) == ["7 of ?"]
    assert labels(compiler.compile_slide(Heading(), slide_number=8).initial) == [
        "8 of ?"
    ]


def test_attach_notes_by_key_or_number_without_rebuilding_the_authored_views():
    from deckkit import Section
    from deckkit.views.slides import TitledSlide

    original = Deck(
        [
            Section(
                "A",
                [
                    TitledSlide("First", "Example", notes="draft").key("first"),
                    Slide("B").key("second"),
                ],
            )
        ]
    )
    edited = original.with_notes({"first": None, 2: "More details"})
    assert edited.outline == original.outline
    assert original.slide("first").speaker_notes == "draft"
    assert edited.slide("first").speaker_notes is None
    assert edited.compile().slide("second").notes == "More details"
    with pytest.raises(ValueError, match="Multiple notes"):
        original.with_notes({"first": "one", 1: "two"})


def test_powerpoint_sections_use_real_slide_ids_and_survive_reordering(tmp_path):
    from pptx import Presentation

    from deckkit import Section

    def sections(deck, name):
        path = tmp_path / name
        deck.write_pptx(path)
        prs = Presentation(path)
        elems = prs._element.findall(
            "{http://schemas.openxmlformats.org/presentationml/2006/main}extLst/"
            "{http://schemas.openxmlformats.org/presentationml/2006/main}ext[@uri='{521415D9-36F7-43E2-AB2F-B90AF26B5E84}']/"
            "{http://schemas.microsoft.com/office/powerpoint/2010/main}sectionLst/"
            "{http://schemas.microsoft.com/office/powerpoint/2010/main}section"
        )
        ids = [int(e.get("id")) for section in elems for e in section[0]]
        if elems:
            assert ids == [slide.slide_id for slide in prs.slides]
        return [(e.get("name"), e.get("id"), len(e[0])) for e in elems]

    deck = Deck(
        [
            Slide("cover"),
            Section("A & B", [Slide("first"), Slide("second")], key="a"),
            Slide("end"),
        ]
    )
    first = sections(deck, "first.pptx")
    assert [(name, n) for name, _, n in first] == [
        ("Unsectioned", 1),
        ("A & B", 2),
        ("Unsectioned", 1),
    ]
    assert len({guid for _, guid, _ in first}) == 3
    assert sections(deck[1:], "second.pptx")[0] == first[1]
    assert sections(deck[:1], "none.pptx") == []


def test_static_packaging_resets_build_numbers_and_notes_are_keyword_only(compiler):
    from deckkit import CompiledDeck, CompiledSlide
    from deckkit.animation import SlideTimeline

    class Walk(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

    slide = compiler.compile_slide(Walk("body").key("walk"), inspect=True)
    deck = CompiledDeck.from_views(slide.state(1))
    assert deck.slide("walk").state().inspect().step == 0
    assert deck.inspect().slide("walk").state().step == 0
    assert slide.state(1).step == 1
    with pytest.raises(TypeError):
        CompiledSlide(slide.states, slide.animation, "internal")


def test_replacing_deck_settings_preserves_its_authored_sections():
    from dataclasses import replace

    from deckkit import Section
    from deckkit.units import pt

    deck = Deck([Section("A", [Slide("B").key("b")], key="a")])
    assert replace(deck, width=pt(400)).outline == deck.outline


def test_notes_keep_modifiers_on_slotted_slide_subclasses():
    import sys
    from dataclasses import dataclass

    if sys.version_info < (3, 10):
        pytest.skip("slots requires Python 3.10")

    @dataclass(frozen=True, slots=True)
    class Heading(Slide):
        title: str

        def content(self, context):
            return self.title

    s = Heading("A").key("a")
    deck = Deck([s]).with_notes({"a": "notes"})
    assert deck.slide("a").speaker_notes == "notes"


def test_step_enums_and_keys_are_shared_by_inspection_and_export(tmp_path):
    from deckkit.animation import StepEnum
    from deckkit.units import pt
    from deckkit.views import Text

    class Walk(StepEnum):
        OPEN = "open"
        END = "end"

    class Demo(Slide):
        def timeline(self):
            return Walk.timeline()

    report = Deck(
        [Demo(Text("large").frame(width=pt(2), height=pt(2))).key("example")]
    ).inspect()
    assert report.compiled.slide("example").state(Walk.END).step == 1
    diagnostics = report.diagnostics.filter(slide="example", step=Walk.END)
    assert diagnostics and diagnostics == report.diagnostics.filter(slide=1, step=1)
    assert report.write_svg(
        tmp_path / "demo.svg", slide="example", step=Walk.END
    ).exists()


def test_standalone_compilation_always_binds_both_location_tokens():
    from deckkit import Compiler
    from deckkit.structure import CurrentOutline, CurrentSlide
    from deckkit.themes import ClarityTheme

    class Empty(Slide):
        def __len__(self):
            return 0

        def content(self, context):
            assert context.environment[CurrentSlide].key == "empty"
            assert context.environment[CurrentOutline] is None
            return "empty"

    other = Deck([Slide("other")])
    compiler = Compiler(ClarityTheme(overrides={CurrentOutline: other.outline}))
    slide = Empty().key("empty")
    assert (
        compiler.compile_view(slide).location == compiler.compile_slide(slide).location
    )


def test_only_named_sections_can_be_joined_across_independent_compilations():
    from deckkit import CompiledDeck, Section

    def join(*parts):
        return CompiledDeck(tuple(s for part in parts for s in part.compile().slides))

    rows = [Slide("x"), Slide("y"), Slide("z")]
    named = Deck([Section("Same", rows, key="a")])
    assert join(named[:1], named[1:]).outline == named.outline
    unnamed = Deck([Section("Same", rows[:1]), Section("Same", rows[1:2])])
    assert join(unnamed[:1], unnamed[1:]).outline == unnamed.outline
    with pytest.raises(ValueError, match="Conflicting titles"):
        join(named, Deck([Section("Other", rows, key="a")]))
    with pytest.raises(ValueError, match="Duplicate section key"):
        join(named, unnamed, named)


def test_outline_rejects_inconsistent_section_extents():
    from deckkit.structure import DeckOutline, SectionInfo, SlideLocation

    with pytest.raises(ValueError, match="Inconsistent slide range"):
        DeckOutline((SlideLocation(1, section=SectionInfo("Test", "test", 1, 1, 2)),))


def test_implicit_and_explicit_sections_share_one_order_and_final_count():
    from deckkit import Section
    from deckkit.drawables import DrawableText
    from deckkit.variables import section_count
    from deckkit.views import SectionNumber, VStack
    from deckkit.views.slides import SectionSlide

    numbers = Slide(VStack(SectionNumber(), section_count.view(final=True)))
    deck = Deck(
        [
            SectionSlide("Opening").key("start"),
            numbers,
            Section("Topic", [SectionSlide("Topic"), numbers]),
            numbers,
        ]
    )
    assert deck.outline.section("start").slide_numbers == range(1, 3)
    assert deck.outline.sections[1].slide_numbers == range(3, 5)
    compiled = deck.compile()

    def labels(number):
        return [
            node.text
            for node in compiled.slide(number).initial.drawable.walk()
            if isinstance(node, DrawableText)
        ]

    assert labels(1) == ["01", "Opening"]
    assert labels(2) == ["1", "2"]
    assert labels(3) == ["02", "Topic"]
    assert labels(4) == ["2", "2"]
    assert labels(5) == ["2"]


def test_diagnostic_selection_and_failure_context_use_the_actual_address(compiler):
    from deckkit.inspection import Diagnostics
    from deckkit.views import State

    class Broken(Slide):
        def content(self, context):
            raise ValueError("oops")

    with pytest.raises(ValueError, match="Slide 6 .*act.*build step 3"):
        compiler.compile_view(Broken().key("act"), State(step=3), slide_number=6)
    for invalid in (True, 1.0):
        with pytest.raises(TypeError, match="Slide number"):
            Diagnostics(()).filter(slide=invalid)


def test_notes_preserve_implicit_openers_for_future_deck_extensions():
    from dataclasses import replace

    from deckkit.views.slides import SectionSlide

    deck = Deck([SectionSlide("Start").key("intro"), Slide("Body")])
    assert deck == deck.with_notes({})
    annotated = deck.with_notes({2: "notes"})
    extended = replace(annotated, entries=(*annotated.entries, Slide("End")))
    assert extended.outline.section("intro").slide_count == 3


def test_repeated_reindexing_keeps_anonymous_sections_intact():
    from deckkit import CompiledDeck, Section

    original = Deck([Section("Topic", [Slide(s) for s in "abc"])]).compile()
    reverse = CompiledDeck(reversed(original.slides))
    assert (
        reverse.outline
        == CompiledDeck(reverse.slides).outline
        == reverse.expanding_steps().outline
    )
    assert all(
        s.location.section is reverse.outline.sections[0] for s in reverse.slides
    )


def test_full_slice_keeps_open_sections_and_partial_slices_close_them():
    from deckkit import Section
    from deckkit.views.slides import SectionSlide

    deck = Deck([SectionSlide("Opening"), Slide("B"), Slide("C")])
    assert deck[:].entries == deck.entries
    assert isinstance(deck[1:].entries[0], Section)


def test_builtin_structure_variables_cannot_be_overridden_by_occurrences():
    from deckkit.variables import section_count, slide_count

    for counter in slide_count, section_count:
        with pytest.raises(ValueError, match="read-only"):
            counter.occurrence("inc")


def test_anonymous_sections_are_not_addressable_by_an_empty_key():
    from deckkit import Section
    from deckkit.structure import SectionInfo

    with pytest.raises(TypeError, match="strings"):
        Deck([Section("a", [Slide("A")])]).section(None)
    for invalid in (0, 1.0, True):
        with pytest.raises(ValueError, match="positive integers"):
            SectionInfo("a", None, 1, invalid, 1)


def test_invalid_xml_section_names_report_the_start_slide(tmp_path):
    from deckkit import Section

    deck = Deck([Slide("cover"), Section("Bad\vtitle", [Slide("a").key("start")])])
    with pytest.raises(ValueError, match="Slide 2 .*start"):
        deck.write_pptx(tmp_path / "bad.pptx")
