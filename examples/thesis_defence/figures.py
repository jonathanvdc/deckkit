"""The paper's figures and tables, rebuilt from code, measurements and text."""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from operator import itemgetter

from deckkit.annotations import Anchor, Annotated, Connector
from deckkit.canvas import Stroke
from deckkit.fonts import Font
from deckkit.geometry import RelativePoint
from deckkit.themes import Typography
from deckkit.units import pt
from deckkit.views import (
    CompositeView,
    Grid,
    GridRow,
    Highlight,
    Strikethrough,
    Text,
    TextSelection,
    TextSpan,
    View,
)
from deckkit.views.semantic import CellStyle, ColumnWidth, RowStyle, Table, TableColumn

from . import charts, listings
from .rewriting import outline_operands
from .strategies import style_policies
from .style import (
    BLUE,
    GRAY,
    INK,
    MINT,
    MIST,
    PAPER,
    RED,
    ROSE,
    SANS,
    TEAL,
    Page,
    block,
    code,
    column,
    comparison,
    comparison_rows,
    emphasis,
    identifier,
    inline_link,
    label,
    row,
    text,
)


def kernel(name: str) -> Text:
    return Text.compose(TextSpan.code(name))


def megabytes(value: str) -> Text:
    return Text(f"{value}\u00a0MB")


def speedup(value: str) -> Text:
    return text(value, 24, BLUE if value != "1×" else GRAY, True)


def calls(value: str) -> Text:
    """Set each routine in code and draw the eye to matrix multiplication."""
    matrix_product = emphasis(TEAL)
    parts = re.split(r"\b([A-Za-z_]\w*)\b", value)

    def call(name: str) -> TextSpan:
        return TextSpan.code(name, matrix_product if name == "gemm" else None)

    return Text.compose(*(call(s) if i % 2 else s for i, s in enumerate(parts)))


def field(
    header: str,
    index: int,
    weight: float = 1,
    cell: Callable[[str], Text] | None = None,
    *,
    numeric: bool = False,
) -> TableColumn[tuple[str, ...], str]:
    return TableColumn(
        header,
        itemgetter(index),
        key=header,
        cell=cell,
        style=CellStyle(
            alignment=RelativePoint.right if numeric else RelativePoint.left
        ),
        width=ColumnWidth(weight=weight),
    )


def table(
    columns: Sequence[TableColumn[tuple[str, ...], str]],
    width: int,
    rows: Sequence[tuple[str, ...]],
    size: int = 19,
) -> View:
    return (
        Table(
            rows,
            row_key=itemgetter(0),
            columns=columns,
            pptx="native",
        )
        .style(
            header=RowStyle(
                background=INK,
                foreground=PAPER,
                font=Typography(Font(SANS.family, 700), pt(size)),
            ),
            body=RowStyle(foreground=INK, font=Typography(SANS, pt(size))),
            alternate_row=RowStyle(background=MIST),
            cell=CellStyle(padding=pt(size * 0.52)),
        )
        .key("results-table")
        .frame(width=pt(width))
    )


def rewriting():
    sequential = """def rewrite_sequential(egraph, rules):
  matches = []
  for r in rules:
    for ecls in egraph.classes:
      case egraph.matchAndCompress(r, ecls) of
        Some(Match(data)):
          matches.append(Match(data))
        None:
          continue

  for match in matches:
    egraph.apply(match)"""
    parallel = """def rewrite_parallel(egraph, rules):
  matches = findMatches(rules, egraph.classes)
  commands = computeUpdates(matches)
  addCmds, unionCmds = simplifyAndBatch(
    commands
  )

  return egraph.addMany(addCmds)
               .unionMany(unionCmds)"""
    return comparison(
        (
            "Classic  /  Sequential graph mutations",
            code(sequential, 15)
            .style("matchAndCompress", emphasis(RED, ROSE))
            .style("apply", emphasis(RED, ROSE)),
            RED,
        ),
        (
            "Foresight  /  Parallel matching and update planning",
            code(parallel, 15)
            .style("findMatches", emphasis(TEAL, MINT))
            .style("computeUpdates", emphasis(TEAL, MINT)),
            TEAL,
        ),
        gap=28,
    )


@dataclass(frozen=True)
class AddDependencies(CompositeView):
    """Only mul depends on pow. Move plus into the first batch beside pow."""

    by_batch: bool

    def body(self, context):
        def operation(name):
            fill = MINT if name in {"pow", "plus"} else MIST
            return block(name, 96, 36, fill, 20, literal=True).key(name)

        if self.by_batch:
            rows = (
                GridRow(label("Batch 1", TEAL), operation("pow"), operation("plus")),
                GridRow(label("Batch 2", BLUE), operation("mul")),
            )
        else:
            rows = (
                GridRow(label("Match 1", GRAY), label("Match 2", GRAY)),
                GridRow(operation("pow")),
                GridRow(operation("mul"), operation("plus")),
            )

        return Annotated(
            Grid(
                *rows,
                alignment=RelativePoint.center,
                horizontal_spacing=pt(20),
                vertical_spacing=pt(22),
            ),
            Connector(
                Anchor("pow", RelativePoint.bottom),
                Anchor("mul", RelativePoint.top),
                stroke=Stroke(GRAY, pt(1.75)),
                gap=pt(2),
            ),
        )


def batching():
    initial, simplified, batched = (
        code(doc, 18, leading=1.2)
        for doc in (listings.INITIAL, listings.ANNOTATED, listings.REORDERED)
    )
    return column(
        comparison(
            (
                "Initial commands",
                outline_operands(
                    initial.decorate(listings.REMOVED_ADD, Strikethrough(RED))
                ),
                GRAY,
            ),
            (
                "After simplification",
                outline_operands(
                    simplified.decorate(listings.REUSED_CLASS, Highlight(MINT)).style(
                        listings.REUSED_CLASS, emphasis(TEAL)
                    )
                ),
                GRAY,
            ),
            (
                "Reordered commands",
                outline_operands(
                    batched.highlight(
                        listings.INDEPENDENT_ADDS, foreground=TEAL, background=MINT
                    )
                ),
                INK,
            ),
            gap=36,
        ),
        row(
            AddDependencies(by_batch=False),
            text("→", 56, INK, True),
            AddDependencies(by_batch=True),
            gap=62,
        ),
        align="center",
        gap=18,
    )


def policy():
    # The paper shows condensed loops. Slides 37 and 39 spell out the
    # assignment of the new e-graph at the end of each iteration.
    classic = """def saturate_naive(egraph, rules):
  while true:
    egraph' = rewrite(egraph, rules)
    if egraph' == egraph:
      return egraph'"""
    general = """def saturate(egraph, rules, condition, scheduler):
  i = 0
  while true:
    egraph' = rewrite(egraph, scheduler(rules, i))
    if egraph' == egraph or condition(egraph'):
      return egraph'
    i += 1"""
    maximal = """strategy = MaximalRuleApplication(rules)
  .repeatUntilStable
strategy(egraph)"""
    backoff = """strategy = BackoffRuleApplication(rules, n, c)
  .withTimeout(timeout)
  .withIterationLimit(iterationLimit)
  .repeatUntilStable
strategy(egraph)"""

    def listing(source, **policies):
        return style_policies(code(source, 15, leading=1.25), **policies)

    return Grid(
        *comparison_rows(
            (
                "Classic loop",
                listing(
                    classic,
                    stop=("egraph' == egraph",),
                    schedule=(TextSelection.literal("rules", occurrence=2),),
                ),
                GRAY,
            ),
            (
                "Scheduler and stopping condition",
                listing(
                    general,
                    stop=("condition",),
                    schedule=("scheduler",),
                ),
                GRAY,
            ),
        ),
        *comparison_rows(
            (
                "As a strategy",
                listing(
                    maximal,
                    schedule=("MaximalRuleApplication",),
                    stop=("repeatUntilStable",),
                ),
                INK,
            ),
            (
                "With a backoff scheduler",
                listing(
                    backoff,
                    schedule=("BackoffRuleApplication",),
                    stop=("withTimeout", "repeatUntilStable"),
                    compose=("withIterationLimit",),
                ),
                INK,
            ),
        ),
        columns=(ColumnWidth(weight=1),) * 2,
        horizontal_spacing=pt(34),
        vertical_spacing=pt(16),
    )


# Figure 5 is pseudocode. Preserve the paper's increment and strict comparison.
ITERATION_LIMIT = """def withIterationLimit(inner_strat, limit):
  i = 0
  def apply(egraph):
    i += 1
    if i < limit:
      return inner_strat(egraph)
    return None
  return apply"""


def figures():
    return [
        Page(
            "Figure 2  /  Rewriting algorithms",
            rewriting(),
            caption=Text.compose(
                "Rewrite to a fixed point.    ",
                TextSpan.code("addMany"),
                " and ",
                TextSpan.code("unionMany"),
                " are partially parallel.",
            ),
        ).key("rewriting"),
        Page(
            "Figure 3  /  Command reordering",
            batching(),
        ).key("batching"),
        Page(
            "Figure 4  /  Expressing loops as strategies",
            policy(),
        ).key("policies"),
        Page(
            "Figure 5  /  Limiting iterations",
            style_policies(
                code(ITERATION_LIMIT, 27),
                compose=("withIterationLimit",),
                stop=("i += 1", "i < limit"),
            ).highlight("i < limit", background=ROSE),
        ).key("iteration-limit"),
        Page(
            "Figure 6  /  Saturation time across engines",
            charts.relative_time(),
            caption=charts.TIME_CAPTION,
        ).key("engine-time"),
        Page(
            "Figure 7  /  Saturation speedups",
            charts.saturation(),
            caption=charts.SATURATION_CAPTION,
        ).key("engine-speedups"),
        Page(
            Text.compose(
                "Figure 8  /  Parallel speedup on ",
                inline_link(
                    identifier("stencil2d"),
                    "scaling",
                    tooltip="Open the scaling walkthrough",
                ),
            ),
            charts.scaling(),
            caption=(
                "Estimates    ·    Matching and application scale well, metadata partially. "
                "Hashconsing stays sequential."
            ),
        ).key("component-scaling"),
        Page(
            "Figure 9  /  Run time speedup relative to LIAR",
            column(
                charts.solution_speedups(),
                text(
                    Text.compose(
                        "* The source prints 3.22 for Isaria on ",
                        TextSpan.code("slim-2mm"),
                        " but draws the bar below 1×.",
                    ),
                    15,
                    GRAY,
                ),
                align="center",
                gap=0,
            ),
            caption="LIAR time ÷ Foresight time    ·    Unlabelled bars estimated    ·    × missing",
        ).key("solution-speedups"),
        Page(
            "Figure 10  /  Incremental equality saturation",
            charts.incremental_time(),
            caption="Identical inputs   ·   One thread   ·   Approximate times",
        ).key("incremental-time"),
        Page(
            "Table 1  /  Memory usage",
            table(
                (
                    field("Kernel", 0, cell=kernel),
                    field("Foresight Java heap", 1, cell=megabytes, numeric=True),
                    field("egg peak RSS", 2, cell=megabytes, numeric=True),
                ),
                748,
                [
                    ("Horner", "40", "4"),
                    ("20mm", "17", "3"),
                    ("40mm", "21", "4"),
                    ("80mm", "55", "13"),
                ],
                24,
            ),
            caption="Foresight   ·   Eight threads",
        ).key("memory"),
        Page(
            "Table 2  /  BLAS idioms found by Foresight",
            table(
                (
                    field("Kernel", 0, 0.85, kernel),
                    field("LIAR solution", 1, 1.55, calls),
                    field("Foresight solution", 2, 1.7, calls),
                    field("Speedup", 3, 0.8, speedup, numeric=True),
                ),
                860,
                [
                    (
                        "2mm",
                        "3 × axpy + 2 × gemv\n+ 4 × memset",
                        "2 × gemm + 1 × memset\n+ 1 × transpose",
                        "3×",
                    ),
                    (
                        "gemm",
                        "3 × axpy + 1 × gemv\n+ 3 × memset",
                        "1 × gemm + 1 × transpose",
                        "10×",
                    ),
                    (
                        "slim-2mm",
                        "1 × gemm + 1 × gemv\n+ 2 × memset\n+ 1 × transpose",
                        "2 × gemm + 2 × memset\n+ 2 × transpose",
                        "1×",
                    ),
                ],
            ),
            caption="All other kernels use identical calls.",
        ).key("blas"),
    ]
