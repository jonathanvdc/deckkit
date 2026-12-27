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
