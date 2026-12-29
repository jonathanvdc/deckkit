"""Pseudocode for the walkthroughs and side-by-side comparisons."""

from deckkit.views import (
    CodeComparison,
    CodeDocument,
    CodeEvolution,
    CodeLine,
    CodeSelection,
    CodeSpan,
    TextSelection,
)


def _commands(source: str) -> CodeDocument:
    """Keep the SSA result name as the line key when instructions move."""
    rows = []
    for line in source.splitlines():
        if line.startswith("//"):
            rows.append(CodeLine(CodeSpan(line, token="comment")))
        else:
            result = line.split()[0] if line.startswith("%") else None
            rows.append(CodeLine(line, key=result))
    return CodeDocument(tuple(rows))


def _matches(first: str, operand: str) -> CodeDocument:
    return _commands(f"""// first match
{first}
%1 = add (pow d, {operand})
%2 = add (mul d, %1)
union %2, c

// second match
%3 = add (plus c, c)
union %3, a""")


INITIAL = _matches("%0 = add (2)", "%0")
# The talk explains the gap with a callout. Figure 3 keeps the inline comment.
SIMPLIFIED = _matches("", "b")
ANNOTATED = _matches("// (2) already in b", "b")
# Figure 3 only numbers the batches of adds. The walkthrough on slide 27
# calls the unions a third batch and performs them in the opposite order.
_ADD_BATCHES = """// first batch
%1 = add (pow d, b)
%3 = add (plus c, c)

// second batch
%2 = add (mul d, %1)"""
BATCHED = _commands(_ADD_BATCHES + "\n\n// third batch\nunion %3, a\nunion %2, c")
REORDERED = _commands(_ADD_BATCHES + "\n\nunion %2, c\nunion %3, a")

COMMAND_VERSIONS = CodeEvolution(
    {"initial": INITIAL, "simplified": SIMPLIFIED, "batched": BATCHED}
)
SIMPLIFICATION = CodeComparison(INITIAL, ANNOTATED)
(REMOVED_ADD,) = SIMPLIFICATION.lines("removed", side="before")
(REUSED_CLASS,) = SIMPLIFICATION.ranges("edited")
INDEPENDENT_ADDS = TextSelection.covering_lines(
    CodeSelection.line("%1"), CodeSelection.line("%3")
)


LOOPS = {
    "stable": """def my_saturate(
    egraph, rules):

  return saturate(egraph, rules)""",
    "timeout": """def my_saturate(
    egraph, rules,
    timeout, n, c):

  return saturate(
    egraph, rules,
    condition = TIMEOUT(timeout),
    scheduler = BACKOFF(n, c))""",
    "rebase": """def my_saturate(
    egraph, rules, iterations,
    timeout, n, c):

  for i in 0..iterations:
    egraph' = saturate(
      egraph, rules,
      condition = TIMEOUT(timeout),
      scheduler = BACKOFF(n, c))

    expression = extract(egraph')
    egraph = egraph_from(expression)

  return egraph""",
    "alternate": """def my_saturate(
    egraph, rules1, rules2, iterations,
    timeout1, timeout2, n1, c1, n2, c2):

  for i in 0..iterations:
    egraph' = saturate(
      egraph, rules1,
      condition = TIMEOUT(timeout1),
      scheduler = BACKOFF(n1, c1))
    egraph'' = saturate(
      egraph', rules2,
      condition = TIMEOUT(timeout2),
      scheduler = BACKOFF(n2, c2))

    expression = extract(egraph'')
    egraph = egraph_from(expression)

  return egraph""",
}

STRATEGIES = {
    "stable": """strategy =
  MaximalRuleApplication(rules)
  .repeatUntilStable""",
    "timeout": """strategy =
  MaximalRuleApplication(rules)
  .withTimeout(timeout)
  .repeatUntilStable""",
    "backoff": """strategy =
  BackoffRuleApplication(rules, n, c)
  .withTimeout(timeout)
  .repeatUntilStable""",
    "rebase": """strategy =
  BackoffRuleApplication(rules, n, c)
  .withTimeout(timeout)
  .repeatUntilStable
  .thenRebase(extract)
  .withIterationLimit(iterations)
  .repeatUntilStable""",
    "combine": """strategy =
  BackoffRuleApplication(rules1, n1, c1)
  .withTimeout(timeout1)
  .repeatUntilStable
  .thenApply(
    BackoffRuleApplication(rules2, n2, c2)
    .withTimeout(timeout2)
    .repeatUntilStable)
  .thenRebase(extract)
  .withIterationLimit(iterations)
  .repeatUntilStable""",
    "extract": """def phase(rules, timeout, n, c):
  return BackoffRuleApplication(rules, n, c)
    .withTimeout(timeout)
    .repeatUntilStable

strategy =
  phase(rules1, timeout1, n1, c1)
  .thenApply(phase(rules2, timeout2, n2, c2))
  .thenRebase(extract)
  .withIterationLimit(iterations)
  .repeatUntilStable""",
}

API = """def saturate(egraph, rules, condition, scheduler):
  i = 0
  while True:
    egraph' = rewrite(egraph, scheduler(rules, i))

    if egraph' == egraph or condition(egraph'):
      return egraph'
    egraph = egraph'
    i += 1"""

VANILLA = (
    """def saturate_naive(
    egraph, rules):
  while True:
    egraph' = rewrite(
      egraph, rules)
    if egraph' == egraph:
      return egraph'

    egraph = egraph'""",
    """saturate(
  egraph,
  rules,
  condition =
    UNTIL_SATURATION,
  scheduler =
    MAXIMAL_RULE_APPLICATION)""",
    """strategy =
  MaximalRuleApplication(
    rules)
  .repeatUntilStable

strategy(egraph)""",
)

BACKOFF = (
    """def saturate_backoff(
    egraph, rules,
    timeout, scheduler):
  i = 0
  end_time = now() + timeout
  while True:
    egraph' = rewrite(
      egraph,
      scheduler(rules, i))

    if egraph' == egraph
      or now() > end_time:
      return egraph'

    egraph = egraph'
    i += 1""",
    """saturate(
  egraph,
  rules,
  condition =
    TIMEOUT(timeout),
  scheduler =
    BACKOFF(n, c))""",
    """strategy =
  BackoffRuleApplication(
    rules, n, c)
  .withTimeout(timeout)
  .repeatUntilStable

strategy(egraph)""",
)

REBASE = (
    """def saturate_rebase(
    egraph, rules, iterations,
    condition, scheduler):
  for i in 0..iterations:
    j = 0
    while True:
      egraph' = rewrite(
        egraph,
        scheduler(rules, j))

      if egraph' == egraph
        or condition(egraph'):
        break
      egraph = egraph'
      j += 1
    expr = extract(egraph')
    egraph = egraph_from(expr)
  return egraph""",
    """def saturate_rebase(
    egraph, rules,
    iterations):
  for i in 0..iterations:
    egraph' = saturate(
      egraph,
      rules,
      condition =
        TIMEOUT(timeout),
      scheduler =
        BACKOFF(n, c))

    expr = extract(egraph')
    egraph = egraph_from(expr)

  return egraph""",
    """strategy =
  BackoffRuleApplication(
    rules, n, c)
  .withTimeout(timeout)
  .repeatUntilStable
  .thenRebase(extract)
  .withIterationLimit(
    iterations)
  .repeatUntilStable

strategy(egraph)""",
)
