from shutil import which
from xml.etree import ElementTree as ET

import pytest
from PIL import Image, ImageSequence

from deckkit import Deck
from deckkit.animation import (
    AfterPrevious,
    Animation,
    SlideTimeline,
    TimelineStep,
    Transition,
    Typing,
    WithPrevious,
)
from deckkit.animation._playback import Playback
from deckkit.backends import gif, svg
from deckkit.effects import Shadow
from deckkit.themes import ClarityTheme, Color
from deckkit.units import pt
from deckkit.views import Rectangle, Slide, State, ZStack
from deckkit.views.semantic import Terminal, TerminalCommand


class Builds(Slide):
    def timeline(self):
        return SlideTimeline(
            State(shown=0),
            (
                TimelineStep(State(shown=1)),
                TimelineStep(State(shown=2), WithPrevious(0.1)),
                TimelineStep(State(shown=3), AfterPrevious(0.1)),
            ),
        )

    def body(self, context):
        return ZStack(
            Rectangle(fill=Color("#FFFFFF")).frame(width=pt(150), height=pt(80)),
            *(
                Rectangle(fill=Color(color))
                .frame(width=pt(20), height=pt(20))
                .position(x=pt(x), y=pt(40))
                .key(color)
                .transition(transition)
                for x, color, transition in (
                    (25, "#FF0000", Transition.fade(0.4)),
                    (75, "#00FF00", Transition.fade(0.2)),
                    (125, "#0000FF", Transition.appear()),
                )[: context.state["shown"]]
            ),
        )


@pytest.mark.skipif(which("rsvg-convert") is None, reason="librsvg is optional")
def test_public_raster_exports_preserve_states_and_automatic_timing(tmp_path):
    deck = Deck([Builds()], theme=ClarityTheme(), width=pt(150), height=pt(80))
    opening, first, second, final = deck.write_pngs(
        tmp_path / "png", all_states=True, width=150
    )
    assert [path.name for path in (opening, first, second, final)] == [
        f"slide-01-state-{step:02d}.png" for step in range(4)
    ]
    assert deck.write_png(
        tmp_path / "selected.png", step=3, width=150
    ).read_bytes() == (final.read_bytes())

    path = deck.write_gif(
        tmp_path / "builds.gif", width=150, click_hold=0.3, end_hold=0.2
    )
    elapsed = 0
    samples = {}
    with Image.open(path) as animation:
        for frame in ImageSequence.Iterator(animation):
            pixels = frame.convert("RGB")
            duration = frame.info["duration"]
            for time in (100, 520, 700):
                if elapsed <= time < elapsed + duration:
                    samples[time] = tuple(
                        pixels.getpixel((x, 40)) for x in (25, 75, 125)
                    )
            elapsed += duration
    assert elapsed == 900
    assert samples[100] == ((255, 255, 255),) * 3
    red, green, blue = samples[520]
    assert red[0] == 255 and 0 < red[1] < 255
    assert green[1] == 255 and 0 < green[0] < 255
    assert blue == (255, 255, 255)
    assert samples[700] == ((255, 0, 0), (0, 255, 0), (0, 0, 255))


@pytest.mark.skipif(which("rsvg-convert") is None, reason="librsvg is optional")
def test_gif_preserves_one_pixel_lines_across_builds(tmp_path):
    class FineLines(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            lines = [
                Rectangle(fill=Color("#FF0000"))
                .frame(width=pt(1), height=pt(540))
                .position(x=pt(0.5), y=pt(270)),
            ]
            if context.state["step"]:
                lines.append(
                    Rectangle(fill=Color("#0000FF"))
                    .frame(width=pt(1), height=pt(540))
                    .position(x=pt(959.5), y=pt(270))
                    .transition(Transition.appear())
                )
            return ZStack(
                Rectangle(fill=Color("#FFFFFF")).frame(width=pt(960), height=pt(540)),
                *lines,
            )

    deck = Deck([FineLines()], theme=ClarityTheme(), width=pt(960), height=pt(540))
    path = deck.write_gif(tmp_path / "lines.gif", width=960)
    with Image.open(path) as animation:
        assert animation.size == (960, 540)
        first = animation.convert("RGB")
        animation.seek(animation.n_frames - 1)
        final = animation.convert("RGB")
    assert first.getpixel((0, 270)) == final.getpixel((0, 270)) == (255, 0, 0)
    assert first.getpixel((959, 270)) == (255, 255, 255)
    assert final.getpixel((959, 270)) == (0, 0, 255)


def test_gif_palette_samples_bounded_frames_including_final_frame():
    frames = [b"initial"] * 127 + [b"final"]
    sampled = []

    def decode(frame):
        sampled.append(frame)
        return Image.new("RGB", (1, 1), "white" if frame == b"initial" else "blue")

    palette = gif._palette(frames, decode)
    assert sampled == [b"initial"] * 64 + [b"final"]
    blue = Image.new("RGB", (1, 1), "blue")
    assert blue.quantize(palette=palette).convert("RGB").getpixel((0, 0)) == (0, 0, 255)


def test_typed_prefix_follows_moving_shadowed_terminal():
    class MovingTerminal(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            step = context.state["step"]
            return (
                Terminal(
                    TerminalCommand("build"),
                    width=pt(240),
                    height=pt(85),
                    visible_entries=step,
                )
                .replay(typing=Typing(interval=0.1))
                .shadow(Shadow.drop(radius=pt(3), y=pt(4)))
                .offset(x=pt(80 * step))
                .animation(Animation.linear(0.4))
            )

    deck = Deck([MovingTerminal()], theme=ClarityTheme())
    slide = deck.compile().slides[0]
    assert slide.animation.motion_spaces
    frame = Playback(slide, click_hold_ms=0).frame(200)
    root = ET.fromstring(svg._render_frame(frame))
    assert root.findall(".//{*}filter")
    ancestors = {child: element for element in root.iter() for child in element}
    (prefix,) = [node for node in root.findall(".//{*}text") if node.text == "bu"]
    ancestors_of_prefix = []
    while prefix in ancestors:
        prefix = ancestors[prefix]
        ancestors_of_prefix.append(prefix)
    assert [
        node.get("transform") for node in ancestors_of_prefix if node.get("transform")
    ] == ["translate(-40 0)"]
    assert any(node.get("filter") is not None for node in ancestors_of_prefix)


def test_playback_seeks_in_both_directions_across_overlapping_builds():
    slide = Deck([Builds()], theme=ClarityTheme()).compile().slides[0]
    playback = Playback(slide, 300)
    times = (0, 350, 425, 500, 640, 700, 900)
    frames = {t: playback.frame(t) for t in times}
    for t in reversed(times):
        assert playback.frame(t) == frames[t]

    def rectangles(markup):
        return [
            e.attrib for e in ET.fromstring(markup).iter() if e.tag.endswith("}rect")
        ]

    for index, t in playback.settled_steps():
        assert rectangles(svg._render_frame(playback.frame(t))) == rectangles(
            svg.render(slide.states[index].drawable)
        )
