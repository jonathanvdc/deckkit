# Draw a graph

Import `Graph` and `Edge` from `deckkit.graphs`. Give each node a string
or integer key and a view. A plain string becomes a text view. The mapping
key supplies the view's identity, so two graphs can reuse the same names.
As with `View.key`, the integer `0` and string `"0"` identify the same node.

DeckKit measures each node at its ideal size. Use a frame for shapes or
other views that need a proposed size. A layout chooses node centers.
[Connectors](connectors.md) then attach to the measured nodes. Each
`Edge` accepts connector options such as `route`, `stroke`, `gap`, markers
and visibility. Edges paint behind the nodes by default.

Use `annotations` for labels, callouts and extra connectors that should
have no effect on node placement. Give an edge a key to attach a label
to its route. Unkeyed edges get stable keys from their endpoint pair and
occurrence. Supply distinct keys when reordering parallel edges.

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

A `GraphLayout` implements `positions(context)`. The context supplies
intrinsic node bounds by normalized string key, directed endpoint pairs
in input order and the parent's size proposal. Return a `Point` for
each node's center. This example aligns the nodes in a row.

```python
from deckkit.annotations import BesidePath, Label, PathAnchor
from deckkit.geometry import Point
from deckkit.graphs import Edge, Graph, GraphLayoutContext
from deckkit.units import pt


class RowLayout:
    def positions(self, context: GraphLayoutContext) -> dict[str, Point]:
        x = pt(0)
        y = max(box.height for box in context.nodes.values()) / 2
        result = {}
        for key, box in context.nodes.items():
            result[key] = Point(x + box.width / 2, y)
            x += box.width + pt(100)
        return result


diagram = Graph(
    {"build": "Build", "test": "Test"},
    [Edge("build", "test", key="run", gap=pt(4))],
    layout=RowLayout(),
    annotations=[Label(PathAnchor("run"), "CI", placement=BesidePath("above"))],
)
```
