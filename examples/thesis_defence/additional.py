"""LIAR and SkeleShare examples on slides 61–66."""

from __future__ import annotations

from dataclasses import dataclass
from enum import auto

from deckkit.animation import StepEnum
from deckkit.annotations import (
    Anchor,
    Annotated,
    BesidePath,
    Bracket,
    Connector,
    Label,
    PathAnchor,
)
from deckkit.canvas import Stroke
from deckkit.geometry import RelativePoint
from deckkit.themes import Color, SpanStyle
from deckkit.units import pt
from deckkit.views import (
    Grid,
    GridCell,
    GridRow,
    TextSelection,
    Variants,
    ViewThatFits,
)

from . import charts
from . import illustrations as art
from .circuits import padding_example
from .liar import (
    array_primitives,
    binder_caption,
    fold_graph,
)
from .style import (
    BLUE,
    GRAY,
    INK,
    MIST,
    PAPER,
    RED,
    ROSE,
    TEAL,
    Page,
    at,
    block,
    box,
    code,
    column,
    comparison,
    emphasis,
    label,
    panel,
    reveal,
    row,
    stage,
    text,
)


class Ingredients(StepEnum):
    INITIAL = auto()
    PRIMITIVES = auto()
    RULES = auto()
    GRAPH = auto()


def three_ingredients(step: Ingredients):
    def ingredient(name, start, icon, example, width):
        return panel(
            name,
            Variants(
                {"icon": icon(scale=1.15), "example": example},
                selection="example" if step >= start else "icon",
            ).frame(width=pt(width), height=pt(320)),
            width,
            RED if step is start else INK,
        )

    rules = column(
        column(
            code("build(N, f)@i = f(i)", 20).style("build", emphasis(BLUE)),
            text("8 language rules", 19, GRAY),
            gap=8,
        ),
        column(
            code("fill(c) = build(N, λi. c)", 20).style("fill", emphasis(BLUE)),
            text("10 BLAS idioms\n11 PyTorch idioms", 19, GRAY),
            gap=8,
        ),
        gap=38,
    )
    return row(
        ingredient(
            "Minimalist IR",
            Ingredients.PRIMITIVES,
            art.abstraction,
            array_primitives(),
            236,
        ),
        ingredient(
            "Language rules + library idioms",
            Ingredients.RULES,
            art.rewrite,
            rules,
            304,
        ),
        ingredient(
            "Equality saturation", Ingredients.GRAPH, art.haystack, fold_graph(), 244
        ),
        gap=38,
    )


class Approach(StepEnum):
    INITIAL = auto()
    DSL = auto()
    SKELETON = auto()
    SATURATION = auto()
    TRANSFORMATIONS = auto()
    DECISION = auto()
    SHARING = auto()
    SYNTHESIS = auto()


def _expression(source, operator, color, size=21):
    return code(source, size).style(operator, emphasis(color))


def approach(step: Approach):
    phases = (
        (Approach.DSL, "DSL", 124, INK),
        (Approach.SKELETON, "Skeleton IR", 142, INK),
        (Approach.SATURATION, "Equality saturation", 176, BLUE),
        (Approach.SHARING, "Skeleton IR with\nshared functions", 162, TEAL),
        (Approach.SYNTHESIS, "Synthesis", 104, BLUE),
    )

    pipeline = row(
        *(
            reveal(block(title, width, 64, color, 19), step >= start).key(start.name)
            for start, title, width, color in phases
        ),
        gap=31,
    ).key("pipeline")

    def sample(phase, source):
        return Label(
            Anchor(phase.name, RelativePoint.top_left, offset_y=pt(-16)),
            source,
            alignment=RelativePoint.bottom_left,
        )

    def insight(number, topic):
        return row(text(str(number), 26, RED, True), text(topic, 21, INK, True))

    shared = code("let dot = c, d → Dot(c, d)\nMatVecSk(A, b, dot)", 17).style(
        TextSelection.literal("dot", occurrence="all"),
        emphasis(TEAL),
    )
    components = column(
        block("Cost model", 184, 46, MIST, 19),
        block("Outlining extractor", 184, 46, MIST, 19),
        block("Transform rules", 184, 46, MIST, 19),
        gap=7,
    )
    return Annotated(
        stage(at(pipeline, 0, 118, RelativePoint.left), h=366),
        *(
            Connector(
                Anchor(start.name, RelativePoint.right, offset_x=pt(4)),
                Anchor(start.name, RelativePoint.right, offset_x=pt(27)),
                stroke=GRAY,
                # The last handoff enters with synthesis, like the original.
                visible=step >= Approach.SYNTHESIS
                if start is Approach.SHARING
                else None,
                key=f"after-{start.name}",
            )
            for start, *_ in phases
        ),
        sample(Approach.DSL, _expression("MatVec(A, b)", "MatVec", TEAL, 17)),
        sample(
            Approach.SKELETON,
            _expression("MatVecSk(A, b,\n  c, d → Dot(c, d))", "MatVecSk", TEAL, 17),
        ),
        sample(Approach.SHARING, shared),
        Label(
            Anchor(Approach.SKELETON.name, RelativePoint.bottom, offset_y=pt(63)),
            insight(1, "Multi-level\nabstraction"),
            alignment=RelativePoint.top,
            key="abstraction",
        ),
        Connector(
            Anchor("abstraction", RelativePoint.top),
            Anchor(Approach.SKELETON.name, RelativePoint.bottom),
            stroke=RED,
            gap=pt(8),
        ),
        Label(
            Anchor(Approach.SATURATION.name, RelativePoint.bottom, offset_y=pt(15)),
            components,
            alignment=RelativePoint.top,
            key="components",
        ),
        Label(
            Anchor(
                "components",
                RelativePoint.bottom_right,
                offset_x=pt(69),
                offset_y=pt(-23),
            ),
            insight(2, "Transformations"),
            alignment=RelativePoint.left,
            key="transformations",
            visible=step >= Approach.TRANSFORMATIONS,
        ),
        Connector(
            Anchor("transformations", RelativePoint.left),
            Anchor("components", RelativePoint.bottom_right, offset_y=pt(-23)),
            stroke=RED,
            gap=pt(10),
        ),
        Connector(
            Anchor("components", RelativePoint.top_right),
            Anchor("components", RelativePoint.bottom_right, offset_y=pt(-53)),
            route=Bracket("right", depth=pt(15)),
            end_marker="none",
            gap=pt(9),
            stroke=RED,
            visible=step >= Approach.DECISION,
            key="decision",
        ),
        Label(
            PathAnchor("decision", segment=1),
            insight(3, "Decision-making\nmechanism"),
            placement=BesidePath(side="right", gap=pt(45)),
        ),
    )


class SkeletonIR(StepEnum):
    SOURCE = auto()
    MATVEC = auto()
    CONVOLUTION = auto()


class Tiling(StepEnum):
    INITIAL = auto()
    TILE = auto()
    PAD = auto()
    SHARED = auto()


def transformations(step: SkeletonIR | Tiling):
    tiling = isinstance(step, Tiling)
    show_matvec = tiling or step >= SkeletonIR.MATVEC
    show_conv = tiling or step >= SkeletonIR.CONVOLUTION
    sharing = step is Tiling.SHARED

    def nested(view, call):
        # The shared call takes on the same treatment as the circuit on slide 18.
        return view.style(
            call,
            emphasis(PAPER, TEAL) if sharing else emphasis(TEAL),
            key="inner",
        )

    matvec = _expression("MatVecSk(A, b, c, d → Dot(c, d))", "MatVecSk", TEAL).style(
        "Dot", SpanStyle(weight="bold")
    )
    inputs = "A, B" if tiling else "A, b"
    call = f"MatVecSk({inputs}, …)"
    convolution = nested(
        _expression(f"ConvSk(Wgt, In, {inputs} → {call})", "ConvSk", BLUE), call
    )
    forms = []
    if tiling:
        inner = "MatVecSk(C, D, …)"
        tiled = _expression(
            f"TiledMatVecSk(A, B, C, D → {inner})", "TiledMatVecSk", INK
        )
        padded = nested(
            _expression(f"PaddedMatVecSk(A, B, C, D → {inner})", "PaddedMatVecSk", RED),
            inner,
        )
        if not sharing:
            padded = padded.highlight(
                TextSelection.covering_lines("PaddedMatVecSk"), background=ROSE
            )
        for start, view in ((Tiling.TILE, tiled), (Tiling.PAD, padded.key("padded"))):
            forms.append(
                GridRow(
                    None,
                    reveal(text("=", 24, GRAY, True), step >= start),
                    reveal(view, step >= start),
                )
            )
    rules = Grid(
        GridRow(label("DSL", INK), None, label("Skeleton IR", INK)),
        GridRow(box(171, 2, INK), None, box(597, 2, INK)),
        GridRow(
            _expression("MatVec(A, b)", "MatVec", TEAL),
            reveal(text("→", 25, RED, True), show_matvec),
            reveal(matvec, show_matvec),
        ),
        *forms,
        GridRow(None),
        GridRow(
            _expression("Conv(Wgt, In)", "Conv", BLUE),
            reveal(text("→", 25, RED, True), show_conv),
            reveal(convolution.key("convolution"), show_conv),
        ),
        horizontal_spacing=pt(32),
        vertical_spacing=pt(24),
        alignment=RelativePoint.left,
    )
    if not tiling:
        return rules
    return Annotated(
        rules,
        Connector(
            Anchor.descendant("padded", "inner", RelativePoint.bottom),
            Anchor.descendant("convolution", "inner", RelativePoint.top),
            route="orthogonal",
            stroke=Stroke(RED, pt(2.8)),
            gap=pt(5),
            visible=sharing,
            key="shared-implementation",
        ),
    )


@dataclass(frozen=True)
class Operation:
    name: str
    title: str
    color: Color
    transforms: tuple[tuple[str, tuple[str, ...]], ...]

    def full_row(self):
        def detail(action, axes):
            label = text(action, 24, INK, True)
            if axes:
                return column(label, text("\n".join(axes), 22), gap=5)
            if action == "Pad":
                return row(text(action, 24, RED, True), padding_example(), gap=22)
            return label

        op = block(self.name, 175, 64, self.color, 25, literal=True)
        return GridRow(
            GridCell(op, alignment=RelativePoint.left),
            *(
                GridCell(detail(action, axes), column_span=3 - len(self.transforms))
                for action, axes in self.transforms
            ),
            alignment=RelativePoint.top_left
            if self.name == "Conv"
            else RelativePoint.left,
        )

    def inset(self):
        lines = [
            f"{action} {axis.lower()}" if axis else action
            for action, axes in self.transforms
            for axis in axes or ("",)
        ]
        details = text("\n".join(lines), 20)
        if self.name == "MatVec":
            details = details.highlight("Pad", background=ROSE, foreground=RED)
        return self.title, column(code(self.name, 19, self.color), details), self.color


def transform_catalogue():
    # Keep the transformation names and axes in sync in both layouts.
    conv = Operation(
        "Conv",
        "Convolution",
        BLUE,
        (
            ("Tile", ("Width and height", "Output channels", "Input channels")),
            ("Pad", ("Width and height",)),
        ),
    )
    matvec = Operation(
        "MatVec", "Matrix–vector product", TEAL, (("Tile", ()), ("Pad", ()))
    )
    dot = Operation("Dot", "Dot product", INK, (("Change parallelism", ()),))
    separator = GridRow(GridCell(box(772, 2, MIST), column_span=3))
    catalogue = Grid(
        conv.full_row(),
        separator,
        matvec.full_row(),
        separator,
        dot.full_row(),
        horizontal_spacing=pt(60),
        vertical_spacing=pt(23),
    )
    compact = comparison(conv.inset(), matvec.inset(), dot.inset(), gap=36)
    return ViewThatFits(catalogue, compact).key("catalogue")


def slides():
    return [
        Page(
            "Three ingredients",
            three_ingredients,
            Ingredients,
            caption=lambda step: reveal(binder_caption(), step >= Ingredients.GRAPH),
        ).key("ingredients"),
        Page(
            "Throughput with fewer multipliers",
            lambda s: charts.throughput(s, data=charts.SMALL, maximum=150),
            charts.Throughput,
            caption="Approximate GOPS",
        ).key("small-fpga"),
        Page(
            "How SkeleShare chooses hardware to share",
            approach,
            Approach,
        ).key("approach"),
        Page(
            "Ingredient 1  /  Skeleton IR",
            transformations,
            SkeletonIR,
            emblem=art.emblem(art.network),
        ).key("skeleton-details"),
        Page(
            "Ingredient 2  /  Transformations",
            transform_catalogue(),
            emblem=art.emblem(art.rewrite),
        ).key("transformations"),
        Page(
            "Tiling and padding",
            transformations,
            Tiling,
            emblem=art.emblem(art.sharing),
        ).key("tiling"),
    ]
