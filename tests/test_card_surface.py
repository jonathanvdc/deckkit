from dataclasses import replace

import pytest
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from deckkit import CompiledDeck
from deckkit.backends import pptx
from deckkit.canvas import Stroke
from deckkit.context import Environment
from deckkit.drawables import Bounds, DrawablePath, DrawableRectangle, DrawableText
from deckkit.effects import Shadow
from deckkit.themes import ClarityTheme, Color
from deckkit.units import pt
from deckkit.views import Edge, EdgeInsets, Rectangle, Text
from deckkit.views.semantic import Card
from examples.card_surfaces import BandedSurface, EdgeBand


def test_card_uses_themed_surface_appearance_at_padded_content_size(compiler, tmp_path):
    fill = Color("#EEEEEE")
    leading = Color("#C03050")
    top = Color("#3050C0")
    stroke = Stroke(Color("#343434"))
    shadow = Shadow.drop(radius=pt(4))
    calls = []

    def surface(style):
        calls.append(style)
        return BandedSurface(
            fill=style.background,
            corner_radius=style.corner_radius,
            stroke=style.stroke,
            shadow_style=style.shadow,
            bands=(
                EdgeBand(Edge.leading, leading, pt(4)),
                EdgeBand(Edge.top, top, pt(2)),
            ),
        )

    token = Card.style_token
    compiler.environment = Environment(
        ClarityTheme(
            overrides={
                token: token.derive(
                    lambda style: replace(
                        style,
                        background=fill,
                        stroke=stroke,
                        shadow=shadow,
                        surface=surface,
                    )
                )
            }
        )
    )
    card = Card(Text("Review the feedback and summarize the changes")).style(
        padding=EdgeInsets(leading=pt(16), top=pt(14), trailing=pt(8), bottom=pt(10)),
        corner_radius=pt(6),
    )
    compiled = compiler.compile_view(card.frame(width=pt(180)))
    assert calls == [Card.SurfaceStyle(fill, pt(6), stroke, shadow)]
    painted = [
        node
        for node in compiled.drawable.walk()
        if isinstance(node, (DrawableRectangle, DrawablePath, DrawableText))
    ]
    base, leading_band, top_band, border, label = painted
    assert label.bounds.x == pt(16)
    assert label.bounds.y == pt(14)
    assert len(label.metrics.lines) > 1
    assert base.bounds == Bounds(pt(0), pt(0), pt(180), label.bounds.height + pt(24))
    assert leading_band.fill == leading.hex
    assert leading_band.bounds.x == pt(0)
    assert leading_band.bounds.width == pt(4)
    assert pt(0) < leading_band.bounds.y < pt(6)
    assert (leading_band.bounds.height + leading_band.bounds.y * 2).points == (
        pytest.approx(base.bounds.height.points)
    )
    assert top_band.fill == top.hex
    assert top_band.bounds.height == pt(2)
    assert border.bounds == base.bounds
    assert border.stroke == stroke.style.hex
    assert border.fill_opacity == 0
    assert [node for node in painted if node.metadata.shadow is not None] == [base]

    path = tmp_path / "card.pptx"
    pptx.render(CompiledDeck.from_views(compiled), path)
    shapes = Presentation(path).slides[0].shapes
    assert shapes[1].shape_type == shapes[2].shape_type == MSO_SHAPE_TYPE.FREEFORM
    assert (
        " ".join(shapes[-1].text.split())
        == "Review the feedback and summarize the changes"
    )


def test_card_surface_receives_size_without_setting_content_size(compiler):
    card = Card(Text("Review")).style(
        surface=lambda _: Rectangle().frame(height=pt(400)),
        padding=pt(10),
    )
    drawable = compiler.compile_view(card).drawable
    card_bounds = drawable.children[0].bounds
    label = next(node for node in drawable.walk() if isinstance(node, DrawableText))
    assert card_bounds.height == label.bounds.height + pt(20)


def test_card_surface_factory_must_return_a_view(compiler):
    with pytest.raises(TypeError, match="Card.Style.surface must return a View"):
        compiler.compile_view(Card(Text("Review")).style(surface=lambda _: None))
