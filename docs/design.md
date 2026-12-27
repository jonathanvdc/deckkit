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

[Layout](../src/deckkit/layout.py) proposes sizes, measures the expanded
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

Subclass `LayoutView` and return a policy from `resolve_layout(lookup)`.
Implement `Layout.measure(proposal, children, context)` on the policy. It
receives opaque children that can be measured, along with services for
font resolution and text measurement. A `ProposedSize` can leave either
dimension as `None` to ask for the child's ideal size.

Return `LayoutPlan.box(width, height, placements)` for a rectangular
allocation or pass a `LayoutGeometry` to `LayoutPlan(geometry, placements)`.
Call `measured = child.measure(proposal)` to obtain a cached `Measurement`.
It pairs the proposal with the resulting `measured.plan`. Pass it to
`Placement(child, measured, x, y)`. A policy may measure a child repeatedly
but may place each supplied child at most once. Repeated occurrences need
distinct child identities. Use finite, nonnegative dimensions. Negative offsets and paint outside the allocation
are allowed. A proposal is advisory, and clipping is explicit.

The plan keeps layout decisions separate from rendering data.

- `geometry` contains local allocation and fitting rectangles.
- `violations` records local constraint failures and `overflow` summarizes
  all fitting failures that contribute to this plan.
- `exports` holds named anchors, alignment guides, path geometry, cutouts
  and optional graph node geometry. Pass `exports=LayoutExports(anchors=...)`
  when constructing the plan. Read exports via `plan.exports`.
- `selection` records the active alternatives from the final placements.
- `payload` can hold an immutable, policy-specific value such as text metrics.
  Retrieve it with `plan.require_payload(MyPayload)` during placement.

A layout can set `Placement(..., hidden=True)` to suppress painting while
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
A custom layout can define `capabilities(self, children)` to describe the
dependencies of its entire subtree. The default assumes every input matters.
A leaf that only reads `gap` can return
`LayoutCapabilities(dependencies=frozenset({gap}))`. A container that reads
no inputs itself can use `LayoutCapabilities.combining(children)`.

The [font search](../src/deckkit/_font_fitting.py) tries the largest size
first. It uses binary search only for a key known to have monotone fitting
behavior. A container can use `LayoutCapabilities.preserving(children)` if it
preserves that guarantee for every child. Flexible allocation and changing
alternatives can violate it. The conservative search tests remaining sizes
in descending order. An independent sizing scope can exclude inputs it fully
overrides from its dependencies.

### Record custom fitting decisions

The engine observes each request and reuses the same result on a cache hit.
A policy can associate any subset of requests with a choice by passing
`observe=search.observe(value, phase)` to `child.measure`. The observer receives
the exact request, including a caught overflow or cache hit. Keep the search
local to one policy invocation. A delegated policy can return its evidence
on the resulting plan even if the caller adds more placements.

```python
from deckkit.inspection import FitDecision, FitSearch
from deckkit.layout import LayoutPlan, Placement


class CompactWidth:
    def measure(self, proposal, children, context):
        regular, compact = children
        search = FitSearch[str](proposal, "width") if context.tracing else None
        for key, child in (("regular", regular), ("compact", compact)):
            observer = search.observe(key, "proposed") if search else None
            measured = child.measure(proposal, observe=observer)
            if measured.fits(proposal, "width"):
                break
        decision = None
        if search:
            decision = FitDecision(search.axes, search.candidates, search.index(key))
        return LayoutPlan.wrapping(Placement(child, measured), fit=decision)
```

Use `context.sizing_of(measured)` while tracing to forward a measured
dimension. For a padded wrapper, pass
`sizing=context.sizing_of(measured).padded(horizontal, vertical)` together
with the padded geometry. `SizeContribution.maximum` and
`SizeContribution.total` describe cross-axis and additive sizing.
If a policy changes the geometry, supply the corresponding derivation
or omit it. The recorder accepts a placement without sizing evidence.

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

A policy that can still place overflowing content can return
`LayoutPlan.box(..., violations=(LayoutViolation(axes, available, required),))`.
Use `AxisSet(width=True)` for a horizontal violation. Supply both rectangles
in local coordinates and optionally identify the measured child with
`subject=child.view_identity`. Use `kind="containment"` for positioned content. A frame can compute the axes with
`measured.geometry.exceeds(ProposedSize(width, height))`. Record a violation
only when the policy constrains that dimension. A proposal alone is advisory.

Child overflow propagates unless a placement declares
`contributes_to_fit=False`. Sizing references can pass along violation
evidence via `plan.reference_violations`. Raise `LayoutOverflow` if no plan
can be measured. See [layout inspection](inspection.md) for examples of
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
