"""Open the talk, introduce the three contributions and bring them back together."""

from __future__ import annotations

from dataclasses import dataclass

from deckkit.animation import StepEnum
from deckkit.annotations import (
    Anchor,
    Annotated,
    Connector,
)
from deckkit.canvas import Stroke
from deckkit.geometry import RelativePoint
from deckkit.themes import Color
from deckkit.units import pt
from deckkit.views import (
    Ellipse,
    Rectangle,
    Spacer,
    Variants,
    View,
)

from . import illustrations as art
from .style import (
    GRAY,
    INK,
    PAPER,
    RED,
    Page,
    at,
    box,
    column,
    reveal,
    row,
    stage,
    text,
)

AUTHOR = "Jonathan Van der Cruysse"


TOPICS = {
    "introduction": (("Introduction", "traditional"),),
    "equality": (("Equality saturation", "equality"),),
    "contributions": (
        ("Latent idiom recognition", "liar"),
        ("Hardware sharing", "skeleshare"),
        ("Programmable, parallel\nequality saturation", "foresight"),
    ),
    "conclusion": (("Conclusion", "conclusion"),),
}
Agenda = StepEnum.from_values("Agenda", ["title", *TOPICS])


def cover(step: StepEnum):
    def topic(links):
        grouped = len(links) > 1
        group = column(
            *(
                row(
                    Ellipse(fill=RED)
                    .frame(width=pt(9), height=pt(9))
                    .frame(height=pt(26))
                    if grouped
                    else None,
                    text(title, 22, INK if grouped else PAPER, True).link_to(
                        key, optional=True
                    ),
                    gap=10,
                    align="top",
                )
                for title, key in links
            ),
            gap=4,
        )
        return (
            group.padding(pt(16)).background(Rectangle(fill=PAPER))
            if grouped
            else group
        )

    topics = []
    for i, (name, links) in enumerate(TOPICS.items()):
        visible = step >= Agenda(name)
        topics.append(reveal(topic(links), visible))
        if i < len(TOPICS) - 1:
            topics.extend(
                (Spacer(), reveal(text("→", 34, PAPER, True), visible), Spacer())
            )

    return stage(
        box(960, 540, RED),
        at(
            column(
                text("Cross-Abstraction\nEquality Saturation", 63, PAPER, True).font(
                    line_height=pt(63)
                ),
                text("for Idiom Recognition and Hardware Sharing", 30, PAPER),
                gap=12,
            ).grouped("Thesis title"),
            50,
            134,
            RelativePoint.left,
        ),
        at(art.haystack(on_red=True, scale=1.52), 790, 138),
        at(row(*topics, gap=0).frame(width=pt(860)), 480, 324),
        at(text(AUTHOR, 28, PAPER, True), 50, 448, RelativePoint.left),
        at(
            text("McGill University    /    Tuesday, March 10, 2026", 21, PAPER),
            50,
            485,
            RelativePoint.left,
        ),
        w=960,
        h=540,
    )


@dataclass(frozen=True)
class Publication:
    title: str
    authors: str
    conference: str
    venue: str


PUBLICATIONS = {
    "LIAR": Publication(
        "Latent Idiom Recognition for a\nMinimalist Functional Array Language\nUsing Equality Saturation",
        AUTHOR + " and Christophe Dubach",
        "CGO 2024",
        "22nd ACM/IEEE International Symposium\non Code Generation and Optimization",
    ),
    "SkeleShare": Publication(
        "SkeleShare: Algorithmic Skeletons and\nEquality Saturation for Hardware\nResource Sharing",
        AUTHOR + ", Tzung-Han Juang,\nShakiba Bolbolian Khah, and Christophe Dubach",
        "CGO 2026",
        "24th IEEE/ACM International Symposium\non Code Generation and Optimization",
    ),
    "Foresight": Publication(
        "Parallel and Customizable\nEquality Saturation",
        AUTHOR + ", Abd-El-Aziz Zayed,\nMai Jacob Peng, and Christophe Dubach",
        "CC 2026",
        "35th ACM SIGPLAN International Conference\non Compiler Construction",
    ),
}


def chapter_title(name: str, size: int, color: Color) -> View:
    return text(name, size, color, True).link_to(
        "agenda", optional=True, tooltip="Return to the title slide"
    )


def chapter(name: str, illustration: View) -> Page:
    publication = PUBLICATIONS[name]
    number = tuple(PUBLICATIONS).index(name) + 1

    # The longest title and author list determine the slots on every opener.
    def slot(render):
        return Variants(
            {key: render(paper) for key, paper in PUBLICATIONS.items()},
            selection=name,
            alignment=RelativePoint.top_left,
        )

    return Page(
        "",
        stage(
            box(960, 540, RED),
            at(box(657, 540, PAPER), 0, 0, RelativePoint.top_left),
            at(
                column(
                    text(
                        f"CONTRIBUTION {number}    /    CHAPTER {number + 3}",
                        17,
                        RED,
                        True,
                    ),
                    chapter_title(name, 76, INK),
                    gap=8,
                ).grouped("Chapter number"),
                50,
                64,
                RelativePoint.top_left,
            ),
            at(
                column(
                    slot(lambda p: text(p.title, 28, INK, True)),
                    slot(lambda p: text(p.authors, 21, GRAY)),
                    column(
                        text(publication.conference, 22, RED, True),
                        text(publication.venue, 19, GRAY),
                        gap=4,
                    ),
                    gap=20,
                )
                .frame(width=pt(567), alignment=RelativePoint.left)
                .grouped(f"{name} publication"),
                50,
                201,
                RelativePoint.top_left,
            ),
            at(
                illustration.frame(width=pt(244), height=pt(244)).background(
                    Ellipse(fill=PAPER)
                ),
                808,
                270,
            ),
            w=960,
            h=540,
        ),
    )


def project_names():
    return row(
        text("Scala", 25, RED, True),
        text("/", 23, GRAY),
        text("GitHub", 25, INK, True),
        gap=14,
    )


def ingredients(name, *items, resources=None):
    topics = row(
        *(
            # Make each caption a single jump. A click in the middle of
            # the artwork still advances the talk.
            column(
                picture,
                text(title, 25, INK, True).link_to(key, optional=True),
                align="center",
                gap=16,
            ).frame(width=pt(260))
            for title, picture, key in items
        ),
        gap=30,
    )
    return Page(
        name,
        stage(
            at(topics, 430, 177),
            at(resources, 430, 352) if resources else None,
            h=400,
        ),
    )


def conclusion():
    # The algorithms apply equality saturation. Foresight provides the engine.
    def contribution(name, key, x, y):
        return at(
            text(name, 41, RED, True).link_to(key, optional=True).key(key),
            x,
            y,
        )

    return Page(
        "Conclusion",
        Annotated(
            stage(
                at(
                    column(
                        art.haystack(scale=1.42),
                        text("Equality saturation", 26, INK, True),
                        gap=3,
                        align="center",
                    ).key("eqsat"),
                    430,
                    152,
                ),
                contribution("LIAR", "liar", 133, 47),
                contribution("SkeleShare", "skeleshare", 727, 47),
                contribution("Foresight", "foresight", 430, 364),
                h=400,
            ),
            *(
                Connector(start, end, stroke=Stroke(INK, pt(3)), gap=pt(16))
                for start, end in (
                    ("eqsat", Anchor("liar", RelativePoint.bottom)),
                    ("eqsat", Anchor("skeleshare", RelativePoint.bottom)),
                    ("foresight", "eqsat"),
                )
            ),
        ),
    ).key("conclusion")
