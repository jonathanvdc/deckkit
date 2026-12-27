from dataclasses import replace
from io import BytesIO
from shutil import which
from xml.etree import ElementTree

import pytest
from PIL import Image as PILImage
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from deckkit import CompiledDeck, Deck
from deckkit.animation import SlideTimeline, Transition
from deckkit.backends import pptx, svg
from deckkit.canvas import CanvasScene, Rect
from deckkit.drawables import Bounds, DrawableRectangle
from deckkit.effects import Shadow, ShadowFallback
from deckkit.geometry import RelativePoint
from deckkit.themes import AccentColor, ClarityTheme, Color, DesignToken, SpanStyle
from deckkit.units import pt
from deckkit.views import (
    Canvas,
    Image,
    Rectangle,
    Slide,
    Text,
    TextLine,
    TextSpan,
    VStack,
    ZStack,
)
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


def test_clipped_effect_preserves_the_visible_source_anchor(compiler, tmp_path):
    shape_bounds = Bounds(pt(3), pt(7), pt(30), pt(20))
    crop = Bounds(pt(0), pt(0), pt(32), pt(30))

    def draw(context, size):
        return CanvasScene(
            Rect(shape_bounds, key="tile", shadow=LIFT),
            anchors={"source": shape_bounds},
            clip=crop,
        )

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
    anchors = draw(None, None).anchors
    assert anchors["tile"] == shape_bounds.intersection(crop)
    assert anchors["source"] == shape_bounds
    with pytest.raises(ValueError, match="shadow_fallback=ShadowFallback.RASTERIZE"):
        pptx.render(CompiledDeck.from_views(result), tmp_path / "clipped.pptx")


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


def test_late_shapes_keep_drawing_order_in_editable_group(compiler, tmp_path):
    class LayeredSlide(Slide):
        def timeline(self):
            return SlideTimeline.steps(3)

        def body(self, context):
            step = context.state["step"]
            return ZStack(
                Text("Back").key("back"),
                Text("Late").key("late") if step == 2 else None,
                Text("Before" if step == 0 else "After").key("changing"),
                Text("Front").key("front"),
            ).grouped()

    path = tmp_path / "layers.pptx"
    pptx.render(CompiledDeck((compiler.compile_slide(LayeredSlide()),)), path)
    (group,) = Presentation(path).slides[0].shapes
    assert [shape.text for shape in group.shapes] == [
        "Back",
        "Late",
        "Before",
        "After",
        "Front",
    ]


def test_incoming_foreground_stays_above_outgoing_background(compiler, tmp_path):
    class OverlaySlide(Slide):
        def timeline(self):
            return SlideTimeline.steps(4)

        def body(self, context):
            step = context.state["step"]
            background = Text("Background").key("back").transition(Transition.fade())
            foreground = Text("Foreground").key("front").transition(Transition.fade())
            return ZStack(
                background if step in (1, 3) else None,
                foreground if step >= 2 else None,
                Text("Anchor").key("anchor") if step != 1 else None,
            ).grouped()

    path = tmp_path / "overlay.pptx"
    pptx.render(CompiledDeck((compiler.compile_slide(OverlaySlide()),)), path)
    slide = Presentation(path).slides[0]
    (group,) = slide.shapes
    assert [shape.text for shape in group.shapes] == [
        "Background",
        "Background",
        "Foreground",
        "Anchor",
        "Anchor",
    ]
    assert [
        (effect.get("transition"), int(effect.find(".//{*}spTgt").attrib["spid"]))
        for effect in slide.element.xpath(".//p:animEffect")
    ] == [
        ("in", group.shapes[0].shape_id),
        ("out", group.shapes[0].shape_id),
        ("in", group.shapes[2].shape_id),
        ("in", group.shapes[1].shape_id),
    ]


def test_conflicting_layer_orders_keep_per_build_placement(compiler, tmp_path):
    class LayerSwap(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            first, second = Text("A").key("a"), Text("B").key("b")
            if context.state["step"]:
                return ZStack(second, Text("New").key("new"), first)
            return ZStack(first, second)

    path = tmp_path / "layer-swap.pptx"
    pptx.render(CompiledDeck((compiler.compile_slide(LayerSwap()),)), path)
    assert [shape.text for shape in Presentation(path).slides[0].shapes] == [
        "B",  # New foreground order requires a second version of B.
        "New",
        "A",
        "B",
    ]


def test_composite_shadow_keeps_native_group_and_independent_child_fades(
    compiler, tmp_path
):
    compiled = compiler.compile_slide(ShadowedBadgeSlide())
    frame = ElementTree.fromstring(svg.render(compiled.states[1].drawable))
    (effect,) = frame.findall(".//{*}g[@filter]")
    assert effect.get("data-deckkit-group") == "true"
    assert len(effect.findall(".//{*}rect")) == 2
    assert effect.find(".//{*}text").text == "Live"
    path = tmp_path / "shadowed-group.pptx"
    pptx.render(CompiledDeck((compiled,)), path)
    slide = Presentation(path).slides[0]
    group, sibling = slide.shapes
    assert group.name == "card"
    assert group.element.xpath("./p:grpSpPr/a:effectLst/a:outerShdw")
    surface, badge_background, badge_label = group.shapes
    assert not surface.element.xpath(".//a:outerShdw")
    assert sibling.text == "Following sibling"
    assert badge_label.text == "Live"
    assert {
        int(target)
        for target in slide._element.xpath(
            ".//p:animEffect/p:cBhvr/p:tgtEl/p:spTgt/@spid"
        )
    } == {badge_background.shape_id, badge_label.shape_id}


def test_text_and_images_receive_native_effects_on_the_editable_objects(
    compiler, tmp_path
):
    asset = tmp_path / "picture.png"
    picture = PILImage.new("RGBA", (80, 40))
    picture.paste("#00675B", (6, 8, 74, 32))
    picture.save(asset)
    layout = VStack(
        Text("Plain text").shadow(LIFT),
        Text(
            TextLine(
                "Rich ", TextSpan("text", style=SpanStyle(foreground=Color("#673500")))
            )
        ).shadow(LIFT),
        Image(str(asset), fit="cover").frame(width=pt(40), height=pt(40)).shadow(LIFT),
    )
    path = tmp_path / "text-and-picture.pptx"
    pptx.render(CompiledDeck.from_views(compiler.compile_view(layout)), path)
    plain, rich, photo = Presentation(path).slides[0].shapes
    for shape, expected in ((plain, "Plain text"), (rich, "Rich text")):
        assert shape.text == expected
        runs = shape.element.xpath(".//a:r/a:rPr")
        assert runs
        assert len(shape.element.xpath(".//a:rPr/a:effectLst/a:outerShdw")) == len(runs)
        assert not shape.element.xpath("./p:spPr/a:effectLst")
    assert photo.shape_type == MSO_SHAPE_TYPE.PICTURE
    assert photo.image.blob == asset.read_bytes()
    assert photo.crop_left == pytest.approx(0.25)
    assert photo.element.xpath("./p:spPr/a:effectLst/a:outerShdw")


def test_a_single_native_shadow_covers_text_and_highlights(compiler, tmp_path):
    view = Text(TextLine("Highlight", background_style=Color("#F9E5AB"))).shadow(LIFT)
    path = tmp_path / "highlight.pptx"
    pptx.render(CompiledDeck.from_views(compiler.compile_view(view)), path)
    (group,) = Presentation(path).slides[0].shapes
    assert group.shape_type == MSO_SHAPE_TYPE.GROUP
    rectangle, label = group.shapes
    assert rectangle.shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE
    assert label.text == "Highlight"
    assert len(group.element.xpath(".//a:outerShdw")) == 1
    assert group.element.xpath("./p:grpSpPr/a:effectLst/a:outerShdw")


def test_changing_a_native_group_shadow_switches_editable_group_versions(
    compiler, tmp_path
):
    class ChangingShadow(Slide):
        def timeline(self):
            return SlideTimeline.steps(3)

        def body(self, context):
            card = ZStack(
                Rectangle(fill=Color("#F1F6F3")),
                Text("Group").padding(pt(15)),
            )
            if context.state["step"] == 1:
                card = card.shadow(LIFT)
            return card.key("changing")

    path = tmp_path / "changing.pptx"
    pptx.render(CompiledDeck((compiler.compile_slide(ChangingShadow()),)), path)
    slide = Presentation(path).slides[0]
    plain, shadowed = slide.shapes
    assert not plain.element.xpath("./p:grpSpPr/a:effectLst/a:outerShdw")
    assert shadowed.element.xpath("./p:grpSpPr/a:effectLst/a:outerShdw")
    for group in (plain, shadowed):
        assert all(shape.text == "Group" for shape in group.shapes if shape.text)
        visibility = [
            change.find(".//{*}strVal").attrib["val"]
            for change in slide._element.xpath(".//p:set")
            if change.find(".//{*}spTgt").attrib["spid"] == str(group.shape_id)
        ]
        assert visibility == (
            ["hidden", "visible"] if group is plain else ["visible", "hidden"]
        )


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
    assert not group.element.xpath(".//a:outerShdw")
    pictures = [
        shape for shape in group.shapes if shape.shape_type == MSO_SHAPE_TYPE.PICTURE
    ]
    assert len(pictures) == 3
    assert group.shapes[3].shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE
    assert [
        shape.text for shape in group.shapes if shape.has_text_frame and shape.text
    ] == ["Live"]
    with (
        PILImage.open(BytesIO(pictures[0].image.blob)) as before,
        PILImage.open(BytesIO(pictures[1].image.blob)) as after,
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


def test_custom_wrapper_can_forward_shadow_without_engine_registration(compiler):
    from deckkit.layout import LayoutPlan
    from deckkit.views import LayoutView

    class Wrapper(LayoutView):
        def resolve_layout(self, lookup):
            return self

        def measure(self, proposal, children, context):
            (child,) = children
            return LayoutPlan.wrapping(child.measure(proposal).place())

    root = compiler.compile_view(Wrapper(Rectangle()).shadow(LIFT)).drawable.children[0]
    assert root.metadata.shadow is None
    assert root.children[0].metadata.shadow is not None


@pytest.mark.parametrize(
    ("orders", "groups"),
    [
        (("AB", "BA", "AB"), "AB"),
        (("BAC", "CAB"), "BC"),
        (("ABC", "BC", "BCA"), "A"),
    ],
)
def test_swapping_native_groups_preserves_editable_layers(
    compiler, tmp_path, orders, groups
):
    class Swap(Slide):
        def timeline(self):
            return SlideTimeline.steps(len(orders))

        def body(self, context):
            def layer(k):
                label = Text(k).key(f"label{k}")
                return ZStack(label).grouped().key(k) if k in groups else label

            return ZStack(*(layer(k) for k in orders[context.state["step"]]))

    output = tmp_path / "groups.pptx"
    pptx.render(
        CompiledDeck((compiler.compile_slide(Swap()),)), output, shape_names="identity"
    )
    page = Presentation(output).slides[0]
    labels = []
    for shape in page.shapes:
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
            (label,) = shape.shapes
            assert label.text in groups
        else:
            label = shape
            assert label.text not in groups
        labels.append(label)
    # Each group keeps an editable child. Replay PowerPoint visibility sets
    # to check paint order without assuming which sibling was reissued.
    visible = {s.shape_id for s in labels if "#build-" not in s.name}
    clicks = page.element.xpath('.//p:cTn[@nodeType="mainSeq"]/p:childTnLst/p:par')
    assert len(clicks) == len(orders) - 1
    for step, order in enumerate(orders):
        if step:
            for change in clicks[step - 1].findall(".//{*}set"):
                target = int(change.find(".//{*}spTgt").get("spid"))
                if change.find(".//{*}strVal").get("val") == "visible":
                    visible.add(target)
                else:
                    visible.discard(target)
        assert "".join(s.text for s in labels if s.shape_id in visible) == order


def test_layer_swap_survives_a_superseded_content_update(compiler, tmp_path):
    from deckkit.animation import Animation, TimelineStep, WithPrevious
    from deckkit.views import State

    class Status(Slide):
        def timeline(self):
            return SlideTimeline(
                State(step=0),
                (
                    TimelineStep(
                        State(step=1), animation=Animation.discrete(delay=0.5)
                    ),
                    TimelineStep(State(step=2), WithPrevious(0.1)),
                ),
            )

        def body(self, context):
            step = context.state["step"]
            a = Text("Foreground").key("a")
            b = Text("Loading" if step == 1 else "Background").key("b")
            return ZStack(a, b) if step < 2 else ZStack(b, a)

    output = tmp_path / "layers.pptx"
    pptx.render(CompiledDeck((compiler.compile_slide(Status()),)), output)
    page = Presentation(output).slides[0]
    assert [s.text for s in page.shapes] == ["Background", "Foreground", "Background"]
    assert page.element.xpath(".//p:cTn[@grpId]/@presetClass") == ["exit", "entr"]
