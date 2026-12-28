# Draw a graph

Import `Graph` and `Edge` from `deckkit.graphs`. Give each node a string
or integer key and a view. A plain string becomes a text view. The mapping
key supplies the view's identity, so two graphs can reuse the same names.
Each node also has a private scope for its contents. For example, two
`Annotated` nodes can both use a local key named `pin`. From the graph,
use the node key or `Anchor.descendant("node", "port")` for geometry
exported by the node's layout.

As with `View.key`, the integer `0` and string `"0"` identify the same node.

DeckKit measures each node at its ideal size. Use a frame for shapes or
other views that need a proposed size. A layout chooses node centers.
[Connectors](connectors.md) then attach to the measured nodes. Each
`Edge` accepts connector options such as `route`, `stroke`, `gap`, markers
and visibility. Edges paint behind the nodes by default.

Use `annotations` for labels, callouts and extra connectors. By default
they leave the nodes in place. Give an edge a key to attach a label
to its route. Unkeyed edges get stable keys from their endpoint pair and
occurrence. Supply distinct keys when reordering parallel edges.

## Compose a node from named members

`NodeGroup` presents one node to a graph layout. Its members are ordinary
views or strings with keys local to the group. By default they form a
centered row with 6 pt spacing. Pass a DeckKit layout policy to arrange
them differently. The policy must place every member exactly once.
The optional background receives the padded size and paints first.

```python
from deckkit.graphs import Graph, NodeGroup, TreeLayout
from deckkit.layout.policies import StackLayout
from deckkit.units import pt
from deckkit.views import Rectangle

pair = NodeGroup(
    {"op": "Add", "type": "Int"},
    layout=StackLayout(axis="vertical", spacing=pt(3)),
    padding=pt(5),
    background=Rectangle(),
)
graph = Graph({"expr": pair}, layout=TreeLayout())
```

Modifiers such as padding, frames, offsets and rotation preserve member
ports. The outer size reserves space and the transformed group supplies
its attachment rectangle. Backgrounds and overlays forward the primary
view's geometry. Custom wrappers can call `plan.forwarding(placement)`.

Each member exports its bounds under its key. A label can use
`Anchor.descendant("expr", "type")` to address the second row.

### Reveal members without moving the graph

```python
from deckkit.graphs import NodeGroup
from deckkit.units import pt
from deckkit.views import Rectangle, Text


def alternatives(expanded: bool):
    return NodeGroup(
        {"one": "Original", "two": Text("Alternative").hidden(when=not expanded)},
        reserve_hidden=True,
        enclosure="visible",
        padding=pt(5),
        background=Rectangle(),
    )
```

By default hidden members reserve their slots and the enclosure spans
the reserved size. Use `enclosure="visible"` for the smallest padded
rectangle around the visible members. The background, whole-node ports,
annotations and automatic routing follow that rectangle. With no visible
members the visible enclosure has no background and attachments fall
back to the reserved bounds.

An edge follows both endpoints by default. A member port follows that
member and its enclosing node. A whole-node port follows the node and
hides when the group has no visible members. A label on a port, edge
path or `EdgeEndpoint` inherits the same behavior. Hidden edges with
measured endpoints keep their port slots and routes. Use
[`visible` overrides](connectors.md#reveal-an-edge-without-moving-its-neighbors)
for independent timing.

Set `reserve_hidden=False` to reflow the remaining members. A removed
member has `bounds=None`. Its edges retain their topology and skip routing.
Annotations that follow the missing geometry stay hidden. Forcing an edge
or label visible requires actual geometry. An alignment or explicitly
visible edge referencing a removed member raises a diagnostic naming it.

Every entry in `context.nodes` is a `NodeGeometry`. Its `reserved` bounds
control placement, `visible` describes visible content and `enclosure`
controls attachments. Its immutable `members` mapping contains
`LocalAnchor` values with local bounds, visibility and obstacle status.
Custom layouts export these through `LayoutExports(anchors=...)`. For a
separate attachment rectangle and visible area, also supply
`attachment=AttachmentBounds(enclosure, visible)`. The allocation always
comes from the layout result. `context.port_bounds(port)` returns the
node-local rectangle or `None` for a known but unavailable port. Use
`context.require_port_bounds(port)` when placement requires that rectangle.
Both methods reject unknown node and member names.

## Evolve a graph across builds

Use `GraphEvolution.revealing` when the final graph determines the layout.
Each stage lists the elements it introduces. Unlisted elements are present
from the start. Node and member order comes from the complete graph, even
when a new member appears to the left of an existing one.

```python
from deckkit.graphs import (
    Edge,
    Graph,
    GraphElements,
    GraphEvolution,
    LayeredLayout,
    NodeGroup,
    Port,
)

complete = Graph(
    {
        "expression": NodeGroup({"sum": "+", "product": "×"}, enclosure="visible"),
        "input": "x",
    },
    [
        Edge(Port("expression", "product"), "input", key="original"),
        Edge(Port("expression", "sum"), "input", key="alternative"),
    ],
    layout=LayeredLayout(),
)
rewrites = GraphEvolution.revealing(
    complete,
    {
        "start": GraphElements(),
        "expand": GraphElements(members=[("expression", "sum")]),
    },
)
opening = rewrites.at("start")
assert rewrites.compare("expand").changes.added.edges == {"alternative"}
```

Use `nodes=[...]` to reveal whole nodes or `edges=[...]` to delay an
individual link. A stage sets the earliest appearance of an element.
A member waits for its node and a link waits for both endpoints, even
if scheduled earlier. Hidden elements keep their slots. A visibility
override can force a link to appear before its endpoints. Dependent
labels follow their targets. A visible
enclosure can change size and reroute edges as its members appear.

For insertions, removal, retargeting or different layouts, pass complete
graphs to `GraphEvolution({version: graph, ...})`. Use
[`KeepPositions`](#keep-part-of-a-graph-in-place) to anchor an expanding
graph. Each version works on its own, including when jumping directly to
a later build. With step enum keys, `step.latest(evolution.versions)`
holds a version through intervening steps.

Use `first.then(second)` to join two independently prepared sequences.
This keeps each phase’s own reserved layout. The first snapshot in
`second` follows the last in `first`, so its changes include the transition
between layouts. Version keys must be disjoint. Neither input changes.

`compare(version).changes` compares with the previous entry in declaration order,
starting with an empty graph. Use `compare(version, since=earlier)` to
choose a different baseline. `GraphChanges.between(before, after)`
compares any pair. Changes concern active node, member and edge keys and
retargeted edges. Give parallel links explicit keys so their identities
survive reordering. Only directly authored visibility on nodes, direct
`NodeGroup` members and edges participates. Inspect the compiled layout
for conditional content inside other views, visual style and geometry.

## Connect to ports

```python
from deckkit.graphs import Edge, Graph, NodeGroup, Port, TreeLayout
from deckkit.units import pt

graph = Graph(
    {"expr": NodeGroup({"add": "+", "mul": "×"}), "input": "x"},
    [
        Edge(
            Port("expr", "add", side="bottom", offset_x=pt(2)),
            Port("input", side="top"),
        )
    ],
    layout=TreeLayout(),
)
```

`Port(node, member)` clips the line to the member boundary.
Omit the member to target the whole node. Specify `side` to pin the
endpoint to the midpoint of `"left"`, `"right"`, `"top"` or `"bottom"`.
The default attachment is `Boundary()`. The shorthand `side="bottom"`
means `attachment=Side("bottom")`. Import policies from `deckkit.graphs`.
Use `Side("bottom", at=0.25)` for a quarter of the way from the left.
Vertical sides measure from the top. A `RelativePoint` selects any fixed
point. Fixed positions and distributed slots use the axis-aligned box
in graph coordinates. For an obliquely rotated member the box can extend
past the outline. Use `Boundary()` to meet the rotated outline.
Offsets move a fixed attachment in slide coordinates. With
`Boundary()` they shift the ray origin inside the box. The connector
still ends on the outline before applying any gap. A port also works as a
label anchor.

`Edge.ports` returns a normalized source and target. Plain node keys
become boundary ports and explicit anchors retain their positions.
Layouts can read the same pair as `LayoutEdge.source_port` and
`target_port`, or use `source` and `target` for the enclosing node keys.
Automatic routing avoids other members in the same group and bundles
parallel edges by measured attachment and departure direction. Bundled edges
plan with the largest requested clearance and gap, then trim each path by
its own gap. Two identical
fixed ports can share a local return bend. Choose different positions
with `Side(..., at=...)` for separate perpendicular exits.
To connect different members of one node
in a DAG, use `constrain=False` to exclude that edge from ranking.

### Distribute ports along a side

Set `attachment=Distributed("bottom")` on the endpoints that should share a side. For
example, these arrows leave the bottom of the operator in separate slots.

```python
from deckkit.graphs import Distributed, Edge, Graph, NodeGroup, Port, TreeLayout

output = Port("expr", "add", attachment=Distributed("bottom"))
graph = Graph(
    {"expr": NodeGroup({"add": "Add"}), "x": "x", "y": "y"},
    [Edge(output, "x"), Edge(output, "y")],
    layout=TreeLayout(),
)
```

Each side of each member or enclosure has its own slots. Incoming and
outgoing edges share them, including hidden edges. DeckKit orders them
by the nearest routing guide or the opposite endpoint, breaking ties in
edge declaration order. Two links to the same target can distribute
both ends. Explicit routes also use the assigned positions.

Slots occupy the centers of equal subdivisions. Fixed ports and ordinary
side anchors divide the side into intervals. DeckKit assigns links to
intervals to minimize crossings with fixed links, then spaces each run.
Use `Distributed("bottom", inset=pt(6), spacing=pt(12), order="declared")`
to reserve corner space, request a centered pitch and follow declaration
order. Pitch and inset shrink to fit. All distributed endpoints sharing
a side must request the same policy. You
can offset a distributed port perpendicular to the side. For an exact
position along the side, use a fixed port. Distribution applies to graph
edge endpoints only.

### Annotate an assigned slot

`EdgeEndpoint(key, "start")` and `EdgeEndpoint(key, "end")` follow the
specific occurrence of a keyed edge after distribution and boundary
attachment. They also work for ordinary connectors. Use them for labels,
connector ends and polyline waypoints. An endpoint is on the attachment
before the connector gap. `PathAnchor(key, at=0)` and `PathAnchor(key, at=1)`
follow the drawn path after the gap.

```python
from deckkit.annotations import Label
from deckkit.graphs import Distributed, Edge, EdgeEndpoint, Graph, Port, TreeLayout
from deckkit.units import pt

output = Port("op", attachment=Distributed("bottom"))
graph = Graph(
    {"op": "Divide", "x": "x", "y": "y"},
    [Edge(output, "x", key="numerator"), Edge(output, "y", key="denominator")],
    layout=TreeLayout(),
    annotations=[Label(EdgeEndpoint("numerator", "start", offset_x=pt(-16)), "1")],
)
```

## Route around nodes

By default, graph edges follow layout guides and take a direct segment
where possible. If another node blocks a segment, DeckKit searches for a
short detour around the measured boxes. This works with all graph layouts,
including custom ones. Set `route=Automatic(clearance=pt(10))` on an
`Edge` to change the preferred 6 pt clearance. Import `Automatic` from
`deckkit.graphs`. The connector's `gap` still controls endpoint spacing.

Hidden nodes reserve their space. The router can reduce clearance or
discard an obstructed guide if necessary. If it cannot find a clear path,
for instance because a node encloses an endpoint, it raises `ValueError`
with the edge key.
Use `route="straight"` to allow an edge to cross intervening nodes.
Other edges are not obstacles. To keep an automatic edge clear of labels,
use `Edge("a", "b", route=Automatic(avoid_labels=True))`. DeckKit resolves
independent labels first, including automatic placements and hidden labels
that retain their size. It routes around their enclosing rectangles, then
resolves labels that depend on that path. A label inside an endpoint and
a label that the connector itself targets stay reachable.
An authored route such as `"straight"`, `Orthogonal()` or `Polyline(...)` bypasses
automatic routing. To provide your own policy, implement the
`ConnectorRoute` protocol. `Automatic` is a final class.

Use [a shared channel](connectors.md#share-a-channel) to specify a common
track across a gap or beyond the graph boundary. For example,
`OuterChannel("return", "right")` keeps a return path outside the full
reserved layout as members appear. Use ports facing the selected side.
An exterior channel may connect a member to its own enclosure.

Parallel automatic edges with the same source and target fan out in input
order. Long DAG edges get separate routing channels. Give each edge its
own key to label it or retain its identity when reordering. Hidden edges
keep their lanes. Opposite directions are separate bundles.

An automatic edge between a member and its own enclosure exits the group
and returns from outside. This works in either direction. Fixed sides
control where it leaves and returns. Use `constrain=False` for feedback
in a layered graph or tree.

A self-loop wraps around an available corner of its node. A loop is a
cycle, so use `Edge("a", "a", constrain=False)` with `TreeLayout` or
`LayeredLayout`. Explicit layouts accept loops directly.

## Arrange a tree

`TreeLayout` arranges a tree or a forest automatically. Each edge points
from a parent to a child. By default, siblings follow edge order and
roots follow node declaration order. Use `LayerOrder` to override the
order of siblings or roots. Each subtree moves with its root. A single
rule cannot mix children of different parents.

```python
from deckkit.graphs import Edge, Graph, LayerOrder, TreeLayout
from deckkit.units import pt
from deckkit.views import Text

diagram = Graph(
    nodes={
        "root": Text("Expression").padding(pt(4)),
        "left": "Variable",
        "right": "Constant",
    },
    edges=[Edge("root", "right"), Edge("root", "left")],
    layout=TreeLayout(
        node_spacing=pt(24),
        layer_spacing=pt(32),
        constraints=[LayerOrder("left", "right")],
    ),
)
```

Choose `"down"`, `"up"`, `"right"` or `"left"`. A parent sits midway
between its first and last child on the cross axis. At every shared depth,
neighboring subtrees leave at least `node_spacing` between node boxes.
The largest node in each layer determines its depth. `layer_spacing` is
the minimum gap between those layers.

Keep nodes and edges in the graph across builds. Use `.hidden()` on
nodes to reserve their space and hide incident edges. A tree must
be acyclic with at most one distinct parent per node. Set `constrain=False` on
a feedback edge, or choose
`LayeredLayout` if the graph itself has shared children.

## Reserve space for edge labels

Set `label_clearance` on an `Edge` to let `TreeLayout` or `LayeredLayout`
make room for captions. For example, this tree grows horizontally as
the caption gets wider.

```python
from deckkit.annotations import InlinePath, Label, PathAnchor
from deckkit.graphs import Edge, Graph, TreeLayout
from deckkit.units import pt

compile_steps = Graph(
    {"source": "Source", "target": "Target"},
    [Edge("source", "target", key="step", gap=pt(5), label_clearance=pt(12))],
    layout=TreeLayout(direction="right"),
    annotations=[
        Label(PathAnchor("step"), "Optimize", placement=InlinePath(padding=pt(4))),
    ],
)
```

DeckKit measures each direct path label at its ideal size before placing
nodes. Give proposal-dependent views a frame. A horizontal layout uses
the caption width, a vertical layout its height. For tangent rotation it
uses the diagonal to allow for any angle. Each end also gets the inline
padding, edge `gap` and `label_clearance`. Zero requests measurement
with no extra clearance. For `InlinePath`, use a positive clearance to keep
the line and arrowhead visible when the caption fills the gap. The
default `None` skips measurement.

Parallel edges and multiple captions share the largest request. Hidden
captions reserve space across builds. Edges with unavailable nodes or
node members drop their request, including when a waypoint depends
on one. An attachment supplied by a later annotation can disappear
after the graph is laid out. Its reserved space then remains.
The usual `layer_spacing` still
applies as a minimum. Long edges can use space across several layers.
Edges with `constrain=False` do not move nodes.

This reserves a span between layers. For off-center captions, routed
paths or several labels on one line, check the actual geometry with
`no_overlap`. Use `BesidePath(side="auto")` to try different positions.

## Arrange a directed acyclic graph

Use `LayeredLayout` when a node has several parents. By default, every source starts
in the first layer. Each subsequent node goes one layer beyond its deepest
parent, even when its other parents are several layers away.

```python
from deckkit.graphs import Edge, Graph, LayeredLayout
from deckkit.units import pt

diagram = Graph(
    {"input": "Input", "a": "Parse", "b": "Index", "out": "Report"},
    [
        Edge("input", "a"),
        Edge("input", "b"),
        Edge("a", "out"),
        Edge("b", "out"),
    ],
    layout=LayeredLayout(direction="right", node_spacing=pt(24), layer_spacing=pt(40)),
)
```

The four directions and both spacing controls work as in `TreeLayout`.
DeckKit starts with declaration order and tries alternate orders from
both directions. It keeps a change only when it reduces edge crossings.
The search uses intermediate positions for edges that skip layers.
After trying orders from either direction, DeckKit considers both neighbors
of each layer together. For up to nine vertices, including guides, it
chooses a minimum-crossing order for that layer with its neighbors fixed.
For wider layers it tries adjacent swaps. The search preserves paint
order. It can leave crossings because changing one layer may affect
the best order for the next one.
The widest layer sets the overall span. Within that span, nodes move
toward their neighbors while maintaining the requested spacing.

By default an edge crosses each skipped layer through the space reserved
for it. When all skipped layers have a common opening, the connector
uses one straight run through it. The resulting polyline is one connector, so `PathAnchor` follows
the complete route. Pass `route="straight"` to force a straight segment,
or supply any [connector route](connectors.md) to take control. These
routing channels leave room beside node boxes in the skipped layers.
`label_clearance` controls the separate distance along the direction of the
graph. Neither prevents every possible intersection.

Disconnected components, isolated nodes and parallel edges are allowed.
Hidden nodes and edges still participate in placement. To draw a feedback arrow
without introducing a cycle, include it in `edges` with `constrain=False`.

```python
from deckkit.graphs import Edge, Graph, LayeredLayout

diagram = Graph(
    {"a": "Parse", "b": "Check", "c": "Run"},
    [
        Edge("a", "b"),
        Edge("b", "c"),
        Edge("c", "a", key="retry", constrain=False),
    ],
    layout=LayeredLayout(direction="right"),
)
```

The retry edge still has a key, supports path labels, and routes around
nodes. It has no influence on ranking, ordering or node placement. Its
path can increase the diagram's overall size.

## Constrain the layers

Supply constraints by node key. DeckKit assigns each group the earliest
layer that satisfies all edges and constraints. Overlapping `SameLayer`
groups combine. Here the cache appears beside the index, with an extra step
before the result.

```python
from deckkit.graphs import Edge, Graph, LayeredLayout, LayerGap, SameLayer

diagram = Graph(
    {"src": "Source", "index": "Index", "cache": "Cache", "out": "Result"},
    [Edge("src", "index"), Edge("index", "out"), Edge("cache", "out")],
    layout=LayeredLayout(
        constraints=[SameLayer("index", "cache"), LayerGap("src", "out", minimum=3)]
    ),
)
```

`LayerGap(a, b)` places `b` at least one layer after `a`, even without
an edge. The minimum counts steps in the layout direction. An empty layer
adds one `layer_spacing` without a node or connector. Constraints never
draw edges. Unknown keys and impossible constraints such as grouping a
node with its ancestor raise `ValueError` during layout. For a rank or
ordering cycle, the error identifies a conflicting path through the graph.

### Control order within a layer

`LayerOrder("a", "b", "c")` places the named nodes in that relative order,
leaving room for other nodes in between. Order runs left to right for
vertical layouts and top to bottom for horizontal ones. The keys must
already share a layer. Combine the rule with `SameLayer` when necessary.

```python
from deckkit.graphs import LayeredLayout, LayerOrder, SameLayer

layout = LayeredLayout(
    constraints=[SameLayer("index", "cache"), LayerOrder("cache", "index")]
)
```

The crossing search respects these constraints even if they force a
crossing. To preserve node declaration order in every layer, pass
`ordering="declared"`. Routing guides can still move. Contradictory
orderings raise `ValueError`. Neither option changes paint order.

### Align centers across layers

Use `Align` to keep a path straight or line up corresponding nodes.
In a vertical graph the centers share an x coordinate. In a horizontal
graph they share a y coordinate. This example keeps the parser on the
main path, with its diagnostics to one side.

```python
from deckkit.graphs import Align, Edge, Graph, LayeredLayout, LayerOrder

diagram = Graph(
    {"src": "Source", "parse": "Parse", "log": "Diagnostics", "out": "Result"},
    [Edge("src", "parse"), Edge("src", "log"), Edge("parse", "out")],
    layout=LayeredLayout(
        constraints=[
            LayerOrder("parse", "log"),
            Align("src", "parse", "out"),
        ]
    ),
)
```

Nodes with the same center must occupy different layers. Overlapping
groups combine. DeckKit can move whole columns together to reduce crossings.
It compares feasible orders using crossings, guide turns and estimated edge travel,
keeping declaration order on ties. Conflicting orders raise `ValueError`.
The layout may grow beyond the widest layer to preserve node spacing
and routing channels. Alignment controls centers only. An edge that
skips a layer can still bend around intervening nodes.

### Align ports across layers

Use `Align` when the endpoints should line up even though the nodes
have different centers. Here the result stays under the first member as
the group grows to the right.

```python
from deckkit.graphs import Align, Edge, Graph, LayeredLayout, NodeGroup, Port

source = Port("stage", "parse", side="bottom")
target = Port("result", side="top")
diagram = Graph(
    {"stage": NodeGroup({"parse": "Parse", "log": "Log"}), "result": "Result"},
    [Edge(source, target)],
    layout=LayeredLayout(constraints=[Align(source, target)]),
)
```

You can mix keys and ports in one rule. A plain key always means the
center of the reserved space. Use `Port("stage")` for the center of
the enclosure, which can move as hidden members appear. A member port
without a side uses the member center. Side positions and offsets count
toward alignment. Custom layouts can use `context.port_position(port)`
to get that point in node-local coordinates.

You can combine overlapping center and port alignments, including
different ports on an intermediate node. The layout accounts for the
reserved size of each node and preserves spacing and routing channels.
For example, two separate `Align` rules can put two children
under different members of a shared parent. `LayerOrder("x", "z", "y")`
can put a third node between aligned children `x` and `y` when there
is space for its measured width and the required gaps. Contradictory alignments raise
`ValueError`. Align fixed ports only. Distributed positions depend
on the layout and are assigned afterward.

## Set a few positions on an automatic layout

A `LayeredLayout` also accepts [position constraints](positions.md).
For example, pin the input on one axis, center it above its children,
and ask for an extra gap between their reserved boxes.

```python
from deckkit.constraints import Between, Pin, RightOf
from deckkit.graphs import Edge, Graph, LayerConstraint, LayeredLayout
from deckkit.units import pt

rules: list[LayerConstraint] = [
    Pin("input", x=pt(160)),
    Between("input", "parse", "check", "x"),
    RightOf("check", "parse", gap=pt(40)),
]
flow = Graph(
    {"input": "Input", "parse": "Parse", "check": "Check"},
    [Edge("input", "parse"), Edge("input", "check")],
    layout=LayeredLayout(constraints=rules),
).key("flow")
```

Ranks are assigned first. Nodes in each layer keep a common center
along the main axis. Measured sizes, layer spacing, node spacing, hard
alignments and explicit order are requirements. Use `SameLayer` or
`LayerGap` to change ranks. A pin sets a local coordinate before the
graph encloses negative positions and before any enclosing frame moves it.
Automatic order can change to accommodate pins and clearances. Use
`ordering="declared"` or `LayerOrder` to keep a specific order.

A `PositionConflict` can include relations derived from the graph. For
example, a layer capacity relation names the nodes that have to fit
between two bounds. It summarizes their measured widths, minimum gaps
and required end clearances.

To prefer alignment to a fixed port, pass a strength to `Align`. For
example, `Align(Port("input", side="left"), "parse", strength="strong")`
asks the left edge of the input to line up with the center of the parser.
The layout tries an order suggested by the preferences when that could
lower their weighted cost. If new and retained nodes tie, it tries placing
new nodes first and last, then checks individual rows for improvements.
The search is bounded, so a feasible arrangement can still have unmet
preferences. `check_positions` reports these with the
node and member names in `details.relation` and the distance in
`details.error`. For a port alignment,
`GraphLayoutResult.unmet[i].constraint` is a `MeasuredAlignment`
whose `source` holds the original `Align`.

## Place nodes by relationships

Use `RelativeLayout` to specify measured gaps and alignments directly.
This works even when the graph has cycles. For example, place a review
step below an editor while keeping the input on the same row as the editor.

```python
from deckkit.constraints import AlignX, AlignY, Below, Pin, RightOf
from deckkit.graphs import Edge, Graph, RelativeLayout
from deckkit.units import pt
from deckkit.views import Text

review = Graph(
    {"start": Text("Input"), "edit": Text("Edit"), "check": Text("Review")},
    [Edge("start", "edit"), Edge("edit", "check"), Edge("check", "start")],
    layout=RelativeLayout(
        [
            Pin("start", x=pt(64), y=pt(30)),
            RightOf("edit", "start", gap=pt(48)),
            AlignY("start", "edit"),
            Below("check", "edit", gap=pt(40)),
            AlignX("edit", "check", strength="strong"),
        ]
    ),
).key("review")
```

Use the [same position constraints](positions.md) as `ConstraintLayout`.
Rules refer to the measured, reserved node boxes. Edges have no say in
these positions. Supply enough constraints to separate the nodes. An
unconstrained coordinate keeps its initial measured position. Required
conflicts raise `PositionConflict`. Inspect relaxed preferences with
`GraphLayoutResult.unmet` or the `check_positions` scene check. Key the
graph directly so that these diagnostics identify it by name.

## Keep part of a graph in place

Use `KeepPositions` to reuse a previous arrangement in `LayeredLayout` or
`RelativeLayout`. No build has to render before another. This example
measures a two-node reference and adds a third node underneath it.

```python
from deckkit.constraints import Pin
from deckkit.graphs import Edge, Graph, KeepPositions, LayeredLayout
from deckkit.units import pt

original = LayeredLayout(constraints=[Pin("read", x=pt(100))])
extended = Graph(
    {"read": "Read", "check": "Check", "write": "Write"},
    [Edge("read", "check"), Edge("check", "write")],
    layout=LayeredLayout(
        constraints=[
            KeepPositions(original, "read", "check", strength="required"),
        ]
    ),
)
```

When given a layout, `KeepPositions` runs it with the current measurements,
the current proposal, the selected nodes in the order given, and current
edges between them. If no keys are given it uses the full current graph.
Include the nodes needed by the original rules. Use `context.place(original)` in a graph layout to obtain a validated
`GraphLayoutResult`. When given a result, `KeepPositions` reuses the recorded
centers of common nodes and ignores removed keys. Explicitly selected keys
must exist on both sides. Omit keys to select all available matches.
Pass `axis="x"` or `axis="y"` to preserve a single coordinate. The default
strength is `"strong"`. Use `"required"` if moving a node must be an error.

These constraints preserve graph-local node centers. Distributed ports
and automatic routes are still computed from the current edges. For a stable location
on the slide, reserve a frame for the largest build, use a fixed alignment
such as `RelativePoint.top_left` and leave room for additions to the left
or above the existing nodes.

## Place nodes explicitly

`ExplicitLayout` accepts one point per node. Coordinates start at the
graph's top left and increase right and down. By default each point
locates the center of its node. Pass `anchor=RelativePoint.top_left`
to position top-left corners instead.

```python
from deckkit.geometry import Point
from deckkit.graphs import Edge, ExplicitLayout, Graph
from deckkit.units import pt

diagram = Graph(
    {"a": "Source", "b": "Cache", "c": "Client"},
    [Edge("a", "b"), Edge("a", "c"), Edge("b", "c")],
    layout=ExplicitLayout(
        {
            "a": Point(pt(60), pt(90)),
            "b": Point(pt(180), pt(30)),
            "c": Point(pt(300), pt(90)),
        }
    ),
)
```

The graph encloses the origin and every measured node. Negative extents
shift all nodes together. Use `.frame(width=..., height=...,
alignment=RelativePoint.top_left)` to reserve additional space for later
builds. Explicit placement supports shared children, cycles and parallel
edges.

## Write a layout

A `GraphLayout` implements `layout(context)`. The context supplies
intrinsic node bounds by normalized string key, a tuple of `LayoutEdge` values
in input order and the parent's size proposal. Each edge has a stable
string `key`, a `source` and `target` node key and flags for `automatic` routing
and `constrain`. Use `context.topology` for placement and `context.edges`
to see all connections. `edge.label_space` is a `LabelSpace` with the
requested horizontal and vertical spans, or `None`. Custom layouts
choose whether to use it.
An authored route still affects ranking but reserves no automatic channel.

Return a `GraphLayoutResult` with a center for each node. Its optional
`waypoints` mapping gives intermediate points by edge key, in the same
coordinate system as the centers. Explicit connector routes take precedence.
You can supply integer or string keys and any iterable of points for a
path. The result copies both mappings, normalizes keys to strings and
stores each path as a tuple. A layout that wraps another layout
can use `dataclasses.replace(result, centers=...)` to preserve compatible
guides. If a wrapper changes the solution, recompute the relevant
waypoints and unmet preferences or return a new result. Both fields
describe the specific positions returned, and neither is recalculated
by `replace`.

This example aligns the nodes in a row.

```python
from deckkit.annotations import BesidePath, Label, PathAnchor
from deckkit.geometry import Point
from deckkit.graphs import Edge, Graph, GraphLayoutContext, GraphLayoutResult
from deckkit.units import pt


class RowLayout:
    def layout(self, context: GraphLayoutContext) -> GraphLayoutResult:
        x = pt(0)
        y = max(node.reserved.height for node in context.nodes.values()) / 2
        result = {}
        for key, node in context.nodes.items():
            box = node.reserved
            result[key] = Point(x + box.width / 2, y)
            x += box.width + pt(100)
        return GraphLayoutResult(result)


diagram = Graph(
    {"build": "Build", "test": "Test"},
    [Edge("build", "test", key="run", gap=pt(4))],
    layout=RowLayout(),
    annotations=[Label(PathAnchor("run"), "CI", placement=BesidePath("above"))],
)
```
