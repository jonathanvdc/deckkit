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
views in place of the component's body. For example, `TitleAndContentSlide`
composes `SlideMargins` and `TitleAndContent` separately, so a theme can
replace either recipe independently.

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
measured geometry to the change records. Build compilation compares
adjacent drawable states to record triggers, effects, and their
endpoints. The PowerPoint backend translates that program into native
timing. See [Builds and export](builds-and-export.md) for the author-facing
timing and fallback options.

## Extend layout

Subclass `LayoutView` and return a policy from `resolve_layout(lookup)`.
Implement `Layout.measure(proposal, children, context)` on the policy. It
receives opaque children that can be measured, along with services for
font resolution and text measurement. A `ProposedSize` can leave either
dimension as `None` to ask for the child's ideal size.

Return a `LayoutPlan` with finite, nonnegative dimensions and a tuple of
`Placement(child, plan, x, y)` values. Use only the supplied children.
Placement may use negative offsets or extend beyond the plan's bounds.
A proposal is advisory, and clipping is explicit where a view requires it.
If a policy needs to report that content cannot fit, `LayoutOverflow`
carries the available and required sizes and is associated with the
owning view.

Measurement is cached per child and proposal for a single scene compilation.
For example, a layout can ask for a child's ideal size before measuring it
again at a concrete width. Placement walks the returned plans without
remeasuring. Policies can also export named anchor bounds for use by
[annotations](charts-and-diagrams.md#draw-at-the-allocated-size).

## Run the project checks

From a checkout, install the PowerPoint and development extras, then run
the same formatting, typing, and test commands used in CI.

```sh
python -m pip install --upgrade pip
python -m pip install -e '.[pptx,dev]'
ruff format --check .
mypy
pytest
```

The package ships a `py.typed` marker. Strict mypy checks cover the library
and the [public typing contracts](../tests/typing/). The tests look for
local fonts and accept `DECKKIT_FONT` as an override. Set it to a TrueType
or OpenType file when the default test paths do not match your system.
