"""Exercise the public math example, including its teaching notes and builds."""

from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest

from deckkit.drawables import DrawableLine, DrawableMath, DrawableRectangle
from deckkit.inspection import require_font
from examples.mathematics import CLAY, GOLD, main, mathematics_deck

STATES = [1, 3, 1, 3, 2, 1, 3, 4]


@pytest.fixture(scope="module")
def report():
    return mathematics_deck().inspect()


def test_showcase_has_stable_equation_bounds_and_a_measured_callout(report):
    assert not report.diagnostics
    assert [len(s.states) for s in report.slides] == STATES
    assert not report.check(
        require_font(text_role="math", family="STIX Two Math"),
        require_font(text_role="code", fixed_pitch=True),
    )
    assert all(scene.layout.font_samples(text_role="math") for scene in report.scenes())
    expand = report.slide("expand")
    assert len({state.layout.find(key="area").bounds for state in expand.states}) == 1
    corners = [s.layout.find(key="area").anchor("corner").bounds for s in expand.states]
    assert corners[-1].x < corners[0].x
    assert len({b.y for b in corners}) == 1
    root = report.slide("roots").state().layout.find(key="formula")
    disc = root.anchor("discriminant")
    assert disc.visible and disc.bounds.width < root.bounds.width


def test_each_border_grows_around_the_previous_tiles(report):
    previous = {}
    for side, scene in enumerate(report.slide("borders").states, 3):
        tiles = {
            node.key: node.bounds
            for node in scene.layout.walk()
            if node.key and node.key.startswith("tile-")
        }
        assert len(tiles) == side**2
        assert previous.items() <= tiles.items()
        previous = tiles


def test_shear_displaces_the_top_edge_without_changing_its_length(report):
    scenes = report.slide("determinant").states
    tops = [
        scene.drawing.find(
            drawable_type=DrawableLine,
            within=scene.layout.find(key="shear"),
            where=lambda line: line.color == CLAY.hex,
        )
        for scene in scenes
    ]
    original = tops[0].bounds
    for scene, top, amount in zip(scenes, tops, [0, 0.25, 0.5]):
        assert top.bounds.width == original.width
        assert top.start.x == original.x + original.width * amount
        assert scene.layout.find(key="matrix").anchor("shift").visible


def test_displayed_upper_sums_match_the_drawn_rectangles(report):
    for n, scene in zip((4, 8, 16, 0), report.slide("integral").states):
        boxes = scene.drawing.find_all(
            drawable_type=DrawableRectangle,
            within=scene.layout.find(key="unit-square"),
            where=lambda box: box.color == GOLD.hex,
        )
        assert len(boxes) == n
        if n:
            side = sum(box.bounds.width.points for box in boxes)
            area = sum(
                box.bounds.width.points * box.bounds.height.points for box in boxes
            )
            assert any(
                formula.text.endswith(f"≈{area / side**2:.4f}")
                for formula in scene.drawing.find_all(drawable_type=DrawableMath)
            )
        else:
            assert scene.drawing.find(drawable_type=DrawableMath, text="=(1)/(3)")


def test_showcase_exports_equations_every_step_and_a_static_handout(tmp_path):
    output = tmp_path / "talk" / "output"
    main(["--output-dir", str(output)])
    svgs = sorted((output / "mathematics-states").glob("*.svg"))
    assert len(svgs) == sum(STATES)
    for file in svgs:
        root = ET.parse(file)
        assert root.find(".//{*}image") is None
        assert root.find(".//{*}g[@role='math']").get("aria-label")

    for suffix, count in [("", len(STATES)), ("-handout", sum(STATES))]:
        with ZipFile(output / f"mathematics{suffix}.pptx") as z:
            pres = ET.fromstring(z.read("ppt/presentation.xml"))
            assert len(pres.findall(".//{*}sldId")) == count
            assert not any(p.startswith("ppt/media/") for p in z.namelist())
            for n in range(1, count + 1):
                slide = ET.fromstring(z.read(f"ppt/slides/slide{n}.xml"))
                assert slide.find(".//{*}Choice//{*}oMath") is not None
                assert slide.find(".//{*}Fallback//{*}custGeom") is not None
                if suffix:
                    assert slide.find(".//{*}timing") is None
                else:
                    assert f"ppt/notesSlides/notesSlide{n}.xml" in z.namelist()
                    if n == 4:
                        assert slide.find(".//{*}animMotion") is not None
