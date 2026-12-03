from dataclasses import replace
from io import BytesIO
from shutil import which
from xml.etree import ElementTree

import pytest
from PIL import Image
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from deckkit import CompiledDeck, Deck
from deckkit.animation import SlideTimeline, Transition
from deckkit.backends import pptx, svg
from deckkit.canvas import CanvasScene, Rect
from deckkit.drawables import Bounds, DrawableRectangle
from deckkit.effects import Shadow, ShadowFallback
from deckkit.geometry import RelativePoint
from deckkit.themes import AccentColor, ClarityTheme, Color, DesignToken
from deckkit.units import pt
from deckkit.views import Canvas, Rectangle, Slide, Text, VStack, ZStack
from deckkit.views.semantic import Card

LIFT = Shadow.drop(radius=pt(4), x=pt(-3), y=pt(4), color=AccentColor, opacity=0.4)


def test_theme_shadow_on_card_surface_preserves_size_and_exports_natively(
    compiler, tmp_path
):
    token = DesignToken("test.shadow", lambda _: LIFT)
    color = Color("#123456")
    base = Card(Text("Headline"))
    styled = base.with_tokens(
        {
            AccentColor: AccentColor.set(color),
            Card.style_token: Card.style_token.derive(
                lambda style: replace(style, shadow=token)
            ),
        }
    )
    original = compiler.compile_view(base)
    result = compiler.compile_view(styled)
    assert original.drawable.children[0].bounds == result.drawable.children[0].bounds
    shadowed = [node for node in result.drawable.walk() if node.metadata.shadow]
    assert len(shadowed) == 1
    assert isinstance(shadowed[0], DrawableRectangle)
    assert shadowed[0].metadata.shadow.color == color.hex

    path = tmp_path / "native.pptx"
    pptx.render(CompiledDeck.from_views(result), path)
    surface, text = Presentation(path).slides[0].shapes
    assert text.text == "Headline"
    assert not text.element.xpath(".//a:outerShdw")
    (shadow,) = surface.element.xpath("./p:spPr/a:effectLst/a:outerShdw")
    assert shadow.get("dist") == str(5 * 12700)
    assert shadow.get("blurRad") == str(4 * 12700)
    assert surface.element.xpath(".//a:outerShdw/a:srgbClr/@val") == ["123456"]
    assert surface.element.xpath(".//a:outerShdw//a:alpha/@val") == ["40000"]


def test_canvas_effect_is_clipped_and_preserves_the_source_anchor(compiler):
    shape_bounds = Bounds(pt(3), pt(7), pt(30), pt(20))
    crop = Bounds(pt(0), pt(0), pt(32), pt(30))

    def draw(context, size):
        return CanvasScene(Rect(shape_bounds, key="tile", shadow=LIFT), clip=crop)

    view = Canvas(draw).frame(width=pt(60), height=pt(40))
    result = compiler.compile_view(view)
    tree = ElementTree.fromstring(svg.render(result.drawable))
    group = next(
        node
        for node in tree.findall(".//{*}g")
        if node.get("id", "").endswith("/key:tile")
    )
    assert group.get("clip-path")
    assert group.find("./{*}g").get("filter")
    (filter_,) = tree.findall(".//{*}filter")
    assert filter_.find("./{*}feGaussianBlur").get("in") == "SourceAlpha"
    assert filter_.find("./{*}feOffset").get("dx") == "-3.0"
    assert draw(None, None).anchors["tile"] == shape_bounds


class BadgeSlide(Slide):
    group_shadow = False

    def timeline(self):
        return SlideTimeline.steps(3)

    def body(self, context):
        step = context.state["step"]
        surface = (
            Rectangle(fill=Color("#DCE8E4"), corner_radius=pt(10))
            .frame(width=pt(130), height=pt(70))
            .key("surface")
        )
        badge = (
            Text("Live")
            .foreground_style(Color("#FFFFFF"))
            .padding(pt(4))
            .background(Rectangle(fill=Color("#00675B")))
            .offset(x=pt(105), y=pt(-10))
            .key("badge")
            .hidden(when=step == 0)
            .transition(Transition.fade())
        )
        card = ZStack(surface, badge, alignment=RelativePoint.top_left)
        if self.group_shadow:
            card = card.shadow(LIFT)
        card = card.grouped().key("card").offset(x=pt(42 if step < 2 else 72), y=pt(42))
        return VStack(card, Text("Following sibling"), spacing=pt(10))


class ShadowedBadgeSlide(BadgeSlide):
    group_shadow = True


def test_export_group_keeps_editable_children_and_their_build_targets(
    compiler, tmp_path
):
    result = compiler.compile_slide(BadgeSlide())
    path = tmp_path / "group.pptx"
    pptx.render(CompiledDeck((result,)), path)
    slide = Presentation(path).slides[0]
    group, sibling = slide.shapes
    assert group.name == "card"
    assert group.shape_type == MSO_SHAPE_TYPE.GROUP
    surface, badge_background, badge_label = group.shapes
    assert badge_label.text == "Live"
    assert sibling.text == "Following sibling"
    assert len({shape.shape_id for shape in (group, sibling, *group.shapes)}) == 5
    assert {
        int(identifier)
        for identifier in slide._element.xpath(
            ".//p:animEffect/p:cBhvr/p:tgtEl/p:spTgt/@spid"
        )
    } == {badge_background.shape_id, badge_label.shape_id}
    assert {
        int(identifier)
        for identifier in slide._element.xpath(
            ".//p:animMotion/p:cBhvr/p:tgtEl/p:spTgt/@spid"
        )
    } == {surface.shape_id, badge_background.shape_id, badge_label.shape_id}


def test_export_group_can_move_between_editable_parents(compiler, tmp_path):
    class RegroupedSlide(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            label = VStack(Text("Editable").key("label")).grouped().key("nested")
            step = context.state["step"]
            return ZStack(
                VStack(Text("Left"), label if step == 0 else None)
                .grouped()
                .key("left"),
                VStack(Text("Right"), label if step == 1 else None)
                .grouped()
                .key("right"),
            )

    path = tmp_path / "regrouped.pptx"
    pptx.render(CompiledDeck((compiler.compile_slide(RegroupedSlide()),)), path)
    slide = Presentation(path).slides[0]
    left, right = slide.shapes
    old, new = left.shapes[1].shapes[0], right.shapes[1].shapes[0]
    assert old.text == new.text == "Editable"
    assert old.shape_id != new.shape_id
    visibility = {
        (
            int(change.find(".//{*}spTgt").attrib["spid"]),
            change.find(".//{*}strVal").attrib["val"],
        )
        for change in slide._element.xpath(".//p:set")
    }
    assert (old.shape_id, "hidden") in visibility
    assert (new.shape_id, "visible") in visibility


def test_composite_shadow_is_one_svg_filter_and_pptx_requires_opt_in(
    compiler, tmp_path
):
    compiled = compiler.compile_slide(ShadowedBadgeSlide())
    frame = ElementTree.fromstring(svg.render(compiled.states[1].drawable))
    (effect,) = frame.findall(".//{*}g[@filter]")
    assert effect.get("data-deckkit-group") == "true"
    assert len(effect.findall(".//{*}rect")) == 2
    assert effect.find(".//{*}text").text == "Live"
    with pytest.raises(ValueError, match="shadow_fallback=ShadowFallback.RASTERIZE"):
        pptx.render(CompiledDeck((compiled,)), tmp_path / "unsupported.pptx")


@pytest.mark.skipif(which("rsvg-convert") is None, reason="librsvg is optional")
def test_rasterized_group_updates_shadow_only_at_build_boundaries(compiler, tmp_path):
    path = tmp_path / "snapshot.pptx"
    source = Deck([ShadowedBadgeSlide()], theme=ClarityTheme())
    source.write_pptx(
        path,
        font_resolver=compiler.font_resolver,
        shadow_fallback=ShadowFallback.RASTERIZE,
    )
    slide = Presentation(path).slides[0]
    group = slide.shapes[0]
    pictures = [
        shape for shape in group.shapes if shape.shape_type == MSO_SHAPE_TYPE.PICTURE
    ]
    assert len(pictures) == 3
    assert group.shapes[3].shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE
    assert [
        shape.text for shape in group.shapes if shape.has_text_frame and shape.text
    ] == ["Live"]
    with (
        Image.open(BytesIO(pictures[0].image.blob)) as before,
        Image.open(BytesIO(pictures[1].image.blob)) as after,
    ):
        assert before.mode == after.mode == "RGBA"
        assert after.width > before.width
        assert before.getchannel("A").getextrema()[0] == 0
    fades = {
        int(identifier)
        for identifier in slide._element.xpath(
            ".//p:animEffect/p:cBhvr/p:tgtEl/p:spTgt/@spid"
        )
    }
    assert fades and not fades.intersection(picture.shape_id for picture in pictures)
    visibility = {
        int(identifier)
        for identifier in slide._element.xpath(".//p:set/p:cBhvr/p:tgtEl/p:spTgt/@spid")
    }
    assert all(picture.shape_id in visibility for picture in pictures)
