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
