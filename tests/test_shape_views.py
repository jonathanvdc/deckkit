from dataclasses import dataclass
from xml.etree import ElementTree as ET

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE, MSO_SHAPE_TYPE

from deckkit import CompiledDeck
from deckkit.animation import Animation, EffectKind, SlideTimeline
from deckkit.backends import pptx, svg
from deckkit.backends.pptx_animation import PptxBehaviorKind, plan_slide
from deckkit.canvas import MoveTo, QuadraticTo, Stroke
from deckkit.drawables import Bounds, DrawableEllipse, DrawableLine, DrawablePath
from deckkit.geometry import Point
from deckkit.themes import AccentColor, Color
from deckkit.units import pt
from deckkit.views import Ellipse, HStack, Line, Path, Rectangle, Slide, State


def test_layout_shapes_measure_and_export_as_native_geometry(compiler, tmp_path):
    stroke = Stroke(AccentColor, width=pt(2), dash=(pt(4), pt(2)))
    view = HStack(
        Ellipse(fill=None, stroke=stroke).frame(width=pt(18), height=pt(12)),
        Line(Point(pt(-4.25), pt(11)), Point(pt(25.75), pt(11)), stroke=stroke),
        Path(
            (
                MoveTo(Point(pt(-3.5), pt(4))),
                QuadraticTo(Point(pt(6.75), pt(-1.5)), Point(pt(10.25), pt(4))),
            )
        ),
        alignment="center",
        spacing=pt(5),
    ).with_token(AccentColor, AccentColor.set(Color("#123456")))
    compiled = compiler.compile_view(view)
    stack = compiled.drawable.children[0]
    oval, line, path = [
        node
        for node in stack.walk()
        if isinstance(node, (DrawableEllipse, DrawableLine, DrawablePath))
    ]
    assert oval.bounds == Bounds(pt(0), pt(0), pt(18), pt(12))
    assert line.bounds == Bounds(pt(23), pt(5), pt(30), pt(2))
    assert (line.start, line.end) == (Point(pt(23), pt(6)), Point(pt(53), pt(6)))
    assert path.bounds == Bounds(pt(58), pt(3.25), pt(13.75), pt(5.5))
    assert stack.bounds.width == pt(71.75)

    xml = ET.fromstring(svg.render(compiled.drawable))
    ellipse = xml.find(".//{*}ellipse")
    segment = xml.find(".//{*}line")
    curve = xml.find(".//{*}path")
    assert ellipse is not None and ellipse.get("fill") == "none"
    assert segment is not None and segment.get("stroke-dasharray") == "4.0 2.0"
    assert curve is not None and curve.get("d") == "M 58 8.75 Q 68.25 3.25 71.75 8.75"

    output = tmp_path / "shape-views.pptx"
    pptx.render(CompiledDeck.from_views(compiled), output)
    oval_shape, line_shape, path_shape = Presentation(output).slides[0].shapes
    assert oval_shape.auto_shape_type == MSO_SHAPE.OVAL
    assert str(oval_shape.line.color.rgb) == "123456"
    assert line_shape.shape_type == MSO_SHAPE_TYPE.LINE
    assert line_shape.line.width.pt == 2
    assert path_shape.shape_type == MSO_SHAPE_TYPE.FREEFORM
    assert (path_shape.left.pt, path_shape.top.pt) == (58, 3.25)
    assert (path_shape.width.pt, path_shape.height.pt) == (13.75, 5.5)
    assert path_shape.element.xpath(".//a:quadBezTo/a:pt/@x") == ["130175", "174625"]


def test_native_line_and_path_reflow_as_motion_effects(compiler, tmp_path):
    @dataclass(frozen=True)
    class Reflow(Slide):
        def timeline(self):
            return SlideTimeline.advance_through(State(width=50), State(width=75))

        def body(self, context):
            a = Point(pt(0), pt(0))
            b = Point(pt(20.5), pt(9.5))
            return HStack(
                Rectangle().frame(width=pt(context.state["width"]), height=pt(10)),
                Line(a, b).key("line").animation(Animation.smooth()),
                Path((MoveTo(a), QuadraticTo(Point(pt(4.2), pt(1.1)), b)))
                .key("path")
                .animation(Animation.smooth()),
            )

    compiled = compiler.compile_slide(Reflow())
    (build,) = compiled.animation.builds
    lowered = plan_slide(compiled).builds[0]
    shapes = [
        (effect, behavior)
        for effect, behavior in zip(build.effects, lowered.behaviors)
        if ":line:" in effect.identity or ":path:" in effect.identity
    ]
    assert len(shapes) == 2
    assert all(
        effect.kind is EffectKind.MOVE and behavior.kind is PptxBehaviorKind.MOTION
        for effect, behavior in shapes
    )
    output = tmp_path / "shape-reflow.pptx"
    pptx.render(CompiledDeck((compiled,)), output)
    (slide,) = Presentation(output).slides
    assert len(slide.element.xpath(".//p:animMotion")) == 2
