# Architecture

DeckKit separates authoring, layout, and export. Python views express what
a slide contains. The compiler evaluates those views under a state and
theme, measures and places the content, and hands drawing geometry to the
backends. This lets SVG and PowerPoint share the same layout and lets slide
builds be resolved before either backend sees them.

## From views to drawables

View values describe one occurrence of content. Modifiers produce new values
or wrapper views, so an author can reuse a view in multiple compositions.
`CompositeView` supplies the `body(context)` contract. `Slide` and
`SemanticView` build on that contract. `LayoutView` delegates arrangement
to a layout policy, and `PrimitiveView` provides the leaf expansion
contract for directly supported content.

[View expansion](../src/deckkit/view_expansion.py) evaluates composite
bodies, resolves scoped theme values, assigns logical identities, and
attaches layout policies. Semantic dispatch takes place here. If a theme
registers a renderer for a component, that renderer composes its supplied
views in place of the component's body.

`Slide.body(context)` resolves `content(context)` and applies the slide
layout. `SlideWithMargins` wraps that content in `SlideMargins`. Its two
specializations share the margins. `TitledSlide` first pairs the heading
and body using `TitleAndContent`, while `SectionSlide` builds its own
numbered opener. A theme can replace the margins and title recipes
independently. Constructor values live in private fields so they leave
subclass properties and methods intact.

During expansion, each token modifier creates a child scope. A component
uses `.with_defaults(...)` or `.defaults(...)` to put its defaults before
the supplied view's modifiers. This preserves the view's identity and
layout. An ordinary `.with_tokens(...)` appends a scope. Partial font
changes derive from the inherited `TextStyle` when the text is resolved,
so one view can be reused in different roles. See
[style precedence](themes-and-fonts.md#choose-which-style-wins).

Expansion also records authored variable occurrences and leaves their text
unresolved. The compiler evaluates the occurrences in slide and build order.
Once it has current, captured, and final values, it supplies them through a
scoped environment token and resolves the text before measurement. This lets a
reference use the correct width even when its target appears on a later slide.
See [Number and reference content](variables.md) for the authoring API.

[Layout](../src/deckkit/layout/) proposes sizes, measures the expanded
tree, and places the measured plans. Geometry stays in physical
`Length` values through placement. The text measurer uses HarfBuzz for
shaped advances and Pillow's FreeType metrics for vertical measurement.
Both measurements use the resolved font file and face index.

The resulting [drawable tree](../src/deckkit/drawables/) has a canvas-sized
root group at the origin. Its first child retains the content's own bounds
and identity. Leaves carry the data their backends need, including
prewrapped text and resolved font metadata, or image bytes and fit. The
allocated bounds can differ from the painting bounds of a drawable.
SVG uses a point-based view box, and PowerPoint converts lengths into
EMUs at export.

## Compile and compare states

Use `Deck.compile()` for normal deck authoring. When working directly with
[the compiler](../src/deckkit/compiler.py), choose an entry point based on
how much of the presentation you need:

- `compile_view(view, state=...)` evaluates a view once and returns
  `CompiledView`, which pairs `expanded_tree` with `drawable`.
- `compile_slide(slide, state=...)` compiles one logical slide. A
  `CompiledSlide` retains all compiled states and a backend-independent
  animation program.
- `compile_deck(deck, state=...)` compiles each slide in order. A
  `CompiledDeck` can also expand every build endpoint into a static slide.

The expanded tree preserves logical identity across the layout stage.
Unkeyed identity uses the parent, child slot, and view type. A composite
body creates a scope for its internal keys. Unkeyed overlays and backgrounds
preserve the content's structural slot, so adding a decoration leaves the
content and its internal keys identifiable across builds. An explicitly
keyed view can move between layout parents in the same scope and keep its
identity. Changing a keyed view's type replaces it. These identities serve
compilation and reconciliation within a deck.

`Compiler.changes(before, after)` reconciles two expanded trees and adds
measured geometry to the change records. Logical changes use a typed
`ViewIdentity`. Drawing geometry uses a `DrawableIdentity` combining the
owning view with the generated component identifier. Use `str(identity)`
for display. Inspection uses the same typed tree matcher on the final placed
nodes. See [compare builds](inspection.md#compare-builds).

Build compilation compares
adjacent drawable states to record triggers, effects, and their
endpoints. The PowerPoint backend translates that program into native
timing. See [Builds and export](builds-and-export.md) for the author-facing
timing and fallback options.

## Export to PowerPoint

[`pptx.render`](../src/deckkit/backends/pptx.py) creates the presentation,
prepares native tables and shadows, and embeds fonts before saving.
The [slide writer](../src/deckkit/backends/_pptx_slide.py) owns the groups,
drawing order, and animation targets for one physical slide.

- [Shape creation](../src/deckkit/backends/_pptx_shapes.py) translates a
  drawable into one or more editable shapes. Shapes and native table cells
  share [DrawingML styles](../src/deckkit/backends/_pptx_drawing.py).
- [Drawing order](../src/deckkit/backends/_pptx_order.py) combines sibling
  order across builds separately for each group. When layers swap, it places
  incoming shapes using the order in that build.
- The [animation planner](../src/deckkit/backends/pptx_animation.py)
  selects PowerPoint behaviors. When a build needs a replacement, the slide
  writer records its shape IDs and starting position. The
  [timing writer](../src/deckkit/backends/_pptx_timing.py) uses that record
  to switch targets. Subsequent motion paths are relative to the replacement's
  starting position.

## Extend layout

Import layout contracts such as `LayoutPlan` and `ProposedSize` from
`deckkit.layout`. Reusable implementations such as `StackLayout` and
`FrameLayout` live in `deckkit.layout.policies` alongside the fitting
strategies. The [policy modules](../src/deckkit/layout/policies/) also
contain the implementations used by built-in views.

Subclass `LayoutView` and return a policy from `resolve_layout(lookup)`.
Implement `Layout.measure(proposal, children, context)` on the policy. It
receives opaque children that can be measured, along with services for
font resolution and text measurement. A `ProposedSize` can leave either
dimension as `None` to ask for the child's ideal size.

For custom drawing, override `LayoutView.resolve_presentation()`. Its
result implements `make_drawable(placement, bounds, metadata, children)`.
The default draws a container. For example, tables use the same sizing
policy for editable PowerPoint tables and collections of shapes. Their
presentation chooses how to draw the measured cells.

Return `LayoutPlan.box(width, height, placements)` for a rectangular
allocation or pass a `LayoutGeometry` to `LayoutPlan(geometry, placements)`.
Each call to `measured = child.measure(proposal)` returns a fresh
`Measurement`. Equivalent calls share `measured.plan` while retaining
their own proposal and request identity. Call `measured.place(x, y)` to
place the child that produced the measurement. A policy may measure a child repeatedly
but may place each supplied child at most once. Repeated occurrences need
distinct child identities. Use finite, nonnegative dimensions. Negative
offsets and paint outside the allocation are allowed. A proposal is advisory, and clipping is explicit.

The plan keeps layout decisions separate from rendering data.

- `geometry` contains local allocation and fitting rectangles.
- `violations` records local constraint failures and `overflow` summarizes
  all fitting failures that contribute to this plan.
- `exports` holds named anchors, alignment guides, path geometry, cutouts
  and optional graph node geometry. Pass `exports=LayoutExports(anchors=...)`
  to `LayoutPlan.box`. The direct constructor accepts `declared_exports`
  and `declared_violations`. Read the combined results via `plan.exports`
  and `plan.violations`.
- `decisions.alternatives` records the active alternatives from the final placements.
- `payload` can hold an immutable, policy-specific value such as text metrics.
  Retrieve it with `plan.require_payload(MyPayload)` during placement.

Rebuilding a plan with `dataclasses.replace` reevaluates its constraints,
inherited guides and forwarded geometry against the current placements.
Replacing the plan in a `Measurement` drops the original trace association.
Use `placement.decorated(PlacementDecoration(...))` for anchors, paths or
cutouts. To target descendants, pass a mapping from view identities to
decorations to `placement.decorating_subtree(...)`. Rendering and inspection
walk `placement.children` and use `placement.exports`. The measured plan
and its trace remain unchanged.

A layout can set `measured.place(hidden=True)` to suppress painting while
retaining the child’s size, identity and anchors. `placement.is_hidden`
includes the child’s own visibility. Only the final placement updates
the logical tree used for builds. A layout that exports named geometry
can list hidden names in `LayoutExports.hidden_anchors`. Wrappers forward
those names with the geometry. Use `anchor_available=False` for a placeholder
whose subtree has no attachment geometry, such as an unroutable edge
after a member is removed.

### Measurement inputs and caching

Each child inherits `context.environment`, an immutable set of values for
the current measurement. To change an input locally, create a reusable
`MeasurementKey("gap", Length)` and call
`child.measure(proposal, environment=context.environment.with_value(gap, pt(8)))`.
Read the value with `context.environment.get(gap)`. Keys use object identity.
Use immutable, hashable values. Design tokens remain scoped to view expansion.

Measurements are cached per scene, child, proposal and relevant inputs.
A custom layout can define `dependencies(self, children)` to describe the
dependencies of its entire subtree. The default assumes every input matters.
A leaf that only reads `gap` can return
`LayoutDependencies(inputs=frozenset({gap}))`. A container that reads
no inputs itself can use `LayoutDependencies.combining(children)`.

The [fitting search](../src/deckkit/fitting.py) tries the largest size
first. It uses binary search only for a key known to have monotone fitting
behavior. A container can use `LayoutDependencies.preserving(children)` if it
preserves that guarantee for every child. Flexible allocation and changing
alternatives can violate it. The conservative search tests remaining sizes
in descending order. An independent sizing scope can exclude inputs it fully
overrides from its dependencies.

### Share a measured width

Create a `SharedWidthGroup` from `deckkit.layout` for each independent
group. Return `SharedWidthLayout(group)` from `deckkit.layout.policies`
to center one child in the widest ideal width of all participants.
`ItemList` uses this policy for its marker column.

A custom policy can return
`LayoutDependencies(shared_widths=((group, children[0]),))` from
`dependencies(self, children)`. Each participant must be a direct child.
A reader without a participant can declare `width_groups=frozenset({group})`.
During measurement, call `context.shared_width(group)` to obtain a
`LayoutDimension`.

The engine registers participants across the tree, then propagates
their inputs to readers and ancestors. Keep `dependencies` pure. The
engine can call it again after resolving a sibling's inputs, and group
membership must stay the same. Each pass caches the maximum by the
inputs read by the participants. Changing a shared width can improve
or worsen fit, so the engine drops monotonicity for those inputs.

A participant must be able to measure its ideal width independently of
the result. The engine reports circular dependencies.

### Lay out columns

Grids and tables share `resolve_tracks` from `deckkit.layout.policies`.
Collect a `TrackRequirement(start, end, minimum, ideal)` for each cell.
Use zero-based column indices with an exclusive end and pass widths as
`LayoutDimension` values to preserve their measurement history.

`resolve_tracks(columns, requirements, proposal, spacing=gap)` computes
the minimum and preferred widths, then distributes the available space.
The resulting `TrackAllocation` gives the offset of a column through
`origin(index)` and the width of a cell through `span(start, end)`.
Spans include their interior gaps. Use `extent` for the overall width.

### Compose traceable measurements

The same layout operations compute lengths during ordinary rendering and
record how each length was obtained during traced rendering. For example,
a wrapper can reserve 5 pt on each side and 2 pt above and below its child.

```python
from deckkit.layout import LayoutPlan
from deckkit.units import pt


class Inset:
    def measure(self, proposal, children, context):
        (child,) = children
        measured = child.measure(proposal.inset(pt(10), pt(4)))
        return LayoutPlan.wrapping(
            measured.place(pt(5), pt(2)),
            geometry=measured.geometry.padded(pt(10), pt(4)),
        )
```

Here `inset` subtracts the total padding from constrained axes. The
child's `geometry.padded` adds it to both allocation and fitting bounds.
Use `proposal.remaining(width=sidebar.allocation.width)` to subtract a
sibling's width, `constrained` to apply limits or `replacing` to override
individual axes. An ideal axis stays unconstrained until given a value.

`ProposedSize` accepts plain lengths and traceable dimensions. Its
`width` and `height` are each a `LayoutDimension` or `None`. Use
`proposal.length("width")` for a plain optional length or
`proposal.resolved("width", fallback)` for a dimension even on an ideal
axis. `measured.size` gives the fitting dimensions and
`measured.allocation` gives the space allocated to the child. Their
widths and heights support arithmetic, clamping and aggregation through
`LayoutDimension.maximum`, `minimum` and `total` in `deckkit.layout`.
Pass the resulting dimensions directly to `LayoutPlan.box`. Reading
`.value` gives a plain `Length` for a coordinate or an external API.
Calculations performed on plain lengths lose their derivation.

### Keep allocation and content separate

`LayoutGeometry` holds two local `LayoutRect` values. Each rectangle
keeps its own origin, dimensions and calculation history. For example,
a child can have a 50 pt slot and a narrower area that participates in
fitting.

```python
from deckkit.layout import LayoutGeometry, ProposedSize

offer = ProposedSize(width=pt(50), height=pt(20))
slot = LayoutGeometry.box(offer.width, offer.height).allocation
content = slot.inset(pt(10), pt(0))
geometry = LayoutGeometry(slot, content)
assert geometry.bounds.width == pt(50)
assert geometry.fitting_bounds.width == pt(30)
assert geometry.fitting.x.value == pt(10)
```

Use `rect.translated(dx, dy)`, `rect.aligned(size, anchor)` or
`rect.transformed(transform)` to compose geometry. `LayoutRect.union`
uses the outermost edges, including offsets. `placement.projected`
expresses a child's fitting rectangle in its parent's coordinate system.
Read `.bounds` for plain numeric coordinates.

### Select a fitting candidate

```python
from deckkit.layout.policies import select_first_fitting, select_largest_fitting


class CompactWidth:
    def measure(self, proposal, children, context):
        return select_first_fitting(
            children, proposal, axes="width", measurement="ideal"
        ).wrapping()


class PreferredWidth:
    def measure(self, proposal, children, context):
        return select_largest_fitting(
            [pt(120), pt(180), pt(240)],
            children[0],
            proposal,
            axes="width",
            propose=lambda width: proposal.replacing(width=width),
        ).wrapping()
```

First-fit tries alternatives in order and places the last as a fallback.
An ideal probe tests the child's natural size before remeasuring a
promising candidate with the actual proposal. Largest-fit takes a sequence
in ascending preference order. It tries the highest rank first and uses
the lowest as fallback. The default `DescendingSearch()` handles disjoint
intervals of fitting values. Use `BinarySearch()` from `deckkit.layout.policies` only when
every smaller rank must fit once a rank fits. Supply `environment=` to
vary measurement inputs for each value. Both searches test against the
original proposal, including when a probe receives a different offer.

A custom `SearchStrategy` provides a name and a `select(count, fits)`
method. It calls `fits(index)` to test ranks, then returns a tested fit or
the tested fallback at index zero. Repeated tests of a rank reuse the
same trial. A probe that raises `LayoutOverflow` returns a failed fit,
even at rank zero. Selecting that fallback re-raises its original error.
The optional `describe` callback specializes the resulting
decision for a domain such as font sizing.

A `FitSelection` exposes the chosen `child`, `measurement` and `value`.
Its `wrapping()` method carries the decision into the plan. To place
additional children, pass `fit=selection.decision` to `LayoutPlan`.
For a policy with its own search algorithm, `FitSearch.observe` can still
associate individual requests with candidates.

### Adaptive layouts

Use `plan.fits(proposal, axes)` to check a candidate. Use
`measured.assess(proposal, axes)` for the verdict, limiting axes and failures.
`AxisSet` supports union with `|`, intersection with `&` and
`rotated(degrees)`. Authoring methods also accept `"width"`, `"height"`
and `"both"`. The fitting rectangle
defaults to the allocation. Pass `fitting_bounds` to `LayoutPlan.box` when
a label or other decoration extends beyond the primary content. Its local
origin lets a parent align the primary content within a constrained frame.
`placement.fitting_bounds` applies translation and rotation.
`LayoutGeometry.union(placements)` combines contributing rectangles.
Use `LayoutPlan.container(allocation, placements)` when only those
rectangles need to fit. Use `LayoutPlan.enclosing(allocation, placements)`
when the full allocation and any protrusions must fit. Fit and containment
checks tolerate differences of up to 0.000001 pt from arithmetic rounding.
Measurement cache keys keep the exact proposals.

A proposal alone is advisory. To constrain a placement, pass
`constraints=(FitsWithin(placement, "width"),)` to `LayoutPlan`,
`LayoutPlan.box` or `LayoutPlan.wrapping`. `FitsWithin` checks projected
size. `Contains` also checks the edges after translation. Each rule
implements `evaluate(available, projected)`. The first argument is the
allocated `LayoutRect`. The second looks up the projected fitting rectangle by
`ViewIdentity`. Return a local `LayoutViolation` only when the rule fails.
Use `LayoutPlan.framing` for aligned content constrained by
a frame and `LayoutPlan.rotating` for a rotated child.

Child overflow propagates unless a placement declares
`contributes_to_fit=False`. Sizing references can pass along violation
evidence via `plan.reference_violations`. If measurement cannot produce a plan, raise
`LayoutOverflow(available, required)` with two dimensions on the same
axis or two `LayoutSize` values. The failed probe retains the originating
view and the two sides of each failed comparison. See [layout inspection](inspection.md) for examples of
checking the resulting placements and drawing geometry.

`LayoutPlan.wrapping(placement)` forwards the child's fitting requirements,
guides, anchors and shadow. Pass `geometry=...` to allocate a different
rectangle, for example to reserve extra space around the child. A custom
single-child wrapper can also set
`forwards_shadow=True` on its placement.

A `LayoutView` policy receives ordinary children, then `references`, then
`alternatives`. Each child exposes a `ChildRole`. References and alternatives
have private key scopes. References are measurement-only. Placing one or more
alternatives adds them to the logical children in placement order, alongside
the permanent content. The final plan determines which alternatives
appear in the logical tree, even when the wrapper is hidden. All candidates
remain available through `layout_children` for later measurement.

## Run the project checks

From the repository root, install DeckKit in editable mode with the
PowerPoint and development extras. This lets you run the same checks
as CI against your local changes.

```sh
python -m pip install --upgrade pip
python -m pip install -e ".[pptx,dev]"
ruff format --check .
mypy
pytest
```

The test suite also runs the Python examples in the README and guides.
For the separate image comparison, follow the
[documentation image instructions](../examples/README.md#regenerate-the-readme-and-guide-images).

The package ships a `py.typed` marker. Strict mypy checks cover the library
and the [public typing contracts](../tests/typing/). The tests look for
local fonts and accept `DECKKIT_FONT` as an override. Set it to a TrueType
or OpenType file when the default test paths do not match your system.
