# Number and reference content

DeckKit assigns numbers to slide and section labels, figures, and citations
using the order in which they appear in the deck. Use a counter when you need
your own sequence. Use a variable when the value that carries across slides or
builds is something else, such as the topic in a running header.

## Number slides, sections, and figures

[Slide and section labels](authoring.md#compose-views) follow the deck
automatically. To change a section opener's typography, spacing, or number
format, use `SectionSlide.style(...)` or set `SectionSlide.style_token` in
your theme. A [semantic renderer](themes-and-fonts.md#customize-clarity) for
`SectionSlide` can replace its layout and place `SectionNumber()` anywhere
on the slide.

For items within slides, create a `Counter` and give each item its own
occurrence key. For example, use an occurrence as the `number` of a
`Figure`. The figure's default caption starts with its assigned number.

```python
from deckkit.variables import Counter
from deckkit.views import Text, VStack
from deckkit.views.semantic import Figure

figures = Counter()
latency = figures.occurrence("latency")

results = VStack(
    Figure(
        Text("Median latency: 34 ms"), caption=Text("Cache enabled"), number=latency
    ),
    latency.label(format=lambda number: f"See Figure {number}"),
)
```

The reference can also appear earlier in the deck. It displays the number
assigned to the figure wherever that figure first appears. A figure keeps that
number when it returns on a later build. A custom figure renderer can use
`component.number.label()` to place the label. Omitting the label from the
recipe still counts the figure.

Use `example.anchor(view)` for an occurrence that belongs to arbitrary
content. Two keys on the same build are numbered in authored order.
`examples.view(format="02d")` displays the latest number as of the end of the
current build. It displays nothing until the first advance. You can change the
first number with `start=` or attach `examples.reset(key="restart")` to a view
at the point where the next occurrence should start the sequence again.

For a rule tied to slide boundaries, pass `advance_on=` or `reset_on=` a
predicate that accepts a slide and register the counter with
`Deck(..., variables=(figures,))`. For instance,
`Counter(reset_on=lambda slide: isinstance(slide, SectionSlide))` starts a
fresh figure sequence in each section. When both predicates match, the reset
runs first. An occurrence that already has a number retains that number
after a reset. Counters using only authored occurrences are discovered
automatically.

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
    [SectionSlide(Text("Performance"))],
    theme=ClarityTheme(),
    variables=(section_title,),
)
```

Build state still determines which views a build creates. Variable reads
produce views whose values resolve before layout. Both current values and
occurrence references display nothing for a missing or `None` value.

If you previously read `context.slide_number` to display a page number, use
`SlideNumber()` for a live field in PowerPoint or `slide_count.view()` from
`deckkit.variables` for ordinary text.

## Cite sources

Give `Citations` a catalog of source keys and `Reference` records. Each
record holds the details of a work, including its title and any authors,
publication year, or venue. Use `Author` for personal names that a renderer
may rearrange or abbreviate, and a string for an organization. Use the same
catalog throughout the deck so repeated citations keep their first numbers.

```python
from deckkit.citations import Citations, Reference
from deckkit.views import HStack, Text

references = Citations(
    {
        "benchmark": Reference(
            "Cache benchmark", authors=("Engineering team",), year=2025
        ),
        "trace": Reference("Query trace", authors=("Operations team",), year=2025),
    }
)

claim = HStack(
    Text("Caching reduced median latency."),
    references.cite("benchmark", locator="p. 4"),
    alignment="first_baseline",
)
works_cited = references.bibliography()
```

By default, citations use bracketed numbers and the bibliography lists each
cited source once in first-citation order. The bibliography includes sources
cited through the current build. Use `bibliography(final=True)` when it
appears before some of its citations. The default renderers export citation
labels and bibliography entries as editable text in PowerPoint.

Register [semantic renderers](themes-and-fonts.md#customize-clarity) for
`Citation`, `BibliographyEntry`, and `Bibliography` to use a different style.
The citation renderer sees the reference and its locator. It can format an
author and year from the record, or use `citation.number()` to place a numbered
label. The entry renderer sees the same reference and its assigned number.
The bibliography renderer receives the entry views, so it can change the
order or layout while each entry retains its source.
