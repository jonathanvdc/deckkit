"""Exercise the examples readers copy from the README and guides."""

from pathlib import Path
from shutil import which
from xml.etree import ElementTree

import pytest
from pptx import Presentation

from deckkit import Deck
from deckkit.backends import svg
from deckkit.drawables import DrawableText
from deckkit.units import pt
from deckkit.views.slides import TitledSlide
from examples._docs import run_examples
from examples.showcase import Quickstart, timing_chart

ROOT = Path(__file__).resolve().parents[1]


def apply_readme_diff(tmp_path, section):
    """Apply the first diff in a section to its preceding Python example."""
    source = (ROOT / "README.md").read_text(encoding="utf-8")
    start = source.index(section)
    example, diff = source[start:].split("```diff\n", 1)
    lines = diff.split("```", 1)[0].splitlines(keepends=True)
    before = "".join(line[1:] for line in lines if line.startswith((" ", "-")))
    after = "".join(line[1:] for line in lines if line.startswith((" ", "+")))
    assert example.count(before) == 1
    edited = tmp_path / "edited.md"
    edited.write_text(example.replace(before, after), encoding="utf-8")
    return edited


def test_readme_edit_moves_chart_down_one_line(tmp_path):
    def positions(path):
        result = run_examples(path, first_in="")["result"]
        chart = timing_chart().frame(height=pt(132))
        card = result(chart, "−26%").frame(width=pt(390))
        deck = Deck([TitledSlide("Compiler benchmark", card)])
        nodes = deck.compile().slides[0].initial.drawable.walk()
        return {
            node.text: node.bounds for node in nodes if isinstance(node, DrawableText)
        }

    before = positions(ROOT / "README.md")
    after = positions(apply_readme_diff(tmp_path, "# DeckKit"))
    line = before["Compile time"].height
    assert after["Compile time across every module in the benchmark"].height == 2 * line
    shift = after["Parse"].y - before["Parse"].y
    assert shift.points == pytest.approx(line.points)


@pytest.mark.parametrize("grid", [False, True], ids=["row", "grid"])
def test_readme_matches_showcase(tmp_path, monkeypatch, grid):
    monkeypatch.chdir(tmp_path)
    title = "Build your first deck"
    path = apply_readme_diff(tmp_path, f"## {title}") if grid else ROOT / "README.md"
    scope = run_examples(path, first_in=title)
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
        assert artwork(scope["slide"], width) == artwork(Quickstart(grid=grid), width)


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
