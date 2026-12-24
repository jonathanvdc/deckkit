# Number and reference content

DeckKit assigns numbers to citations, figures, and slide and section labels
in presentation order. These numbers follow the deck as you add or reorder
content. You can also carry your own values across builds, such as the topic
in a running header.

## Cite a source on its first-use slide

Use one `Citations` catalog to generate both inline markers and references.
The example uses a fictional benchmark report to show three ways to display
the same entry. The first slide pairs an inline marker with a footer. The
second reuses the marker, and the last lists all cited works. Save the
example as `cited-results.py`.

```python
from deckkit import Deck
from deckkit.citations import Citations, Reference
from deckkit.themes import CaptionTextStyle, ClarityTheme, MutedColor, TitleTextStyle
from deckkit.units import pt
from deckkit.views import HStack, Slide, Spacer, Text, VStack
from deckkit.views.slides import SlideMargins, TitleAndContentSlide

references = Citations(
    {
        "benchmark": Reference(
            "Compiler cache benchmark", authors=("Engineering team",), year=2025
        ),
    }
)

claim = HStack(
    Text("Compile time fell from 282 ms to 210 ms."),
    references.cite("benchmark"),
    alignment="first_baseline",
    spacing=pt(4),
)
footer = references.bibliography().font(CaptionTextStyle).foreground_style(MutedColor)
first_use = Slide.from_view(
    SlideMargins(
        VStack(
            Text("Cite a source on first use").font(TitleTextStyle),
            claim,
            Spacer(min_length=pt(24)),
            footer,
            spacing=pt(24),
        )
    )
)
recap = TitleAndContentSlide.of(
    "Reuse a citation",
    HStack(
        Text("The optimization saved 72 ms."),
        references.cite("benchmark"),
        alignment="first_baseline",
        spacing=pt(4),
    ),
)
works_cited = TitleAndContentSlide.of(
    "Works cited", references.bibliography(final=True)
)
deck = Deck([first_use, recap, works_cited], theme=ClarityTheme())
```

Append these calls to `cited-results.py` and run `python cited-results.py`
to preview the first slide in a browser and export all three to PowerPoint.

```python
deck.write_svg("cited-results.svg", slide=1, embed_fonts=True)
deck.write_pptx("cited-results.pptx")
```

![The claim ends with [1]. The footer reads [1] Engineering team (2025). Compiler cache benchmark.](assets/metrics-citation.png)

On the first slide, `cite("benchmark")` records the source and displays
`[1]` beside the claim. The two views in the `HStack` share a baseline.
`bibliography()` lists the sources cited through the current build, so on
this slide it contains one entry. The footer position comes from the
`VStack` and its `Spacer()`, which takes the available space between the
claim and the reference. The recap shows the same `[1]` because it uses
the same catalog and source key.

Each source appears once in the bibliography, in first-citation order.
`bibliography(final=True)` includes all works cited anywhere in the deck,
so the works-cited slide can also go before slides that cite more sources.
A footer using `bibliography()` on a later slide includes sources cited on
earlier slides as well.

Use `cite("benchmark", locator="p. 4")` to display `[1, p. 4]`. Use `Author`
for personal names that a renderer may rearrange or abbreviate, and a
string for an organization. The default renderers export the marker and
full reference as editable PowerPoint text. For another citation style,
register [semantic renderers](themes-and-fonts.md#customize-clarity) for
`Citation`, `BibliographyEntry`, or `Bibliography`. A citation renderer can
call `citation.number()` for a view containing just the assigned number.
The entry renderer receives that number and the reference data, and the
bibliography renderer receives the entry views.

## Number figures and refer to them from other slides

Create a `Counter` and give each figure its own occurrence key. The example
uses that occurrence twice. A forward reference on the first slide reads it
to say “See Figure 1,” and the caption on the second slide uses it to number
the metric.

```python
from deckkit import Deck
from deckkit.themes import ClarityTheme
from deckkit.variables import Counter
from deckkit.views import Text
from deckkit.views.semantic import Figure, Metric
from deckkit.views.slides import TitleAndContentSlide

figures = Counter()
compile_time = figures.occurrence("compile-time")

overview = TitleAndContentSlide.of(
    "Refer to a figure by number",
    compile_time.label(format=lambda number: f"See Figure {number} for the result."),
)
results = TitleAndContentSlide.of(
    "Number a figure automatically",
    Figure(
        Metric(Text("−26%"), Text("Compile time")),
        caption=Text("Compile time fell from 282 ms to 210 ms."),
        number=compile_time,
    ),
)
deck = Deck([overview, results], theme=ClarityTheme())
```

Add this line to write both slides to the `figure-previews` directory.

```python
deck.write_svgs("figure-previews", embed_fonts=True)
```

| Forward reference | Numbered figure |
| --- | --- |
| ![The overview reads “See Figure 1 for the result.”](assets/figure-reference.png) | ![The metric has a caption that starts “Figure 1” and describes the change from 282 ms to 210 ms.](assets/figure-caption.png) |

`compile_time.label(...)` reads the number. Passing `number=compile_time`
to `Figure` registers the occurrence where the figure appears. DeckKit
resolves the reference before measuring it. A figure keeps its assigned
number when it returns in a later build. A custom figure renderer can use
`component.number.label()` to place the number in its own layout. Omitting
the label from that layout still counts the figure.

For a numbered item outside `Figure`, attach its occurrence to the view
with `compile_time.anchor(view)` in place of passing it to `Figure`.
Two distinct keys on the same build are numbered in authored order.
`figures.view(format="02d")` displays the latest number at the end of the
current build and displays nothing until the counter first advances. Set
`start=` when creating the counter to change its first number. Attach
`figures.reset(key="restart").anchor(view)` where the next occurrence should
start the sequence again.

To restart figure numbering at each section opener, create the counter
with `Counter(reset_on=lambda slide: isinstance(slide, SectionSlide))`
and pass it to `Deck(..., variables=(figures,))`. Use `advance_on=` for
a predicate that advances a counter at a slide boundary. When both
predicates match, the reset runs first. An assigned occurrence keeps
its number after a reset. Counters driven by authored occurrences alone
are discovered automatically.

## Number slides and sections

[Slide and section labels](authoring.md#number-slides-and-sections) follow
the deck automatically. Use `SlideNumber()` for a live field in PowerPoint
or `slide_count.view()` from `deckkit.variables` for ordinary text. These
replace reads of `context.slide_number` in slide bodies.

To change a section opener's typography, spacing, or number format, use
`SectionSlide.style(...)` or set `SectionSlide.style_token` in your theme.
A [semantic renderer](themes-and-fonts.md#customize-clarity) for
`SectionSlide` can replace its layout and place `SectionNumber()` anywhere
on the slide.

## Carry a value across builds

Use `Variable[T]` when a build introduces a value that later content can
display. The example below changes the running topic when its details view
first appears.

```python
from typing import Optional

from deckkit.variables import Variable
from deckkit.views import Text

topic = Variable[Optional[str]](initial=None)
caching = topic.set("Caching", key="caching")
details = caching.anchor(Text("Cache repeated queries to reduce latency."))
header = topic.view()
recap = caching.view()
```

`header` updates with the topic at the end of the current build. `recap`
always displays “Caching” once that occurrence exists somewhere in the deck.
Use `variable.view(final=True)` to display the deck's final value on any slide.
`variable.update(transform, key=...)` receives the preceding value and
returns its replacement. Use immutable values so earlier snapshots retain
their contents. A variable applies the first update for a key once per deck
compilation, even when the anchored view is reused.

To update a variable at a slide boundary, supply `on_slide(previous, slide)`
and register the variable with `Deck(..., variables=(...))`. The callback runs
once before the slide's first build. For example, this variable can supply a
running section title on any slide that displays `section_title.view()`.

```python
from deckkit import Deck
from deckkit.themes import ClarityTheme
from deckkit.variables import Variable
from deckkit.views import Slide, Text
from deckkit.views.slides import SectionSlide


def read_section_title(previous: str, slide: Slide) -> str:
    if isinstance(slide, SectionSlide) and isinstance(slide.title, Text):
        return slide.title.text
    return previous


section_title = Variable(initial="", on_slide=read_section_title)
deck = Deck(
    [SectionSlide("Performance")],
    theme=ClarityTheme(),
    variables=(section_title,),
)
```

Build state still determines which views a build creates. Variable reads
produce views whose values resolve before layout. Both current values and
occurrence references display nothing for a missing or `None` value.
