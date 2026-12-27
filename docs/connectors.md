# Connect views

Give each view a key and place the connectors in an `Annotated` wrapper.
DeckKit resolves their endpoints after measuring the content. By default
a connector is straight and has an arrow at the end.

## Specify bends

Use `Polyline` to specify intermediate points in order, measured from the
top left of the content. Here the return path travels below both boxes.
The wrapper grows to include any bends outside the content.

```python
from deckkit.annotations import Anchor, Annotated, Connector, Polyline
from deckkit.geometry import Point, RelativePoint
from deckkit.units import pt
from deckkit.views import HStack, Text

steps = HStack(
    Text("Build").frame(width=pt(80), height=pt(40)).key("build"),
    Text("Test").frame(width=pt(80), height=pt(40)).key("test"),
    spacing=pt(40),
)
diagram = Annotated(
    steps,
    Connector(Anchor("build", RelativePoint.right), Anchor("test", RelativePoint.left)),
    Connector(
        Anchor("test", RelativePoint.bottom),
        Anchor("build", RelativePoint.bottom),
        route=Polyline(Point(pt(160), pt(60)), Point(pt(40), pt(60))),
    ),
)
```

Pass a color or color token as `stroke` for the default 2 pt line, or supply
a complete `Stroke` for a custom width, dash, opacity, line cap and join.
Set either `start_marker` or `end_marker`
to `"arrow"` or `"none"`. SVG uses one polyline for a bent connector and
PowerPoint uses one editable open freeform. Regenerate the deck to update
its bends after moving a node.

PowerPoint keeps a straight line connected when you move a matching
native shape. Each endpoint must coincide with a unique side midpoint
of a shape in the referenced view and share its PowerPoint parent.
For example, `Connector("build", "test")` between adjacent, center-aligned
rectangles binds both ends. If the rectangle is a background, drag the
background to move the connected end. Selection Pane names help identify
which shape to edit.

DeckKit preserves the measured route. It leaves unmatched ends free,
including deliberate gaps, offsets, named subregions, connections across
groups and attachments to moving or replaced shapes. A build can reveal a wire between static
objects without losing either connection.

## Attach to the boundary

Pass a view key to meet the edge of its measured rectangle. For example,
`Connector("build", "test", gap=pt(3))` follows the line between the two
centers and leaves three points of space at each end. A polyline uses
the direction of the leg that exits each box. Bends inside the box
are clipped away. The attachment uses layout bounds even for rounded
or irregular shapes.

Mix keys and explicit anchors freely. In `Connector(Anchor("build"), "test")`
the line starts at the center of Build. An explicit position or offset
also fixes the attachment point. A nonnegative `gap` shortens the line
by that distance from each end after attachment, continuing past short
segments. If the gaps use up the route, it collapses to its midpoint.

## Route at right angles

With `route="orthogonal"`, keyed endpoints attach to facing side midpoints
on the axis with more room between the boxes. Aligned endpoints connect
directly. Otherwise the route turns halfway across the gap.

Explicit anchors let you choose the sides. For example, a feedback arrow
between two bottom edges follows the boxes as they move or change size.

```python
from deckkit.annotations import Anchor, Annotated, Connector, Orthogonal
from deckkit.geometry import RelativePoint
from deckkit.units import pt
from deckkit.views import HStack, Text

steps = HStack(Text("Build").key("build"), Text("Test").key("test"), spacing=pt(40))
diagram = Annotated(
    steps,
    Connector("build", "test", route="orthogonal", gap=pt(3)),
    Connector(
        Anchor("test", RelativePoint.bottom),
        Anchor("build", RelativePoint.bottom),
        route=Orthogonal(clearance=pt(24)),
    ),
)
```

The default clearance for outside turns is 12 points. The return path
above extends 24 points below the lower endpoint. The router considers
only the two endpoints. Use a `Polyline` to steer around other views.

## Keep an edge’s identity across builds

Give an edge a stable key when you insert, remove or reorder other
annotations. For example, `Connector("build", "test", key="run-tests")`
keeps its identity even if another edge appears before it on the next
click. Omit the key to use the connector’s position in the view tree.

Connector keys share the surrounding view’s key scope. Choose a unique
string or integer for each edge. An annotation such as
`Label(Anchor("run-tests"), "CI")` targets the center of the connector’s
bounding box, which can be off the path for a bent connector.

## Reveal an edge without moving its neighbors

By default a connector appears when both endpoints are visible. A label
follows its anchor. Hide just the Test view to reveal the box, the arrow
and its caption on the same click.

```python
from deckkit.annotations import Annotated, BesidePath, Connector, Label, PathAnchor
from deckkit.units import pt
from deckkit.views import HStack, Text


def pipeline(show_tests: bool):
    return Annotated(
        HStack(
            Text("Build").key("build"),
            Text("Test").key("test").hidden(when=not show_tests),
            spacing=pt(96),
        ),
        Connector("build", "test", key="run-tests"),
        Label(PathAnchor("run-tests"), "CI", placement=BesidePath("above")),
    )
```

Omit `visible` or pass `None` to inherit visibility. This works through
hidden ancestors, named text ranges, Canvas paths, graph ports and other
annotations, including forward references. A hidden waypoint still guides
a connector. Only the two endpoints control its visibility.

Pass a boolean for independent timing. For example,
`Connector("build", "test", key="run-tests", visible=step >= 2)` delays the
arrow and its caption until the second click. Use
`Label(PathAnchor("run-tests"), "CI", visible=True)` to show the caption
even while the arrow is hidden. An override only controls inheritance.
It cannot reveal hidden label content or a hidden enclosing view.

Hidden views retain their bounds. Hidden connectors still reserve their
routes, and hidden labels reserve space without cutting gaps in paths.
Keep targets in the layout with `.hidden(when=...)` across builds.
Removing a target entirely leaves its key unresolved.

## Draw behind the content

Both `Connector` and `Label` accept `layer="background"` to draw behind
the content of their enclosing `Annotated`. The default layer is
`"foreground"`. DeckKit preserves declaration order within each layer.
Layers affect drawing only. A background edge can still attach to a
foreground label, even one declared later.

```python
from deckkit.annotations import Anchor, Annotated, Connector, Label
from deckkit.geometry import RelativePoint
from deckkit.units import pt
from deckkit.views import HStack, Text

steps = HStack(Text("Build").key("build"), Text("Test").key("test"), spacing=pt(64))
diagram = Annotated(
    steps,
    Connector("build", "test", key="run-tests", layer="background"),
    Label(Anchor("run-tests", offset_y=pt(-6)), "CI", alignment=RelativePoint.bottom),
)
```

## Sample a path

`deckkit.geometry.PathGeometry` takes a tuple of points. Its `length` is
the total distance along the polyline. `path.sample(0.5)` returns the
halfway point, distance from the start, zero-based segment index, unit
tangent and clockwise unit normal. At a bend the tangent follows the next
segment. Consecutive duplicates are ignored. A collapsed path keeps its
location and uses a rightward tangent.

## Attach a label to the path

Use `Label(PathAnchor("run-tests", at=0.5), "CI")` to follow the actual
route. The fraction is measured along the line after boundary attachment
and endpoint gaps. The default is halfway. `Anchor("run-tests")` still
selects the center of the bounding box. A path label can contain any
DeckKit view, including a padded badge, a code snippet or a stack.

Path anchors use the same key scope and dependency resolution as other
anchors. A label can precede its connector. Hidden connectors still supply
a path. The label inherits its connector’s visibility by default.
Labels accept their own `key` and can serve as endpoints for other connectors.
Keys can be strings or integers, including zero. The integer `1` and the
string `"1"` identify the same view.

### Choose a segment or a distance

`PathAnchor` and `PathGeometry.sample` accept the same positions.

| Position | Result |
| --- | --- |
| `at=0.25` | A quarter of the total length |
| `at=pt(12)` | Twelve points from the start |
| `at=pt(-12)` | Twelve points back from the end |
| `segment="longest"` | Center of the longest leg, with ties going to the first |
| `segment=-1, at=0.75` | Three quarters of the way along the last leg |

Indices start at zero. Negative indices count back from the last leg.
A selected segment keeps its own direction even at its endpoint.
Distances clamp to the selected span as a route shrinks. Fractions
outside 0–1 and missing segment indices raise an error.

## Place a label beside a path

```python
from deckkit.annotations import Annotated, BesidePath, Connector, Label, PathAnchor
from deckkit.units import pt
from deckkit.views import HStack, Text

steps = HStack(Text("Build").key("build"), Text("Test").key("test"), spacing=pt(100))
diagram = Annotated(
    steps,
    Connector("build", "test", key="run"),
    Label(
        PathAnchor("run", segment="longest"),
        Text("Run CI").padding(pt(2)),
        placement=BesidePath(side="above", gap=pt(6)),
    ),
)
```

The sides `"above"`, `"below"`, `"left"` and `"right"` measure the gap
from the selected point to the label boundary along a slide axis.
For a diagonal, use `"right_of_path"` or `"left_of_path"` for
perpendicular clearance from the line. The right side of the path points down
on a rightward edge and flips when the edge reverses. The gap includes
the effect of the measured label size and is measured from the path
centerline. A placement policy determines alignment.

## Branch from another edge

Use a path anchor at either end of a connector. For example,
`Connector("observer", PathAnchor("run", at=0.75), route="orthogonal")`
ends three quarters of the way along the keyed route. The point is fixed
on that route before applying the branch’s own gap. Dependencies may
refer forward, but forming a cycle raises an error.

## Position a callout around a view

```python
from deckkit.annotations import Anchor, Annotated, Beside, Label
from deckkit.canvas import Stroke
from deckkit.units import pt
from deckkit.views import Text

captioned = Annotated(
    Text("Build").key("action"),
    Label(
        Anchor("action"),
        "Runs after tests pass",
        placement=Beside(
            "right", alternatives=("above", "below"), gap=pt(12), allow_sliding=True
        ),
        leader=Stroke(),
        priority=2,
        contributes_to_fit=True,
    ),
)
```

`Beside` measures the label at its natural size. Frame the content to
limit its width. The gap runs from the outer edge of the attachment to
the edge of the label. When sliding is enabled, the label center can
move along a side to avoid obstacles. Omitting `alternatives` tries all
other sides. Pass `()` to restrict placement to the preferred side.

A leader is a straight line painted behind the content. Center attachments
start on the boundary facing the label. Offsets on a center anchor move
the label while keeping the leader attached to the original box. An
explicit edge or corner starts the leader at that point including its
offset. A path leader starts at the requested sample even if the label
slides. Leaders inherit visibility from their endpoints. Inline labels
occupy the path itself and cannot have leaders.

By default annotations can extend beyond the content without affecting
fit. Use `contributes_to_fit=True` when a candidate in `ViewThatFits`
must leave room for its label.

## Avoid crowded positions

`BesidePath(side="auto")` chooses a side at the selected point.
`BesidePath(side="auto", preferred_side="below", allow_sliding=True)` can also move along
the path. If you select a segment, it stays on that leg. Automatic
placement scores measured node and label overlaps, route crossings,
distance from the requested position and side preference. For otherwise
equal choices, the closer label center wins. A rotated label is checked
against lines and other labels using its actual orientation. Fixed labels
take priority. Automatic labels with higher integer `priority` go first
once their dependencies are ready. Ties follow declaration order. Paint
order stays independent. Automatic placement also checks a proposed leader
against other boxes and paths.

This is a best-effort search. It keeps every label even if no candidate
is clear. Use `fallback="error"` to fail when all candidates collide.
Keys identify views independently of collision scoring. Leaf views, named
geometry and annotation frames supply obstacles. Hidden annotations reserve space, so use visibility to keep
placements stable between builds. Use
[`check_placements`](inspection.md#check-spacing-and-collisions) to
inspect labels that exhausted their alternatives.

## Interrupt a line under a label

`Label(PathAnchor("run"), "CI", placement=InlinePath(padding=pt(5)))`
removes the part of the line under the measured view plus five points
on each side. This leaves the real background visible. Overlapping
cutouts merge, including around bends. PowerPoint groups the remaining
editable pieces. Only the original endpoints can carry arrows.

Other anchors sample the original continuous route. Hiding the label
with `visible=False` restores the line. Multiple labels can share one route.

## Follow the line’s angle

`Label(PathAnchor("run"), "CI", rotation="tangent", placement=InlinePath())`
rotates the entire label about its center, including composite views,
backgrounds and padding. The angle stays upright when an edge reverses.
Vertical labels read bottom to top. PowerPoint keeps the components in
an editable group. Omit `rotation` for horizontal labels.

### Rotating a diagram

Use `view.rotation(30)` to turn any view clockwise about its measured center.
Layout reserves the rotated bounding box. Descendant anchors and route samples
follow the rotation. The content remains editable as a group in PowerPoint.

### Named paths

`PathAnchor.descendant("plot", "trend", segment=-1)` samples the last leg of a
keyed Canvas line or unfilled open polyline. Custom layouts and `CanvasScene.anchors`
can also export a `PathGeometry` alongside ordinary bounds. Curved, filled and closed
Canvas paths export bounds only. Inline gaps require a painted, unfilled line
or polyline. Presentations receive gaps in `placement.exports.cutouts` by export
name, with `None` identifying the primary path.

### Share a channel

`Channel` routes a group across the middle of the open strip shared by
all endpoint pairs. Name the axis of the shared leg. For example, a
vertical channel connects columns of nodes with horizontal entry and
exit legs. `OuterChannel` places the shared leg beyond a side of the
container, including hidden content that still reserves space.

```python
from deckkit.annotations import Anchor, Annotated, Channel, Connector, OuterChannel
from deckkit.geometry import RelativePoint
from deckkit.units import pt
from deckkit.views import HStack, Text, VStack

inputs = Channel("inputs", "vertical", spacing=pt(6))
wiring = Annotated(
    HStack(
        VStack(Text("Raw").key("raw"), Text("Model").key("model"), spacing=pt(50)),
        Text("Review").key("review"),
        spacing=pt(80),
        alignment="center",
    ),
    Connector("raw", Anchor("review", RelativePoint(0, 0.25)), route=inputs),
    Connector("model", Anchor("review", RelativePoint(0, 0.75)), route=inputs),
    Connector("review", "raw", route=OuterChannel("retry", "top")),
)
```

The same policies work on graph edges. Choose distinct ports to separate
the legs at a common endpoint. An aligned pair goes straight across.
Use `spacing=pt(0)` (the default) for
one shared track. Positive spacing assigns parallel tracks in declaration
order, top to bottom, left to right, or from the inside out for a return.
Each gap leaves room for the connector’s endpoint trim. `OuterChannel`
adds 12 pt of clearance by default. Set `around="endpoints"` to wrap
just the participating boxes.

Each route checks its own endpoints. Keep entry and exit legs clear
of other boxes, including the endpoints of other links in the same group.
A missing common gap or a return that would retrace its entry leg raises
an error.
For automatic obstacle avoidance, see [graph routing](graphs.md).

### Custom routes

A `ConnectorRoute` implements `route(context: RoutingContext) -> PathGeometry`.
The context contains the measured `start` and `end` endpoints, `gap`, and
`container` bounds. Call `context.via(*points)` to apply standard boundary
attachment, or return your own attached route in content coordinates.
The first and last points supply the `EdgeEndpoint` anchors. DeckKit
then applies `gap` once to the result of every router, including custom ones.
`Straight()` and `Orthogonal()` also accept the shorthands `"straight"`
and `"orthogonal"` on a connector.

A `Polyline` can mix fixed points, `Anchor` and `PathAnchor` waypoints.
For example, `Polyline(Anchor("test", RelativePoint.bottom, offset_y=pt(20)))`
keeps the bend 20 points below Test when the layout changes. Custom routers
can declare a `waypoints` tuple like `WaypointRoute`. DeckKit resolves its
dependencies before calling the router with `context.waypoints` in order.

A custom route can set `avoid_labels = True` to implement `LabelAwareRoute`.
DeckKit schedules it after independent labels and supplies their measured
rectangles in `context.label_obstacles`, including any rotations. Nested
labels and hidden labels with reserved bounds count. Unavailable labels
and labels targeted by this connector are excluded. Labels attached to
this route are placed later. When several routes need one another’s
labels, DeckKit starts with the one that unlocks the most labels, breaking
ties in declaration order. Check the result with `no_overlap` if those
preferences compete. The route chooses how to use the
rectangles. For a built-in implementation, set
`route=Automatic(avoid_labels=True)` from `deckkit.graphs` on a connector
or graph edge.

### Plan several routes together

Subclass `GroupedRoute` to choose paths using all the measured endpoints in
a named group. The same policy works for ordinary connectors and graph
edges. Return one attached path per request, in declaration order. For
example, the following router keeps all the turns below the lowest node.

```python
from deckkit.annotations import GroupedRoute, RoutingContext
from deckkit.geometry import PathGeometry, Point
from deckkit.units import pt


class ReturnPath(GroupedRoute):
    def route_group(
        self, requests: tuple[RoutingContext, ...]
    ) -> tuple[PathGeometry, ...]:
        track = max(
            end.bounds.y + end.bounds.height + r.gap
            for r in requests
            for end in (r.start, r.end)
        ) + pt(16)
        return tuple(
            r.via(Point(r.start.point.x, track), Point(r.end.point.x, track))
            for r in requests
        )


returns = ReturnPath("retries")
```

Pass `route=returns` to every member. For this particular track, the
built-in `OuterChannel("retries", "bottom", clearance=pt(16), around="endpoints")`
also checks for degenerate turns and endpoint crossings.

Group names are local to the enclosing
`Annotated` or graph. All policies with the same group name must compare
equal. Use `@dataclass(frozen=True)` for policies that add fields so
equality includes their configuration. Hidden connectors with measured
endpoints keep their slots.
Suppressed connectors with unavailable endpoints drop out. The first
declaration still sets the group’s position in a priority tie. Routing waits
for every dependency, so one path in a group cannot depend on another
path in the same group. Each connector keeps its own gap, paint, identity,
labels, and layer.

## Compare positions with a bracket

Use `Bracket` as a connector route and switch off the arrowhead. The two
short tips have equal depth even when the endpoints are staggered. Attach
an ordinary label to segment 1, the span between the bends.

```python
from deckkit.annotations import (
    Annotated,
    Bracket,
    Connector,
    InlinePath,
    Label,
    PathAnchor,
)
from deckkit.units import pt
from deckkit.views import HStack, Text

steps = HStack(
    Text("Build").key("build"),
    Text("Test").key("test"),
    spacing=pt(120),
)

compared = Annotated(
    steps,
    Connector(
        "build",
        "test",
        key="range",
        end_marker="none",
        route=Bracket("top", depth=pt(10)),
        gap=pt(6),
    ),
    Label(PathAnchor("range", segment=1), "CI", placement=InlinePath()),
)
```

For `"top"` and `"bottom"`, the bracket spans the endpoint x coordinates.
For `"left"` and `"right"`, it spans the y coordinates. Those two positions
must differ. DeckKit projects the tips onto a common line at the outermost
of the two references. For a top bracket that means the smaller y coordinate.

- A view key uses the outside edge of its measured box.
- An explicit `Anchor` or `PathAnchor` uses its exact position, including
  offsets. Choose a point on the appropriate edge to clear the whole box.

The gap moves both tips outward together, preserving the depth. The more
distant view can have extra space between its edge and the bracket.
`EdgeEndpoint` selects the projected tip before the gap.
If the caption plus padding could cover the span, use `BesidePath`
to keep both tips visible. A bracket and its label
inherit endpoint visibility just like other connectors.


## Place a view from multiple anchors

An `Annotation` provides the view. Its `resolve` method looks up the keys
once and returns a `ResolvedAnnotation`. Here a badge sits halfway between
two centers even if the two boxes have different widths.

```python
from collections.abc import Callable

from deckkit.annotations import Annotated, Annotation
from deckkit.identity import ViewIdentity
from deckkit.layout import LayoutChild, Placement, ProposedSize
from deckkit.layout.policies.annotations import AnnotationContext, ResolvedAnnotation
from deckkit.units import pt
from deckkit.views import HStack, Text


class Midpoint(Annotation):
    @property
    def view(self) -> Text:
        return Text("+")

    def resolve(self, lookup: Callable[[str], ViewIdentity]) -> ResolvedAnnotation:
        a, b = lookup("a"), lookup("b")

        class Badge(ResolvedAnnotation):
            dependencies = (a, b)
            inherit_visibility = True

            def place(
                self, child: LayoutChild, context: AnnotationContext
            ) -> Placement:
                start = context.bounds[a].bounds.center
                end = context.bounds[b].bounds.center
                size = child.measure(ProposedSize())
                return size.place(
                    (start.x + end.x - size.width) / 2,
                    (start.y + end.y - size.height) / 2,
                )

        return Badge()


terms = HStack(Text("Cost").key("a"), Text("Tax").key("b"), spacing=pt(72))
equation = Annotated(terms, Midpoint())
```

The current hook takes `place(child, context)`. Older implementations
can read the former `bounds` and `container` arguments from `context.bounds`
and `context.container`. The mapping is live and read-only. Use it during
placement and declare every geometry input in `dependencies`. Independent
annotations may still be pending. A custom plan runs as soon as its
inputs settle, before automatic labels and routes that avoid labels.

With `inherit_visibility = True`, `visibility_dependencies` defaults to
all geometry inputs. Override it to follow a subset or additional targets.
A hidden target preserves the placement. An unavailable visibility target
suppresses the annotation and its attachments. If a later route needs
to avoid the entire caption, use `Label` so the frame is reserved.
