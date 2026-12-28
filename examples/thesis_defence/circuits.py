"""SkeleShare diagrams, from logic blocks to the shared matrix–vector circuit."""

from __future__ import annotations

from enum import auto

from deckkit.animation import StepEnum
from deckkit.annotations import (
    Anchor,
    Annotated,
    Beside,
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
    TreeLayout,
)
from deckkit.units import pt
from deckkit.views import (
    ConstraintLayout,
    Math,
    Text,
)

from .diagrams import eclass, edge, enode, operand
from .style import (
    BLUE,
    GRAY,
    INK,
    MINT,
    MIST,
    RED,
    ROSE,
    TEAL,
    at,
    block,
    box,
    code,
    column,
    identifier,
    label,
    reveal,
    row,
    stage,
    symbol,
    text,
)


def node(title, width, fill, height=42):
    return block(title, width, height, fill, 17, literal=True)


def fpga():
    # A programmable route across the array of logic blocks.
    active = {(0, 0), (1, 0), (1, 1), (2, 1), (3, 1), (3, 2)}
    wires = []
    blocks = {}
    constraints: list[PositionConstraint] = []
    for j in range(3):
        row_keys = [f"logic-{i}-{j}" for i in range(4)]
        constraints.extend([AlignY(*row_keys), DistributeX(*row_keys, gap=pt(37))])
    for i in range(4):
        column_keys = [f"logic-{i}-{j}" for j in range(3)]
        constraints.append(AlignX(*column_keys))
        if i == 0:
            constraints.append(DistributeY(*column_keys, gap=pt(51)))
        for j, key in enumerate(column_keys):
            color = RED if (i, j) in active else MIST
            blocks[key] = block("Logic", 82, 52, color, 17)
            for x, y in ((i + 1, j), (i, j + 1)):
                if x < 4 and y < 3:
                    used = (i, j) in active and (x, y) in active
                    wires.append(
                        Connector(
                            key,
                            f"logic-{x}-{y}",
                            key=f"wire-{i}-{j}-{x}-{y}",
                            layer="background",
                            end_marker="none",
                            stroke=Stroke(RED, pt(5)) if used else Stroke(GRAY, pt(1)),
                        )
                    )
    array = Annotated(
        ConstraintLayout(blocks, constraints).frame(width=pt(460), height=pt(300)),
        *wires,
    )
    layout = row(
        column(
            symbol("10110", 19, BLUE),
            symbol("01101", 19, BLUE),
            symbol("11001", 19, BLUE),
            label("Configuration"),
            gap=3,
            align="center",
        ),
        text("→", 30, RED),
        array,
        column(
            label("Logic blocks"),
            text("Implement functions", 20, GRAY),
            label("Programmable routing").key("routing"),
            text("Connect blocks", 20, GRAY),
            gap=14,
        ),
        gap=14,
    )
    return Annotated(
        layout,
        Connector(
            Anchor("routing", RelativePoint.left, offset_x=pt(-6)),
            PathAnchor("wire-3-1-3-2"),
            key="route-callout",
            gap=pt(5),
            stroke=Stroke(GRAY, pt(1.5), dash=(pt(4), pt(3))),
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


def tensor(name, dimensions, key, *, size=16):
    return text(
        Text.compose(
            identifier(name), "  ", Math(dimensions).as_inline(key="dimensions")
        ),
        size,
    ).key(key)


def _pipeline(parts, *, key="pipeline"):
    return Annotated(
        row(*(part.key(key) for key, part in parts), gap=35),
        *(edge(a, b, gap=4) for (a, _), (b, _) in zip(parts, parts[1:])),
    ).key(key)


def _matrix(padded):
    # The active 2×2 region stays blue as the extra row and column appear.
    return column(
        *(
            row(
                *(
                    reveal(
                        box(9, 9, BLUE if i < 2 and j < 2 else RED),
                        padded or (i < 2 and j < 2),
                    )
                    for i in range(3)
                ),
                gap=2,
            )
            for j in range(3)
        ),
        gap=2,
    )


def _weights(target, name, shape, key):
    return Label(
        Anchor(target, RelativePoint.top),
        tensor(name, shape, key),
        placement=Beside("above", gap=pt(28), alternatives=()),
        leader=Stroke(GRAY, pt(1.5)),
    )


def _dataflow(expression, pipeline, *details, links):
    """Keep the expression and inputs in place as the circuit changes."""
    return Annotated(
        stage(at(expression, 430, 24), at(pipeline, 430, 161), *details, h=394),
        _weights("conv", "cWgt", LARGE, "conv-weights"),
        _weights("matvec", "fWgt", SMALL, "weights"),
        Label(
            Anchor("input", RelativePoint.bottom),
            Math(INPUT).font(size=pt(15)),
            placement=Beside("below", gap=pt(10), alternatives=()),
        ),
        *links,
    )


EXPRESSION = "MatVec(fWgt, Flatten(Conv(cWgt, In)))"


def lowering(step: Lowering):
    expression = code(EXPRESSION, 23)
    if step >= Lowering.LOWER:
        expression = expression.highlight(
            "fWgt" if step is Lowering.PAD else "Conv(cWgt, In)",
            foreground=RED,
            background=ROSE,
        )
    pipeline = _pipeline(
        [
            ("input", node("In", 74, MIST, 49)),
            ("conv", node("Conv", 161, BLUE, 49)),
            ("flatten", node("Flatten", 118, MIST, 49)),
            ("matvec", node("MatVec", 161, BLUE, 49)),
        ]
    )

    def implementation(key, preparation, color):
        return column(
            _pipeline(
                [
                    (preparation, node(preparation, 110, color, 46)),
                    (f"{key}-call", node("MatVec", 126, TEAL, 46)),
                ],
                key=key + "-pipeline",
            ),
            Math(LARGE).font(size=pt(17)),
            align="center",
            gap=8,
        ).key(key)

    return _dataflow(
        expression,
        reveal(pipeline, step >= Lowering.PIPELINE),
        at(
            reveal(implementation("lower", "Slide2D", BLUE), step >= Lowering.LOWER),
            236,
            292,
        ),
        at(reveal(implementation("pad", "Pad", RED), step >= Lowering.PAD), 624, 292),
        at(reveal(label("Lower"), step >= Lowering.LOWER), 236, 364),
        at(
            reveal(
                row(_matrix(False), symbol("→", 20, RED), _matrix(True)),
                step >= Lowering.PAD,
            ),
            624,
            364,
        ),
        links=[
            Connector(
                Anchor(source, RelativePoint.bottom),
                Anchor(target, RelativePoint.top),
                key=f"{source}-to-{target}",
                route=Channel("preparation", "horizontal"),
                gap=pt(4),
                stroke=GRAY,
            )
            for source, target in (("conv", "lower"), ("matvec", "pad"))
        ],
    )


def invocation(step: Invocation):
    shared = step is Invocation.SHARED

    def call():
        return node("Invoke" if shared else "MatVec", 112, TEAL, 49)

    pipeline = _pipeline(
        [
            ("input", node("In", 74, MIST, 49)),
            ("slide", node("Slide2D", 110, BLUE, 49)),
            ("conv", call()),
            ("flatten", node("Flatten", 118, MIST, 49)),
            ("prepare", node("Pad", 83, RED, 49)),
            ("matvec", call()),
        ]
    )
    circuit = column(
        node("MatVec", 156, TEAL, 48),
        Math(LARGE).font(size=pt(17)),
        align="center",
        gap=7,
    ).key("circuit")
    # Dimension labels follow their calls. Their lower edges start the two
    # routes, leaving the entire formula clear of the wiring.
    links = []
    for call_key, key, side in (
        ("conv", "lower", RelativePoint.left),
        ("matvec", "pad", RelativePoint.right),
    ):
        links.extend(
            [
                Label(
                    Anchor(call_key, RelativePoint.bottom),
                    Math(LARGE).font(size=pt(16)),
                    key=key,
                    placement=Beside("below", gap=pt(14), alternatives=()),
                ),
                Connector(
                    Anchor(key, RelativePoint.bottom),
                    Anchor("circuit", side),
                    key=f"invoke-{key}",
                    route="orthogonal",
                    gap=pt(5),
                    stroke=Stroke(TEAL, pt(2)),
                ),
            ]
        )
    return _dataflow(
        code(EXPRESSION, 23),
        pipeline,
        at(reveal(circuit, shared), 547, 334),
        links=links,
    )


class Skeleton(StepEnum):
    ORIGINAL = auto()
    CONVOLUTION = auto()
    MATVEC = auto()
    DOT = auto()


def skeleton(step: Skeleton):
    def typed(name, dimensions):
        return column(
            node(name, 102, MIST, 36),
            Math(dimensions).font(size=pt(14)),
            align="center",
            gap=2,
        )

    original = Graph(
        {
            "conv": node("Conv", 110, BLUE),
            "w": typed("cWgt", LARGE),
            "in": typed("In", INPUT),
        },
        [edge("conv", "w", gap=2), edge("conv", "in", gap=2)],
        layout=TreeLayout(node_spacing=pt(18), layer_spacing=pt(58)),
    )
    nodes = {
        "conv": node("ConvSk", 112, BLUE),
        "w": typed("cWgt", LARGE),
        "in": typed("In", INPUT),
        "ab": node("A, b →", 109, ROSE),
        "mv": node("MatVecSk", 125, TEAL),
        "a": typed("A", LARGE),
        "b": typed("b", r"64 \times T"),
        "cd": node("c, d →", 105, ROSE),
        "dot": node("Dot", 105, INK),
    }
    links = [
        ("conv", "w"),
        ("conv", "in"),
        ("conv", "ab"),
        ("ab", "mv"),
        ("mv", "a"),
        ("mv", "b"),
        ("mv", "cd"),
        ("cd", "dot"),
    ]
    expanded = Graph(
        nodes,
        [edge(a, b, gap=2) for a, b in links],
        layout=TreeLayout(
            node_spacing=pt(20),
            layer_spacing=pt(25),
        ),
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
    return row(
        original.frame(width=pt(277), height=pt(160)),
        text("→", 42, RED),
        skeletons.at(step).frame(width=pt(520), height=pt(380)),
        gap=10,
    )


class Extraction(StepEnum):
    ORIGINAL = ("Original expression", "Two operators")
    SKELETON = ("Skeleton IR", Text.compose("Expose ", identifier("MatVec")))
    CLASSES = ("E-graph construction", "Build the e-classes")
    SATURATE = ("Saturation", "Apply the padding rule")
    EXTRACT = ("Extraction", Text.compose("Share one ", identifier("MatVec")))


def extraction(step: Extraction):
    def item(value, width, fill=MIST):
        return enode(value, width, fill, height=32, size=17)

    def single(value, width, fill=MIST):
        return eclass(
            {"op": item(value, width, fill)}, outlined=step >= Extraction.CLASSES
        )

    nodes = {
        "top": eclass(
            {
                "matvec": item(
                    "MatVecSk" if step >= Extraction.SKELETON else "MatVec",
                    140,
                    MIST if step >= Extraction.EXTRACT else MINT,
                ),
                "pad": item("Padded MatVecSk", 165, MINT),
            },
            outlined=step >= Extraction.CLASSES,
        ),
        "flatten": single("Flatten", 115),
        "f": single("fWgt", 85),
        "function": single("a, b →", 90, ROSE),
        "body": single("…", 45),
        "conv": single("ConvSk" if step >= Extraction.SKELETON else "Conv", 115, MINT),
        "in": single("In", 72),
        "c": single("cWgt", 86),
        "ab": single("A, b →", 100, ROSE),
        "mv": single("MatVecSk", 128, MINT),
    }
    links = [
        operand("top", "matvec", "flatten", aligned=True).tag("original-route"),
        operand("top", "matvec", "f").tag("original-route"),
        operand("flatten", "op", "conv", aligned=True).tag("original-route"),
        operand("top", "matvec", "function"),
        operand("function", "op", "body", aligned=True),
        operand("conv", "op", "in"),
        operand("conv", "op", "c", aligned=True).tag("original-route"),
        operand("conv", "op", "ab"),
        operand("ab", "op", "mv", aligned=True),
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
            stroke=Stroke(RED, pt(3)),
        ).tag("operand"),
    ]
    graph = Graph(
        nodes,
        links,
        layout=LayeredLayout(
            node_spacing=pt(35),
            layer_spacing=pt(41),
            constraints=[
                Align(Port("top", "matvec", side="bottom"), "flatten", "conv", "c"),
                Align("ab", "mv"),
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
            Extraction.SKELETON: GraphElements(nodes=["ab", "mv", "function", "body"]),
            Extraction.SATURATE: GraphElements(members=[("top", "pad")]),
            Extraction.EXTRACT: GraphElements(edges=["shared-matvec"]),
        },
    )
    title, detail = step.value
    return row(
        step.latest(stages.versions).key("extraction-graph"),
        column(
            label(title),
            text(detail, 23, INK, True),
            tensor("In", INPUT, "input-size"),
            tensor("cWgt", LARGE, "conv-size"),
            tensor("fWgt", SMALL, "fc-size"),
            gap=18,
        ).frame(width=pt(230), alignment=RelativePoint.left),
        gap=48,
    )
