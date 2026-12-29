"""SkeleShare diagrams, from logic blocks to the shared matrix–vector circuit."""

from __future__ import annotations

from dataclasses import dataclass
from enum import auto

from deckkit.animation import StepEnum
from deckkit.annotations import (
    Anchor,
    Annotated,
    Beside,
    BesidePath,
    Channel,
    Connector,
    Label,
    OuterChannel,
    PathAnchor,
)
from deckkit.canvas import Stroke
from deckkit.constraints import (
    AlignX,
    AlignY,
    DistributeX,
    DistributeY,
    PositionConstraint,
)
from deckkit.geometry import RelativePoint
from deckkit.graphs import (
    Align,
    Automatic,
    Edge,
    Graph,
    GraphElements,
    GraphEvolution,
    LayeredLayout,
    LayerOrder,
    Port,
    Side,
    TreeLayout,
)
from deckkit.themes import Color
from deckkit.units import pt
from deckkit.views import (
    ConstraintLayout,
    Ellipse,
    Math,
    Text,
)

from . import illustrations as art
from .diagrams import eclass, edge, enode, operand
from .style import (
    BLUE,
    GRAY,
    INK,
    MINT,
    MIST,
    PAPER,
    RED,
    ROSE,
    TEAL,
    at,
    block,
    box,
    code,
    column,
    emphasis,
    identifier,
    ink_on,
    label,
    node_frame,
    reveal,
    row,
    stage,
    symbol,
    text,
)


def node(title, width, fill, height=42):
    return block(title, width, height, fill, 20, literal=True)


def fpga():
    # Each row and column runs from a pin, through the fabric, to another pin.
    parts = {}
    constraints: list[PositionConstraint] = []
    wires = []

    # Follow one configuration from an input to an output.
    route = ("left-0", "logic-0-0", "logic-1-0", "logic-1-1", "logic-2-1", "right-1")
    active = set(zip(route, route[1:]))

    def chain(keys, *, horizontal):
        align, distribute, gap = (
            (AlignY, DistributeX, 58) if horizontal else (AlignX, DistributeY, 31)
        )
        constraints.extend([align(*keys), distribute(*keys, gap=pt(gap))])
        for pin in (keys[0], keys[-1]):
            parts[pin] = Ellipse(
                fill=art.GOLD if pin in route else PAPER,
                stroke=Stroke(INK if pin in route else GRAY, pt(2)),
            ).frame(width=pt(15), height=pt(15))
        for start, end in zip(keys, keys[1:]):
            wires.append(
                Connector(
                    start,
                    end,
                    key=f"wire-{start}-{end}",
                    layer="background",
                    end_marker="none",
                    stroke=Stroke(RED, pt(6))
                    if (start, end) in active
                    else Stroke(GRAY, pt(2)),
                )
            )

    for j in range(2):
        blocks = [f"logic-{i}-{j}" for i in range(3)]
        for key in blocks:
            parts[key] = block("Logic", 103, 57, BLUE, 23)
        chain([f"left-{j}", *blocks, f"right-{j}"], horizontal=True)
    for i in range(3):
        chain(
            [f"top-{i}", f"logic-{i}-0", f"logic-{i}-1", f"bottom-{i}"],
            horizontal=False,
        )

    def caption(title, subtitle, key, color):
        return column(
            text(title, 23, color, True).key(key),
            text(subtitle, 20, GRAY),
            gap=4,
            align="center",
        )

    diagram = stage(
        at(
            column(
                art.configuration(),
                text("Configuration", 22, INK, True),
                align="center",
                gap=9,
            ).key("file"),
            85,
            131,
        ),
        at(ConstraintLayout(parts, constraints).key("fabric"), 548, 131),
        at(caption("Logic blocks", "Implement functions", "blocks", BLUE), 356, 351),
        at(
            caption("Programmable routing", "Custom connections", "routing", RED),
            629,
            351,
        ),
        h=400,
    )
    guides = Stroke(GRAY, pt(1.7), dash=(pt(5), pt(4)))
    return Annotated(
        diagram,
        *wires,
        Connector(
            Anchor("file", RelativePoint.right),
            Anchor("fabric", RelativePoint.left),
            key="program",
            stroke=Stroke(INK, pt(3)),
            gap=pt(9),
        ),
        Label(
            PathAnchor("program"),
            text("Program", 18, INK, True),
            placement=BesidePath("above", gap=pt(9)),
        ),
        Connector(
            Anchor("blocks", RelativePoint.top),
            Anchor("logic-0-1", RelativePoint(0.2, 1)),
            key="block-callout",
            gap=pt(7),
            stroke=guides,
        ),
        Connector(
            Anchor("routing", RelativePoint.top),
            PathAnchor("wire-logic-1-1-logic-2-1"),
            key="route-callout",
            gap=pt(5),
            stroke=guides,
        ),
    )


class Lowering(StepEnum):
    SOURCE = auto()
    PIPELINE = auto()
    LOWER = auto()
    PAD = auto()


class Invocation(StepEnum):
    SEPARATE = auto()
    SHARED = auto()


INPUT = r"(64 \times 4 \times 4) \times T"
LARGE = r"(64 \times 3 \times 3) \times 64 \times T"
SMALL = r"(64 \times 2 \times 2) \times 64 \times T"


def tensor(name, dimensions, key, *, size=18):
    return text(
        Text.compose(
            identifier(name), "  ", Math(dimensions).as_inline(key="dimensions")
        ),
        size,
    ).key(key)


_GAP = 35
_HEIGHT = 49
_CALL_WIDTH = 112


@dataclass(frozen=True)
class Expansion:
    """The two operations that take the place of one high-level call."""

    operator: str
    prepare: str
    width: int
    color: Color

    def original(self):
        return node(self.operator, self.width + _GAP + _CALL_WIDTH, BLUE, _HEIGHT)

    def parts(self, key, *, shared=False):
        return [
            (self.prepare, node(self.prepare, self.width, self.color, _HEIGHT)),
            (
                key,
                node(
                    "Invoke" if shared else "MatVec",
                    _CALL_WIDTH,
                    MINT if shared else TEAL,
                    _HEIGHT,
                ),
            ),
        ]


_CONV = Expansion("Conv", "Slide2D", 110, BLUE)
_MATVEC = Expansion("MatVec", "Pad", 83, RED)


def _pipeline(parts, *, key="pipeline"):
    def wires(a, b):
        # Preserve the parallel window outputs in both views of the circuit.
        if a == "Slide2D":
            for offset in (0.25, 0.5, 0.75):
                yield Connector(
                    Anchor(a, RelativePoint(1, offset)),
                    Anchor(b, RelativePoint(0, offset)),
                    gap=pt(4),
                    stroke=Stroke(GRAY, pt(1.6)),
                )
        else:
            yield edge(a, b, gap=4)

    return Annotated(
        row(*(part.key(name) for name, part in parts), gap=_GAP),
        *(line for (a, _), (b, _) in zip(parts, parts[1:]) for line in wires(a, b)),
    ).key(key)


def _matrix(n, *, window=None, pad=False):
    """Use a common cell size for the sliding window and padded kernel."""

    def color(i, j):
        if window is not None:
            x, y = window
            return BLUE if x <= i < x + 3 and y <= j < y + 3 else MIST
        if pad and (i == 2 or j == 2):
            return RED
        return BLUE

    return column(
        *(row(*(box(12, 12, color(i, j)) for i in range(n)), gap=2) for j in range(n)),
        gap=2,
    )


def padding_example():
    return row(_matrix(2), symbol("→", 29, RED), _matrix(3, pad=True), gap=22)


def _weights(target, name, shape, key):
    port = Anchor(target, RelativePoint.top)
    return (
        Label(
            port,
            tensor(name, shape, key),
            placement=Beside("above", gap=pt(28), alternatives=()),
        ),
        Connector(Anchor(key, RelativePoint.bottom), port, stroke=GRAY, gap=pt(3)),
    )


def _program(version: Invocation | None = None):
    """The widths of Conv and MatVec reserve their complete implementations."""

    def parts(key, expansion):
        if version is None:
            return [(key, expansion.original())]
        return expansion.parts(key, shared=version is Invocation.SHARED)

    return _pipeline(
        [
            ("input", node("In", 74, MIST, _HEIGHT)),
            *parts("conv", _CONV),
            ("flatten", node("Flatten", 118, BLUE, _HEIGHT)),
            *parts("matvec", _MATVEC),
        ]
    )


def _dataflow(expression, pipeline, links):
    """Keep the expression and inputs in place as the circuit changes."""
    return Annotated(
        stage(at(expression, 430, 24), at(pipeline, 430, 149), h=394),
        *_weights("conv", "cWgt", LARGE, "conv-weights"),
        *_weights("matvec", "fWgt", SMALL, "weights"),
        Label(
            Anchor("input", RelativePoint.bottom),
            Math(INPUT).font(size=pt(18)),
            placement=Beside("below", gap=pt(10), alternatives=()),
        ),
        *links,
    )


EXPRESSION = "MatVec(fWgt, Flatten(Conv(cWgt, In)))"


def lowering(step: Lowering):
    expression = code(EXPRESSION, 26)
    if step is Lowering.LOWER:
        expression = expression.style("Conv(cWgt, In)", emphasis(BLUE, MIST))
    if step is Lowering.PAD:
        expression = expression.style("fWgt", emphasis(RED, ROSE))

    def implementation(key, expansion, matrix):
        return column(
            _pipeline(expansion.parts(f"{key}-call"), key=key + "-pipeline"),
            Math(LARGE).font(size=pt(19)),
            matrix.frame(height=pt(54)),
            align="center",
            gap=11,
        ).key(key)

    windows = row(
        label("Lower", BLUE),
        *(_matrix(4, window=(i, j)) for j in range(2) for i in range(2)),
        gap=12,
    )
    padded = padding_example()
    links = []
    for source, key, expansion, matrix, first in (
        ("conv", "lower", _CONV, windows, Lowering.LOWER),
        ("matvec", "pad", _MATVEC, padded, Lowering.PAD),
    ):
        origin = Anchor(source, RelativePoint.bottom)
        links.append(
            Label(
                origin,
                reveal(implementation(key, expansion, matrix), step >= first),
                placement=Beside("below", gap=pt(65), alternatives=()),
            )
        )
        links.append(
            Connector(
                origin,
                Anchor(expansion.prepare, RelativePoint.top),
                key=f"{source}-to-{key}",
                route=Channel("preparation", "horizontal"),
                gap=pt(4),
                stroke=GRAY,
            )
        )
    return _dataflow(expression, reveal(_program(), step >= Lowering.PIPELINE), links)


def invocation(step: Invocation):
    circuit = column(
        block("MatVec", 181, 60, TEAL, 25, literal=True).key("circuit"),
        Math(LARGE).font(size=pt(19)),
        align="center",
        gap=7,
    )
    # Each call sends operands and receives a result. Route the return
    # outside the request, keeping both clear of the dimension label.
    # The trailing edge of Flatten is halfway between the two calls.
    links = [
        Label(
            Anchor("flatten", RelativePoint.bottom_right, offset_y=pt(104)),
            reveal(circuit, step is Invocation.SHARED),
            alignment=RelativePoint.top,
        )
    ]
    for call_key, key, side in (
        ("conv", "lower", RelativePoint.left),
        ("matvec", "pad", RelativePoint.right),
    ):
        links.append(
            Label(
                Anchor(call_key, RelativePoint.bottom),
                Math(LARGE).font(size=pt(18)),
                key=key,
                placement=Beside("below", gap=pt(14), alternatives=()),
            )
        )
        inward = 1 if side == RelativePoint.left else -1
        for direction, offset in (("invoke", 10), ("return", -10)):
            links.append(
                Connector(
                    Anchor(key, RelativePoint.bottom, offset_x=pt(inward * offset)),
                    Anchor("circuit", side, offset_y=pt(-offset)),
                    key=f"{direction}-{key}",
                    start_marker="arrow" if direction == "return" else "none",
                    end_marker="arrow" if direction == "invoke" else "none",
                    route="orthogonal",
                    gap=pt(5),
                    stroke=Stroke(TEAL, pt(2.6)),
                )
            )
    return _dataflow(code(EXPRESSION, 26), _program(step), links)


class Skeleton(StepEnum):
    ORIGINAL = auto()
    CONVOLUTION = auto()
    MATVEC = auto()
    DOT = auto()


def _sized_matvec(name, dimensions, fill, *, outlined=True, width=158):
    color = ink_on(fill)
    content = column(
        symbol(name, 18, color),
        Math(dimensions).font(size=pt(15)).foreground_style(color),
        align="center",
        gap=0,
    )
    return node_frame(content, width, 50, fill, outlined=outlined)


def skeleton(step: Skeleton):
    def typed(name, dimensions):
        return column(
            node(name, 102, MIST, 36),
            Math(dimensions).font(size=pt(16)),
            align="center",
            gap=2,
        )

    nodes = {
        "original": node("Conv", 112, BLUE),
        "weights": typed("cWgt", LARGE),
        "input": typed("In", INPUT),
        "conv": node("ConvSk", 112, BLUE),
        "w": typed("cWgt", LARGE),
        "in": typed("In", INPUT),
        "ab": node("A, b →", 109, ROSE),
        "mv": _sized_matvec("MatVecSk", LARGE, TEAL, outlined=False),
        "a": typed("A", LARGE),
        "b": typed("b", r"64 \times T"),
        "cd": node("c, d →", 105, ROSE),
        "dot": node("Dot", 105, INK),
    }
    links = [
        ("original", "weights"),
        ("original", "input"),
        ("conv", "w"),
        ("conv", "in"),
        ("conv", "ab"),
        ("ab", "mv"),
        ("mv", "a"),
        ("mv", "b"),
        ("mv", "cd"),
        ("cd", "dot"),
    ]
    # Lay both trees out together. The arrow between their roots is
    # visible before the first click, as in the original presentation.
    expanded = Graph(
        nodes,
        [edge(a, b, gap=2) for a, b in links],
        layout=TreeLayout(node_spacing=pt(26), layer_spacing=pt(27)),
        annotations=[
            Connector(
                Anchor("original", RelativePoint.right),
                Anchor("conv", RelativePoint.left),
                stroke=Stroke(RED, pt(3)),
                gap=pt(25),
                visible=True,
                key="abstract",
            )
        ],
    )
    skeletons = GraphEvolution.revealing(
        expanded,
        {
            Skeleton.ORIGINAL: GraphElements(),
            Skeleton.CONVOLUTION: GraphElements(nodes=["conv", "w", "in", "ab"]),
            Skeleton.MATVEC: GraphElements(nodes=["mv", "a", "b", "cd"]),
            Skeleton.DOT: GraphElements(nodes=["dot"]),
        },
    )
    return skeletons.at(step)


class Extraction(StepEnum):
    ORIGINAL = ("Original expression", "")
    SKELETON = ("Skeleton IR", "")
    CLASSES = ("E-graph construction", "")
    SATURATE = ("Saturation", Text.compose(identifier("MatVec"), " padding rule"))
    EXTRACT = ("Extraction", Text.compose("Share one ", identifier("MatVec")))


def extraction(step: Extraction):
    def item(value, width, fill=MIST):
        return enode(value, width, fill, height=32, size=18)

    def single(value, width, fill=MIST):
        return eclass(
            {"op": item(value, width, fill)}, outlined=step >= Extraction.CLASSES
        )

    extracted = step is Extraction.EXTRACT
    # MatVecSk takes a matrix, a vector and a dot product implementation.
    parameters = ("matrix", "vector", "dot-impl")
    nodes = {
        "top": eclass(
            {
                "matvec": _sized_matvec(
                    "MatVecSk" if step >= Extraction.SKELETON else "MatVec",
                    SMALL,
                    MIST if extracted else BLUE,
                ),
                "pad": _sized_matvec(
                    "Padded MatVecSk", LARGE, RED if extracted else ROSE, width=185
                ),
            },
            outlined=step >= Extraction.CLASSES,
        ),
        "flatten": single("Flatten", 115, BLUE),
        "f": single("fWgt", 85),
        "function": single("a, b →", 90, ROSE),
        "body": single("…", 45),
        "conv": single("ConvSk" if step >= Extraction.SKELETON else "Conv", 115, BLUE),
        "in": single("In", 72),
        "c": single("cWgt", 86),
        "ab": single("A, b →", 100, ROSE),
        "mv": eclass(
            {"op": _sized_matvec("MatVecSk", LARGE, TEAL)},
            outlined=step >= Extraction.CLASSES,
        ),
        **{key: eclass({"op": symbol("…", 18)}, outlined=False) for key in parameters},
    }
    links = [
        operand("top", "matvec", "flatten", aligned=True).tag("original-route"),
        operand("top", "matvec", "f", departure=Side("bottom", at=0.7)).tag(
            "original-route"
        ),
        operand("flatten", "op", "conv", aligned=True).tag("original-route"),
        operand("top", "matvec", "function"),
        operand("function", "op", "body", aligned=True),
        operand("conv", "op", "in"),
        operand("conv", "op", "c", aligned=True).tag("original-route"),
        operand("conv", "op", "ab"),
        operand("ab", "op", "mv", aligned=True, selected=extracted),
        *(operand("mv", "op", key) for key in parameters),
        operand("top", "pad", "f", key="pad-to-f"),
        Edge(
            Port("top", "pad", side="top"),
            Port("flatten", side="left"),
            key="pad-to-flatten",
            route=Automatic(clearance=pt(15)),
            stroke=GRAY,
        ).tag("operand"),
        Edge(
            Port("top", "pad", side="right"),
            Port("ab", side="right"),
            key="shared-matvec",
            route=OuterChannel("share", "right", clearance=pt(23)),
            stroke=Stroke(RED, pt(3)) if extracted else Stroke(GRAY, pt(1.85)),
        ).tag("operand"),
    ]
    graph = Graph(
        nodes,
        links,
        layout=LayeredLayout(
            node_spacing=pt(35),
            layer_spacing=pt(19),
            constraints=[
                Align(Port("top", "matvec", side="bottom"), "flatten", "conv", "c"),
                Align("ab", "mv", "vector"),
                DistributeX(*parameters, gap=pt(56)),
                LayerOrder("flatten", "function", "f"),
                LayerOrder("in", "c", "ab"),
                Align("function", "body"),
            ],
        ),
    )

    stages = GraphEvolution.revealing(
        graph,
        {
            Extraction.ORIGINAL: GraphElements(),
            Extraction.SKELETON: GraphElements(
                nodes=["ab", "mv", "function", "body", *parameters]
            ),
            Extraction.SATURATE: GraphElements(members=[("top", "pad")]),
        },
    )
    title, detail = step.value
    return row(
        step.latest(stages.versions).key("extraction-graph"),
        column(
            text(title, 24, INK, True),
            tensor("In", INPUT, "input-size"),
            tensor("cWgt", LARGE, "conv-size"),
            tensor("fWgt", SMALL, "fc-size"),
            reveal(padding_example(), step >= Extraction.SATURATE),
            reveal(text(detail or " ", 22, RED, True), bool(detail)).frame(
                width=pt(265), height=pt(37), alignment=RelativePoint.left
            ),
            gap=17,
        ).frame(width=pt(265), alignment=RelativePoint.left),
        gap=48,
    )
