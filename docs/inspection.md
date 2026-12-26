# Inspect a slide layout

Use `deck.inspect()` to see the final placements for each build and find content
that exceeds a constraint. The following slide gives a 160 pt rectangle a
120 pt frame.

```python
from deckkit import Deck
from deckkit.inspection import DiagnosticCode, LayoutOverlay
from deckkit.units import pt
from deckkit.views import Rectangle, Slide

bar = Rectangle().frame(width=pt(160), height=pt(24)).key("bar")
card = bar.frame(width=pt(120)).key("card").padding(pt(40))
deck = Deck([Slide(card)])
report = deck.inspect()
print(report.diagnostics.summary())

scene = report.slide(1).state(0)
frame = scene.layout.find(key="card")
assert frame.bounds.width == pt(120)
assert frame.find(key="bar").bounds.width == pt(160)
report.write_svg("card.svg", slide=1, root=frame, overlay=LayoutOverlay(keys=True))
```

Slide numbers start at 1. Step 0 is the opening state. Use `report.scenes()`
to visit all states in presentation order. Each scene describes one endpoint
of the timeline. Animation frames between endpoints are outside the snapshot.

## Query a placement

A `layout` snapshot and each node support the same queries. A
search includes its root. `find` requires exactly one result and raises
`LookupError` if the key is missing or ambiguous. Use `find_all` to keep all
matches in placement order. Keys may recur in different scopes. Start from
a shorter subtree or specify an exact `scope` to disambiguate them.

```python
bar_node = frame.find(key="bar")
assert scene.layout.find(key="bar", scope=bar_node.scope) is bar_node
assert scene.layout.lookup(bar_node.identity) is bar_node
assert len(scene.layout.find_all(view_type=Rectangle, hidden=False)) == 1
print(frame.proposal, frame.fitting_bounds)
```

Use `view_type`, `layout_type`, `role`, `hidden`, `overflow`, `local_overflow`
and a `where` predicate to narrow a search. Hidden placements keep their layout space. Rejected alternatives,
sizing references and intermediate font-fitting probes have no placement.

- `geometry` and `exports` are local. The proposal describes the size offered
  during measurement. An unconstrained dimension is `None`.
- `bounds`, `fitting_bounds`, `visible_bounds`, `anchors`, `guides` and `path`
  use slide coordinates. Rectangles enclose the transformed corners. Use
  `transform` to map individual points. Baselines are line segments.
  `node.guide(FIRST_BASELINE)` returns the segment or `None`.
- `node.anchor()` returns the attachment geometry used by connectors.
  Pass a name for a member, range or other export. Hidden anchors retain
  geometry with `visible=False`. Missing or unavailable anchors return `None`.
- `scene.drawing.find_all(text="Results")` searches exact text runs in the
  emitted drawing tree, including generated content such as chart labels.
  You can also search by `drawable_type` or string `identity`. These are
  drawing primitives with their original group transforms.

Search for generated elements by their owning subtree. The owner of a text
run or chart annotation can have a different identity from the drawable.

```python
from deckkit.drawables import DrawableRectangle

paint = scene.drawing.find(within=frame, drawable_type=DrawableRectangle)
owner = scene.owner(paint)
assert owner is not None and owner.visible
wide = scene.layout.find_all(where=lambda node: node.bounds.width > pt(140))
assert bar_node in wide
```

## Read diagnostics

```python
warnings = report.diagnostics.filter(code=DiagnosticCode.LAYOUT_OVERFLOW, slide=1)
assert len(warnings) == 1
issue = warnings[0]
violation = issue.details.violation
assert violation.axes.width
assert violation.required.width - violation.available.width == pt(40)
assert scene.layout.lookup(issue.location.identity) is frame
for group in report.diagnostics.grouped():
    print(group.first.code, group.steps)
```

Deck, slide and scene inspections expose a lazy `diagnostics` collection.
Use `warnings`, `errors` and `filter(...)` to refine it, then call `summary()`
or `grouped()`. Groups preserve presentation order and combine identical
findings on one slide across steps, including nonconsecutive steps.

| Default check | Evidence |
| --- | --- |
| `check_layout` | `layout-overflow` identifies a local failure. `OverflowDetails.violation` records both rectangles and axes in the original coordinate system. `details.transform` maps them onto the slide. A sizing reference can supply evidence without having a placement. |
| `check_boundaries` | `out-of-bounds` records the slide canvas and transformed drawing bounds in `BoundaryDetails`. Use `issue.location.drawable_identity` to locate the primitive inside its owning view. |

Boundary checks use geometric bounds, including path control points. They
exclude individual glyph pixels, strokes and shadows. Both default checks
produce warnings. Fatal compilation failures still raise their usual exceptions.

## Add a check

Pass the checks you want to `check()`. This leaves the default collection
unchanged. This example treats a card narrower than 130 pt as an error.

```python
from deckkit.inspection import (
    Diagnostic,
    Severity,
    check_layout,
    check_boundaries,
    minimum_font_size,
)


def card_width(scene):
    for node in scene.layout.find_all(key="card", hidden=False):
        if node.bounds.width < pt(130):
            yield Diagnostic(
                "narrow-card",
                Severity.ERROR,
                scene.at(node),
                "Allow at least 130 pt for the card.",
                details=node.bounds,
                group_key=node.bounds,
            )


issues = report.check(
    check_layout, check_boundaries, minimum_font_size(pt(14)), card_width
)
assert len(issues.errors.filter(code="narrow-card")) == 1
report.diagnostics.raise_for_errors()
```

`scene.at()` locates a finding on a whole scene. Pass a node or drawable for
a more specific location. Details can hold any evidence. The grouping
fingerprint uses the code, severity, source and message. Supply a hashable
`group_key` to group by evidence in place of the message. In CI, call
`issues.raise_for_errors()` to raise `DiagnosticError` with the errors.

## Choose overlay layers

```python
scene.write_svg("overflow.svg", overlay=LayoutOverlay(bounds=False))
scene.write_svg(
    "detail.svg",
    root="card",
    overlay=LayoutOverlay(fitting_bounds=True, anchors=True, max_depth=1),
)
```

The default overlay outlines allocations in blue and flags overflow in red.
Shading shows excess content. For off-slide artwork a red dot marks its
position within the viewport. Toggle `diagnostics` to hide warnings or
`bounds` to focus on them. Other options include dashed orange
`fitting_bounds`, magenta `baselines`, green `anchors`, violet `paths`,
`keys` and `hidden` placements. The root can be a unique key, a typed
identity or a node from that scene. Depth 0 includes only that root.
The underlying artwork always includes the entire slide.

Use `LayoutOverlay(...).build(scene, root=frame)` for backend-independent
groups of marks. Each group has a local transform and a typed identity.
Use `scene.render_svg()` for an SVG string. All inspection SVG methods
accept `embed_fonts=True`. Ordinary exports remain free of overlays.

## Compare builds

Use `slide.compare(before, after)` to compare any two steps, including in
reverse. Both arguments accept an index or a `StepEnum` member. Iterate
`slide.comparisons()` for consecutive pairs in presentation order.

```python
from deckkit.animation import SlideTimeline
from deckkit.views import Text


class Reveal(Slide):
    def timeline(self):
        return SlideTimeline.steps(3)

    def body(self, context):
        step = context.state["step"]
        return Text("Result").key("title").offset(x=pt(step * 4))


builds = Deck([Reveal()]).inspect().slide(1)
diff = builds.compare(0, 2)
title = diff.before.layout.find(key="title")
change = diff.lookup(title.identity)
assert change.displacement().x == pt(8)
assert change.moved_locally
assert len(tuple(builds.comparisons())) == 2
diff.write_svg("movement.svg", root=title)
```

Reconciliation and inspection use the same typed identities. A key identifies
a view within its lexical scope. A keyed view can change parents. A different
view type or scope gives a removal and insertion, even with the same key.
Unkeyed views follow their structural positions. Give reordered items keys
when their identity should follow the data.

`inserted` and `removed` hold nodes from their respective scenes.
`matched` holds pairs with `before` and `after` nodes, including unchanged
placements. A pair can appear in several change lists.

| Lists | What changed |
| --- | --- |
| `moved`, `resized`, `rotated`, `reparented` | Slide-space top left, local allocation size, accumulated angle or actual parent. A move can have both `moved_locally` and `inherited_movement`. |
| `bounds_changed`, `visible_bounds_changed`, `fitting_bounds_changed` | The corresponding rectangle in slide coordinates. |
| `visibility_changed` | The effective hidden flag, including hidden ancestors. |
| `selection_changed`, `font_size_changed` | A variant key or fitting alternative changed, or a font fitter chose another size. |
| `routes_changed`, `attachments_changed`, `anchors_changed` | Path vertices, start/end attachments or any named exports. Read `pair.changed_anchors` for the names. |

The SVG shows the destination build with dashed orange outlines for previous
geometry, teal outlines for current geometry and purple arrows for movement.
A subtree includes descendants on either side. Use `ComparisonOverlay` from
`deckkit.inspection` to toggle `bounds`, `movement`, `paths` and `hidden`.
The overlay shows geometry and visibility changes only.

## Check stability

For invariants, check each later state against the opening build. This catches
drift that stays within tolerance on each individual transition.

```python
from deckkit.inspection import stable_position, stable_font_size

issues = builds.check(
    stable_position(key="title", tolerance=pt(5)),
    stable_font_size(key="title"),
)
assert len(issues) == 1
assert issues[0].location.step == 2
assert issues[0].details.baseline_step == 0
```

Each rule takes the same filters as `layout.find()`. Select exactly one node
in step 0. An absent or ambiguous baseline, including a missing initial
property, raises `LookupError`. The rule follows that identity even when it
moves or becomes hidden. A missing placement or property later in the slide
produces a warning. `StabilityDetails` carries both values and the tolerance.
Both comparisons and checks allow a difference of `pt(1e-6)` per coordinate
by default.

- `stable_position` checks the top-left corner of the allocation.
- `stable_bounds` also checks its dimensions. Use `kind="visible"` or
  `kind="fitting"` to inspect a different rectangle.
- `stable_font_size` checks a fitted size when present. Otherwise it compares
  the distinct sizes of visible text in the subtree, ignoring changes to words.
- `stable_path` checks every path vertex. `stable_anchor("port", key="node")`
  checks one named anchor's geometry and visibility.

Slide and deck checks accept both scene rules and slide rules. Wrap a custom
function yielding diagnostics for one slide with `SlideCheck`. Deck checks
start fresh on each slide, so use a slide-specific check for a key that
appears on only one slide. Stability rules are opt-in and leave the default
diagnostics unchanged.

## Reuse a compilation

Inspection is opt-in. `deck.inspect()` compiles once and keeps the result in
`report.compiled`. If your workflow starts with compilation, call
`compiled = deck.compile(inspect=True)` and then `compiled.inspect()`.
Calling `inspect()` on a deck compiled without snapshots raises `ValueError`
when a state has no snapshot. The compiler's `compile_view`, `compile_slide`
and `compile_deck` methods also accept `inspect=True`. Each resulting
`CompiledView.layout` holds an immutable snapshot, detached from layout
plans and measurement caches.

```python
from deckkit import Compiler

compiler = Compiler(deck.theme)
standalone = compiler.compile_view(card, inspect=True).inspect()
assert standalone.layout.find(key="card").local_overflow.width
slide = compiler.compile_slide(deck[0], slide_number=7, inspect=True).inspect()
assert slide.state().location.number == 7
```
