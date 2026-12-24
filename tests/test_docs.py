"""Exercise the examples readers copy from the README and guides."""

from pathlib import Path
from shutil import which
from xml.etree import ElementTree

import pytest
from pptx import Presentation

from deckkit import Deck
from deckkit.backends import svg
from deckkit.units import pt
from examples._docs import run_examples
from examples.showcase import Quickstart

ROOT = Path(__file__).resolve().parents[1]


def test_readme_matches_showcase(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    scope = run_examples(ROOT / "README.md")
    assert len(Presentation("metrics.pptx").slides) == 1

    def artwork(slide, width):
        deck = Deck([slide], theme=scope["deck"].theme, width=pt(width))
        root = ElementTree.fromstring(
            svg.render(deck.compile().slides[0].initial.drawable)
        )
        # The example and showcase use different slide classes in their view IDs.
        for group in root.iter("{http://www.w3.org/2000/svg}g"):
            group.attrib.pop("id", None)
        return ElementTree.tostring(root)

    for width in (960, 720):
        assert artwork(scope["slide"], width) == artwork(Quickstart(), width)


@pytest.mark.parametrize(
    "guide",
    [
        path
        for path in sorted((ROOT / "docs").glob("*.md"))
        if "```python" in path.read_text(encoding="utf-8")
    ],
    ids=lambda path: path.name,
)
def test_guide_examples(guide, tmp_path, monkeypatch, make_font):
    monkeypatch.chdir(tmp_path)
    skip = () if which("rsvg-convert") else ("Export PNG previews and animated GIFs",)
    scope = run_examples(guide, skip=skip)
    if guide.name == "themes-and-fonts.md":
        # Measure with a bundled face and embed a synthetic test face.
        measure = ROOT / "src/deckkit/_font_assets/SourceCodePro-Regular.ttf"
        scope["write_listing"](str(measure), make_font("Consolas"))
        assert len(Presentation("listing.pptx").slides) == 1
