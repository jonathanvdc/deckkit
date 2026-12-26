# Builds and export

A slide has a timeline of steps. Each step describes a state of the slide.
A build is the change between two successive steps. The compiler compares
the states to work out what enters, leaves, moves, or changes.
PowerPoint can play those builds. SVG and PNG show one state at a time.
A GIF plays all the builds on one slide as a loop.

## Choose an export format

| What you need | Method | Installation |
| --- | --- | --- |
| [Editable slides with notes and builds](#export-powerpoint) | `deck.write_pptx("talk.pptx")` | `python -m pip install "deckkit[pptx]"` |
| [A scalable browser preview](#preview-a-state-in-svg) | `deck.write_svg("slide.svg", embed_fonts=True)` | `python -m pip install deckkit` |
| [A still image](#export-png-previews-and-animated-gifs) | `deck.write_png("slide.png", width=1200)` | DeckKit and `rsvg-convert` from librsvg |
| [A looping replay](#export-png-previews-and-animated-gifs) | `deck.write_gif("reveal.gif", slide=1)` | DeckKit and `rsvg-convert` from librsvg |

For PNG and GIF you can also install `resvg-py` and pass
`rasterizer="resvg"` to the export method. The optional
[rasterized PowerPoint shadow](#export-shadows-to-powerpoint) still
requires `rsvg-convert`.

Slides start at **1**. Steps start at **0**. For a slide with two clicks
and no timed steps, `step=2` selects the result after both clicks. To
review every endpoint, use `write_svgs(..., all_states=True)`,
`write_pngs(..., all_states=True)`, or [expand the builds into separate
PowerPoint slides](#export-powerpoint).

## Add a build to a slide

To reveal a view on a click, use the current step to control its
visibility. This example fades in the metric from the
[README quickstart](../README.md#build-your-first-deck). The opening layout reserves
space for it below the prompt. Save the example as `results.py`.

```python
from deckkit import Deck
from deckkit.animation import SlideTimeline, Transition
from deckkit.themes import MutedColor
from deckkit.units import pt
from deckkit.views import HStack, Text, VStack
from deckkit.views.semantic import Metric
from deckkit.views.slides import TitledSlide


class ResultsSlide(TitledSlide):
    title = "Reveal a metric on click"

    def timeline(self):
        return SlideTimeline.steps(2)

    def content(self, context):
        result = HStack(
            Metric("−26%", "Compile time"),
            Text("282 ms before\n210 ms after").foreground_style(MutedColor),
            alignment="center",
            spacing=pt(56),
        )
        return VStack(
            "How much time did the optimization save?",
            result.key("compile-time-result")
            .hidden(when=context.state["step"] == 0)
            .transition(Transition.fade()),
            spacing=pt(32),
        )


deck = Deck([ResultsSlide()])
```

`timeline()` returns `SlideTimeline.steps(2)`, which gives the slide an
opening state with `step=0` and one presenter advance to `step=1`. DeckKit
calls `content(context)` for both states. The `.hidden(...)` condition is
true at step 0, so the result row still takes up space while only the
question is visible. The stable `.key("compile-time-result")` identifies
the row across both states, and `.transition(Transition.fade())` fades it
in at step 1. The question stays in the same position.

Add these lines to `results.py` and run it to compare the two endpoints as
SVG and play the reveal in PowerPoint. `slide=1` selects the first logical
slide for both previews.

```python
deck.write_svg("results-opening.svg", slide=1, step=0, embed_fonts=True)
deck.write_svg("results-revealed.svg", slide=1, step=1, embed_fonts=True)
deck.write_pptx("results.pptx")
```

| Opening state (`step=0`) | After one click (`step=1`) |
| --- | --- |
| ![The prompt is visible and the metric row reserves space below it.](assets/metrics-opening.png) | ![The metric and timing text appear in that space while the prompt stays in place.](assets/metrics-revealed.png) |

A hidden view also retains its annotation anchors. If the reveal should
move nearby content, conditionally include the view and pass `None` to
the stack in states where the view is absent. Give views stable keys when
they move or when siblings can appear, disappear, or reorder. A composite
body has its own scope for keys, so two instances of the same component
can reuse internal keys. Use each key once per scope.

Use `.transition(...)` for an insertion or removal and `.animation(...)`
for a change to a view that persists. Applying an animation to a container
lets descendants inherit it. Use `.animation_boundary()` to stop an ancestor's
animation and transition settings from propagating into a subtree.

The [showcase build](../examples/showcase.py) uses timed steps to stagger
bars on one click, then fade in a callout. Fixed chart domains give each
bar its final position and height as soon as it appears. See
[Explore the showcase](../README.md#explore-the-showcase) to try it in PowerPoint.

## Name the steps of a slide

Use `StepEnum` when you know the steps while writing the slide. Use
`NamedSteps` when names come from input data. Both create a regular
`SlideTimeline` and read the zero-based `step` from the current state.
You can also use either with an existing `SlideTimeline.steps(...)`.

### Declare fixed steps with an enum

The opening prompt, result and explanation give this slide three steps
and two builds. Define the enum at module scope to share it across
views, or nest it inside the slide class and use `self.Reveal`.

```python
from enum import auto

from deckkit.animation import StepEnum
from deckkit.views import Slide, Text, VStack


class Reveal(StepEnum):
    PROMPT = auto()
    RESULT = auto()
    EXPLAIN = auto()


class Results(Slide):
    def timeline(self):
        return Reveal.timeline()

    def body(self, context):
        step = Reveal.current(context.state)
        return VStack(
            Text("How much faster?"),
            Text("2.4×").hidden(when=step < Reveal.RESULT),
            Text("We cached the repeated work.").hidden(when=step < Reveal.EXPLAIN),
        )
```

`Reveal.current(...)` returns a member of `Reveal`. Use `step is Reveal.RESULT`
for an exact match or `step >= Reveal.RESULT` to include later steps.
Only members of the same enum can be ordered. Use `step.index` for the
zero-based preview number. Its order follows the declarations, even if
you assign strings such as code version names to `step.value`.
Every member needs a distinct value. DeckKit rejects aliases.

Use a mapping for values that persist and for per-step timing. Here
the result stays visible during the automatic explanation.

```python
from deckkit.animation import AfterPrevious, TimelineStep
from deckkit.context import State

timed = Reveal.timeline(
    overrides={Reveal.EXPLAIN: TimelineStep(State(), AfterPrevious(0.5))}
)
assert timed.advance_count == 1
caption = {Reveal.PROMPT: "Question", Reveal.RESULT: "2.4×"}
assert Reveal.EXPLAIN.latest(caption) == "2.4×"
```

`latest()` requires a value for the opening step and uses declaration
order regardless of mapping order. You can also define properties on
your enum to encapsulate choices shared by multiple views.

### Derive step names from data

For a list of categories or a dictionary of code versions, pass the
names directly with `NamedSteps(*versions)`. Here the same reveal uses
three string names.

```python
from deckkit.animation import NamedSteps
from deckkit.views import Slide, Text, VStack


class Results(Slide):
    steps = NamedSteps("prompt", "result", "explain")

    def timeline(self):
        return self.steps.timeline()

    def body(self, context):
        step = self.steps.current(context.state)
        return VStack(
            Text("How much faster?"),
            Text("2.4×").hidden(when=step.before("result")),
            Text("We cached the repeated work.").hidden(when=step.before("explain")),
        )
```

`steps.current(context.state)` returns a `NamedStep`. It reads the same
zero-based `step` as `steps[context.state["step"]]`, so it also works with
an existing `SlideTimeline.steps(len(steps))` timeline.

- `step.is_at("result")` matches one step. Pass multiple names to match any
  of them, as in `step.is_at("result", "explain")`.
- `step.before("result")` matches every step before the result.
- `step.reached("result")` includes the result and every later step.
- `step.after("result")` matches only the steps after the result.

Step names must be unique. The predicates check every name for typos.
Use `step.name` to select a [variant](authoring.md#select-a-variant) or
code version and `step.index` for numbered previews. To inspect a step
outside the slide body, use `steps.at("result")` or `steps[1]`. You can
also iterate over `steps` in presentation order.

### Keep a value until it changes

`step.latest()` selects the latest change at or before the current step.
Supply a value for the opening step and for each step where it changes.
For example, this slide keeps the original code visible during the
explanation, then retains the simplified code during the review.

```python
from deckkit.animation import NamedSteps

steps = NamedSteps("initial", "explain", "simplify", "review", "batch")
step = steps.at("review")
version = step.latest(initial="source", simplify="simplified", batch="batched")
assert version == "simplified"
```

Inserting a step without a new value preserves the previous value.
Values can include `None` to clear an earlier choice.
For names with spaces, pass a dictionary with `step.latest(**changes)`.
You can preview any step independently.

## Use named states and timed steps

When a number is awkward to read in the slide body, give the state fields
names with `State` from `deckkit.context`. Use
`SlideTimeline.advance_through(initial, *states)` for successive presenter
clicks. Use `SlideTimeline(initial, subsequent)` with a tuple of
`TimelineStep` values when you need to specify triggers or animation per
step.

```python
from deckkit.animation import AfterPrevious, SlideTimeline, TimelineStep
from deckkit.context import State

timeline = SlideTimeline(
    State(show_result=False, emphasize=False),
    (
        TimelineStep(State(show_result=True, emphasize=False)),
        TimelineStep(
            State(show_result=True, emphasize=True),
            trigger=AfterPrevious(delay=0.5),
        ),
    ),
)
```

`TimelineStep` defaults to `OnAdvance()`. `AfterPrevious` waits for the
preceding build, and `WithPrevious` starts alongside it. Delays are in
seconds. Treat each step as a snapshot and include all the fields your
slide needs. A shared state passed to `Deck.compile()` or a deck export method
supplies inputs to every slide, and the slide's snapshot takes precedence
for keys it defines.

### Customize a named step

By default each step after the opening waits for a presenter advance.
Pass `overrides` to `timeline()` to customize a step’s state, trigger or
animation by name. You can reuse the same names with different timings.
Here the explanation follows the answer automatically after half a second.

```python
from deckkit.animation import AfterPrevious, NamedSteps, TimelineStep
from deckkit.context import State

quiz = NamedSteps("question", "answer", "explanation")
timeline = quiz.timeline(
    initial=State(prompt="How much faster?"),
    overrides={
        "explanation": TimelineStep(State(detail="Cache hit"), AfterPrevious(0.5)),
    },
)
assert len(quiz) == 3
assert timeline.advance_count == 1
assert quiz.timeline().advance_count == 2
```

`len(quiz)` counts all steps, including the opening state. Of the two
builds, only the answer uses `OnAdvance`. Every `SlideTimeline` exposes
`advance_count` so you can count the clicks even when some builds run
automatically.

Use `initial` for the opening snapshot. Subsequent snapshots receive only
their own state, the generated `step`, and shared inputs.
`step.latest()` can carry a choice across steps regardless of their timing.

### Animate a component within a build

Some components use several visual changes to play one authored build.
For example, a [terminal reveal](presenting-code.md#replay-a-terminal-session)
types the newly visible command before showing its output. Other views on
the same build can animate alongside it. A subsequent slide step triggered
by `AfterPrevious` waits for the build's effects to finish.

If you author a reusable composite, mix in `BuildAnimatedView[Model]`
from `deckkit.views`. Implement `build_state(context)` to capture the model
at each endpoint, and `animate_build(change, context)` to return a
`LocalAnimation` when a change calls for custom timing. Use
`BuildSlot(name, content)` to identify a part of the composite. Return
`None` from the hook to use ordinary animation inference throughout.

`LocalAnimation` contains `LocalStep` values. Each step groups one or more
`SlotAction` values, each targeting a different slot. Use `SetSlot` to
supply intermediate text, a view, or an `Endpoint` value. Use `TypeSlot` to type
the single text block already laid out in a destination slot. A `TextBoundary` in a
`TextLine` can mark where typing starts, with preceding text visible
immediately. Use `RevealSlot` to show a slot's destination and start any
descendant animations there.

```python
from deckkit.animation import (
    AfterPrevious,
    LocalAnimation,
    LocalStep,
    RevealSlot,
    TypeSlot,
)
from deckkit.views import BuildSlot, Text, TextBoundary, TextLine

command = BuildSlot(
    "command",
    Text(TextLine("$ ", TextBoundary("input"), "ls"), flow="verbatim"),
)
output = BuildSlot("output", "config.py")
animation = LocalAnimation(
    (
        LocalStep((TypeSlot("command", from_boundary="input"),)),
        LocalStep((RevealSlot("output"),), AfterPrevious(0.2)),
    )
)
```

Local `WithPrevious` and `AfterPrevious` refer to the preceding step in
that sequence. With `TypeSlot`, the step ends after the final character
batch. With `RevealSlot`, it waits for the descendant animations it starts.
Slots with custom updates must finish at their authored destination. The
compiler reconciles the rest of the view as usual.
Reserve space for intermediate content in the slot's layout. An animated
component can translate during the same build. Its slots move with it, and
ordinary child animations use positions relative to the component. A slot
can also translate independently while its content changes. PowerPoint
exports those shared translations as motion paths on groups, while the
slot's editable content follows its own timing.

For decorations that follow measured text, use
`text.anchor("rows", TextSelection.lines(1, 3))` to
export bounds for a range of one-based authored lines. A wrapped line's
anchor includes all of its visual rows. Use that named bound to position
the decoration and the existing baseline guides for alignment.

## Export PowerPoint

Call `deck.write_pptx("results.pptx")` to compile and export in one step.
PowerPoint export requires at least one slide. DeckKit embeds the bundled
faces used by the deck by default, including faces introduced during a build.
Pass `embed_fonts=True` to include the resolved custom and fallback faces as
well. Use the same `font_resolver` for your previews when measuring with
specific files. [Themes and fonts](themes-and-fonts.md#make-fonts-available-to-readers)
covers embedding permissions and supplying a different face for PowerPoint.

PowerPoint supports native appear, disappear, fade, motion paths, and build
timing. A chart exports as editable marks and labels. To keep those parts
together, [group the chart](authoring.md#add-shadows-and-preserve-groups).

When a view moves without changing size, PowerPoint can move the existing
shape. A smooth resize or a change in content needs a replacement. By
default, an unsupported smooth animation raises a `PptxLoweringError`.
Use `FallbackPolicy.CROSSFADE` to fade between editable versions or
`FallbackPolicy.DISCRETE` to switch immediately. For example, apply this
setting to a bar that grows between steps.

```python
from deckkit.animation import Animation, FallbackPolicy
from deckkit.units import pt
from deckkit.views import Rectangle


def bar(width):
    return (
        Rectangle()
        .frame(width=pt(width), height=pt(24))
        .key("duration")
        .animation(Animation.smooth(fallback=FallbackPolicy.CROSSFADE))
    )
```

To review all endpoints on separate pages or share a static version of a
deck, expand its builds before export. The initial state and each build
endpoint become independent slides.

```python
from deckkit.backends import pptx

compiled = deck.compile()
pptx.render(compiled.expanding_steps(), "results-static.pptx")
```

[Speaker notes](authoring.md#add-speaker-notes) are shared by all builds on a
logical slide. When you expand the builds for a static PowerPoint export,
each resulting slide gets a copy of the original notes. SVG, PNG, and GIF
exports contain only the slide visuals.

### Export tables to PowerPoint

`Table` exports editable text and shapes by default. That keeps custom cell
views and lets keyed content participate in slide builds. Pass
`pptx="native"` to the `Table` constructor when the reader needs to edit
the table as a grid, including adding rows or resizing columns. DeckKit uses
the measured column widths and row heights and marks the first row as a
header.

Native export supports tables with text headers and text or formatted values
in the body. Use the default shape export for custom views in cells,
fractional alignment, shape grouping, or tables that change across builds.
An incompatible native request raises an error. An unrelated build
elsewhere on the slide can still run with a static native table. See
[table authoring](authoring.md#present-exact-values-in-a-table) for the
layout and styling API.

### Export shadows to PowerPoint

PowerPoint exports shadows on shapes, pictures, and text as editable
effects. A text shadow follows the glyphs. A shadow on an assembled view
creates a native group with one shadow for the whole group. Its children
stay editable and retain their individual build targets. When a group's
shadow settings change, DeckKit switches the group at the build boundary.

Use a rasterized shadow layer when a viewer omits native shadows on
composites, text, or pictures, or when the shadow must respect a Canvas
clip. With this option, unclipped vector shapes keep their native shadows.

```python
from deckkit.effects import ShadowFallback

deck.write_pptx("results.pptx", shadow_fallback=ShadowFallback.RASTERIZE)
```

This option uses `rsvg-convert` from librsvg on the build machine. Make the
fonts for any shadowed text available to librsvg, including bundled Clarity
faces when used. DeckKit places a transparent image containing just the shadow
behind the editable foreground shapes. The image switches at each build
boundary where the silhouette changes.
For a shadow that needs to follow a moving shape continuously, use a native
shadow on the shape.

## Preview a state in SVG

Use `deck.write_svg()` to preview one slide state. Slides are numbered from
1 in deck order. Step 0 is the opening state, and each subsequent step is the
endpoint of a build, including timed builds. For the results slide above,
step 1 shows the revealed metric. SVG font embedding is opt-in, including
for the bundled faces. Pass `embed_fonts=True` to make the measured faces
available to the viewer when their embedding permissions allow it.

```python
deck.write_svg("results-revealed.svg", slide=1, step=1, embed_fonts=True)
```

Use `deck.write_svgs()` to write the opening state of every slide to a
directory, or add `all_states=True` to include every build endpoint. The
method returns the paths it wrote in slide and step order, with names such
as `slide-01-state-00.svg` and `slide-01-state-01.svg`.

```python
paths = deck.write_svgs("output/previews", all_states=True)
```

Both methods compile the full deck so previews use its slide numbering and
references. To produce both formats from one compilation, pass the compiled
deck to the backends.

```python
from deckkit.backends import pptx, svg

compiled = deck.compile()
pptx.render(compiled, "results.pptx")
svg.write_svgs(compiled, "output/previews", all_states=True)
```

The SVG and PowerPoint backends share measured geometry and line breaks.
Viewer font availability and rendering can still affect how the text
appears. See [font embedding](themes-and-fonts.md#make-fonts-available-to-readers)
for format details, and [the error guide](#find-the-slide-behind-an-error)
if a preview reports a slide or build you need to locate.
Use `svg.render(drawable)` when you need SVG markup as a string.

## Export PNG previews and animated GIFs

Check that `rsvg-convert --version` works in the environment running Python.
On Ubuntu, install it with `sudo apt-get install librsvg2-bin`. To use the
Python package instead, run `python -m pip install resvg-py` and add
`rasterizer="resvg"` to each PNG and GIF call below.

Use `write_png()` to render one state as an image. `write_pngs()` writes
numbered files, with the same ordering and `all_states` option as
`write_svgs()`. Pass `width` in pixels to set the image width while keeping
the slide's aspect ratio. The default size follows the slide dimensions at
96 DPI.

```python
deck.write_png("results-revealed.png", slide=1, step=1, width=1200)
deck.write_pngs("output/png", all_states=True, width=1200)
```

`write_gif()` plays one slide from its opening state through its final
build. `click_hold` sets the pause before each presenter advance, including
the first. Automatic steps keep their authored timing. `end_hold` sets the
pause before the loop restarts. Both pause durations are in seconds. A slide
without builds produces a single-frame GIF.

```python
deck.write_gif("results.gif", slide=1, width=960, click_hold=1, end_hold=2)
```

DeckKit samples the compiled animation, including typing, fades, and
positional motion. When an animated change needs to replace artwork,
`FallbackPolicy.CROSSFADE` fades between its versions and
`FallbackPolicy.DISCRETE` switches immediately at the effect's start.

The default librsvg renderer receives the font files resolved during layout
through Fontconfig. Use `png.write_png()` and `gif.write_gif()` from
`deckkit.backends` to reuse a compiled deck for several outputs.

## Find the slide behind an error

Errors tied to a slide identify its position in the deck. They also include
an inline text title or the slide's class name when available. A failure in
a particular state also identifies the opening state or the build step
number. Build steps use the same numbering as SVG previews, including timed
steps.

For example, a layout error that starts with
`Slide 2 (Results), build step 1: Grid needs 1,016 pt of width, but only 864 pt is available`
points to the first build endpoint on the second slide. The view path below
the message can help locate a nested grid. If an error applies to a whole
slide, such as a canvas size mismatch, it identifies the slide alone.

### Troubleshoot common export problems

| Symptom | What to check |
| --- | --- |
| A preview is missing the reveal | The default is the opening state. Pick the step explicitly or [write all states](#preview-a-state-in-svg) to see how timed steps affect the numbering. |
| A grid overflows | Add up the fixed column widths, minimum widths, and gaps. Reduce those sizes or [let columns share the available width](authoring.md#align-views-in-a-grid). |
| A font is missing or looks different on another machine | For `FontNotFoundError`, [resolve the requested weight and style](themes-and-fonts.md#resolve-fonts-on-the-build-machine) on the build machine. If only the recipient sees a different font, [check embedding](themes-and-fonts.md#make-fonts-available-to-readers). |
| A chart or label fails during a smooth animation | Check whether its size or contents change. [Choose a replacement effect](#export-powerpoint) or keep its geometry fixed and animate only its position. |
| PNG or GIF export cannot find `rsvg-convert` | [Install librsvg or select resvg](#export-png-previews-and-animated-gifs) in the environment that runs the script. |
