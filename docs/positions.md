# Position views by their relationships

Use `ConstraintLayout` for a diagram in which several rows or columns
share a relationship. Each item is a view or a string. DeckKit measures
its natural size, then positions the boxes together. Use a frame to size
an individual box. All items reserve their geometry while hidden.

```python
from deckkit.annotations import Annotated, Connector
from deckkit.constraints import AlignY, RightOf
from deckkit.units import pt
from deckkit.views import ConstraintLayout

pipeline = ConstraintLayout(
    {"source": "Source", "compiler": "Compiler", "target": "Target"},
    constraints=[
        RightOf("compiler", "source", gap=pt(40)),
        RightOf("target", "compiler", gap=pt(40)),
        AlignY("source", "compiler", "target"),
    ],
)
content = Annotated(
    pipeline,
    Connector("source", "compiler"),
    Connector("compiler", "target"),
)
```

Mapping keys identify the children for connectors and inspection. They
share the usual view key namespace, where `0` and `"0"` refer to the same
item. Giving the layout a key does not create a new scope for those names.
To reuse a diagram with the same item keys twice on one slide, place each
instance inside its own `CompositeView`. Declaration order controls painting.

## Choose the relationships

- `Pin("a", x=pt(36))` fixes one coordinate. Supply both `x` and `y` for
  explicit placement. The default anchor is the center. Use
  `anchor=RelativePoint.top_left` to pin the top left.
- `RightOf("b", "a", gap=pt(10))` measures the gap between edges.
  `Below` works vertically. Add `minimum=True` to allow a larger gap.
- `AlignX("a", "b", "c")` aligns centers on a vertical line.
  Use `at=0` for left edges or `at=1` for right edges. `AlignY` aligns
  centers, tops or bottoms.
- `Between("parent", "a", "b", axis="y")` centers the parent between
  two children vertically. Set `fraction` to bias it toward either child.
- `DistributeX("a", "b", "c")` and `DistributeY` enforce equal gaps
  between adjacent edges, even for different sizes. Pin the first and
  last items to span a distance or give a fixed `gap`. Without either,
  use `minimum_gap` to leave breathing room.

To share a position without drawing a view, supply a sequence of guide
names to `guides`. Treat a guide like a zero-size item in any rule. A guide
does not enlarge the layout. For a layout keyed `"plan"`, use
`Anchor.descendant("plan", "junction")` to attach to its `"junction"`
guide.

Coordinates are local. The layout encloses the origin and all children,
translating them together when a box extends into negative coordinates.
With no preference or constraint for an axis, a box starts at zero on
that axis. These relationships do not imply collision avoidance.
Use [inspection checks](inspection.md#check-spacing-and-collisions) to
verify a diagram across builds.

## Diagnose incompatible relationships

Constraints are required by default. A `PositionConflict` names a minimal
set of conflicting declarations in `error.constraints`. To allow a
relationship to yield, give it `strength="strong"`, `"medium"` or
`"weak"`. The solver minimizes weighted absolute errors, so multiple
preferences at one strength can outweigh another preference.
Use `scene.check(check_positions)` from `deckkit.inspection` to see
relaxed preferences, their relations and the error in points.

## Build a custom relationship

Define `relations()` returning an iterable of `Relation` values, or
pass one directly. Each term takes a key, a multiplier and an anchor
fraction. Use finite multipliers of magnitude at least `1e-7` so the
solver can distinguish them from zero. This example places the center of a caption 12 points right
of a box's left edge.

```python
from deckkit.constraints import Relation, Term
from deckkit.units import pt

inset = Relation("x", (Term("caption"), Term("box", -1, at=0)), "==", pt(12))
```

`solve_positions(bounds, constraints)` accepts a mapping of measured
`Bounds` and returns centers and unmet preferences. Input positions
serve as tie breakers when this preserves the authored optimum. The solution is in the solver's original local
coordinates before a view translates it into its enclosing box.

## Compare placement alternatives

Use `PositionProblem` to try several arrangements of the same boxes.
Each trial starts from the original measurements. Shared declarations
expand to relations once. For example, consider either order of two nodes
and keep the feasible one with the smallest weighted preference error.

```python
from deckkit.constraints import Pin, PositionProblem, RightOf
from deckkit.geometry import Bounds
from deckkit.units import pt

box = Bounds(pt(0), pt(0), pt(40), pt(20))
problem = PositionProblem(
    {"a": box, "b": box},
    [Pin("a", x=pt(20)), Pin("b", x=pt(90), strength="strong")],
)
choices = [
    problem.try_solve([RightOf("a", "b", gap=pt(30))]),
    problem.try_solve([RightOf("b", "a", gap=pt(30))]),
]
best = min((s for s in choices if s is not None), key=lambda s: s.penalty)
```

`try_solve` returns `None` for conflicting requirements. Invalid keys
still raise errors. Use `problem.solve(extra_rules)` to identify a minimal
conflict. The penalty includes small errors below the reporting threshold
for `unmet`. Compare it only between trials with the same preferences.

Inspect the common declarations without running another trial.
`problem.relations_for("x")` returns their x relations in declaration
order. `problem.targets("x")` returns the referenced keys. Both accept
`required=True` for requirements or `required=False` for preferences.
Extra trial rules do not change these queries.

`problem.minimum_offsets("x")` reports the strongest directly declared
lower bound on each difference of two centers. The entry for `("a", "b")`
is a minimum for `b.x - a.x`, including any offsets to the measured edges.
The two combined coefficients must be exactly opposite so translating
the pair preserves the difference. A required equality contributes bounds
in both directions. Absolute pins,
preferences and indirect chains do not add entries.
