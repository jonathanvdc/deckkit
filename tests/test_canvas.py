from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest

from deckkit.annotations import Anchor, Annotated, Connector, Label
from deckkit.backends import pptx, svg
from deckkit.canvas import (
    ArcTo,
    CanvasItem,
    CanvasPathCommand,
    CanvasScene,
    CanvasText,
    ClosePath,
    CubicTo,
    Ellipse,
    Line,
    LineTo,
    MoveTo,
    Path,
    QuadraticTo,
    Rect,
    ResolvedPathCommand,
    Stroke,
)
from deckkit.compiler import CompiledDeck
from deckkit.drawables import (
    Bounds,
    DrawableConnector,
    DrawableEllipse,
    DrawableLine,
    DrawablePath,
    DrawableRectangle,
    DrawableText,
    PathClose,
    PathCubic,
    PathLine,
    PathMove,
    PathQuadratic,
)
from deckkit.fonts import Font
from deckkit.geometry import Point, RelativePoint
from deckkit.theme import AccentColor, Color, MutedColor, Typography
from deckkit.units import pt
from deckkit.views import Canvas, Text


def _point(x, y):
    return Point(pt(x), pt(y))


def test_canvas_renderer_receives_resolved_size_and_materializes_scene(compiler):
    observed = []

    def draw(context, size):
        observed.append(size)
        return CanvasScene(
            Rect(
                Bounds(pt(0), pt(0), size.width / 2, size.height),
                fill=AccentColor,
                stroke=Stroke(MutedColor, pt(2), (pt(4), pt(2))),
                key="bar",
            ),
            Line(
                _point(0, 0),
                Point(size.width, size.height),
                Stroke(Color("#112233"), pt(3)),
                key="rule",
            ),
            Ellipse(
                Bounds(size.width / 2, pt(10), pt(12), pt(8)),
                fill=None,
                stroke=Stroke(AccentColor, pt(1)),
                key="point",
            ),
            Path(
                (
                    MoveTo(_point(10, 60)),
                    LineTo(_point(30, 30)),
                    LineTo(_point(50, 60)),
                    ClosePath(),
                ),
                fill=MutedColor,
                stroke=None,
                key="area",
            ),
        )

    compiled = compiler.compile_view(Canvas(draw).frame(width=pt(120), height=pt(80)))
    canvas = compiled.drawable.children[0].children[0]

    assert observed[-1].width == pt(120)
    assert observed[-1].height == pt(80)
    assert [type(child) for child in canvas.children] == [
        DrawableRectangle,
        DrawableLine,
        DrawableEllipse,
        DrawablePath,
    ]
    assert [child.identity.rsplit("/", 1)[-1] for child in canvas.children] == [
        "key:bar",
        "key:rule",
        "key:point",
        "key:area",
    ]

    markup = svg.render(compiled.drawable)
    root = ET.fromstring(markup)
    namespace = {"svg": "http://www.w3.org/2000/svg"}
    assert len(root.findall(".//svg:ellipse", namespace)) == 1
    assert len(root.findall(".//svg:path", namespace)) == 1
    assert 'stroke-dasharray="4.0 2.0"' in markup
    assert f'fill="{compiler.environment[AccentColor].hex}"' in markup


def test_canvas_text_measures_aligns_and_exports_natively(compiler, tmp_path):
    from pptx import Presentation

    compiled = compiler.compile_view(
        Canvas(
            lambda context, size: (
                CanvasText(
                    "Axis label",
                    Point(size.width / 2, size.height),
                    color=AccentColor,
                    typography=Typography(
                        Font("Source Sans 3"), pt(20), line_height=pt(26)
                    ),
                    horizontal_alignment="center",
                    vertical_alignment="bottom",
                    key="label",
                ),
            )
        ).frame(width=pt(200), height=pt(80))
    )
    canvas = compiled.drawable.children[0].children[0]
    text = canvas.children[0]
    assert isinstance(text, DrawableText)
    assert text.bounds.x + text.bounds.width / 2 == pt(100)
    assert text.bounds.y + text.bounds.height == pt(80)
    assert text.bounds.height == pt(26)
    assert text.color == compiler.environment[AccentColor].hex
    assert ">Axis label<" in svg.render(compiled.drawable)

    output = tmp_path / "canvas-text.pptx"
    pptx.render(CompiledDeck.from_views(compiled), output)
    shape = Presentation(output).slides[0].shapes[0]
    assert shape.text == "Axis label"
    assert shape.left.pt == pytest.approx(text.content_bounds.x.points, abs=0.001)
    assert shape.width.pt > text.content_bounds.width.points + 10
    assert shape.text_frame.word_wrap is False


def test_canvas_text_rotates_around_its_center(compiler, tmp_path):
    from pptx import Presentation

    compiled = compiler.compile_view(
        Canvas(
            lambda context, size: (
                CanvasText(
                    "Vertical",
                    _point(50, 50),
                    horizontal_alignment="center",
                    vertical_alignment="center",
                    rotation=-90,
                ),
            )
        ).frame(width=pt(100), height=pt(100))
    )
    text = next(
        node for node in compiled.drawable.walk() if isinstance(node, DrawableText)
    )

    assert text.rotation == -90
    assert text.bounds.width.points == pytest.approx(text.content_bounds.height.points)
    assert 'transform="rotate(-90' in svg.render(compiled.drawable)

    output = tmp_path / "rotated-text.pptx"
    pptx.render(CompiledDeck.from_views(compiled), output)
    shape = Presentation(output).slides[0].shapes[0]
    assert shape.rotation == pytest.approx(270)
    # A -90° rotation places the left edge below the center. Widening the
    # shape must leave the original position of that edge in place.
    bounds = text.content_bounds
    growth = shape.width.pt - bounds.width.points
    assert growth > 0
    assert shape.left.pt + growth / 2 == pytest.approx(bounds.x.points, abs=0.001)
    assert shape.top.pt + growth / 2 == pytest.approx(bounds.y.points, abs=0.001)


def test_pptx_exports_plain_axis_aligned_lines_as_filled_rules(compiler, tmp_path):
    from pptx import Presentation

    view = Canvas(
        lambda context, size: (
            Line(_point(30, 10), _point(10, 10), Stroke(width=pt(2))),
            Line(_point(50, 30), _point(50, 10), Stroke(width=pt(4))),
        )
    ).frame(width=pt(80), height=pt(60))
    output = tmp_path / "rules.pptx"
    pptx.render(CompiledDeck.from_views(compiler.compile_view(view)), output)

    horizontal, vertical = Presentation(output).slides[0].shapes
    for shape, expected in (
        (horizontal, (10, 9, 20, 2)),
        (vertical, (48, 10, 4, 20)),
    ):
        assert shape.element.xpath(".//a:prstGeom/@prst") == ["rect"]
        assert (
            shape.left.pt,
            shape.top.pt,
            shape.width.pt,
            shape.height.pt,
        ) == expected


def test_canvas_bezier_paths_export_natively(compiler, tmp_path):
    compiled = compiler.compile_view(
        Canvas(
            lambda context, size: (
                Path(
                    (
                        MoveTo(_point(10, 50)),
                        QuadraticTo(_point(30, 10), _point(50, 50)),
                        CubicTo(
                            _point(65, 80),
                            _point(85, 20),
                            _point(100, 50),
                        ),
                    ),
                    key="curve",
                ),
            )
        ).frame(width=pt(120), height=pt(90))
    )
    markup = svg.render(compiled.drawable)
    assert "Q 30 10 50 50" in markup
    assert "C 65 80 85 20 100 50" in markup

    output = tmp_path / "canvas-curves.pptx"
    pptx.render(CompiledDeck.from_views(compiled), output)
    with ZipFile(output) as archive:
        slide_xml = archive.read("ppt/slides/slide1.xml")
    assert b"quadBezTo" in slide_xml
    assert b"cubicBezTo" in slide_xml


def test_canvas_arcs_lower_to_equivalent_native_curves(compiler, tmp_path):
    compiled = compiler.compile_view(
        Canvas(
            lambda context, size: (
                Path(
                    (
                        MoveTo(_point(100, 60)),
                        ArcTo(_point(60, 60), pt(40), pt(30), 0, 270),
                    ),
                    key="arc",
                ),
            )
        ).frame(width=pt(120), height=pt(110))
    )
    markup = svg.render(compiled.drawable)
    assert markup.count(" C ") == 3

    output = tmp_path / "canvas-arc.pptx"
    pptx.render(CompiledDeck.from_views(compiled), output)
    with ZipFile(output) as archive:
        slide_xml = archive.read("ppt/slides/slide1.xml")
    drawing = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
    assert len(ET.fromstring(slide_xml).findall(".//a:cubicBezTo", drawing)) == 3


def test_canvas_arc_validates_geometry():
    with pytest.raises(ValueError, match="radii"):
        ArcTo(_point(0, 0), pt(0), pt(10), 0, 90)
    with pytest.raises(ValueError, match="sweep"):
        ArcTo(_point(0, 0), pt(10), pt(10), 0, 0)


def test_canvas_path_commands_resolve_and_lower_polymorphically():
    commands: tuple[CanvasPathCommand, ...] = (
        MoveTo(_point(10, 20)),
        QuadraticTo(_point(20, 5), _point(30, 20)),
        ArcTo(_point(30, 30), pt(10), pt(10), -90, 180),
        ClosePath(),
    )

    resolved = tuple(item for command in commands for item in command.resolve())

    assert all(isinstance(command, ResolvedPathCommand) for command in resolved)
    assert len(resolved) == 5
    assert tuple(point for command in resolved for point in command.points)
    assert [type(command.make_drawable(_point(5, 10))) for command in resolved] == [
        PathMove,
        PathQuadratic,
        PathCubic,
        PathCubic,
        PathClose,
    ]


def test_canvas_scene_clips_geometry_before_backend_export(compiler, tmp_path):
    clip = Bounds(pt(20), pt(20), pt(60), pt(40))
    compiled = compiler.compile_view(
        Canvas(
            lambda context, size: CanvasScene(
                Line(_point(0, 40), _point(100, 40), key="line"),
                Rect(Bounds(pt(10), pt(10), pt(30), pt(30)), key="rect"),
                Ellipse(Bounds(pt(65), pt(35), pt(30), pt(30)), key="ellipse"),
                Path(
                    (
                        MoveTo(_point(0, 30)),
                        CubicTo(_point(25, 0), _point(75, 80), _point(100, 30)),
                    ),
                    key="curve",
                ),
                clip=clip,
            )
        ).frame(width=pt(100), height=pt(80))
    )
    canvas = compiled.drawable.children[0].children[0]
    line = next(node for node in canvas.walk() if isinstance(node, DrawableLine))
    rectangle = next(
        node for node in canvas.walk() if isinstance(node, DrawableRectangle)
    )
    assert line.start == _point(20, 40)
    assert line.end == _point(80, 40)
    assert rectangle.bounds == Bounds(pt(20), pt(20), pt(20), pt(20))
    for node in canvas.walk():
        if isinstance(node, (DrawableLine, DrawableRectangle, DrawablePath)):
            assert node.bounds.x >= clip.x
            assert node.bounds.y >= clip.y
            assert node.bounds.x + node.bounds.width <= clip.x + clip.width
            assert node.bounds.y + node.bounds.height <= clip.y + clip.height

    assert 'x1="20.0"' in svg.render(compiled.drawable)
    output = tmp_path / "canvas-clipping.pptx"
    pptx.render(CompiledDeck.from_views(compiled), output)
    from pptx import Presentation

    assert len(Presentation(output).slides[0].shapes) == 4


def test_canvas_fill_and_stroke_opacity_export_natively(compiler, tmp_path):
    compiled = compiler.compile_view(
        Canvas(
            lambda context, size: (
                Rect(
                    Bounds(pt(10), pt(10), pt(40), pt(30)),
                    fill_opacity=0.4,
                    stroke=Stroke(width=pt(2), opacity=0.25),
                ),
                Line(
                    _point(10, 60),
                    _point(90, 60),
                    Stroke(width=pt(3), opacity=0.5),
                ),
            )
        ).frame(width=pt(100), height=pt(80))
    )
    markup = svg.render(compiled.drawable)
    assert 'fill-opacity="0.4"' in markup
    assert 'stroke-opacity="0.25"' in markup
    assert 'stroke-opacity="0.5"' in markup

    output = tmp_path / "canvas-opacity.pptx"
    pptx.render(CompiledDeck.from_views(compiled), output)
    with ZipFile(output) as archive:
        slide_xml = archive.read("ppt/slides/slide1.xml")
    assert b'<a:alpha val="40000"' in slide_xml
    assert b'<a:alpha val="25000"' in slide_xml
    assert b'<a:alpha val="50000"' in slide_xml

    with pytest.raises(ValueError, match="opacity"):
        Stroke(opacity=1.1)


def test_canvas_line_caps_and_joins_export_natively(compiler, tmp_path):
    compiled = compiler.compile_view(
        Canvas(
            lambda context, size: (
                Path(
                    (
                        MoveTo(_point(10, 50)),
                        LineTo(_point(50, 10)),
                        LineTo(_point(90, 50)),
                    ),
                    stroke=Stroke(
                        width=pt(6),
                        line_cap="round",
                        line_join="bevel",
                    ),
                ),
            )
        ).frame(width=pt(100), height=pt(60))
    )
    markup = svg.render(compiled.drawable)
    assert 'stroke-linecap="round"' in markup
    assert 'stroke-linejoin="bevel"' in markup

    output = tmp_path / "canvas-stroke-geometry.pptx"
    pptx.render(CompiledDeck.from_views(compiled), output)
    with ZipFile(output) as archive:
        slide_xml = archive.read("ppt/slides/slide1.xml")
    assert b'cap="rnd"' in slide_xml
    assert b"<a:bevel" in slide_xml

    with pytest.raises(ValueError, match="line cap"):
        Stroke(line_cap="invalid")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="line join"):
        Stroke(line_join="invalid")  # type: ignore[arg-type]


def test_canvas_coordinates_are_translated_but_not_rescaled(compiler):
    view = Canvas(
        lambda context, size: (Rect(Bounds(pt(5), pt(7), pt(20), pt(10)), key="rect"),)
    ).frame(width=pt(100), height=pt(50))
    drawable = compiler.compile_view(view.padding(pt(11))).drawable
    canvas = drawable.children[0].children[0].children[0]
    rectangle = canvas.children[0]
    assert rectangle.bounds == Bounds(pt(16), pt(18), pt(20), pt(10))


def test_canvas_rejects_duplicate_keys(compiler):
    view = Canvas(
        lambda context, size: (
            Line(_point(0, 0), _point(1, 1), key="same"),
            Line(_point(1, 0), _point(0, 1), key="same"),
        )
    )
    with pytest.raises(ValueError, match="unique"):
        compiler.compile_view(view)


def test_annotations_target_keyed_canvas_elements(compiler):
    canvas = Canvas(
        lambda context, size: (
            Rect(Bounds(pt(20), pt(30), pt(40), pt(25)), key="bar"),
            Ellipse(Bounds(pt(75), pt(35), pt(10), pt(10)), key="point"),
        )
    ).key("plot")
    compiled = compiler.compile_view(
        Annotated(
            canvas.frame(width=pt(100), height=pt(80)).padding(pt(10)),
            Label(
                Anchor.descendant("plot", "bar", RelativePoint.top),
                Text("Peak"),
                alignment=RelativePoint.bottom,
            ),
            Connector(
                Anchor.descendant("plot", "bar", RelativePoint.right),
                Anchor.descendant("plot", "point", RelativePoint.left),
                end_marker="none",
            ),
        )
    )
    bar = next(
        node
        for node in compiled.drawable.walk()
        if isinstance(node, DrawableRectangle) and node.identity.endswith("key:bar")
    )
    label = next(
        node
        for node in compiled.drawable.walk()
        if isinstance(node, DrawableText) and node.text == "Peak"
    )
    connector = next(
        node for node in compiled.drawable.walk() if isinstance(node, DrawableConnector)
    )

    assert (
        label.bounds.x + label.bounds.width / 2 == bar.bounds.x + bar.bounds.width / 2
    )
    assert label.bounds.y + label.bounds.height == bar.bounds.y
    assert connector.start.x == bar.bounds.x + bar.bounds.width
    assert connector.start.y == bar.bounds.y + bar.bounds.height / 2
    assert connector.end.x == bar.bounds.x + pt(55)


def test_canvas_exports_native_powerpoint_shapes(compiler, tmp_path):
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    view = Canvas(
        lambda context, size: (
            Rect(Bounds(pt(5), pt(5), pt(30), pt(20)), key="rect"),
            Ellipse(Bounds(pt(45), pt(5), pt(20), pt(20)), key="ellipse"),
            Line(
                _point(5, 35),
                _point(65, 35),
                Stroke(width=pt(2), dash=(pt(4), pt(2))),
                key="line",
            ),
            Path(
                (
                    MoveTo(_point(5, 50)),
                    LineTo(_point(30, 40)),
                    LineTo(_point(65, 50)),
                ),
                key="path",
            ),
        )
    ).frame(width=pt(80), height=pt(60))
    compiled = compiler.compile_view(view)
    output = tmp_path / "canvas.pptx"
    pptx.render(CompiledDeck.from_views(compiled), output)

    shapes = Presentation(output).slides[0].shapes
    assert len(shapes) == 4
    assert shapes[0].shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE
    assert shapes[1].shape_type == MSO_SHAPE_TYPE.AUTO_SHAPE
    assert shapes[2].shape_type == MSO_SHAPE_TYPE.LINE
    assert shapes[3].shape_type == MSO_SHAPE_TYPE.FREEFORM
    with ZipFile(output) as archive:
        slide_xml = archive.read("ppt/slides/slide1.xml")
    assert b"custDash" in slide_xml
    assert slide_xml.count(b'<a:effectRef idx="0"') == 4


def test_named_canvas_paths_support_samples_branches_and_inline_labels(compiler):
    from deckkit.annotations import InlinePath, PathAnchor
    from deckkit.geometry import PathGeometry
    from deckkit.views import Rectangle

    canvas = Canvas(
        lambda context, size: CanvasScene(
            Line(_point(10, 20), _point(90, 20), key="axis"),
            Path(
                (
                    MoveTo(_point(20, 50)),
                    LineTo(_point(60, 50)),
                    LineTo(_point(60, 90)),
                ),
                key="trend",
            ),
            anchors={"guide": PathGeometry((_point(40, 40), _point(80, 40)))},
        )
    ).key("chart")
    view = Annotated(
        canvas.frame(width=pt(100), height=pt(100)).padding(pt(5)),
        Label(
            PathAnchor.descendant("chart", "axis"),
            Rectangle().frame(width=pt(10), height=pt(8)),
            placement=InlinePath(padding=pt(0)),
        ),
        Connector(
            PathAnchor.descendant("chart", "trend", segment=1),
            PathAnchor.descendant("chart", "guide"),
        ),
    )
    nodes = tuple(compiler.compile_view(view).drawable.walk())
    left, right = (n for n in nodes if isinstance(n, DrawableLine))
    assert left.end == _point(50, 25)
    assert right.start == _point(60, 25)
    edge = next(n for n in nodes if isinstance(n, DrawableConnector))
    assert edge.points == (_point(65, 75), _point(65, 45))


@pytest.mark.parametrize("degrees", [0, 37, 90])
def test_inline_cutouts_follow_the_painted_path_through_wrappers(compiler, degrees):
    from deckkit.annotations import InlinePath, PathAnchor
    from deckkit.views import Rectangle

    def runs(key_wrapper):
        canvas = Canvas(
            lambda context, size: CanvasScene(
                Line(_point(10, 20), _point(90, 20), key="axis")
            )
        )
        if not key_wrapper:
            canvas = canvas.key("plot")
        group = (
            canvas.frame(width=pt(100), height=pt(100))
            .padding(pt(5))
            .rotation(degrees)
            .padding(pt(9))
        )
        label = Label(
            PathAnchor.descendant("plot", "axis"),
            Rectangle().frame(width=pt(10), height=pt(8)),
            placement=InlinePath(padding=pt(0)),
        )
        scene = compiler.compile_view(
            Annotated(group.key("plot") if key_wrapper else group, label)
        )
        return [
            (line.start.x.points, line.end.x.points)
            for line in scene.drawable.walk()
            if isinstance(line, DrawableLine)
        ]

    direct, forwarded = runs(False), runs(True)
    assert len(direct) == len(forwarded) == 2
    for actual, expected in zip(forwarded, direct):
        assert actual == pytest.approx(expected)


def test_generated_cutout_fragments_cannot_collide_with_canvas_keys(compiler):
    from deckkit.annotations import InlinePath, PathAnchor
    from deckkit.views import Rectangle

    canvas = (
        Canvas(
            lambda context, size: CanvasScene(
                Line(_point(0, 0), _point(40, 20), key="line"),
                Line(_point(0, 30), _point(40, 30), key="line/part:0"),
            )
        )
        .frame(width=pt(40), height=pt(30))
        .key("chart")
    )
    label = Label(
        PathAnchor.descendant("chart", "line"),
        Rectangle().frame(width=pt(3), height=pt(3)),
        placement=InlinePath(),
    )
    before = compiler.compile_view(Annotated(canvas))
    after = compiler.compile_view(Annotated(canvas, label))
    assert (
        len({d.identity for d in after.drawable.walk() if isinstance(d, DrawableLine)})
        == 3
    )
    compiler.changes(before, after)


@pytest.mark.parametrize("angle", [30, 45, 120])
def test_forwarding_composes_rotations_before_projecting_rectangles(compiler, angle):
    from deckkit.geometry import Bounds

    source = Bounds(pt(10), pt(20), pt(30), pt(10))
    canvas = Canvas(lambda context, size: CanvasScene(anchors={"box": source})).key(
        "inner"
    )
    group = (
        canvas.frame(width=pt(100), height=pt(100))
        .rotation(angle)
        .rotation(-angle)
        .key("outer")
    )
    scene = compiler.compile_view(group, inspect=True)
    inner, outer = (
        scene.layout.find(key=k).anchor("box").bounds for k in ("inner", "outer")
    )
    assert outer.width == inner.width == source.width
    assert outer.height == inner.height == source.height
    assert outer.x.points == pytest.approx(inner.x.points)
    assert outer.y.points == pytest.approx(inner.y.points)


def test_canvas_keys_cannot_impersonate_generated_text_runs():
    from deckkit import Compiler
    from deckkit.inspection import BuildComparison
    from deckkit.themes import ClarityTheme

    compiler = Compiler(ClarityTheme())

    font = Typography(
        Font("Source Sans 3"), pt(10), fallback_fonts=(Font("Source Code Pro"),)
    )
    suffix = "axis/line:0/run:0"
    scene = CanvasScene(
        CanvasText("A─", _point(0, 0), font, key="axis"),
        CanvasText("A", _point(0, 25), key=suffix),
        CanvasText("A", _point(0, 50), key=suffix + "/line:0/run:0"),
    )
    view = Canvas(lambda *_: scene).key("plot")
    a, b = (compiler.compile_view(view, inspect=True) for _ in range(2))
    assert not compiler.changes(a, b)
    diff = BuildComparison.between(a.inspect(), b.inspect())
    plot = diff.find(key="plot")
    assert not plot.kinds
    assert plot.before.anchor(suffix) is not None
    identities = [f.identity for f in plot.before.fonts]
    assert len(identities) == len(set(identities)) == 4
    with pytest.raises(TypeError, match="keys must be strings"):
        CanvasText("A", _point(0, 0), key=123)


def test_clipping_preserves_curves_and_closures_inside_the_clip(compiler):
    path = Path(
        (
            MoveTo(_point(5, 5)),
            QuadraticTo(_point(20, 40), _point(40, 20)),
            ClosePath(),
        ),
        fill=AccentColor,
    )
    compiled = compiler.compile_view(
        Canvas(
            lambda ctx, size: CanvasScene(
                path, clip=Bounds(pt(0), pt(0), pt(45), pt(45))
            )
        ).frame(width=pt(50), height=pt(50))
    )
    (curve,) = [
        node for node in compiled.drawable.walk() if isinstance(node, DrawablePath)
    ]
    assert [type(c) for c in curve.commands] == [PathMove, PathQuadratic, PathClose]


def test_reclipping_a_path_respects_breaks_and_implicit_fill(compiler):
    from deckkit.canvas.clipping import clip_drawable

    points = (
        MoveTo(_point(0, 20)),
        LineTo(_point(100, 20)),
        LineTo(_point(100, 60)),
        LineTo(_point(0, 60)),
    )
    clip = Bounds(pt(0), pt(0), pt(80), pt(80))
    compiled = compiler.compile_view(
        Canvas(
            lambda ctx, size: CanvasScene(
                Path(points), Path(points, fill=AccentColor, stroke=None), clip=clip
            )
        ).frame(width=pt(100), height=pt(80))
    )
    line, filled = [
        node for node in compiled.drawable.walk() if isinstance(node, DrawablePath)
    ]
    assert filled.fill and isinstance(filled.commands[-1], PathClose)
    again = clip_drawable(line, Bounds(pt(5), pt(0), pt(80), pt(80)))
    assert [type(c) for c in again.commands] == [PathMove, PathLine, PathMove, PathLine]


def test_canvas_item_anchors_follow_both_clip_regions():
    from deckkit.canvas import CanvasItem
    from deckkit.geometry import PathGeometry

    box = Bounds(pt(20), pt(20), pt(60), pt(60))
    scene = CanvasScene(
        CanvasItem(Line(_point(0, 30), _point(100, 30), key="line"), box),
        CanvasItem(Line(_point(0, 10), _point(100, 10), key="hidden"), box),
        CanvasItem(
            Path(
                (
                    MoveTo(_point(0, 30)),
                    LineTo(_point(90, 30)),
                    LineTo(_point(90, 40)),
                    LineTo(_point(0, 40)),
                ),
                key="split",
            ),
            box,
        ),
        clip=Bounds(pt(0), pt(0), pt(60), pt(60)),
    )
    assert scene.anchors["line"] == PathGeometry((_point(20, 30), _point(60, 30)))
    assert scene.anchors["hidden"] is None
    assert scene.anchors["split"] == Bounds(pt(20), pt(30), pt(40), pt(10))


def test_canvas_ideal_size_only_applies_to_unspecified_dimensions(compiler):
    from deckkit.canvas import CanvasSize
    from deckkit.layout import ProposedSize

    ideal = CanvasSize(pt(80), pt(60))
    view = Canvas(lambda context, size: (), ideal_size=ideal)
    root = compiler.compile_view(view).expanded_tree

    def measure(**kwargs):
        bounds = compiler.layout_engine.measure(root, ProposedSize(**kwargs)).bounds
        return CanvasSize(bounds.width, bounds.height)

    assert measure() == ideal
    assert measure(width=pt(0)) == CanvasSize(pt(0), pt(60))
    assert measure(height=pt(20)) == CanvasSize(pt(80), pt(20))


@pytest.mark.parametrize("trace", [False, True])
def test_canvas_size_requirement_rejects_only_insufficient_proposals(compiler, trace):
    from deckkit.layout import LayoutOverflow
    from deckkit.views import ViewThatFits

    def panel(context, size):
        size.require(width=pt(100), height=pt(40), reason="Plot too small")
        yield CanvasText("plot", _point(0, 0))

    def render(width):
        view = ViewThatFits(Canvas(panel), "fallback").frame(
            width=pt(width), height=pt(40)
        )
        return next(
            n.text
            for n in compiler.compile_view(view, trace=trace).drawable.walk()
            if isinstance(n, DrawableText)
        )

    assert render(99) == "fallback"
    assert render(100) == "plot"
    with pytest.raises(LayoutOverflow, match="Plot too small") as rejected:
        compiler.compile_view(
            Canvas(panel).frame(width=pt(60), height=pt(50)), trace=trace
        )
    assert rejected.value.required == (pt(100), None)
    assert rejected.value.available == (pt(60), pt(50))


def test_canvas_callback_errors_still_surface_in_fitting(compiler):
    from deckkit.views import ViewThatFits

    def broken(context, size):
        raise ValueError("invalid input")

    with pytest.raises(ValueError, match="invalid input"):
        compiler.compile_view(ViewThatFits(Canvas(broken), "fallback"))


@pytest.mark.parametrize("trace", [False, True])
def test_use_final_flex_offer_after_a_rejected_trial(compiler, trace):
    from deckkit.layout import LayoutOverflow
    from deckkit.views import HStack, Rectangle

    def panel(context, size):
        size.require(width=pt(100))
        return (Rect(Bounds(pt(0), pt(0), size.width, size.height), key="panel"),)

    view = HStack(
        Canvas(panel).flex(), Rectangle().frame(width=pt(20)).flex(), spacing=pt(0)
    )
    nodes = compiler.compile_view(
        view.frame(width=pt(160), height=pt(40)), trace=trace
    ).drawable.walk()
    assert next(
        n for n in nodes if n.identity.endswith("key:panel")
    ).bounds.width == pt(140)
    with pytest.raises(LayoutOverflow) as failed:
        compiler.compile_view(view.frame(width=pt(110), height=pt(40)), trace=trace)
    assert failed.value.available[0] == pt(90)


@pytest.mark.parametrize("trace", [False, True])
@pytest.mark.parametrize("horizontal", [False, True])
def test_stretch_can_negotiate_a_rejected_ideal_size(compiler, trace, horizontal):
    from deckkit.layout.policies import StretchCrossAxis
    from deckkit.views import HStack, Rectangle, VStack

    def panel(context, size):
        if horizontal:
            size.require(height=pt(40))
        else:
            size.require(width=pt(40))
        return (Rect(Bounds(pt(0), pt(0), size.width, size.height), key="panel"),)

    stack = HStack if horizontal else VStack
    view = stack(
        Canvas(panel).layout_preference(StretchCrossAxis, True).flex(),
        Rectangle().frame(width=pt(60), height=pt(60)),
        spacing=pt(0),
    )
    nodes = compiler.compile_view(
        view.frame(width=pt(150), height=pt(150)), trace=trace
    ).drawable.walk()
    bounds = next(n for n in nodes if n.identity.endswith("key:panel")).bounds
    assert (bounds.width, bounds.height) == (
        (pt(90), pt(60)) if horizontal else (pt(60), pt(90))
    )


@pytest.mark.parametrize("trace", [False, True])
@pytest.mark.parametrize("horizontal", [False, True])
def test_spacer_can_yield_to_flex_child_with_a_hard_requirement(
    compiler, trace, horizontal
):
    from deckkit.views import HStack, Spacer, VStack

    def panel(context, size):
        size.require(width=pt(70), height=pt(70))
        return (Rect(Bounds(pt(0), pt(0), size.width, size.height), key="panel"),)

    stack = HStack if horizontal else VStack
    view = stack(Canvas(panel).flex(), Spacer(), spacing=pt(0))
    nodes = compiler.compile_view(
        view.frame(width=pt(100), height=pt(100)), trace=trace
    ).drawable.walk()
    bounds = next(n for n in nodes if n.identity.endswith("key:panel")).bounds
    assert (bounds.width, bounds.height) == (
        (pt(70), pt(100)) if horizontal else (pt(100), pt(70))
    )


@pytest.mark.parametrize("trace", [False, True])
def test_resolved_stretch_can_change_a_flexible_childs_minimum(compiler, trace):
    from deckkit.layout.policies import StretchCrossAxis
    from deckkit.views import HStack, Rectangle, Spacer

    def square(context, size):
        size.require(width=size.height)
        return (Rect(Bounds(pt(0), pt(0), size.width, size.height), key="square"),)

    view = HStack(
        Canvas(square).layout_preference(StretchCrossAxis, True).flex(),
        Spacer(),
        Rectangle().frame(width=pt(10), height=pt(80)),
        spacing=pt(0),
    ).frame(width=pt(110), height=pt(100))
    nodes = compiler.compile_view(view, trace=trace).drawable.walk()
    box = next(n for n in nodes if n.identity.endswith("key:square")).bounds
    assert box.width == box.height == pt(80)


@pytest.mark.parametrize("trace", [False, True])
@pytest.mark.parametrize(
    "flex_panel,flex_sibling", [(True, False), (True, True), (False, False)]
)
def test_rejected_ideal_stretch_uses_measured_siblings(
    compiler, trace, flex_panel, flex_sibling
):
    from deckkit.layout.policies import StretchCrossAxis
    from deckkit.views import HStack, Rectangle

    def responsive(context, size):
        if flex_panel:
            size.require(width=pt(80) if size.height < pt(40) else pt(30))
        else:
            size.require(height=pt(40))
        return (Rect(Bounds(pt(0), pt(0), size.width, size.height), key="panel"),)

    panel = Canvas(responsive)
    if not flex_panel:
        panel = panel.frame(width=pt(60), min_height=pt(40))
    panel = panel.layout_preference(StretchCrossAxis, True)
    sibling = Rectangle().frame(width=pt(10), height=pt(80))
    view = HStack(
        panel.flex() if flex_panel else panel,
        sibling.flex() if flex_sibling else sibling,
        spacing=pt(0),
    ).frame(width=pt(70))
    nodes = compiler.compile_view(view, trace=trace).drawable.walk()
    box = next(n for n in nodes if n.identity.endswith("key:panel")).bounds
    assert (box.width, box.height) == (pt(60), pt(80))


def test_scene_can_preserve_semantics_beside_its_painted_layers(compiler):
    from dataclasses import dataclass

    from deckkit.drawables import DrawableGroup

    @dataclass(frozen=True)
    class Icon(DrawableGroup):
        symbol: str = "plus"

    class IconScene(CanvasScene):
        def make_group(self, group, *, fragmented):
            assert not fragmented
            return Icon(group.identity, group.bounds, group.metadata, group.children)

    scene = IconScene(
        Rect(Bounds(pt(0), pt(4), pt(10), pt(2))),
        Rect(Bounds(pt(4), pt(0), pt(2), pt(10))),
    )
    result = compiler.compile_view(Canvas(lambda canvas, size: scene))
    (icon,) = [n for n in result.drawable.walk() if isinstance(n, Icon)]
    assert icon.symbol == "plus" and len(icon.children) == 2
    assert svg.render(result.drawable).count("<rect") >= 2


def test_canvas_can_declare_unavailable_attachments(compiler):
    from deckkit.annotations import Anchor, Annotated, Label
    from deckkit.drawables import DrawableText

    scene = CanvasScene(anchors={"location": None})
    assert "location" in scene.anchors
    canvas = Canvas(lambda context, size: scene).key("drawing")
    label = Label(Anchor.descendant("drawing", "location"), "Missing")
    result = compiler.compile_view(Annotated(canvas, label))
    assert not any(isinstance(n, DrawableText) for n in result.drawable.walk())
    with pytest.raises(TypeError, match="location"):
        CanvasScene(anchors={"location": 42})


def test_scene_clipping_preserves_item_obstacle_policy():
    item = CanvasItem(Line(_point(0, 5), _point(20, 5), key="guide"), obstacle=False)
    scene = CanvasScene(item, clip=Bounds(pt(4), pt(0), pt(10), pt(10)))
    guide = scene.attachments(None)["guide"]
    assert guide.bounds == Bounds(pt(4), pt(5), pt(10), pt(0))
    assert not guide.obstacle
    with pytest.raises(TypeError, match="obstacle"):
        CanvasItem(item.element, obstacle=1)


@pytest.mark.parametrize("visible", [False, True])
def test_canvas_item_reserves_hidden_geometry_across_wrappers(compiler, visible):
    shape = Rect(Bounds(pt(110), pt(20), pt(30), pt(40)), key="mark")
    scene = CanvasScene(CanvasItem(shape, visible=visible))
    canvas = Canvas(lambda *_: scene).padding(pt(5)).key("canvas")
    anchor = Anchor.descendant("canvas", "mark")
    view = Annotated(
        canvas, Label(anchor, "Always", visible=True), Label(anchor, "Sometimes")
    )
    nodes = list(compiler.compile_view(view).drawable.walk())
    assert len([n for n in nodes if isinstance(n, DrawableRectangle)]) == int(visible)
    texts = {n.text: n.bounds for n in nodes if isinstance(n, DrawableText)}
    assert ("Sometimes" in texts) == visible
    assert texts["Always"].center == _point(130, 45)
    assert scene.attachments(None)["mark"].visible == visible


def test_invalid_canvas_item_visibility():
    with pytest.raises(TypeError, match="visible"):
        CanvasItem(Line(_point(0, 0), _point(5, 5)), visible=1)


def test_explicit_guide_and_item_share_one_attachment_contract():
    from deckkit.layout import LocalAnchor

    guide = LocalAnchor(Bounds(pt(0), pt(0), pt(20), pt(10)), obstacle=False)
    scene = CanvasScene(anchors={"caption": guide})
    assert scene.anchors["caption"] == guide.shape
    assert scene.attachments(None)["caption"] == guide


@pytest.mark.parametrize("flag", ["visible", "obstacle"])
def test_explicit_guide_flags_are_booleans(flag):
    from deckkit.layout import LocalAnchor

    with pytest.raises(TypeError, match="booleans"):
        LocalAnchor(None, **{flag: "false"})


@pytest.mark.parametrize("width", [4, 180])
def test_partial_text_clip_keeps_the_full_painted_attachment(compiler, width):
    text = CanvasText("W" * 10, _point(10, 10), key="heading")

    def render(ctx, size):
        item = CanvasItem(text, clip=Bounds(pt(10), pt(10), pt(width), pt(40)))
        assert item.anchor_geometry(ctx) == text.measured_anchor_bounds(ctx)
        return CanvasScene(item)

    assert any(
        isinstance(n, DrawableText)
        for n in compiler.compile_view(Canvas(render)).drawable.walk()
    )


def test_clipped_ellipse_corner_does_not_offer_an_attachment(compiler):
    corner = Bounds(pt(30), pt(30), pt(5), pt(5))
    circle = Ellipse(Bounds(pt(30), pt(30), pt(100), pt(100)), key="circle")
    curve = Path(
        (MoveTo(_point(30, 130)), QuadraticTo(_point(30, 30), _point(130, 30))),
        key="curve",
    )
    scene = CanvasScene(circle, curve, clip=corner)
    assert scene.anchors == {"circle": None, "curve": None}
    view = Canvas(lambda *_: scene).key("clip")
    captions = [Label(Anchor.descendant("clip", name), name) for name in scene.anchors]
    result = compiler.compile_view(Annotated(view, *captions))
    assert not any(
        isinstance(n, (DrawableText, DrawablePath, DrawableEllipse))
        for n in result.drawable.walk()
    )


def test_clipped_open_fill_exports_its_visible_interior(compiler):
    clip = Bounds(pt(60), pt(60), pt(80), pt(30))
    path = Path(
        (
            MoveTo(_point(20, 20)),
            LineTo(_point(260, 20)),
            LineTo(_point(260, 140)),
            LineTo(_point(20, 140)),
        ),
        fill=AccentColor,
        stroke=None,
        key="window",
    )
    scene = CanvasScene(path, clip=clip)
    assert scene.anchors["window"] == clip
    view = Canvas(lambda *_: scene).key("clip")
    label = Label(Anchor.descendant("clip", "window"), "Visible")
    result = compiler.compile_view(Annotated(view, label))
    (drawn,) = [n.bounds for n in result.drawable.walk() if isinstance(n, DrawablePath)]
    (caption,) = [
        n.bounds for n in result.drawable.walk() if isinstance(n, DrawableText)
    ]
    assert drawn.center == caption.center


def test_tangent_clip_suppresses_empty_fills_but_retains_a_line(compiler):
    clip = Bounds(pt(100), pt(0), pt(10), pt(100))
    circle = Ellipse(Bounds(pt(0), pt(0), pt(100), pt(100)), key="circle")
    path = Path(
        (
            MoveTo(_point(0, 0)),
            LineTo(_point(100, 0)),
            LineTo(_point(100, 100)),
            LineTo(_point(0, 100)),
        ),
        fill=AccentColor,
        stroke=None,
        key="square",
    )
    line = Line(_point(100, 0), _point(100, 100), key="line")
    scene = CanvasScene(circle, path, line, clip=clip)
    assert scene.anchors["circle"] is scene.anchors["square"] is None
    assert scene.anchors["line"] is not None
    result = compiler.compile_view(Canvas(lambda *_: scene))
    assert not any(
        isinstance(n, (DrawablePath, DrawableEllipse)) for n in result.drawable.walk()
    )
    assert any(isinstance(n, DrawableLine) for n in result.drawable.walk())


def test_filled_open_path_exports_a_region_even_without_a_clip():
    path = Path(
        (MoveTo(_point(0, 0)), LineTo(_point(80, 0)), LineTo(_point(40, 60))),
        fill=AccentColor,
        key="triangle",
    )
    assert CanvasScene(path).anchors["triangle"] == Bounds(pt(0), pt(0), pt(80), pt(60))


def test_translation_rounding_does_not_flatten_an_enclosed_curve(compiler):
    path = Path(
        (MoveTo(_point(0.1, 10)), QuadraticTo(_point(61.4, 110), _point(0.1, 80))),
        key="curve",
    )
    scene = CanvasScene(path, clip=Bounds(pt(0.1), pt(0), pt(61.3), pt(120)))
    view = (
        Canvas(lambda *_: scene)
        .key("clip")
        .frame(width=pt(130), height=pt(140))
        .padding(pt(5))
    )
    label = Label(Anchor.descendant("clip", "curve"), "Curve")
    result = compiler.compile_view(Annotated(view, label))
    (drawn,) = [n for n in result.drawable.walk() if isinstance(n, DrawablePath)]
    (caption,) = [
        n.bounds for n in result.drawable.walk() if isinstance(n, DrawableText)
    ]
    assert isinstance(drawn.commands[-1], PathQuadratic)
    assert drawn.bounds.center == caption.center


def test_coincident_stroke_uses_same_tolerance_as_its_attachment(compiler):
    line = Line(_point(100 + 1e-7, 10), _point(100 + 1e-7, 90), key="rule")
    scene = CanvasScene(line, clip=Bounds(pt(0), pt(0), pt(100), pt(100)))
    result = compiler.compile_view(Canvas(lambda *_: scene))
    assert scene.anchors["rule"] is not None
    assert any(isinstance(n, DrawableLine) for n in result.drawable.walk())


def test_hollow_ellipse_clipped_inside_does_not_invent_an_outline(compiler):
    shape = Ellipse(
        Bounds(pt(0), pt(0), pt(100), pt(100)), fill=None, stroke=Stroke(), key="ring"
    )
    scene = CanvasScene(shape, clip=Bounds(pt(40), pt(40), pt(10), pt(10)))
    assert scene.anchors["ring"] is None
    result = compiler.compile_view(Canvas(lambda *_: scene))
    assert not any(
        isinstance(n, (DrawablePath, DrawableEllipse)) for n in result.drawable.walk()
    )


@pytest.mark.parametrize("left,width,count", [(50, 60, 2), (100, 10, 1), (20, 60, 2)])
def test_crop_never_outlines_the_cut_or_closes_an_open_stroke(
    compiler, left, width, count
):
    path = Path(
        (
            MoveTo(_point(0, 0)),
            LineTo(_point(100, 0)),
            LineTo(_point(100, 100)),
            LineTo(_point(0, 100)),
        ),
        fill=AccentColor,
        stroke=Stroke(width=pt(3)),
        key="box",
    )
    scene = CanvasScene(path, clip=Bounds(pt(left), pt(0), pt(width), pt(100)))
    result = compiler.compile_view(Canvas(lambda *_: scene))
    layers = [n for n in result.drawable.walk() if isinstance(n, DrawablePath)]
    assert len(layers) == count
    assert len({p.identity for p in layers}) == count
    assert scene.anchors["box"] is not None
    if count == 2:
        assert layers[0].fill and not layers[0].stroke
    stroke = layers[-1]
    assert stroke.stroke and not stroke.fill
    assert stroke.stroke_width == pt(3)
    for a, b in zip(stroke.commands, stroke.commands[1:]):
        if isinstance(b, PathLine):
            assert a.point.y == b.point.y or a.point.x == b.point.x == pt(100)
    assert all(not isinstance(c, PathClose) for c in stroke.commands)


@pytest.mark.parametrize("radius", [0, 20])
def test_rect_clip_only_keeps_the_actual_outline(compiler, radius):
    box = Rect(
        Bounds(pt(0), pt(0), pt(100), pt(100)),
        corner_radius=pt(radius),
        stroke=Stroke(width=pt(6)),
        key="box",
    )
    clip = Bounds(pt(40), pt(40), pt(10), pt(10))
    scene = CanvasScene(box, clip=clip)
    assert scene.anchors["box"] == clip
    result = compiler.compile_view(Canvas(lambda *_: scene))
    (fill,) = [n for n in result.drawable.walk() if isinstance(n, DrawablePath)]
    assert fill.fill and not fill.stroke and fill.bounds == clip
    corner = CanvasScene(box, clip=Bounds(pt(0), pt(0), pt(1), pt(1)))
    assert (corner.anchors["box"] is None) == bool(radius)


@pytest.mark.parametrize("kind", ["line", "path", "turn"])
def test_point_only_tangency_does_not_export_a_phantom_run(compiler, kind):
    from deckkit.geometry import PathGeometry

    a, b, c = _point(-10, 10), _point(10, -10), _point(10, 20)
    commands = (MoveTo(a), LineTo(b))
    mark = (
        Line(a, b, key="mark")
        if kind == "line"
        else Path(commands + ((LineTo(c),) if kind == "turn" else ()), key="mark")
    )
    scene = CanvasScene(mark, clip=Bounds(pt(0), pt(0), pt(100), pt(100)))
    assert scene.anchors["mark"] == (
        PathGeometry((_point(10, 0), c)) if kind == "turn" else None
    )
    view = Canvas(lambda *_: scene).key("plot")
    result = compiler.compile_view(
        Annotated(view, Label(Anchor.descendant("plot", "mark"), "Here"))
    )
    assert any(isinstance(n, DrawableText) for n in result.drawable.walk()) == (
        kind == "turn"
    )


def test_split_contours_inherit_opacity_and_navigation(compiler):
    box = Rect(Bounds(pt(0), pt(0), pt(100), pt(100)), stroke=Stroke())
    scene = CanvasScene(box, clip=Bounds(pt(50), pt(0), pt(50), pt(100)))
    view = Canvas(lambda *_: scene).opacity(0.33).link_to("target", optional=True)
    drawing = compiler.compile_view(view).drawable
    area, border = [n for n in drawing.walk() if isinstance(n, DrawablePath)]
    assert area.metadata.link and area.metadata.link == border.metadata.link
    markup = svg.render(drawing)
    assert 'fill-opacity="0.33"' in markup
    assert 'stroke-opacity="0.33"' in markup


def test_crop_preserves_corner_join_across_closed_outline_start(compiler):
    box = Rect(Bounds(pt(0), pt(0), pt(100), pt(100)), stroke=Stroke(width=pt(10)))
    scene = CanvasScene(box, clip=Bounds(pt(50), pt(0), pt(50), pt(100)))
    result = compiler.compile_view(Canvas(lambda *_: scene))
    (outline,) = [
        n for n in result.drawable.walk() if isinstance(n, DrawablePath) and n.stroke
    ]
    assert outline.commands == (
        PathMove(_point(50, 0)),
        PathLine(_point(100, 0)),
        PathLine(_point(100, 100)),
        PathLine(_point(50, 100)),
    )


@pytest.mark.parametrize("delta", [0, 1e-7])
def test_negligible_leg_does_not_split_the_visible_path(compiler, delta):
    from deckkit.geometry import PathGeometry

    path = Path(
        (
            MoveTo(_point(-10, 20)),
            LineTo(_point(50, 20)),
            LineTo(_point(50 + delta, 20)),
            LineTo(_point(50, 50)),
        ),
        key="path",
    )
    scene = CanvasScene(path, clip=Bounds(pt(0), pt(0), pt(100), pt(100)))
    assert scene.anchors["path"] == PathGeometry(
        (_point(0, 20), _point(50, 20), _point(50, 50))
    )
    result = compiler.compile_view(Canvas(lambda *_: scene))
    (outline,) = [n for n in result.drawable.walk() if isinstance(n, DrawablePath)]
    assert [type(c) for c in outline.commands] == [PathMove, PathLine, PathLine]


@pytest.mark.parametrize("kind", [Rect, Ellipse])
def test_translating_a_decimal_tangency_never_activates_a_fill(compiler, kind):
    shape = kind(Bounds(pt(0.1), pt(0), pt(30.3), pt(100)), key="shape")
    scene = CanvasScene(shape, clip=Bounds(pt(30.4), pt(0), pt(10), pt(100)))
    assert scene.anchors["shape"] is None
    view = (
        Canvas(lambda *_: scene)
        .key("clip")
        .frame(width=pt(200), height=pt(200))
        .padding(pt(5))
    )
    label = Label(Anchor.descendant("clip", "shape"), "Empty")
    result = compiler.compile_view(Annotated(view, label))
    assert not any(
        isinstance(n, (DrawableText, DrawablePath, DrawableRectangle))
        for n in result.drawable.walk()
    )


@pytest.mark.parametrize("extent", [0, 10])
def test_concave_fill_ignores_arms_tangent_to_the_crop_edge(compiler, extent):
    shape = Path(
        (
            MoveTo(_point(-10, -10)),
            *(
                LineTo(_point(x, y))
                for x, y in [(90, -10), (90, 0), (extent, 0), (extent, 90), (-10, 90)]
            ),
        ),
        fill=AccentColor,
        stroke=None,
        key="L",
    )
    scene = CanvasScene(shape, clip=Bounds(pt(0), pt(0), pt(100), pt(100)))
    expected = Bounds(pt(0), pt(0), pt(extent), pt(90)) if extent else None
    assert scene.anchors["L"] == expected
    result = compiler.compile_view(Canvas(lambda *_: scene))
    assert [
        n.bounds for n in result.drawable.walk() if isinstance(n, DrawablePath)
    ] == ([expected] if expected else [])


def test_self_intersecting_fill_with_zero_signed_area_survives_clipping():
    bow = Path(
        (
            MoveTo(_point(0, 0)),
            LineTo(_point(100, 100)),
            LineTo(_point(0, 100)),
            LineTo(_point(100, 0)),
        ),
        fill=AccentColor,
        stroke=None,
        key="bow",
    )
    clip = Bounds(pt(10), pt(10), pt(80), pt(80))
    assert CanvasScene(bow, clip=clip).anchors["bow"] == clip


def test_clipped_control_polygon_keeps_a_closed_stroke_join(compiler):
    commands = (
        MoveTo(_point(10, 10)),
        LineTo(_point(90, 10)),
        QuadraticTo(_point(110, 50), _point(10, 90)),
        ClosePath(),
    )
    scene = CanvasScene(Path(commands), clip=Bounds(pt(0), pt(0), pt(100), pt(100)))
    result = compiler.compile_view(Canvas(lambda *_: scene))
    (outline,) = [n for n in result.drawable.walk() if isinstance(n, DrawablePath)]
    assert isinstance(outline.commands[-1], PathClose)


def test_reclip_a_shape_with_separate_fill_and_outline(compiler):
    from deckkit.canvas.clipping import clip_drawable
    from deckkit.drawables import DrawableGroup

    box = Rect(Bounds(pt(0), pt(0), pt(100), pt(100)), stroke=Stroke())
    scene = CanvasScene(box, clip=Bounds(pt(50), pt(0), pt(50), pt(100)))
    result = compiler.compile_view(Canvas(lambda *_: scene))
    (pair,) = [
        n
        for n in result.drawable.walk()
        if isinstance(n, DrawableGroup) and len(n.children) == 2
    ]
    assert not clip_drawable(pair, Bounds(pt(0), pt(0), pt(30), pt(100))).children
    middle = Bounds(pt(60), pt(30), pt(10), pt(10))
    again = clip_drawable(pair, middle)
    assert again.bounds == middle
    assert len(again.children) == 1 and again.children[0].fill
