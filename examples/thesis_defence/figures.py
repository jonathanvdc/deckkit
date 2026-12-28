"""The paper's figures and tables, rebuilt from code, measurements and text."""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from operator import itemgetter

from deckkit.fonts import Font
from deckkit.themes import SpanStyle, Typography
from deckkit.units import pt
from deckkit.views import (
    Strikethrough,
    Text,
    TextSpan,
    Underline,
    View,
)
from deckkit.views.semantic import CellStyle, ColumnWidth, RowStyle, Table, TableColumn

from . import charts, listings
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
    box,
    code,
    column,
    comparison,
    panel,
    row,
    symbol,
    text,
)


def megabytes(value: str) -> Text:
    return Text(f"{value}\u00a0MB")


def calls(value: str) -> Text:
    parts = re.split(r"\b([A-Za-z_]\w*)\b", value)
    return Text.compose(
        *(TextSpan.code(s) if i % 2 else s for i, s in enumerate(parts))
    )


def field(
    header: str,
    index: int,
    weight: float = 1,
    cell: Callable[[str], Text] | None = None,
) -> TableColumn[tuple[str, ...], str]:
    return TableColumn(
        header,
        itemgetter(index),
        key=header,
        cell=cell,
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
            "Classic",
            code(sequential, 14).highlight(
                "matchAndCompress", foreground=RED, background=ROSE
            ),
            RED,
        ),
        (
            "Deferred",
            code(parallel, 14)
            .highlight("findMatches", foreground=TEAL, background=MINT)
            .highlight("computeUpdates", foreground=TEAL, background=MINT),
            TEAL,
        ),
        gap=38,
    )


def batch(number, operations, width, color):
    return (
        row(
            text(f"Batch {number}", 19, PAPER, True),
            symbol(operations, 18, PAPER),
            gap=20,
        )
        .frame(width=pt(width), height=pt(48))
        .background(box(width, 48, color))
    )


def batching():
    initial, simplified, batched = (code(doc, 15) for doc in listings.COMMANDS)
    stages = (
        initial.decorate(listings.REMOVED_ADD, Strikethrough(RED)),
        simplified.decorate(listings.REUSED_CLASS, Underline(BLUE)),
        batched.highlight(listings.INDEPENDENT_ADDS, background=MINT),
    )
    return column(
        comparison(
            *(
                (name, source, color)
                for name, source, color in zip(
                    ("Initial commands", "After simplification", "After batching"),
                    stages,
                    (GRAY, BLUE, TEAL),
                )
            ),
            gap=40,
        ),
        row(
            batch(1, "pow + plus", 254, BLUE),
            text("→", 28, RED),
            batch(2, "mul", 212, TEAL),
            text("→", 28, RED),
            batch(3, "union", 220, INK),
        ),
        align="center",
        gap=25,
    )


def policy():
    return row(
        column(
            panel("Classic loop", code(listings.VANILLA[0], 14), 351),
            panel("As a strategy", code(listings.VANILLA[2], 14), 351, TEAL),
        ),
        column(
            panel(
                "Scheduler and stopping condition",
                code(listings.API, 14),
                455,
            ),
            panel(
                "With a backoff scheduler",
                code(
                    "strategy = BackoffRuleApplication(rules, n, c)\n  .withTimeout(timeout)\n"
                    "  .withIterationLimit(iterationLimit)\n  .repeatUntilStable\nstrategy(egraph)",
                    14,
                ),
                455,
                TEAL,
            ),
            gap=6,
        ),
        gap=36,
        align="top",
    )


ITERATION_LIMIT = """def withIterationLimit(inner_strat, limit):
  i = 0
  def apply(egraph):
    nonlocal i
    if i >= limit:
      return None
    i += 1
    return inner_strat(egraph)
  return apply"""


def figures():
    return [
        Page(
            "Figure 2  /  Rewriting algorithms",
            rewriting(),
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
            code(ITERATION_LIMIT, 22).style(
                "withIterationLimit", SpanStyle(foreground=BLUE, weight="bold")
            ),
        ).key("iteration-limit"),
        Page(
            "Figure 6  /  Saturation time across engines",
            charts.relative_time(),
            caption="Baseline   egg = 1×    ·    Lower is faster",
        ).key("engine-time"),
        Page(
            "Figure 7  /  Saturation speedups",
            charts.saturation(),
            caption="Foresight vs. LIAR   ·   BLAS kernels",
        ).key("engine-speedups"),
        Page(
            "Figure 8  /  Parallel speedup by component",
            charts.scaling(direct_labels=True),
            caption=Text.compose(
                TextSpan.code("stencil2d").link_to(
                    "scaling", optional=True, tooltip="Open the scaling walkthrough"
                ),
                "    ·    Approximate speedups",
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
                    field("Kernel", 0),
                    field("Foresight Java heap", 1, cell=megabytes),
                    field("egg peak RSS", 2, cell=megabytes),
                ),
                674,
                [
                    ("Horner", "40", "4"),
                    ("20mm", "17", "3"),
                    ("40mm", "21", "4"),
                    ("80mm", "55", "13"),
                ],
                22,
            ),
            caption="Foresight   ·   Eight threads",
        ).key("memory"),
        Page(
            "Table 2  /  BLAS idioms found by Foresight",
            table(
                (
                    field(
                        "Kernel",
                        0,
                        0.85,
                        lambda name: Text.compose(TextSpan.code(name)),
                    ),
                    field("LIAR solution", 1, 1.55, calls),
                    field("Foresight solution", 2, 1.7, calls),
                    field("Speedup", 3, 0.8),
                ),
                836,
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
