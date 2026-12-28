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
Use `scene.layout.subtree(root)` to resolve a key, `LayoutSelector`,
`ViewIdentity`, or a node from that scene. Drawing queries accept the
same roots with `within=root`, and scene and comparison overlays accept
them with `root=root`.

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
  during measurement. An unconstrained dimension is `None`. Use
  `node.proposal.length("width")` for a plain length when a proposal exists.
- `bounds`, `fitting_bounds`, `visible_bounds`, `anchors`, `guides` and `path`
  use slide coordinates. Rectangles enclose the transformed corners. Use
  `transform` to map individual points. Baselines are line segments.
  `node.guide(FIRST_BASELINE)` returns the segment or `None`.
- `node.anchor()` returns the attachment geometry used by connectors.
  Pass a name for a member, range or other export. Hidden anchors retain
  geometry with `visible=False`. Missing or unavailable anchors return `None`.
- `scene.drawing.find_all(text="Results")` searches exact text runs in the
  emitted drawing tree, including generated content such as chart labels.
  This also matches the linear text of an equation, for example `text="x^2"`.
  Use `drawable_type=DrawableMath` from `deckkit.drawables` to limit matches
  to equations.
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

### Select placements by tag

Use a key for identity and tags for membership. Tags are additive, local
to the placement and independent of paint, layout and animation.
Several placements can have the same tag. Changing only tags leaves
the visual build unchanged.

```python
from deckkit import Deck
from deckkit.inspection import LayoutSelector, for_each, no_overlap, stable_bounds
from deckkit.views import HStack, Slide, Text

pairs = HStack(
    Text("Read").key("reader").tag("stage", "input"),
    Text("Write").key("writer").tag("stage"),
).key("pipeline")
pipeline = Deck([Slide(pairs)]).inspect()
stages = LayoutSelector(tag="stage")
root = pipeline.slide(1).state().layout.find(key="pipeline")
assert len(root.find_all(stages)) == 2
assert root.find(tag="input").key == "reader"
assert not pipeline.check(
    no_overlap(stages, within="pipeline"),
    for_each(stages, stable_bounds()),
)
```

`Edge`, `Connector` and `Label` accept the same `.tag(...)` modifier.
Tag a wrapper after applying a frame to check the frame's allocation.
Tag the content before framing to check its own size. Descendants do
not inherit tags. A selector may combine one tag with a key, view type
or other filters. Use `where=lambda n: {"a", "b"} <= n.tags` for a
conjunction. Build comparisons select by destination properties.
`for_each` follows identities found in its baseline, even if tags change.
Check the number of matches separately when an empty selection is an error.

## Explain fitting decisions

Pass `trace=True` to capture the measurements behind each placement. This
example fits ten code characters into 95 pt. The default theme gives each
character 9 pt at a font size of 15 pt. At 16 pt the line needs 96 pt.

```python
from deckkit.inspection import FontFitDecision
from deckkit.views import Code

listing = (
    Code("0123456789")
    .fit_font(minimum=pt(10), maximum=pt(24), step=pt(1))
    .key("listing")
    .frame(width=pt(95))
)
traced = Deck([Slide(listing)]).inspect(trace=True)
build = traced.slide(1).state()
node = build.layout.find(key="listing")
print(build.layout.explain(node))
fit = node.fit
assert isinstance(fit, FontFitDecision)
assert fit.selected_size == pt(15)
assert fit.limiting_candidate.value == pt(16)
assert not node.constraints
(limit,) = fit.limiting_constraints
assert limit.axis == "width" and limit.available == pt(95)
assert limit.available_source == node.proposal.source("width")
assert limit.available_source.label == "frame"
assert round(limit.required.points, 2) == 96
assert not build.diagnostics
build.write_svg(
    "fit.svg", root=node, overlay=LayoutOverlay(bounds=False, constraints=True)
)
```

Use `node.fit` on the placement that makes the choice, such as a
`FontSizeGroup` or `ViewThatFits`. A group's participants can report
their applied font size through `node.decisions.font_size`.

- `node.constraints` describes the selected placement against its own proposal.
  `node.local_constraints` excludes failures propagated from placed
  descendants. It includes sizing references owned by this placement,
  even if the reference itself has no drawing. The overlay uses this
  distinction to label the reserving placement once. For a containment
  failure, `failure.transform` projects the local edge into the coordinates
  of the placement being tested.
  `fit.limiting_constraints` explains what limited the choice. A width-only
  search can succeed while the chosen view still exceeds its height.
- `fit.candidates` contains the choices tested in execution order. See
  `candidate.probes` for the request and assessment at each phase and
  `candidate.outcome` for the final probe. Binary search
  may skip sizes. Descending search can stop at the first fit. A successful
  trial can be superseded by a larger one. A selected minimum or fallback
  can overflow.
- `fit.limiting_candidate` is the nearest larger rejected size tested or
  the last rejected alternative. A selection that overflows supplies its
  own evidence. A winning first choice has no limiting candidate.
- `ViewThatFits` records ideal, proposed and fallback phases as applicable.
  An ideal probe can be unconstrained on an axis. Its candidate still
  tests the measured extent against the outer proposal. Use
  `AlternativeFitDecision.selected_alternative` for the chosen identity.
  A `FontFitDecision` preserves the full `FontSizeRange` or `FontSizeSet`
  in `fit.sizes`, including sizes the search skipped.
- Each constraint identifies its `owner` and the responsible `source`.
  The lengths and `axis` are local to the owner. The `contribution`
  describes the affected axes after rotation and reservation. A
  failure of kind `extent` compares size with available space. A
  `containment` failure retains both rectangles so the inspector can
  identify each overflowing edge. A caught `LayoutOverflow` yields an
  `exception` and disqualifies the entire probe, even on an ignored axis.
- `limit.path` follows contributing sizes and `limit.variants` keeps nested
  keys in outer-to-inner order. An empty tuple means no variant contributed.
  Each failure pairs a `limit` dimension with a `demand` dimension.
  `limit.available_source` explains the local limit when known. A column
  inside a group can impose a narrower limit than the group received.
  Multiple sources can tie. A sizing reference or rejected alternative
  may have no placement. The SVG layer annotates the final owner when
  available and otherwise the fitting view.

### Explain where a dimension came from

`node.proposal.source("width")` explains the width offered to a placement.
For a flexible child it can show the parent width minus siblings and gaps.
`node.sizing` explains the resulting fitting width and height. Both are
optional. DeckKit collects these calculations as policies compose
[layout operations](design.md#compose-traceable-measurements).
Each `SizeExpression` describes the operation, measured extent and inputs.
`SizeDerivation` pairs the expressions for width and height. A maximum exposes every tie through `controlling`.
Sums keep padding and spacing separate from the measured children.
The calculation graph shares repeated inputs. Input resolution and
constraint attribution are lazy. `assessment.failures` gives the local
comparisons, while `assessment.constraints` follows their causes and
combines repeated probes of the same contributor. Distinct ties remain
visible. For a reserved area, inspect `node.geometry.allocation.width.source`
and `node.geometry.fitting.width.source` separately.

```python
from deckkit.views import VStack

column = (
    VStack(
        Rectangle().frame(width=pt(30), height=pt(20)),
        Rectangle().frame(width=pt(30), height=pt(12)),
        spacing=pt(4),
    )
    .key("column")
    .padding(pt(5))
    .key("padded")
)
sizes = Deck([Slide(column)]).inspect(trace=True).slide(1).state().layout
stack = sizes.find(key="column")
assert len(stack.sizing.width.controlling) == 2
height = sizes.find(key="padded").sizing.height
content, padding = height.inputs
assert content.extent == pt(36) and padding.extent == pt(10)
assert height.extent == pt(46)
```

For grids and tables, inspect `node.sizing.width.inputs` to see the allocated
columns and any spacing. Each row height follows the tallest padded cell.
A table cell’s explanation includes its row key, so cells with the same
column key can be distinguished across rows. For a column squeezed between
its minimum and preferred widths, the `interpolate` operation records both
widths, the available space and the two totals used to compute its fraction.
Weighted columns show their extra width separately. The underlying
calculation remains available through `inputs`.

A grid also publishes `GridDecisions` from `deckkit.layout.policies`.
Read `node.decisions.column_widths` and `row_heights` for final track sizes
in declaration order, excluding gaps. When the grid tried to redistribute
width for shorter rows, `initial_widths` and `initial_height` describe the
first allocation. Compare the two width tuples to see whether the retry
succeeded. Without a retry, `initial_height` is `None`. These values and the
summary in `node.explain()` are available without tracing.

### Follow measurement requests

```python
trace = build.trace
assert trace is not None and node.measurement is not None
assert trace.find(key="listing") is node.measurement
assert trace.requests_for(node) == (node.measurement,)
work = trace.descendant_stats(node.measurement)
assert work.requests == len(trace.descendants(node.measurement))
assert work.computations + work.cache_hits == work.requests
for request in trace.children(node.measurement):
    assert trace.parent(request) is node.measurement
    print(request.index, request.proposal, request.result.geometry)
for request in trace.descendants(node.measurement):
    print(request.key, request.environment)
for request in trace.find_all(cache_hit=True):
    print(request.index, request.cached_from)
```

`trace.requests` records requests in call order within one build. Each
`parent` index identifies the calling measurement. Cache hits link back
to the original request through `cached_from` and share its immutable
`result`. Numeric proposals with different origins can share a computation.
Use `trace.stats` for totals across the build. `trace.descendant_stats(request)`
counts only calls issued under that request. A cache hit therefore has
zero nested calls, even if the original result took many measurements.
The shared result uses symbolic proposal inputs. Read `request.sizing` to
resolve them for a particular call. A cached parent reuses its original
child calls. Read `node.sizing`, `node.proposal` and `node.fit` for the
origins at the final placement. Use `trace.find_all` to search by
identity, key, view or layout type, role, cache status or predicate.
Each `request.environment` entry records a name, type and whether the input
affects caching. Environment inputs and candidate values preserve
primitive scalars, lengths and view identities. Other values become an
`OpaqueValue` carrying the type name. A live selection still provides the
original candidate to its policy. Use `request.assess(proposal, axes)` to test recorded
geometry against another limit without reflowing content.

Tracing implies inspection and retains additional data for every request.
It observes the same compilation pass, including probes that never reach
the final layout. These probes do not add diagnostics. Use
`compiler.compile_slide(slide, trace=True)` to limit collection to one
slide, or `deck.compile(trace=True)` to reuse the compilation for export.
Use `build.layout.explain(root)` with a key, identity, selector or node
to inspect a placement. Omit `root` for the whole layout. A traced
explanation shows the nested work for the placed request. Counts for a
fit decision describe its original search, even for a cache hit. If a
parent reused a measurement, the report identifies the nearest such
parent. Its descendants still describe the original requests. Each
candidate can require several probes. Local limits are shown alongside
the enclosing offer when a participant uses a different frame.

With ordinary inspection, `node.explain()` summarizes final geometry and
decisions. Both `node.measurement` and `build.trace` are then `None`.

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

## Check font choices

A listing can retain its size even if a theme or glyph fallback changes
the face. Check the visible runs of every code view across the builds.

```python
from deckkit import Deck
from deckkit.inspection import minimum_font_size, require_font
from deckkit.units import pt
from deckkit.views import Code, Slide, Text, VStack

sample = Deck([Slide(VStack(Text("Input"), Code("a + b").key("expr")))])
proof = sample.inspect()
font_issues = proof.check(
    require_font(view_type=Code, fixed_pitch=True),
    minimum_font_size(pt(12), key="expr"),
)
assert not font_issues
font_scene = proof.slide(1).state()
(run,) = font_scene.layout.font_samples(key="expr")
assert run.resolved.fixed_pitch
assert run.text == "a + b"
```

`font_samples` accepts the same selectors as `find_all`. It includes each
visible, nonblank text run in the matching subtrees once, including
generated labels. Each sample retains the request, resolved face, text
and final size. Its `text` comes from the drawing component. A single
component can retain the original whitespace of a multiline listing,
while mixed-face spans may already be split into shaped runs. When several
requests share a single glyph run, the sample gives the first request.
Use `text_role` to inspect the individual fragments. Use
`font_scene.at(run)` in a custom diagnostic. A scope with
no visible text yields no samples. Check that the result is nonempty
when the content itself must be present.

[Mathematical expressions](mathematics.md) have the `"math"` role. A single
editable equation can use several sizes. Its sample keeps the equation's
base `size` and lists all measured `glyph_sizes`, including scripts and
nested fractions. `minimum_font_size` checks the smallest of these and
`distinct_font_sizes` includes them all.

For content that can appear inside ordinary prose, use a `text_role`.
`Code` assigns `"code"` to the listing itself. `Diff` lines backed by
`CodeLine` and `TerminalCommand` text also carry this role. Gutters, prompts
and terminal output are excluded. A `Text` can set a default
for its content and a `SpanStyle` can override it for just one selection.

```python
from deckkit.themes import CodeFont, SpanStyle

caption = Text("Call map here").style("map", SpanStyle(face=CodeFont, text_role="code"))
checked = Deck([Slide(VStack(caption, Code("map(f, xs)")))]).inspect()
assert not checked.check(require_font(text_role="code", fixed_pitch=True))
parts = checked.slide(1).state().layout.font_samples(text_role="code")
assert "".join(part.text for part in parts) == "mapmap(f, xs)"
```

Supplying `text_role` to `font_samples`, `require_font` or `minimum_font_size`
selects measured fragments with that role, including inter-word spaces at
soft wraps and spaces used to position indented code. This preserves the distinction between prose and identifiers
even if they share a face. The fragments follow wrapping and font fallback,
exclude hidden text and empty rows, and can be scoped by a layout selector.

`require_font(family="Source Code Pro", view_type=Code)` compares the
measured typographic family case-insensitively. The `fixed_pitch`
condition uses the font file's declaration. An unknown pitch fails
either explicit pitch requirement. These checks describe the faces used
during layout. A recipient's viewer may substitute another font.

## Check spacing and collisions

Spatial checks are opt-in. Select the roles whose overlap would actually
be a mistake, such as node labels and boxes. This avoids warnings for
intentional overlays, backgrounds, and containers with their children.

```python
from deckkit.graphs import NodeGroup
from deckkit.inspection import (
    LayoutOverlay,
    LayoutSelector,
    minimum_clearance,
    no_crossings,
    no_overlap,
)
from deckkit.units import pt

labels = LayoutSelector(where=lambda n: (n.key or "").startswith("cost-"))
nodes = LayoutSelector(view_type=NodeGroup)
checks = (
    no_overlap(labels),
    minimum_clearance(labels, nodes, pt(4)),
    no_crossings(LayoutSelector(where=lambda n: n.path is not None), labels),
)
overlay = LayoutOverlay(bounds=False, checks=checks)
```

Run `scene.check(*checks)` or `slide.check(*checks)`. Pass the overlay to
`scene.render_svg(overlay=overlay)` to mark shared areas, crossings and
short gaps. Add `within="diagram"` to restrict a rule to a subtree or
`exclude=lambda a, b: ...` to skip intentional pairs. A single selector
checks all distinct pairs in its matches. For `minimum_clearance` use
`None` as the second selector for this behavior.

Use `spatial_pairs(scene.layout, labels, nodes, maximum=pt(8))` to inspect
nearby pairs. Each has `first`, `second` and `proximity`, including the
distance and one intersection witness. These rules use visible oriented
rectangles and route centerlines, ignoring stroke thickness and paint
cutouts. They ignore hidden placements unless `include_hidden=True`.
A shared boundary or endpoint alone has zero clearance and is allowed
by the overlap and crossing checks. Two paths meeting at an interior bend
count as a crossing even if they do not change sides. A collapsed frame has no interior.
It still has zero clearance from a containing box. An overlay draws a
conflict only when both participants are in its scope.

Use `scene.check(check_placements)` to report visible automatic labels that
could not find a clear candidate. This check uses the same scoring as
placement, including space reserved by hidden siblings and the buffer
around connector bends. Each warning exposes `details.interference` with
overlap area in square points, route crossings and vertex buffer overlap.
Pass `checks=(check_placements,)` to `LayoutOverlay` to mark those labels.

## Inspect equations

`layout.math(key)` selects one authored formula. `layout.equations()` returns
all formulas in a scope, including those in paragraphs. Both queries see
the same expression whether it paints as a single shape or as a set of
[animated terms](mathematics.md#track-terms-across-builds).

```python
from deckkit import Deck
from deckkit.views import Math, Slide, Text

power = Math(r"1 + \term{square}{x^2}").key("power")
sentence = Text.compose("Consider ", power, ".")
page = Deck([Slide(sentence)]).inspect().slide(1).state()
formula = page.layout.math("power")
square = formula.term("square")
assert square.visible
assert square.bounds == formula.root.anchor("square").bounds
assert formula.select("2")[0].font_sizes[0] < max(square.font_sizes)
```

`root` is the authored placement. `placement` locates the selected formula
inside any reserved space. Its geometry uses local points. `formula.bounds`,
`formula.baseline` and the bounds of each selected term use slide coordinates.
For a single exported shape, use `page.drawing.find` with `drawable_type=DrawableMath`.

## Inspect graph attachments

Select the graph by its own key, then use its local node and edge keys.
Unrelated connectors in the annotation layer are outside this namespace.

```python
from deckkit import Deck
from deckkit.graphs import Distributed, Edge, Graph, LayeredLayout, NodeGroup, Port
from deckkit.inspection import minimum_edge_clearance, valid_attachments
from deckkit.units import pt
from deckkit.views import Slide

operator = Port("root", "add", Distributed("bottom"))
formula = Graph(
    {"root": NodeGroup({"add": "+"}), "x": "x"},
    [
        Edge(operator, "x", key="left", gap=pt(2)).tag("operand"),
        Edge(operator, "x", key="right", gap=pt(2)).tag("operand"),
    ],
    layout=LayeredLayout(),
).key("formula")
example = Deck([Slide(formula)]).inspect()
graph = example.slide(1).state().layout.graph("formula")
left = graph.edge("left")
assert graph.find_nodes(view_type=NodeGroup) == (graph.node("root"),)
assert graph.find_edges(tag="operand", where=lambda e: e.source.port == operator) == (
    left,
    graph.edge("right"),
)
assert left.source.port == operator
assert left.source.anchor == graph.node("root").anchor("add")
assert left.source.point != graph.edge("right").source.point
assert left.source.point != left.path.points[0]
assert not example.check(valid_attachments(), minimum_edge_clearance())
```

Use `layout.graphs()` for all graphs or `node.graphs()` within a subtree.
`graph()` requires one match. Within that graph, `find_nodes` and `find_edges`
preserve declaration order and exclude the contents of nested graphs.
They accept the same placement filters as `find_all`. An edge query's
`where` predicate receives the `GraphEdge` so it can test port addresses.
Use `LayoutSelector(where=...)` to test its placement instead.

Each endpoint reports the authored port,
its anchor geometry, the assigned point for fixed and distributed ports
and the actual contact before trimming. Coordinates are in slide space.
Boundary ports have no fixed assignment. Hidden routes can keep their
slots. Unavailable routes have no assignment, contact or path.

Use `graph.visible_elements` for the keys of nodes with visible bounds,
visible exported member anchors and visible edges. This includes anchors
forwarded through wrappers and keyed text spans. A forced visible edge
can outlive its hidden endpoints. Use `after.changes_from(before)` on
two inspected graphs to find added, removed and retargeted elements.
It compares local keys, so you can also compare separately compiled
graphs. Unlike [authored graph versions](graphs.md), these changes
reflect the resolved visibility of the builds you inspected.

`valid_attachments()` checks visible routes against each requested
boundary or assigned point. This is also available as `endpoint.attached`.
Set `require_boundary=True` to additionally require `endpoint.on_boundary`
for every visible contact. This catches side slots outside rotated shapes
as well as intentional offsets and center attachments.
Both checks accept `graph=` to select diagrams and `edges=` to narrow
their visible edges. For example,
`minimum_edge_clearance(pt(4), graph="formula", edges=LayoutSelector(tag="operand"))`
checks operand paths against other nodes and siblings of member ports.
Filtering edges leaves all obstacles in place.
An edge may leave its own enclosure. Re-entering an endpoint is a
conflict even when clearance is zero. An `EdgeConflict` identifies
the obstructing node and member, and names the source or target for
a route that crosses its own endpoint. Inspect `AttachmentFailure.endpoint`
to tell which end missed its port. Pass the checks to `LayoutOverlay`
to see missed attachments and conflicts. Across builds,
`stable_ports(key="left")` checks target identities and contact points,
allowing changes to the gap or intermediate bends. Its `PortContacts`
evidence includes `targets` for both identities and `source` and `target`
for the contact points in slide coordinates. The message distinguishes
a new target from movement of the same contact.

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
from deckkit.inspection import ChangeKind, LayoutSelector, ComparisonOverlay

title = LayoutSelector(key="title")
change = diff.find(title)
assert diff.before.layout.find(title) is change.before
assert ChangeKind.POSITION in change.kinds
assert change.displacement().x == pt(8)
assert change.moved_locally
assert diff.within(title).change_counts[ChangeKind.POSITION] == 1
print(diff.summary())
assert len(tuple(builds.comparisons())) == 2
diff.within(title).write_svg(
    "movement.svg", overlay=ComparisonOverlay(captions=True, inherited=False)
)
```

Use `diff.summary()` to report inserted and removed placements and the
kinds of changes among matched placements. `diff.change_counts` includes
a count for every `ChangeKind`, including zeroes. A placement may both
move and resize, so use `len(diff.changed)` for a distinct count.
Both summaries follow the current `within` scope and tolerance.

Reconciliation and inspection use the same typed identities. A key identifies
a view within its lexical scope. A keyed view can change parents. A different
view type or scope gives a removal and insertion, even with the same key.
Unkeyed views follow their structural positions. Give reordered items keys
when their identity should follow the data.

### Query changes

`inserted` and `removed` hold nodes from the corresponding scene.
`matched` holds a `PlacementComparison` for every shared identity, including
unchanged placements. `changed`, `moved` and `resized` are convenient subsets.
A pair can have several change kinds. Changes cover placements, final layout
decisions and the geometry of exported anchors. A text edit that leaves all
these properties and font sizes intact can produce an empty `changed` tuple.

Use `Compiler.changes` for reconciliation of authored views. A connector
can keep its authored properties while its route changes as endpoints move.
Use `slide.compare` to detect that movement, and inspect the compiled slide's
animation builds to see the effects scheduled for playback. For text,
`ChangeKind.FONT_SIZE` compares runs shared by both states. A
`stable_font_size` check also flags changes to the set of runs.

```python
from deckkit.geometry import RelativePoint

moves = diff.find_all(
    changed=ChangeKind.POSITION,
    view_type=Text,
    where=lambda p: p.displacement().x > pt(3),
)
assert moves == (change,)
assert change.after.position(RelativePoint.center) == change.after.bounds.center
assert not change.bounds_changed(space="local")
assert diff.lookup(change.identity) is change
```

`find` expects one match. `find_all` returns all matching pairs in source
order. Both accept a reusable `LayoutSelector` or layout keyword filters,
applied to the destination. A selector predicate receives a node.
The comparison's `where` predicate receives the pair. Use `diff.within(root)`
to include descendants on either side of a reparenting or replacement.
Pass a node from either scene, an identity, a unique key or a selector.
You can also pass `within=root` to a comparison query. Each call resolves
its root inside the current selection. For example,
`diff.within("left").within("title")` selects the left title even if a
second panel has its own title key.

| ChangeKind | What to inspect |
| --- | --- |
| `POSITION`, `SIZE`, `ROTATION`, `PARENT` | Slide-space top left, local allocation dimensions, accumulated angle and actual parent |
| `LOCAL_POSITION`, `INHERITED_POSITION` | Contributions of local placement and parent motion to the final top-left displacement |
| `BOUNDS`, `VISIBLE_BOUNDS`, `FITTING_BOUNDS` | Rectangles in slide coordinates |
| `VISIBILITY` | The effective hidden flag, including hidden ancestors |
| `VARIANT`, `ALTERNATIVES` | Authored variant key and selected alternative identities |
| `FITTED_FONT_SIZE`, `FONT_SIZE` | Fitter decision and corresponding rendered text sizes |
| `ROUTE`, `ATTACHMENT`, `TARGET` | Path vertices, attachment geometry and logical connector targets |
| `ANCHOR` | Named geometry, including appearance, removal and visibility |

`node.decisions` exposes `variant`, `alternatives` and `font_size`.
Use `has_variant` to distinguish a selected `None` key from an absent choice.
For connectors, `pair.anchor("start")` and `pair.anchor("end")` give
`AnchorComparison` objects. Hiding a fixed endpoint changes
`visibility_changed` alone. Check `geometry_changed`, `path_changed`,
`inserted` and `removed` independently. A coincident target switch appears
in `pair.targets_changed` and the two nodes' `exports.targets`.

### Choose a coordinate space

`node.bounds_in(space, kind="allocation")` and
`pair.bounds_changed(space=..., kind=...)` also accept `kind="visible"`
and `kind="fitting"`. A hidden node has no visible bounds.
Use `space="local"` for the node's own frame, `"parent"` for its immediate
container or `"slide"` for the entire slide. `position()` and `displacement()`
accept a `RelativePoint` on the axis-aligned allocation in that space.

`inherited_displacement` applies the new parent transform to the old
placement. `local_displacement` accounts for the remainder. Both are in
slide coordinates and may cancel. They are `None` after reparenting.
Direct parent-space comparisons across different parents raise `ValueError`.

### Compare visually

The SVG shows the destination with dashed orange outlines for previous
geometry, teal for current geometry and purple arrows for movement.
Use `ComparisonOverlay` to toggle `bounds`, `movement`, `paths`, `hidden`,
`visibility`, `insertions`, `removals`, `anchors`, `attachments` and
displacement `captions`. Set `inherited=False` to omit arrows caused solely
by an ancestor. Use `kinds=frozenset({ChangeKind.POSITION})` to restrict
the overlay to matching pairs with any specified kind. This excludes
insertions and removals. The overlay draws geometric evidence only.

## Check stability

Stability rules follow a baseline across later builds. This catches drift
that stays within tolerance on each individual transition.

```python
from deckkit.inspection import (
    for_each,
    stable,
    stable_bounds,
    stable_font_size,
    stable_position,
)

issues = builds.check(
    stable_position(title, tolerance=pt(5)),
    stable_font_size(title),
    stable(title, measure=lambda node: node.bounds.width, name="Title width"),
)
assert len(issues) == 1
assert issues[0].location.step == 2
assert issues[0].details.baseline_step == 0

assert not builds.check(
    for_each(
        LayoutSelector(view_type=Text),
        stable_bounds(space="local"),
        stable_position(from_step=1, through_step=2, when="visible", tolerance=pt(4)),
    )
)
```

A rule accepts a selector or the same filters as `layout.find()`. Without
a selector it checks the root. `for_each` binds one or more unbound rules to
each selected identity independently and skips slides with no matches.
An empty or ambiguous single baseline
raises `LookupError`, as does an unavailable initial built-in measurement.

- `from_step` and `through_step` delimit an inclusive build range. Use step
  numbers or `StepEnum` members. The default covers the whole slide.
- `when="always"` starts at the first step in the range. Missing placements
  and replacements produce warnings. `when="present"` starts at the first
  occurrence and skips absences. `when="visible"` also skips hidden builds.
  A single rule keeps following the same identity after its first match.
- `stable_position` accepts `anchor` and `space`. `stable_bounds` accepts
  `kind` and `space`. Parent-relative checks report a change of parent.
- `stable_path` compares every vertex. `stable_anchor("port", key="node")`
  checks named geometry and visibility.
- `stable_fitted_font_size` checks the size chosen by a fitter.
  `stable_font_size` tracks the visible text components and sizes within
  the selected subtree, including individual rich text runs. Changing the
  set of runs also produces a warning. For an aggregate, pass
  `measure=distinct_font_sizes` to `stable`.
- `stable` compares custom values by equality. Pass a length tolerance for
  lengths, geometry or tuples of those measurements. Optional values may
  be `None`, with a change reported when a value appears or disappears.
  Built-in checks and
  comparisons allow `pt(1e-6)` per coordinate by default.

`StabilityDetails` carries the baseline step, values, tolerance and failure
reason. Use `SceneCheck` or `SlideCheck` as decorators for custom rules yielding
diagnostics. Plain scene functions also work. Slide and deck checks run rules
in declaration order, starting fresh on each slide. Stability rules are
opt-in and leave the default diagnostics unchanged.

## Reuse a compilation

Inspection is opt-in. `deck.inspect()` compiles once and keeps the result in
`report.compiled`. If your workflow starts with compilation, call
`compiled = deck.compile(inspect=True)` and then `compiled.inspect()`.
Calling `inspect()` on a deck compiled without snapshots raises `ValueError`
when a state has no snapshot. The compiler's `compile_view`, `compile_slide`
and `compile_deck` methods also accept `inspect=True`. Each resulting
`CompiledView.layout` holds an immutable snapshot, detached from layout
results and measurement caches. A traced `node.measurement.result.summary`
keeps the owning identity and the comparisons for that computation.
Use `node.measurement.assess(proposal)` to bind the summary to the request
before testing a new offer.

```python
from deckkit import Compiler

compiler = Compiler(deck.theme)
standalone = compiler.compile_view(card, inspect=True).inspect()
assert standalone.layout.find(key="card").local_overflow.width
slide = compiler.compile_slide(deck[0], slide_number=7, inspect=True).inspect()
assert slide.state().location.number == 7
```
