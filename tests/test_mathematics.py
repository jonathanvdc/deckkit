"""Exercise the public math example, including its teaching notes and builds."""

from xml.etree import ElementTree as ET
from zipfile import ZipFile

from deckkit.inspection import require_font
from examples.mathematics import main, mathematics_deck


def test_showcase_has_stable_equation_bounds_and_a_measured_callout():
    report = mathematics_deck().inspect()
    assert not report.diagnostics
    assert [len(s.states) for s in report.slides] == [1, 3, 1, 3, 1, 1, 1, 3]
    assert not report.check(
        require_font(text_role="math", family="STIX Two Math"),
        require_font(text_role="code", fixed_pitch=True),
    )
    assert all(scene.layout.font_samples(text_role="math") for scene in report.scenes())
    expand = report.slide("expand")
    assert len({state.layout.find(key="area").bounds for state in expand.states}) == 1
    root = report.slide("roots").state().layout.find(key="formula")
    disc = root.anchor("discriminant")
    assert disc.visible and disc.bounds.width < root.bounds.width


def test_showcase_exports_equations_every_step_and_a_static_handout(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    main()
    output = tmp_path / "output"
    svgs = sorted((output / "mathematics-states").glob("*.svg"))
    assert len(svgs) == 14
    for file in svgs:
        root = ET.parse(file)
        assert root.find(".//{*}image") is None
        assert root.find(".//{*}g[@role='math']").get("aria-label")

    for suffix, count in [("", 8), ("-handout", 14)]:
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
