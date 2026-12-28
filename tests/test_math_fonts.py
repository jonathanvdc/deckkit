from fontTools.ttLib import TTFont

from deckkit._bundled_fonts import STIX_MATH, DefaultFontResolver, is_bundled_face


def test_math_face_provides_scripts_variants_and_editable_embedding():
    face = DefaultFontResolver().resolve(STIX_MATH)
    assert is_bundled_face(face)
    with TTFont(face.path) as font:
        assert font["OS/2"].fsType == 0
        assert font["MATH"].table.MathConstants.ScriptPercentScaleDown == 70
        assert all(ord(c) in font.getBestCmap() for c in "𝑥ℎ∫∏∑√π")


def test_math_variants_and_assemblies_increase_ink_height():
    from deckkit.math import Symbol
    from deckkit.math._font import MathMetrics
    from deckkit.math.notation import symbol_text

    face = DefaultFontResolver().resolve(STIX_MATH)
    metrics = MathMetrics(face, 20)
    assert symbol_text(Symbol("h")) == "ℎ"
    assert symbol_text(Symbol("π")) == "𝜋"
    assert symbol_text(Symbol("lim", "operator")) == "lim"
    for value in ("√", "(", "}"):
        assert metrics.vertical(value, 40).height >= 39
        tall = metrics.vertical(value, 140)
        assert tall.height >= 139
        assert len(tall.glyphs) > 1
