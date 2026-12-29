"""The 29-slide talk. Each function describes one slide or a recurring composition."""

from __future__ import annotations

from enum import auto

from deckkit.animation import StepEnum
from deckkit.annotations import (
    Anchor,
    Annotated,
    BesidePath,
    Connector,
    InlinePath,
    Label,
    PathAnchor,
    Polyline,
)
from deckkit.canvas import Stroke
from deckkit.geometry import Point, RelativePoint
from deckkit.graphs import Edge, Graph, GraphElements, GraphEvolution, TreeLayout
from deckkit.units import pt
from deckkit.views import (
    EdgeInsets,
    SharedWidthGroup,
)

from . import chapters, charts, circuits, diagrams, history, liar, rewriting
from . import illustrations as art
from .diagrams import DOUBLE, POWER, RESULT, SOURCE
from .style import (
    BLUE,
    GRAY,
    INK,
    PAPER,
    RED,
    ROSE,
    Page,
    at,
    box,
    code,
    column,
    emphasis,
    reveal,
    stage,
    symbol,
    text,
)


class Traditional(StepEnum):
    SOURCE = auto()
    TARGET = auto()
    TRANSLATION = auto()
    COMPILER = auto()

    @property
    def show_translation(self) -> bool:
        return self >= Traditional.TRANSLATION


class Modern(StepEnum):
    HARDWARE = auto()
    QUESTION = auto()
    EQUALITY = auto()

    @property
    def show_translation(self) -> bool:
        return self >= Modern.QUESTION


def workflow(step: Traditional | Modern):
    modern = isinstance(step, Modern)
    source = "MatMul(A, B)" if modern else SOURCE
    midline = 250
    hardware_x = 746
    chip_scale = 1.22
    fork_x = 593
    left = (
        at(art.programmer(scale=1.39), 113, 107),
        at(code(source, 26).key("program"), 113, midline),
    )
    if modern:
        middle = "Equality saturation" if step is Modern.EQUALITY else "Compiler?"
        show_middle = step.show_translation
        # One translator has two possible targets. Both wires share the trunk.
        hardware = (
            at(art.chip("TPU", scale=chip_scale).key("TPU"), hardware_x, 101),
            at(art.chip("FPGA", scale=chip_scale).key("FPGA"), hardware_x, 299),
        )
        destinations = ("TPU", "FPGA")
    else:
        middle = "Compiler"
        show_middle = step is Traditional.COMPILER
        hardware = (
            at(
                reveal(art.chip("CPU", scale=1.39), step >= Traditional.TARGET),
                hardware_x,
                107,
            ),
            at(
                reveal(
                    code("mul  x1, x0, x0\nmul  x1, x1, x0\nlsl  x0, x1, #1", 24),
                    step >= Traditional.TARGET,
                ).key("instructions"),
                hardware_x,
                midline,
            ),
        )
        destinations = ("instructions",)

    def arrow(target):
        route = (
            Polyline(
                Point(pt(fork_x), pt(midline)),
                Anchor(target, offset_x=pt(fork_x - hardware_x)),
            )
            if modern
            else "straight"
        )
        return Connector(
            Anchor("program", RelativePoint.right),
            Anchor(target, art.CHIP_INPUT if modern else RelativePoint.left),
            key=target + "-route",
            stroke=Stroke(RED, pt(4), line_join="round"),
            route=route,
            gap=pt(22),
            visible=step.show_translation,
        )

    return Annotated(
        stage(*left, *hardware, h=400),
        *(arrow(target) for target in destinations),
        Label(
            # Hold the wand in place when the route forks on slide 4.
            PathAnchor(
                destinations[0] + "-route", at=0.55 if modern else 0.5, segment=0
            ),
            column(
                art.haystack(scale=0.88) if step is Modern.EQUALITY else art.wand(),
                text(middle, 28, INK if step is Modern.QUESTION else RED, True),
                align="center",
                gap=13,
            ),
            placement=BesidePath("above", gap=pt(21)),
            visible=show_middle,
        ),
    )


class PhaseOrder(StepEnum):
    SOURCE = auto()
    CHOICES = auto()
    TERMS = auto()
    PREFERRED = auto()


def phase_order(step: PhaseOrder):
    outputs = (RESULT, "pow(v, 3) + pow(v, 3)")
    next_terms = (
        "2 * v * v * pow(v, 1)",
        "v * pow(v, 2) + v * pow(v, 2)",
        "v * pow(v, 2) + pow(v, 3)",
        "pow(v, 3) + v * pow(v, 2)",
    )
    preferred = step is PhaseOrder.PREFERRED

    def expression(term, rank):
        value = code(term, 17)
        if preferred and rank == 0:
            return value.style(term, emphasis(RED, ROSE))
        return value

    choices = {f"choice-{i}": expression(term, i) for i, term in enumerate(outputs)}
    width = SharedWidthGroup()
    terms = {
        f"term-{i}": expression(term, i).shared_width(width, alignment="leading")
        for i, term in enumerate(next_terms)
    }
    links = []
    labels = []

    def branch(source, target, rule, *, inline=False, side="above"):
        key = f"{source}-to-{target}"
        chosen = preferred and target in {"choice-0", "term-0"}
        links.append(
            Edge(
                Anchor(source, RelativePoint.right),
                Anchor(target, RelativePoint.left),
                key=key,
                route="straight",
                stroke=Stroke(RED if chosen else GRAY, pt(3 if chosen else 2.2)),
                gap=pt(9),
                label_clearance=pt(8 if inline else 22),
            )
        )
        labels.append(
            Label(
                PathAnchor(key),
                symbol(rule, 16, BLUE),
                key=f"rule-{key}",
                placement=InlinePath(padding=pt(5))
                if inline
                else BesidePath(side, gap=pt(11)),
                rotation="tangent" if inline else None,
            ).tag("rewrite-item")
        )

    branch("source", "choice-0", POWER.name, inline=True)
    branch("source", "choice-1", DOUBLE.name, inline=True)
    branch("choice-0", "term-0", POWER.name)
    branch("choice-0", "term-1", DOUBLE.name, side="below")
    branch("choice-1", "term-2", POWER.name)
    branch("choice-1", "term-3", POWER.name, side="below")

    expressions = {"source": code(SOURCE, 17), **choices, **terms}
    tree = Graph(
        {key: value.tag("rewrite-item") for key, value in expressions.items()},
        links,
        layout=TreeLayout(direction="right", node_spacing=pt(54)),
        annotations=labels,
    ).key("phase-tree")
    expansion = GraphEvolution.revealing(
        tree,
        {
            PhaseOrder.SOURCE: GraphElements(),
            PhaseOrder.CHOICES: GraphElements(nodes=choices),
            PhaseOrder.TERMS: GraphElements(nodes=terms),
        },
    )
    # Leave the same space below the tree as the feedback loop on the next slide.
    return diagrams.rewrite_example(
        step.latest(expansion.versions).padding(EdgeInsets(bottom=pt(55)))
    )


def introduction():
    return [
        Page(
            "",
            chapters.cover,
            chapters.Agenda,
        ).key("agenda"),
        Page(
            "Traditional workflow",
            workflow,
            Traditional,
        ).key("traditional"),
        Page(
            "CPU performance vs workloads",
            history.workloads,
            history.Workloads,
            caption=history.history_caption,
        ).key("workloads"),
        Page(
            "Modern hardware",
            workflow,
            Modern,
        ).key("modern"),
        Page(
            "",
            stage(
                box(960, 540, INK),
                at(
                    column(
                        art.haystack(on_dark=True, scale=1.73),
                        chapters.chapter_title("Equality saturation", 62, PAPER),
                        gap=28,
                        align="center",
                    ),
                    480,
                    260,
                ),
                w=960,
                h=540,
            ),
        ).key("equality"),
        Page(
            "Phase ordering problem",
            phase_order,
            PhaseOrder,
            emblem=lambda step: reveal(
                art.emblem(art.haystack), step is PhaseOrder.PREFERRED
            ),
        ).key("phase-order"),
        Page(
            "Equality saturation",
            diagrams.rewrite_cycle,
            diagrams.RewriteCycle,
            emblem=art.emblem(art.haystack),
        ).key("saturation"),
    ]


def recognition():
    return [
        chapters.chapter("LIAR", art.abstraction(scale=1.10)).key("liar"),
        Page(
            "Latent idiom recognition",
            liar.idioms,
            liar.Recognition,
        ).key("recognition"),
        chapters.ingredients(
            "LIAR",
            ("Minimalist IR", art.abstraction(scale=1.23), "minimal-ir"),
            ("Rewrite rules", art.rewrite(scale=1.23), "fold"),
            ("Equality saturation", art.haystack(scale=1.23), "saturation"),
        ).key("liar-ingredients"),
        Page(
            "Minimalist IR",
            liar.minimalist,
            liar.Primitives,
            emblem=art.emblem(art.abstraction),
        ).key("minimal-ir"),
        Page(
            "Minimalist IR, applied",
            liar.idioms,
            liar.Programs,
            emblem=art.emblem(art.abstraction),
        ).key("programs"),
        Page(
            "LIAR in action",
            liar.rewrites,
            liar.Fold,
            caption=liar.binder_caption(),
            emblem=art.emblem(art.rewrite, art.haystack),
        ).key("fold"),
        Page(
            "Run time speedup with parallel CPU BLAS",
            charts.runtime,
            charts.Speedups,
            caption="Relative to PolyBench C kernels",
        ).key("speedups"),
    ]


def hardware():
    return [
        chapters.chapter("SkeleShare", art.network(scale=1.23)).key("skeleshare"),
        Page(
            "FPGAs · Programmable circuits",
            circuits.fpga(),
        ).key("fpga"),
        Page(
            "Resource sharing for FPGAs",
            circuits.lowering,
            circuits.Lowering,
        ).key("lowering"),
        Page(
            "Resource sharing for FPGAs",
            circuits.invocation,
            circuits.Invocation,
        ).key("invocation"),
        chapters.ingredients(
            "SkeleShare",
            ("Skeleton IR", art.network(scale=1.23), "skeleton-ir"),
            ("Sharing extractor", art.sharing(scale=1.23), "extraction"),
            ("Equality saturation", art.haystack(scale=1.23), "saturation"),
        ).key("hardware-ingredients"),
        Page(
            "Skeleton IR",
            circuits.skeleton,
            circuits.Skeleton,
            emblem=art.emblem(art.network),
        ).key("skeleton-ir"),
        Page(
            "Equality saturation with sharing",
            circuits.extraction,
            circuits.Extraction,
            emblem=art.emblem(art.sharing, art.haystack),
        ).key("extraction"),
        Page(
            "Throughput compared with prior work",
            charts.throughput,
            charts.Throughput,
            caption="Approximate GOPS",
        ).key("throughput"),
    ]


def engine():
    return [
        chapters.chapter("Foresight", art.parallelism(scale=1.23)).key("foresight"),
        chapters.ingredients(
            "Foresight",
            ("Strategies", art.strategies(scale=1.23), "strategies"),
            ("Parallelism", art.parallelism(scale=1.23), "matching"),
            ("Generalized metadata", art.metadata(scale=1.23), "metadata"),
            resources=chapters.project_names(),
        ).key("engine-ingredients"),
        Page(
            "E-matching and rewriting",
            rewriting.matching,
            rewriting.Matching,
            emblem=art.emblem(art.parallelism),
        ).key("matching"),
        Page(
            "Parallel rewriting",
            rewriting.parallel_rewrite,
            rewriting.ParallelRewrite,
            emblem=art.emblem(art.parallelism),
        ).key("parallel"),
        Page(
            "Parallel rewriting",
            rewriting.commands,
            rewriting.Commands,
            emblem=art.emblem(art.parallelism),
        ).key("command-order"),
        Page(
            "Saturation speedup for idiom recognition",
            charts.saturation,
            charts.Speedups,
            caption=charts.SATURATION_CAPTION,
        ).key("saturation-speedups"),
    ]
