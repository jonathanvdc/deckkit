"""Backup slides 30–49. Walk through Foresight's implementation choices."""

from __future__ import annotations

from enum import auto

from deckkit.animation import StepEnum
from deckkit.annotations import Anchor, Annotated, Connector
from deckkit.canvas import Stroke
from deckkit.geometry import RelativePoint
from deckkit.themes import SpanStyle
from deckkit.units import pt
from deckkit.views import (
    AlignedMath,
    Grid,
    GridRow,
    Highlight,
    Math,
    MathEvolution,
    MathSelection,
    Text,
    TextSpan,
    Variants,
)

from . import charts, history, listings, rewriting, strategies
from . import illustrations as art
from .diagrams import (
    ACTIVE_CLASSES,
    ACTIVITY,
    ALL_CLASSES,
    COSTS,
    Analysis,
    Incremental,
    Programmable,
    Rewrite,
    class_tag,
    egraph,
    incremental_graph,
    rewrite_cycle,
)
from .style import (
    BLUE,
    GRAY,
    INK,
    MINT,
    MIST,
    RED,
    TEAL,
    Page,
    block,
    code,
    column,
    emphasis,
    identifier,
    inline_link,
    label,
    reveal,
    row,
    text,
)


class Landscape(StepEnum):
    EXTREMES = auto()
    CUSTOMIZED = auto()
    PROGRAMMABLE = auto()


def landscape(step: Landscape):
    def entry(name, projects, color=MIST):
        return row(block(name, 302, 78, color, 22), text(projects, 21), gap=26)

    customized = entry(
        "Library with custom tweaks",
        "Isaria (ASPLOS ’24), SymPy (GECCO ’23),\nIncremental EqSat (EGRAPHS ’25)",
        BLUE,
    )
    levels = (
        column(
            entry(
                "Vanilla EqSat library",
                "egg (POPL ’21), egglog (PLDI ’23),\nslotted (PLDI ’25)",
            ),
            Variants(
                {
                    Landscape.EXTREMES: customized.hidden(),
                    Landscape.CUSTOMIZED: customized,
                    Landscape.PROGRAMMABLE: block("Foresight", 754, 90, RED, 42),
                },
                selection=step,
                alignment=RelativePoint.left,
            ).key("middle-ground"),
            entry(
                "Custom implementation",
                "Peggy (PLDI ’11), Herbie (PLDI ’15),\nLIAR (CGO ’24), SkeleShare (CGO ’26)",
            ),
            gap=16,
        )
        .frame(width=pt(824))
        .key("levels")
    )

    def axis(start, end):
        return Connector(
            Anchor("levels", start), Anchor("levels", end), stroke=Stroke(GRAY, pt(2.5))
        )

    return column(
        text("Easier to use", 22, GRAY, True).frame(
            width=pt(824), alignment=RelativePoint.right
        ),
        Annotated(
            levels,
            axis(RelativePoint.top_left, RelativePoint.bottom_left),
            axis(RelativePoint.bottom_right, RelativePoint.top_right),
        ),
        text("More flexible", 22, GRAY, True),
        gap=12,
    )


def analyses(step: Analysis):
    def cost(expression, result, *stages):
        color = RED if step in stages else BLUE
        return (
            Math(expression).foreground_style(color),
            Math(result).foreground_style(color),
        )

    winners = tuple(
        (key, minimum.member) for key, minimum in COSTS.items() if step is minimum.step
    )
    return row(
        column(
            Grid(
                GridRow(
                    text("Derive", 23, INK, True),
                    text(
                        Text.compose("cost ", Math("c").as_inline(), " per e-node"), 23
                    ),
                ),
                GridRow(
                    text("Join", 23, INK, True),
                    text(
                        Text.compose(Math(r"\min(x, y)").as_inline(), " per e-class"),
                        23,
                    ),
                ),
                vertical_alignment="first_baseline",
                vertical_spacing=pt(6),
                horizontal_spacing=pt(24),
            ),
            reveal(
                AlignedMath(
                    cost(r"c(x+y)", "= 1 + c(x) + c(y)"),
                    cost(r"c(x \times y)", "= 3 + c(x) + c(y)", Analysis.ROOT),
                    cost(
                        r"c(x^y)",
                        "= 10 + c(x) + c(y)",
                        Analysis.SQUARE,
                        Analysis.CUBE,
                    ),
                    cost(r"c(\text{variable or constant})", "= 1", Analysis.LEAVES),
                    vertical_spacing=pt(7),
                )
                .font(size=pt(23))
                .key("cost-equations"),
                step >= Analysis.RULES,
            ),
            reveal(
                text("What if the metadata doesn’t fit?", 24, RED, True),
                step >= Analysis.LIMITS,
            ),
            gap=26,
        ),
        egraph(Rewrite.SUM, costs=step, focus=winners, accent=RED),
        gap=55,
    )


SQUARE = MathSelection.term("square")
POWER_DERIVATION = MathEvolution(
    {
        Incremental.INITIAL: r"\term{square}{v^2}",
        Incremental.SQUARE: r"\term{square}{v^2} = v \cdot v",
        Incremental.CUBE: r"\term{square}{v^2} = v \cdot v",
        Incremental.PRODUCT: r"v^3 = v \cdot \term{square}{v^2}",
        Incremental.QUESTION: r"v^3 = v \cdot \term{square}{(v \cdot v)}",
    }
)


def incremental(step: Incremental):
    show_cube = step >= Incremental.CUBE
    reuse = POWER_DERIVATION.at(
        step,
        reserve="both",
        alignment=RelativePoint.left,
        vertical_alignment="first_baseline",
    ).style(SQUARE, foreground=TEAL)
    if step >= Incremental.PRODUCT:
        reuse = reuse.decorate(SQUARE, Highlight(MINT, padding=pt(2.5)))

    def expression(heading, n, product, start, *, previous=False):
        return column(
            label(heading, GRAY if previous else RED),
            code(f"pow(v, {n})", 25, GRAY if previous else INK),
            reveal(code("→ " + product, 25, GRAY if previous else TEAL), step >= start),
            gap=6,
        )

    details = column(
        expression(
            "Previous expression", 2, "v * v", Incremental.SQUARE, previous=show_cube
        ),
        reveal(
            expression("New expression", 3, "v * v * v", Incremental.PRODUCT), show_cube
        ),
        gap=24,
    ).frame(width=pt(300), alignment=RelativePoint.left)
    return row(
        column(reuse.font(size=pt(42)).key("reuse"), details, gap=33),
        incremental_graph(step),
        gap=79,
    )


class Metadata(StepEnum):
    GRAPH = auto()
    SEPARATE = auto()
    VALUES = auto()
    OBSERVE = auto()


def metadata(step: Metadata, *, active=False):
    if active:
        heading = "Track active e-classes"
        annotated = ACTIVE_CLASSES
        bare = ALL_CLASSES
        values = ACTIVITY
    else:
        heading = "Derive and join costs"
        annotated = egraph(Rewrite.SUM, costs=Analysis.LIMITS)
        bare = egraph(Rewrite.SUM)
        values = {key: minimum.value for key, minimum in COSTS.items()}

    entries = [
        row(
            class_tag(key),
            code(f"→ {value}", 18, GRAY if value == "done" else INK),
            gap=4,
        )
        for key, value in values.items()
    ]
    table = Grid(
        GridRow(*entries[:3]),
        GridRow(*entries[3:]),
        horizontal_spacing=pt(22),
        vertical_spacing=pt(5),
    )
    observer = Text.compose(
        "Observe ",
        TextSpan("e-node additions", SpanStyle(foreground=BLUE)),
        " and ",
        TextSpan("e-class unions", SpanStyle(foreground=TEAL)),
    )
    separate = step >= Metadata.SEPARATE
    frames = Grid(
        GridRow(
            annotated.frame(width=pt(370), height=pt(286)).key("annotated"),
            None,
            reveal(bare.frame(width=pt(370), height=pt(286)), separate).key("bare"),
        ),
        GridRow(
            text(heading, 24, INK, True),
            None,
            reveal(
                row(text("+", 30, BLUE, True), table, gap=12),
                step >= Metadata.VALUES,
            ).key("side-table"),
        ),
        GridRow(
            None,
            None,
            reveal(
                text(observer, 20, INK, True),
                step >= Metadata.OBSERVE,
            ).key("observer"),
        ),
        alignment=RelativePoint.center,
        vertical_spacing=pt(14),
        horizontal_spacing=pt(46),
    )
    return Annotated(
        frames,
        Connector(
            Anchor("annotated", RelativePoint.right),
            Anchor("bare", RelativePoint.left),
            gap=pt(8),
            stroke=Stroke(INK, pt(3)),
            key="separate",
        ),
    )


class AttachAnalyses(StepEnum):
    STRATEGY = auto()
    ANALYSES = auto()


def metadata_listing(step: AttachAnalyses | None = None):
    # Align the strategy, the added analysis pass and the observer interface.
    strategy = code(listings.STRATEGIES["stable"], 26)
    added = code(
        "  .addAnalyses(\n"
        "    costAnalysis,\n"
        "    extractionAnalysis,\n"
        "    typeAnalysis)",
        26,
    ).style("addAnalyses", emphasis(RED))
    interface = (
        code(
            "interface Metadata:\n\n"
            "  def onAddMany(\n"
            "    added: Seq[(ENode, EClass)],\n"
            "    after: EGraph) → Metadata\n\n"
            "  def onUnionMany(\n"
            "    equivalences: Set[Set[EClass]],\n"
            "    after: EGraph) → Metadata",
            26,
        )
        .style("onAddMany", emphasis(BLUE))
        .style("onUnionMany", emphasis(TEAL))
    )
    return Variants(
        {
            "strategy": column(
                strategy, reveal(added, step is AttachAnalyses.ANALYSES), gap=0
            ),
            "interface": interface,
        },
        selection="interface" if step is None else "strategy",
        alignment=RelativePoint.top_left,
    ).key("metadata-listing")


def backup():
    return [
        Page(
            "Single-threaded integer performance",
            history.cpu_history,
            history.CpuHistory,
            caption="B. A. Sylla   ·   SPECint with and without SIMD   ·   Sampled from plot",
        ).key("cpu-history"),
        Page(
            "Compute used to train AI systems",
            history.compute_history(),
            caption="Approximate values from the original plot",
        ).key("training"),
        Page(
            "Saturation loops",
            strategies.loops,
            strategies.Loop,
            emblem=art.emblem(art.haystack),
        ).key("loops"),
        Page(
            "Saturation strategies",
            strategies.compose,
            strategies.Strategy,
            emblem=art.emblem(art.strategies),
        ).key("strategies"),
        Page(
            "Parallel e-matching",
            rewriting.parallel_matching,
            rewriting.ParallelMatch,
            emblem=art.emblem(art.parallelism),
        ).key("parallel-matching"),
        Page(
            "Programmable, parallel equality saturation",
            rewrite_cycle,
            Programmable,
        ).key("programmable"),
        Page(
            "The equality saturation landscape",
            landscape,
            Landscape,
        ).key("libraries"),
        Page(
            "Saturation loops and library APIs",
            strategies.api,
            strategies.LoopOptions,
            emblem=art.emblem(art.haystack),
        ).key("loop-api"),
        Page(
            "Parallel e-matching",
            strategies.parallel,
            strategies.Parallelism,
            emblem=art.emblem(art.parallelism),
        ).key("parallelism"),
        *strategies.comparisons(),
        Page(
            "E-class analyses",
            analyses,
            Analysis,
        ).key("analyses"),
        Page(
            "Incremental equality saturation",
            incremental,
            Incremental,
        ).key("incremental"),
        Page(
            "Generalized metadata",
            metadata,
            Metadata,
            emblem=art.emblem(art.metadata),
        ).key("metadata"),
        Page(
            "Generalized metadata",
            lambda s: metadata(s, active=True),
            Metadata,
            emblem=art.emblem(art.metadata),
        ).key("metadata-active"),
        Page(
            "Generalized metadata",
            metadata_listing,
            AttachAnalyses,
            emblem=art.emblem(art.metadata),
        ).key("attach"),
        Page(
            "Metadata interface",
            metadata_listing(),
            emblem=art.emblem(art.metadata),
        ).key("metadata-api"),
        Page(
            "Saturation time · Horner and matrix chains",
            charts.relative_time,
            charts.RelativeTime,
            caption=charts.TIME_CAPTION,
        ).key("horn"),
        Page(
            Text.compose(
                "Parallel scaling on LIAR’s ",
                inline_link(
                    identifier("stencil2d"),
                    "component-scaling",
                    tooltip="Open the annotated figure",
                ),
                " kernel",
            ),
            charts.scaling,
            charts.Scaling,
            caption="Approximate speedups   ·   One thread = 1×",
        ).key("scaling"),
    ]
