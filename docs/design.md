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
changes derive from the inherited typography at the target role. A view
can set `default_font_role` to identify the typography its body consumes.
The caller can choose another role with `for_role`. See
[style precedence](themes-and-fonts.md#choose-which-style-wins).

Expansion also records authored variable occurrences and leaves their text
unresolved. The compiler evaluates the occurrences in slide and build order.
Once it has current, captured, and final values, it supplies them through a
scoped environment token and resolves the text before measurement. This lets a
reference use the correct width even when its target appears on a later slide.
See [Number and reference content](variables.md) for the authoring API.

[Layout](../src/deckkit/layout/) proposes sizes, measures the expanded
tree, and places the measured children. Geometry stays in physical
`Length` values through placement. The text measurer uses HarfBuzz for
shaped advances and Pillow's FreeType metrics for vertical measurement.
Both measurements use the resolved font file and face index.

The [text layout pass](../src/deckkit/measurement.py) keeps source
offsets, glyph positions and paint separate. Compatible spans share a
shaping context, so a highlight or an inline code role can begin inside a
ligature. The [line planner](../src/deckkit/_line_breaks.py) asks for
fragment widths and caret positions. It can reuse advances only where
[shaping](../src/deckkit/_font_metrics.py) guarantees that breaking the
line preserves them. Otherwise each candidate is measured in its own
context. The resulting rows keep source offsets through tab expansion
and wrapping. They serve [range anchors](authoring.md#anchor-a-text-range),
[font inspection](inspection.md#check-font-choices) and typing animations.

The resulting [drawable tree](../src/deckkit/drawables/) has a canvas-sized
root group at the origin. Its first child retains the content's own bounds
and identity. Leaves carry the data their backends need, including
prewrapped text and resolved font metadata, or image bytes and fit. The
allocated bounds can differ from the painting bounds of a drawable.
SVG uses a point-based view box, and PowerPoint converts lengths into
EMUs at export.

## Compose paragraphs and equations

`Text.compose` normalizes its arguments into an immutable paragraph.
An `Inline` contributes one object to the paragraph and one marker to
the text shaper. Its optional key names the text anchor and gives the
object a stable slot local to the paragraph. The embedded view can still
supply its own explicit view key.

The [inline layout](../src/deckkit/layout/policies/inline.py) measures
each object at its ideal size and sends its dimensions and baseline to
the paragraph. The [positioned fragments](../src/deckkit/text_geometry.py)
describe the resulting text and object bounds in reading order.
Placement and editable export use the same fragments.

The [math parser](../src/deckkit/math/parser.py) produces an immutable
expression tree. Child paths address occurrences within one formula.
Names identify terms across versions. [Notation rules](../src/deckkit/math/notation.py)
classify signs and determine which operands belong to a sum or integral.
Term matching and Office Math export agree on those boundaries.

`deckkit.math.typeset` accepts a tree, a resolved face and a point size.
It returns [measured geometry](../src/deckkit/math/geometry.py) with
local term bounds, glyphs, rules, baseline and math axis. `MathLayout`
exports guides and anchors. Inspection can read a complete formula even
when animation projects its terms into several independently editable
shapes. Projection preserves the spacing measured in context.
See [Typeset mathematics](mathematics.md#export-and-inspect).

For a new drawing primitive, use `local_appearance()` to describe its
paint in local coordinates. Animation owns the tolerance comparison.
`accessible_text` supplies a plain label. `font_usage()` describes painted
runs and `editable_fonts()` also accounts for fonts needed by native
graphics, such as labels a chart editor may restore. Exporters choose
their own native or vector representations.

## Compile and compare states

The [deck outline](../src/deckkit/structure.py) assigns a location to each
slide before view expansion. Slide keys and section keys belong to this
outline. A link stores its destination key, so moving a section changes
where the link lands without changing the drawing's identity. Compiling
a deck excerpt gives it a new outline.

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

You can pass a compiled view’s `expanded_tree` back to
`LayoutEngine.layout_result` at a different size. The engine starts from
`expanded_tree.layout_source`, the expansion before any previous placement
hid a child or selected an alternative. Earlier results stay unchanged.

The expanded tree preserves logical identity across the layout stage.
Unkeyed identity uses the parent, child slot, and view type. A composite
body creates a scope for its internal keys. Unkeyed frames, padding, placement,
size reservations and layers preserve their primary child's structural
slot. An extra wrapper can change layout without replacing a moving term.
An explicitly keyed view can move between layout parents in the same
scope and keep its identity. Changing a keyed view's type replaces it. These identities serve
compilation and reconciliation within a deck.

`Compiler.changes(before, after)` reconciles two expanded trees and adds
measured geometry to the change records. Logical changes use a typed
`ViewIdentity`. Drawing geometry uses a `DrawableIdentity` combining the
owning view with the generated component identifier. Use `str(identity)`
for display. Inspection uses the same typed tree matcher on the final placed
nodes. See [compare builds](inspection.md#compare-builds).

## Prepare related versions

`CodeEvolution`, `MathEvolution` and `GraphEvolution` implement the
[shared evolution protocol](../src/deckkit/evolution.py). A `Versions`
mapping retains declaration order and the predecessor of each entry.
Keys can be step enum members. `None` denotes the default baseline.
`compare(step)` compares adjacent sources, starting with empty content.
`compare(step, since=earlier)` compares the endpoints directly. Neither
operation changes the identities prepared for `at(step)`.

Code and equations share a [versioned view](../src/deckkit/views/_versioned.py).
The outer occurrence carries tags, actions and identity. Local styles and
guides are measured with each version. `reserve="both"` measures the
other versions in private reference scopes. `Variants` uses the same
size reservation policy. Graph reveals instead reserve topology, since
the layout needs hidden nodes and edges to keep their neighbors in place.

## Compile and schedule builds

The compiler passes the laid-out states to [build assembly](../src/deckkit/animation/_compile.py).
For each pair of states, [scene indexing](../src/deckkit/animation/_scene.py)
records inherited animations, transitions and motion spaces. [Local slot
plans](../src/deckkit/animation/_local.py) claim the artwork they control.
The remaining artwork uses the same visual change classifier.

The resulting `AnimationProgram` retains triggers and effect endpoints.
[Scheduling](../src/deckkit/animation/_timing.py) resolves interpolation,
fallbacks and overlapping updates relative to each presenter click. A
superseding update starts from the last visible state, so its duration can
affect later `AfterPrevious` triggers. Frame sampling adds click holds.
PowerPoint uses the same scheduler with a one-millisecond minimum for
native effects. See [Builds and export](builds-and-export.md) for examples.

## Export to PowerPoint

[`pptx.render`](../src/deckkit/backends/pptx.py) allocates all physical
slides before writing the first one so a shape can link to a later slide.
It writes sections from the same outline and collects the fonts used by
build endpoints and intermediate artwork before saving.

- The [native graphics pass](../src/deckkit/backends/_pptx_native.py) checks a table
  or chart across builds before replacing its drawing with one editable
  object. A [chart](../src/deckkit/charts/_retained.py) keeps the workbook
  values and resolved styles alongside its vector preview. If the native
  representation would lose a required feature, the error names the slide
  and explains how to export the shapes.
- The [slide writer](../src/deckkit/backends/_pptx_slide.py) owns groups,
  drawing order and animation targets. [Shape creation](../src/deckkit/backends/_pptx_shapes.py)
  translates a drawable into one or more editable shapes. Shapes, native
  tables and charts share [DrawingML styles](../src/deckkit/backends/_pptx_drawing.py).
  [Selection pane names](../src/deckkit/backends/_pptx_names.py) are
  assigned separately from the identities used for reconciliation.
- [Connector binding](../src/deckkit/backends/_pptx_connections.py) runs
  once shape IDs and group geometry are final. It checks for a unique,
  stable connection site at each endpoint. Other endpoints keep their
  routed positions.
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
`Measurement`. Equivalent calls share `measured.result` while retaining
their own proposal and request identity. Call `measured.place(x, y)` to
place the child that produced the measurement. A policy may measure a child repeatedly
but may place each supplied child at most once. Repeated occurrences need
distinct child identities. Use finite, nonnegative dimensions. Negative
offsets and paint outside the allocation are allowed. A proposal is advisory, and clipping is explicit.

### Preferences before measurement

Use `view.layout_preference(key, value)` to supply an immutable input to
its parent. For example, a flow layout can define
`BreakBefore = LayoutValueKey("break before", bool)` and read
`child.traits.preferences.get(BreakBefore)` before deciding what space
to offer each item. A policy can also publish defaults by implementing
`preferences(children)` from `DeclaresPreferences`. It receives child
occurrences and returns a `LayoutValues` collection. Explicit modifiers
override those defaults, with the last modifier winning for each key.

A wrapper chooses what to forward. A policy with no declaration starts
with empty preferences. For instance, a `CompositeView` can set
`forwarded_layout_preferences = (FlexWeight,)` to expose its body's
flex weight to a stack. Import `FlexWeight` and `StretchCrossAxis` from
`deckkit.layout.policies`. Use `preferences_of(policy, children)` when
delegating to another policy. Keep values that depend on the proposal
in the measured plan's outputs instead.

A stack redistributes space released by capped children before acting on
a rejected share. When a flexible child rejects the share itself, the
stack can try the size it requested and redistribute the rest. It accepts
that trial only if the entire split fits. A stretching child can likewise
request a cross size before alignment. Nested failures describe local
constraints, so a stack never assumes they give the enclosing child's
minimum. Give a flexible child a frame with `min_width` in a row or
`min_height` in a column to declare its minimum share. For a stretching
child with no natural cross size, supply `ideal_height` in a row or
`ideal_width` in a column. If it rejects the unspecified size the stack
can also try the size established by measured siblings.

### From policy to drawing

Each call to `LayoutEngine.layout_result` starts a fresh
[layout pass](../src/deckkit/layout/_pass.py). The pass owns the shared
widths, cache and optional trace recorder. The engine returns a
`LayoutOutput` with the selected expanded tree, drawing and optional snapshot.

| Value | Responsibility |
| --- | --- |
| `child.occurrence` | Identifies the expanded view, its key, scope, role and policy type. |
| `child.traits` | Provides the hidden flag and preference map, including `FlexWeight` and `StretchCrossAxis` for stacks. |
| `LayoutPlan` | Declares geometry, placements, constraints, exports and decisions. |
| `LayoutResult` | Holds the resolved exports, active alternatives and fit summary for that occurrence. |
| `Measurement` | Pairs the result with a child, a proposal and an optional trace request. |
| `Placement` | Positions the measurement in its parent's coordinate system. |
| `ResolvedPlacement` | Applies ancestor transforms, visibility, decorations and proposal bindings. |

A policy can use `dataclasses.replace` to revise a plan before returning it.
The pass calls `plan.resolve(owner)` once on a cache miss. It evaluates
constraints, inherits guides, forwards named geometry and records selected
alternatives in `result.decisions.alternatives`. For an intermediate plan
that needs these operations, call `resolve` with its owning `ViewIdentity`.

Pass local geometry via `exports=LayoutExports(anchors={"tag": LocalAnchor(box)})` and local
failures via `violations=...`. Read the combined geometry from
`measured.result.exports`. Local failures are in `measured.result.violations`.
The `FitSummary` in `measured.result.summary` includes contributing
descendant failures. Replacing a result in a measurement drops its trace
association. The result must belong to the same child. Copying a measurement
retains its proposal binding. To change the offered size, measure the child
again.

Call `placement.resolve().walk()` to traverse the placed subtree in
enclosing coordinates. The renderer and inspector share the resolved
root. Inspection copies out the geometry and detached measurement
evidence so a snapshot can outlive the pass.

Use `placement.decorated(PlacementDecoration(...))` to change anchors or paths.
Use `placement.decorated(PathCutouts(...))` to add gaps in painted paths
without changing their geometry. To target descendants, pass a mapping
from view identities to edits to `placement.decorating_subtree(...)`.
When applying the same edits to multiple siblings, wrap the mapping once in
`PlacementLayer` and pass that layer to each sibling. Rendering and inspection
read the resulting `placement.exports`. A placement forwards changes to
descendant attachments through its wrappers, including newly added names.
The measured result and its trace remain unchanged.

A layout can set `measured.place(hidden=True)` to suppress painting while
retaining the child’s size, identity and anchors. `placement.is_hidden`
includes the child’s own visibility. Only the final placement updates
the logical tree used for builds. Use `LocalAnchor(shape)` for each named attachment.
The shape is a rectangle or polyline in the original view’s coordinates.
The attachment keeps that geometry and composes transforms when a wrapper
forwards it, so rotations do not repeatedly enlarge its bounds.
`LocalAnchor(shape, visible=False)` retains hidden geometry.
`LocalAnchor(None)` identifies a known attachment that has no geometry
in this state. Leave the name out entirely for an unknown attachment.
Use `anchor_available=False` for a placeholder
whose subtree has no attachment geometry, such as an unroutable edge
after a member is removed. Forwarded named paths retain their original
painting identity, so an inline label can target a wrapper and still cut
the path in the drawing’s own coordinate system.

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
preserves that guarantee for every child. That promise describes fit at the
policy's own boundary. For a stack to compose results, the fitting rectangle
must also stay aligned with the allocation. A layout that preserves this
stronger property can use `LayoutDependencies.boxes(children)`. This retains
the optimization only when every child is a simple box, including siblings
that are independent of the search key. Flexible allocation, annotations and
changing alternatives can violate this property. The conservative search tests remaining sizes
in descending order. An independent sizing scope can exclude inputs it fully
overrides from its dependencies.

A simple box fills its allocation for fitting, has a default top guide
and grows in each dimension as a monotone input increases. If a policy
moves content independently of its allocation or overrides the top guide,
use `combining`, or `preserving` if it preserves fit locally. An authored
`.alignment_guide("top", ...)` automatically disables the box guarantee.

A policy can add an input with `dependencies.reading(key)`. Set
`required=True` to identify a participant that expects an enclosing scope
to supply that input. The scope checks `key in child.dependencies.required`
and calls `dependencies.providing(key)` to consume the requirement. An
opaque wrapper retains its children's requirements. An indirect input from
a shared width affects the cache without importing another subtree's
participants.

### Share a measured width

Create a `SharedWidthGroup` from `deckkit.layout` for each independent
group. Return `SharedWidthLayout(group)` from `deckkit.layout.policies`
to center one child in the widest ideal width of all participants.
`ItemList` uses this policy for its marker column.

A custom policy can define `relationships(self, children)`. Its arguments
are direct child occurrences. Each occurrence includes its layout traits,
so policies can choose participants before resolving dependencies. Return `(SharedWidth(group, children[0]),)`
to contribute the first child's ideal width or `(SharedWidth(group),)`
to read the group without contributing. During measurement, call
`context.shared_width(group)` to obtain a `LayoutDimension`. Each
reader declares its own relationship so the cache accounts for the
inputs of all participants. Child measurement and shared-width queries
are available only during an active layout pass.

The pass registers every relationship before it evaluates
`dependencies(self, children)` once per occurrence in dependency order.
This second method receives read-only `LayoutChildInfo` objects. Each
exposes the child’s occurrence, traits and effective dependencies.
Only the measurement phase supplies live `LayoutChild` handles. The resolver propagates participant inputs to
readers and ancestors. It rejects missing participants and circular
dependencies. A change to a shared width can improve or worsen fit, so the
resolver drops monotonicity for inputs that affect the shared width.

### Delegate to another policy

Use the optional protocols `DeclaresRelationships` and `DeclaresDependencies`
to type-check the corresponding methods on a custom layout. A policy that
delegates measurement should also delegate these methods. Call
`relationships_of(policy, occurrences)` and `dependencies_of(policy, children)`
from `deckkit.layout`. Both use the same defaults as the layout pass.
Supply the same children in the same order to all three phases. Account
separately for any additional children, such as a background.
`LayoutDependencies.union(content, background)` combines two declarations
when the composition cannot guarantee monotonicity.

If the delegate arranges the contents of a padded container, use
`plan.embedded(padding=amount)` to translate placements, preserve the
fitting geometry and evaluate the inner constraints in local coordinates.
The container supplies its own exports, presentation data and layout
values. To forward a coordinate-independent count, pass
`values=plan.values.selecting(LineCount)` to `embedded`. Translate any
positions into the outer coordinates before publishing them. See the
[`NodeGroup` policy](../src/deckkit/graphs/group.py) for an example.

### Publish layout values

A parent can read typed values published by a measured child. Define the
key once so the two policies share its identity. For example, a child
can publish a count and a parent can read it during measurement.

```python
from deckkit.layout import LayoutPlan, LayoutValueKey, LayoutValues

LineCount = LayoutValueKey("line count", int)


def line_plan(width, height, lines):
    values = LayoutValues().with_value(LineCount, len(lines))
    return LayoutPlan.box(width, height, values=values)


def line_count(child, proposal):
    return child.measure(proposal).values.require(LineCount)
```

Use immutable values. `get(key)` returns `None` for an absent key.
`require(key)` raises `KeyError`. Outputs stay local unless a wrapper
passes `values=measured.values`. To forward only specific keys, use
`values=measured.values.selecting(LineCount)`. On a `CompositeView`, declare
`forwarded_layout_values = (LineCount,)` to publish that value from its
body when available. The built-in `Table` uses this for `ResolvedTracks`.

For private drawing data, pass
`presentation_data=metrics` to the plan and retrieve it with
`placement.presentation_data(Metrics)` in the presentation.

Use `measured.values` to read an output at the current call site. The
cached `measured.result.values` still holds the local expressions from
the original calculation. DeckKit binds a published `LayoutDimension`,
`LayoutSize`, `LayoutRect` or `LayoutGeometry` automatically. For a record
containing dimensions, supply a `bind(value, binding)` function on its key
that returns a copy with each dimension resolved through
`dimension.bound(binding)`. For example, `ResolvedTracks` uses
`bind=TrackAllocation.bound`.

Environment inputs participate in the numeric cache key. Prefer passing
plain lengths for measurements from a different coordinate system. If an
input depends on a proposal, the same proposal parameters must reach the
child. The table policy forwards its width unchanged to its rows.

### Lay out columns

Grids and tables share `resolve_tracks` from `deckkit.layout.policies`.
Collect a `TrackRequirement(start, end, minimum, ideal)` for each cell.
Use zero-based column indices with an exclusive end and pass widths as
`LayoutDimension` values to preserve their measurement history. For
content-sized cells, `TrackRequirement.for_cell(child, start, end)` probes
the preferred and minimum widths. Either probe may fail. A failed probe
supplies no width requirement, even if the rejected constraint was a
height. For example, a wider cell may let a legend use fewer rows. Check
the actual fit after allocation.
Skip these probes for fully fixed spans.

`resolve_tracks(columns, requirements, proposal, spacing=gap)` computes
the minimum and preferred widths, then distributes the available space.
The resulting `TrackAllocation` gives the offset of a column through
`origin(index)` and the width of a cell through `span(start, end)`.
Spans include their interior gaps. Use `extent` for the overall width.
Both policies publish the allocation under the `ResolvedTracks` key
from `deckkit.layout.policies`.

### Position measured views and graphs

A [position rule](positions.md#build-a-custom-relationship) expands to one
or more linear relations. A [`PositionProblem`](../src/deckkit/constraints/_solver.py)
combines those relations with measured box sizes. Each solver trial
can add constraints without changing the common measurements. The
solver preserves the authored declarations in conflict errors and
unsatisfied preferences. Inspection copies
only the comparison and residual into `PositionDecisions`.

[`PositionLayout`](../src/deckkit/layout/policies/positions.py) arranges
ordinary views this way. For [graphs](graphs.md#write-a-layout), the
layout strategy receives node geometry and edges through `GraphLayoutContext`.
`RelativeLayout` solves the relationships directly. `LayeredLayout` first
ranks and orders nodes, then refines their positions if the author supplied
spatial constraints. `KeepPositions` turns a reference placement into
preferences or pins. A previous build need not be compiled first.

The [graph adapter](../src/deckkit/graphs/_integration.py) places the
children, distributes ports and passes routing information to the edge
layer. Edges and ordinary connectors use the same
[annotation scheduler](../src/deckkit/layout/policies/annotations/_schedule.py).
For example, a path label waits for the route it names. A connector
targeting the label can run once the label publishes its attachment.
This dependency order is independent of the final paint order.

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
decision for a domain such as font sizing. When recording a trace,
`decision.detached()` projects custom subclasses onto the standard
decision fields. Unknown candidate values become `OpaqueValue` records.
Override this method to preserve domain details in a snapshot. The
returned decision must contain only immutable data independent of the
live layout pass. Inspection keeps only the standard fields of
`MeasurementProbe` and `LayoutDecisions` by default. Variant keys remain
available for comparison, so choose stable keys independent of a
measurement pass. Put data needed only while arranging children in
`LayoutValues`.

For a tentative offer call `child.probe(proposal)`. This returns the
same `Measurement` as `child.measure(proposal)` on success. A sizing
failure returns an immutable `LayoutRejection` with the comparisons and
an optional reason. Raise `rejection.exception()` if the offer becomes
mandatory. Both methods share the pass cache, including failed attempts.
Each request binds evidence to its own proposal. A cached rejection does
not retain the layout pass through an exception traceback.

A `FitSelection` exposes the chosen `child`, `measurement` and `value`.
Its `wrapping()` method carries the decision into the plan. To place
additional children, pass `fit=selection.decision` to `LayoutPlan`.
For a policy with its own search algorithm, `FitSearch.observe` can still
associate individual requests with candidates.

### Adaptive layouts

Use `measured.fits(proposal, axes)` to check a candidate. Use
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

For children with arbitrary offsets, `Arrangement.normalized(placements)`
shifts their enclosing rectangle to the origin. It returns `geometry`,
`placements` and the translation `offset` for any related waypoints.
Use `include_origin=True` to preserve space between the authored origin
and the first child. Annotations can reserve space while leaving fit to
the content by setting `contributes_to_fit=False`.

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
evidence via `measured.projected_violations(transform, axes)`. If measurement cannot produce a plan, raise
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
`alternatives`. Each child exposes a `ChildRole` through `child.occurrence.role`. References and alternatives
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
