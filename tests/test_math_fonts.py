from fontTools.ttLib import TTFont

from deckkit._bundled_fonts import STIX_MATH, DefaultFontResolver, is_bundled_face


def test_math_face_provides_scripts_variants_and_editable_embedding():
    face = DefaultFontResolver().resolve(STIX_MATH)
    assert is_bundled_face(face)
    with TTFont(face.path) as font:
        assert font["OS/2"].fsType == 0
        assert font["MATH"].table.MathConstants.ScriptPercentScaleDown == 70
        assert all(ord(c) in font.getBestCmap() for c in "𝑥ℎ∫∏∑√π")
