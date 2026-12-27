from dataclasses import dataclass, field, replace
from zipfile import ZipFile

import pytest

from deckkit import CompiledDeck
from deckkit.animation import (
    AfterPrevious,
    Animation,
    BuildChange,
    EffectKind,
    Endpoint,
    FallbackPolicy,
    LocalAnimation,
    LocalStep,
    OnAdvance,
    SetSlot,
    SlideTimeline,
    TimelineStep,
    Transition,
    WithPrevious,
)
from deckkit.backends.pptx_animation import (
    PptxBehaviorKind,
    PptxLoweringError,
    PptxTrigger,
    plan_slide,
)
from deckkit.themes import SpanStyle
from deckkit.units import pt
from deckkit.views import (
    BuildAnimatedView,
    BuildSlot,
    Rectangle,
    Slide,
    State,
    Text,
    VStack,
)


def test_advance_count_counts_only_presenter_triggers():
    assert SlideTimeline.static().advance_count == 0
    assert SlideTimeline.steps(3).advance_count == 2
    timeline = SlideTimeline(
        State(),
        (
            TimelineStep(State(), OnAdvance()),
            TimelineStep(State(), WithPrevious()),
            TimelineStep(State(), AfterPrevious()),
        ),
    )
    assert timeline.advance_count == 1


@dataclass(frozen=True)
class ReflowExample(Slide):
    authored_timeline: SlideTimeline = field(default_factory=SlideTimeline.static)

    def timeline(self):
        return self.authored_timeline

    def body(self, context):
        return VStack(
            Text("A").key("a"),
            Text("B").key("b").transition(Transition.fade())
            if context.state.get("show_b", True)
            else None,
            Text("C").key("c"),
        ).animation(Animation.smooth())


@dataclass(frozen=True)
class UnanimatedReflowExample(Slide):
    authored_timeline: SlideTimeline = field(default_factory=SlideTimeline.static)

    def timeline(self):
        return self.authored_timeline

    def body(self, context):
        return VStack(
            Text("A").key("a"),
            Text("B").key("b") if context.state.get("show_b", True) else None,
            Text("C").key("c"),
        )


def test_string_animation_forms_are_rejected():
    with pytest.raises(TypeError, match="Animation"):
        Text("No legacy strings").animation("smooth")  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="Transition"):
        Text("No legacy strings").transition("opacity")  # type: ignore[arg-type]


def test_zero_duration_animation_is_explicitly_discrete():
    animation = Animation.discrete(delay=0.25)
    assert animation.is_discrete
    assert animation.duration == 0
    assert animation.delay == 0.25
    assert TimelineStep(State()).animation == Animation.discrete()
    assert not Animation.smooth().is_discrete


def test_sequence_defaults_to_presenter_advance_and_compiles_reflow(compiler):
    sequence = compiler.compile_slide(
        ReflowExample(
            SlideTimeline.advance_through(State(show_b=True), State(show_b=False))
        )
    )
    build = sequence.animation.builds[0]
    assert isinstance(build.trigger, OnAdvance)
    assert any(
        e.kind is EffectKind.REMOVE and "key:b:" in e.identity for e in build.effects
    )
    move = next(
        e for e in build.effects if e.kind is EffectKind.MOVE and "key:c:" in e.identity
    )
    assert move.before is not None and move.after is not None
    assert (
        move.before.bounds.y < move.after.bounds.y
        or move.before.bounds.y > move.after.bounds.y
    )
    assert move.animation == Animation.smooth()

    pptx_plan = plan_slide(sequence)
    assert pptx_plan.builds[0].trigger is PptxTrigger.ON_CLICK
    assert any(
        b.kind is PptxBehaviorKind.FADE_OUT for b in pptx_plan.builds[0].behaviors
    )
    assert any(b.kind is PptxBehaviorKind.MOTION for b in pptx_plan.builds[0].behaviors)


def test_hidden_view_preserves_layout_and_anchors_while_building(compiler, tmp_path):
    from pptx import Presentation

    from deckkit.annotations import Anchor, Annotated, Label
    from deckkit.backends import pptx, svg
    from deckkit.drawables import DrawableText

    @dataclass(frozen=True)
    class Reveal(Slide):
        def timeline(self):
            return SlideTimeline.advance_through(State(show=False), State(show=True))

        def body(self, context):
            return Annotated(
                VStack(
                    Text("Reveal").key("reveal").hidden(when=not context.state["show"]),
                    Text("Neighbor").key("neighbor"),
                ),
                Label(Anchor("reveal"), Text("Label").key("label"), visible=True),
            )

    compiled = compiler.compile_slide(Reveal())
    before, after = compiled.states
    scope = {
        node.text: node.bounds
        for node in before.drawable.walk()
        if isinstance(node, DrawableText)
    }
    assert set(scope) == {"Neighbor", "Label"}
    assert {
        node.text: node.bounds
        for node in after.drawable.walk()
        if isinstance(node, DrawableText) and node.text != "Reveal"
    } == scope
    assert ">Reveal<" not in svg.render(before.drawable)
    assert ">Reveal<" in svg.render(after.drawable)
    (effect,) = compiled.animation.builds[0].effects
    assert effect.kind is EffectKind.INSERT
    assert "key:reveal:" in effect.identity
    output = tmp_path / "hidden.pptx"
    pptx.render(CompiledDeck((compiled,)), output)
    slide = Presentation(output).slides[0]
    target = next(shape for shape in slide.shapes if shape.text == "Reveal")
    assert slide.element.xpath(
        f'.//p:cTn[@presetClass="entr"]//p:spTgt[@spid="{target.shape_id}"]'
    )


def test_timed_build_lowers_to_after_previous(compiler):
    sequence = compiler.compile_slide(
        ReflowExample(
            SlideTimeline(
                State(show_b=True),
                (TimelineStep(State(show_b=False), trigger=AfterPrevious(delay=1.25)),),
            )
        ),
    )
    build = plan_slide(sequence).builds[0]
    assert build.trigger is PptxTrigger.AFTER_PREVIOUS
    assert build.delay_ms == 1250


@pytest.mark.parametrize("finish", [True, False])
def test_view_local_sequence_reuses_endpoint_and_supports_temporary_slots(
    compiler, tmp_path, finish
):
    from pptx import Presentation

    from deckkit.backends import pptx

    class LocalReveal(Slide, BuildAnimatedView[bool]):
        def timeline(self):
            return SlideTimeline.advance_through(State(show=False), State(show=True))

        def build_state(self, context):
            return context.state["show"]

        def animate_build(self, change: BuildChange[bool], context):
            if not change.after:
                return None
            steps = (
                LocalStep(
                    (
                        SetSlot("message", Endpoint.AFTER),
                        SetSlot("notice", "Preview"),
                    )
                ),
                LocalStep(
                    (
                        SetSlot("message", Endpoint.HIDDEN),
                        SetSlot("notice", Endpoint.AFTER),
                    ),
                    AfterPrevious(0.1),
                ),
            )
            if finish:
                steps += (
                    LocalStep((SetSlot("message", Endpoint.AFTER),), WithPrevious(0.1)),
                )
            return LocalAnimation(steps)

        def body(self, context):
            return VStack(
                BuildSlot("message", "Ready").hidden(when=not context.state["show"]),
                BuildSlot("notice", Text("Preview")).hidden(),
            )

    if not finish:
        with pytest.raises(ValueError, match="must finish at its authored endpoint"):
            compiler.compile_slide(LocalReveal())
        return

    compiled = compiler.compile_slide(LocalReveal())
    output = tmp_path / "local-build.pptx"
    pptx.render(CompiledDeck((compiled,)), output)
    slide = Presentation(output).slides[0]
    assert len([shape for shape in slide.shapes if shape.text == "Ready"]) == 2
    notice = next(shape for shape in slide.shapes if shape.text == "Preview")
    assert (
        len(
            slide.element.xpath(
                f'.//p:set/p:cBhvr/p:tgtEl/p:spTgt[@spid="{notice.shape_id}"]'
            )
        )
        == 2
    )


@pytest.mark.parametrize("grouped", [True, False])
def test_visible_slot_replaces_its_content_in_a_moving_view(
    compiler, tmp_path, grouped
):
    from pptx import Presentation

    from deckkit.backends import pptx
    from deckkit.geometry import RelativePoint
    from deckkit.views.composite_view import CompositeView

    interim = Text("Working").frame(width=pt(130), alignment=RelativePoint.top_left)
    interim = interim.grouped("Counter") if grouped else interim.named("Counter")

    class MovingLabel(CompositeView, BuildAnimatedView[bool]):
        def build_state(self, context):
            return context.state["moved"]

        def animate_build(self, change, context):
            if not change.after:
                return None
            return LocalAnimation(
                (
                    LocalStep((SetSlot("label", interim),)),
                    LocalStep((SetSlot("label", Endpoint.AFTER),), WithPrevious(0.3)),
                )
            )

        def body(self, context):
            return (
                BuildSlot(
                    "label",
                    Text("Done" if context.state["moved"] else "Ready").frame(
                        width=pt(160), height=pt(32), alignment=RelativePoint.top_left
                    ),
                )
                .offset(x=pt(48 if context.state["moved"] else 0))
                .animation(Animation.smooth(0.4))
            )

    class MovingSlide(Slide):
        def timeline(self):
            return SlideTimeline.advance_through(State(moved=False), State(moved=True))

        def body(self, context):
            return (
                MovingLabel()
                .link_to("b" if context.state["moved"] else "a")
                .offset(y=pt(108 if context.state["moved"] else 0))
                .animation(Animation.smooth(0.6))
            )

    compiled = compiler.compile_slide(MovingSlide())
    output = tmp_path / "moving-label.pptx"
    pptx.render(
        CompiledDeck(
            (
                compiled,
                compiler.compile_slide(Slide("a").key("a")),
                compiler.compile_slide(Slide("b").key("b")),
            )
        ),
        output,
    )
    slide, a, b = Presentation(output).slides
    (outer,) = slide.shapes
    (group,) = outer.shapes
    from deckkit.backends._pptx_drawing import walk_shapes

    leaves = [s for s in walk_shapes(group.shapes) if not hasattr(s, "shapes")]
    assert {s.text: s.click_action.target_slide for s in leaves} == {
        "Ready": a,
        "Working": b,
        "Done": b,
    }
    temporary = next(s for s in group.shapes if s.name == "Counter · Build 1")
    assert hasattr(temporary, "shapes") is grouped
    assert len({(shape.left, shape.top) for shape in group.shapes}) == 1
    for container, path, duration in (
        (outer, "M 0 0 L 0 0.2 E", "600"),
        (group, "M 0 0 L 0.05 0 E", "400"),
    ):
        motion = slide.element.xpath(
            f'.//p:animMotion[.//p:spTgt[@spid="{container.shape_id}"]]'
        )
        assert [element.get("path") for element in motion] == [path]
        assert slide.element.xpath(
            f'.//p:animMotion[.//p:spTgt[@spid="{container.shape_id}"]]/p:cBhvr/p:cTn/@dur'
        ) == [duration]


def test_pptx_automatic_builds_share_click_rewind_boundary(compiler, tmp_path):
    from pptx import Presentation

    from deckkit.backends import pptx
    from deckkit.views import ZStack

    transitions = {
        name: replace(
            Transition.fade(duration), animation=Animation.smooth(duration, delay=delay)
        )
        for name, duration, delay in (
            ("long", 0.4, 0.2),
            ("short", 0.1, 0.3),
            ("parallel", 0.25, 0.05),
        )
    }

    @dataclass(frozen=True)
    class AutomaticBuilds(Slide):
        def timeline(self):
            return SlideTimeline(
                State(shown=0),
                (
                    TimelineStep(State(shown=1), WithPrevious(delay=0.025)),
                    TimelineStep(State(shown=2), AfterPrevious(delay=0.075)),
                    TimelineStep(State(shown=4)),
                    TimelineStep(State(shown=5), AfterPrevious(delay=0.04)),
                    TimelineStep(State(shown=6), WithPrevious(delay=0.1)),
                    TimelineStep(State(shown=7), AfterPrevious(delay=0.02)),
                    TimelineStep(State(shown=6)),
                ),
            )

        def body(self, context):
            names = ("intro", "ready", "long", "short", "after", "parallel", "tail")
            return ZStack(
                *[
                    Text(name)
                    .frame(width=pt(120), height=pt(40))
                    .key(name)
                    .transition(transitions.get(name, Transition.appear()))
                    for name in names[: context.state["shown"]]
                ]
            )

    output = tmp_path / "click-groups.pptx"
    pptx.render(CompiledDeck((compiler.compile_slide(AutomaticBuilds()),)), output)
    slide = Presentation(output).slides[0]
    xpath = slide.element.xpath
    main = './/p:cTn[@nodeType="mainSeq"]'
    clicks = main + "/p:childTnLst/p:par"
    groups = "/p:cTn/p:childTnLst/p:par"
    assert len(xpath(clicks)) == 3
    assert xpath(clicks + "/p:cTn/p:stCondLst/p:cond[1]/@delay") == ["indefinite"] * 3
    assert xpath(
        clicks + '[1]/p:cTn/p:stCondLst/p:cond[@evt="onBegin"]/p:tn/@val'
    ) == xpath(main + "/@id")
    assert not xpath(clicks + "[position() > 1]/p:cTn/p:stCondLst/p:cond[@evt]")
    assert xpath(clicks + "[1]" + groups + "/p:cTn/p:stCondLst/p:cond/@delay") == [
        "25",
        "101",
    ]

    click_groups = clicks + "[2]" + groups
    assert xpath(click_groups + "/p:cTn/p:stCondLst/p:cond/@delay") == [
        "0",
        "640",
        "1060",
    ]
    effects = click_groups + groups + "/p:cTn"
    assert xpath(effects + "/@nodeType") == [
        "clickEffect",
        "withEffect",
        "afterEffect",
        "withEffect",
        "afterEffect",
    ]
    assert xpath(effects + "/p:stCondLst/p:cond/@delay") == [
        "200",
        "300",
        "0",
        "150",
        "0",
    ]

    tail = next(shape for shape in slide.shapes if shape.text == "tail")
    tail_target = f'.//p:spTgt[@spid="{tail.shape_id}"]'
    assert xpath(effects + f"[{tail_target}]/@grpId") == ["0"]
    final_click = clicks + "[3]" + groups + groups + "/p:cTn"
    assert xpath(final_click + f"[{tail_target}]/@grpId") == ["1"]
    assert xpath(final_click + "/p:stCondLst/p:cond/@delay") == ["0"]


def test_unanimated_reflow_is_explicitly_discrete(compiler):
    sequence = compiler.compile_slide(
        UnanimatedReflowExample(
            SlideTimeline.advance_through(State(show_b=True), State(show_b=False))
        )
    )
    plan = plan_slide(sequence)
    move = next(
        behavior
        for behavior in plan.builds[0].behaviors
        if "key:c:" in behavior.identity
    )
    assert move.kind is PptxBehaviorKind.DISCRETE


def test_pptx_sequence_contains_union_shapes_and_native_timing(compiler, tmp_path):
    from deckkit.backends import pptx

    sequence = compiler.compile_slide(
        ReflowExample(
            SlideTimeline.advance_through(State(show_b=True), State(show_b=False))
        )
    )
    output = tmp_path / "animated.pptx"
    pptx.render(CompiledDeck((sequence,)), output, shape_names="identity")

    with ZipFile(output) as archive:
        slide = archive.read("ppt/slides/slide1.xml").decode()
    assert "<p:timing>" in slide
    assert 'nodeType="clickEffect"' in slide
    assert '<p:animEffect transition="out" filter="fade">' in slide
    assert "<p:animMotion" in slide
    assert 'presetID="42" presetClass="path"' in slide
    assert 'pathEditMode="relative" ptsTypes=""' in slide
    assert "key:b:" in slide
    assert 'presetID="10" presetClass="exit" presetSubtype="0"' in slide
    assert 'evt="onPrev"' in slide and 'evt="onNext"' in slide
    assert "<p:bldLst><p:bldP" in slide


@pytest.mark.parametrize(
    "animation",
    [Animation.discrete(), Animation.smooth(fallback=FallbackPolicy.CROSSFADE)],
)
@pytest.mark.parametrize("insert", [False, True])
def test_pptx_chains_motion_from_each_emitted_shape_origin(
    compiler, tmp_path, animation, insert
):
    from pptx import Presentation
    from pptx.oxml.ns import qn

    from deckkit.backends import pptx
    from deckkit.theme import Color

    class MovingShape(Slide):
        def timeline(self):
            states = (
                State(x=48),
                State(x=144),
                State(x=336),
                State(x=480, changed=True),
                State(x=576, changed=True),
                State(x=384, changed=True),
            )
            return SlideTimeline.advance_through(
                *((State(), *states) if insert else states)
            )

        def body(self, context):
            x = context.state.get("x")
            if x is None:
                return VStack()
            fill = Color("#000000" if context.state.get("changed") else "#FFFFFF")
            return (
                Rectangle(fill=fill)
                .frame(width=pt(10), height=pt(10))
                .offset(x=pt(x), y=pt(x * 9 / 16))
                .key("marker")
                .animation(animation)
            )

    output = tmp_path / "chained.pptx"
    pptx.render(CompiledDeck((compiler.compile_slide(MovingShape()),)), output)
    slide = Presentation(output).slides[0]
    paths = slide.element.xpath(".//p:animMotion")
    targets = [path.find(".//" + qn("p:spTgt")).get("spid") for path in paths]
    assert [path.get("path") for path in paths] == [
        "M 0 0 L 0.1 0.1 E",
        "M 0.1 0.1 L 0.3 0.3 E",
        "M 0 0 L 0.1 0.1 E",
        "M 0.1 0.1 L -0.1 -0.1 E",
    ]
    assert targets[0] == targets[1]
    assert targets[2] == targets[3]
    assert targets[0] != targets[2]


@pytest.mark.parametrize("initial", [None, "before"])
def test_pptx_builds_keep_highlighted_code_and_backgrounds_together(
    compiler, tmp_path, initial
):
    from pptx import Presentation

    from deckkit.backends import pptx
    from deckkit.theme import Color
    from deckkit.views import Code, CodeLine, CodeSpan, ZStack

    @dataclass(frozen=True)
    class HighlightedBuilds(Slide):
        def timeline(self):
            return SlideTimeline.advance_through(
                State(value=initial),
                State(value="first"),
                State(value="second"),
                State(value=None),
            )

        def body(self, context):
            value = context.state["value"]
            listing = (
                Code(
                    CodeLine(
                        CodeSpan("print", token="keyword"),
                        "(",
                        CodeSpan(value, style=SpanStyle(background=Color("#AAFFAA"))),
                        ")",
                        background_style=Color("#FFFFAA"),
                    ),
                    language="python",
                ).key("listing")
                if value is not None
                else None
            )
            return ZStack(listing, Text("Foreground").key("foreground"))

    compiled = compiler.compile_slide(HighlightedBuilds())
    output = tmp_path / "highlighted-builds.pptx"
    pptx.render(CompiledDeck((compiled,)), output)

    slide = Presentation(output).slides[0]
    shapes = list(slide.shapes)
    assert shapes.pop().text == "Foreground"
    versions = ["first", "second"] if initial is None else [initial, "first", "second"]
    assert len(shapes) == 3 * len(versions)
    for index, value in enumerate(versions):
        line_background, run_background, text = shapes[index * 3 : index * 3 + 3]
        assert str(line_background.fill.fore_color.rgb) == "FFFFAA"
        assert str(run_background.fill.fore_color.rgb) == "AAFFAA"
        assert [run.text for run in text.text_frame.paragraphs[0].runs] == [
            "print",
            f"({value})",
        ]
        expected = ["exit"] if index == 0 and initial is not None else ["entr", "exit"]
        for shape in (line_background, run_background, text):
            effects = slide.element.xpath(
                f'.//p:cTn[@presetClass][.//p:spTgt[@spid="{shape.shape_id}"]]'
            )
            assert [effect.get("presetClass") for effect in effects] == expected


def test_pptx_ignores_empty_groups_during_builds(compiler, tmp_path):
    from pptx import Presentation

    from deckkit.backends import pptx

    @dataclass(frozen=True)
    class EmptyStacks(Slide):
        def timeline(self):
            return SlideTimeline.advance_through(State(first=True), State(first=False))

        def body(self, context):
            return VStack(
                Text("Visible"),
                VStack().key("first" if context.state["first"] else "second"),
            )

    compiled = compiler.compile_slide(EmptyStacks())
    assert not compiled.animation.builds[0].effects
    output = tmp_path / "empty-stacks.pptx"
    pptx.render(CompiledDeck((compiled,)), output)
    assert [shape.text for shape in Presentation(output).slides[0].shapes] == [
        "Visible"
    ]


def test_pptx_enter_and_exit_get_distinct_groups(compiler, tmp_path):
    from pptx import Presentation

    from deckkit.backends import pptx

    @dataclass(frozen=True)
    class EnterThenExit(Slide):
        def timeline(self):
            return SlideTimeline.advance_through(
                State(show=False), State(show=True), State(show=False)
            )

        def body(self, context):
            return VStack(
                Text("Static"),
                Text("Transient") if context.state["show"] else None,
                Rectangle().frame(width=pt(10), height=pt(10))
                if context.state["show"]
                else None,
            )

    output = tmp_path / "enter-then-exit.pptx"
    pptx.render(CompiledDeck((compiler.compile_slide(EnterThenExit()),)), output)
    slide = Presentation(output).slides[0]
    static, text, rectangle = slide.shapes
    for shape in (text, rectangle):
        groups = slide.element.xpath(
            f'.//p:cTn[@grpId][.//p:spTgt[@spid="{shape.shape_id}"]]'
        )
        assert [group.get("grpId") for group in groups] == ["0", "1"]
        assert [group.get("presetClass") for group in groups] == ["entr", "exit"]
    builds = slide.element.xpath(".//p:bldLst/p:bldP")
    assert [(build.get("spid"), build.get("grpId")) for build in builds] == [
        (str(text.shape_id), "0"),
        (str(text.shape_id), "1"),
    ]
    assert static.text == "Static"


@pytest.mark.parametrize("animation", [Animation.smooth(), Animation.discrete()])
def test_pptx_motion_keeps_one_shape_despite_size_roundoff(
    compiler, tmp_path, animation
):
    from pptx import Presentation

    from deckkit.backends import pptx

    class MovingSlide(Slide):
        def timeline(self):
            return SlideTimeline.advance_through(State(moved=False), State(moved=True))

        def body(self, context):
            moved = context.state["moved"]
            height = pt((0.1 + 0.2) * 100 if moved else 30)
            return (
                Rectangle()
                .frame(width=pt(100), height=height)
                .offset(x=pt(40 if moved else 0))
                .animation(animation)
            )

    output = tmp_path / "motion.pptx"
    pptx.render(CompiledDeck((compiler.compile_slide(MovingSlide()),)), output)
    slide = Presentation(output).slides[0]
    assert len(slide.shapes) == 1
    assert len(slide.element.xpath(".//p:animMotion")) == 1


def test_pptx_discrete_resize_replaces_shape(compiler, tmp_path):
    from deckkit.backends import pptx

    @dataclass(frozen=True)
    class ResizingSlide(Slide):
        def timeline(self):
            return SlideTimeline.advance_through(State(width=100), State(width=200))

        def body(self, context):
            return (
                Rectangle()
                .key("box")
                .frame(width=pt(context.state["width"]), height=pt(40))
                .animation(Animation.smooth(fallback=FallbackPolicy.DISCRETE))
            )

    compiled = compiler.compile_slide(ResizingSlide())
    (behavior,) = plan_slide(compiled).builds[0].behaviors
    assert behavior.kind is PptxBehaviorKind.DISCRETE and behavior.duration_ms == 0
    output = tmp_path / "resizing.pptx"
    pptx.render(CompiledDeck((compiled,)), output, shape_names="identity")

    with ZipFile(output) as archive:
        slide = archive.read("ppt/slides/slide1.xml").decode()
    assert "key:box:" in slide
    assert "#build-1" in slide
    assert "<p:animScale>" not in slide
    assert slide.count('presetID="1"') == 2
    assert 'filter="fade"' not in slide


def test_pptx_motion_and_exit_target_the_resized_shape(compiler, tmp_path):
    from pptx import Presentation
    from pptx.oxml.ns import qn

    from deckkit.backends import pptx

    class MovingBox(Slide):
        def timeline(self):
            return SlideTimeline.advance_through(
                State(x=0, width=40),
                State(x=96, width=80),
                State(x=192, width=80),
                State(),
            )

        def body(self, context):
            if context.state.get("x") is None:
                return VStack()
            return (
                Rectangle()
                .frame(width=pt(context.state["width"]), height=pt(20))
                .offset(x=pt(context.state["x"]))
                .key("box")
                .animation(Animation.discrete())
            )

    output = tmp_path / "resize-move-exit.pptx"
    pptx.render(CompiledDeck((compiler.compile_slide(MovingBox()),)), output)
    slide = Presentation(output).slides[0]
    original, resized = (str(shape.shape_id) for shape in slide.shapes)
    (motion,) = slide.element.xpath(".//p:animMotion")
    assert motion.find(".//" + qn("p:spTgt")).get("spid") == resized
    assert motion.get("path") == "M 0 0 L 0.1 0 E"
    visibility = [
        (
            effect.find(".//" + qn("p:spTgt")).get("spid"),
            effect.find(".//" + qn("p:strVal")).get("val"),
        )
        for effect in slide.element.xpath(".//p:set")
    ]
    assert visibility == [
        (original, "hidden"),
        (resized, "visible"),
        (resized, "hidden"),
    ]


def test_results_slide_only_fades_in_the_metrics(gallery_compiler):
    from examples.api_sketch import ResultsSlide

    compiled = gallery_compiler.compile_slide(ResultsSlide())
    (build,) = compiled.animation.builds
    assert [effect.after.drawable.text for effect in build.effects] == [
        "2.7×",
        "Throughput",
        "+170",
        "Modules per minute",
    ]
    assert all(
        behavior.kind is PptxBehaviorKind.FADE_IN
        for behavior in plan_slide(compiled).builds[0].behaviors
    )


def test_results_slide_resizes_chart_discretely(gallery_compiler):
    from deckkit.drawables import DrawableRectangle, DrawableText
    from examples.api_sketch import ResultsSlide

    compiled = gallery_compiler.compile_slide(ResultsSlide(reflow=True))
    planned = plan_slide(compiled)
    pairs = tuple(
        zip(compiled.animation.builds[0].effects, planned.builds[0].behaviors)
    )

    chart_rectangle = next(
        behavior
        for effect, behavior in pairs
        if effect.before is not None
        and isinstance(effect.before.drawable, DrawableRectangle)
    )
    chart_label = next(
        behavior
        for effect, behavior in pairs
        if effect.before is not None
        and isinstance(effect.before.drawable, DrawableText)
    )
    assert chart_rectangle.kind is PptxBehaviorKind.DISCRETE
    assert chart_label.kind is PptxBehaviorKind.MOTION
    assert not planned.diagnostics


def test_pptx_replacement_background_stays_below_unchanged_label(
    gallery_compiler, tmp_path
):
    from lxml import etree

    from deckkit.backends import pptx
    from examples.api_sketch import ResultsSlide

    compiled = gallery_compiler.compile_slide(ResultsSlide(reflow=True))
    output = tmp_path / "results.pptx"
    pptx.render(CompiledDeck((compiled,)), output, shape_names="identity")

    with ZipFile(output) as archive:
        root = etree.fromstring(archive.read("ppt/slides/slide1.xml"))

    namespaces = {
        "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
        "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    }
    shapes = root.xpath("./p:cSld/p:spTree/p:sp", namespaces=namespaces)
    replacement_index = next(
        index
        for index, shape in enumerate(shapes)
        if "#build-1"
        in shape.xpath("string(p:nvSpPr/p:cNvPr/@name)", namespaces=namespaces)
        and not shape.xpath(".//a:t", namespaces=namespaces)
    )
    label_index = next(
        index
        for index, shape in enumerate(shapes)
        if shape.xpath("string(.//a:t)", namespaces=namespaces)
        == "Compilation throughput"
    )
    assert replacement_index < label_index


def test_animation_boundary_stops_ancestor_animation(compiler):
    @dataclass(frozen=True)
    class BoundaryExample(Slide):
        def timeline(self):
            return SlideTimeline.advance_through(
                State(show_b=True), State(show_b=False)
            )

        def body(self, context):
            return VStack(
                VStack(
                    Text("B").key("b") if context.state.get("show_b", True) else None,
                    Text("C").key("c"),
                ).animation_boundary()
            ).animation(Animation.smooth())

    sequence = compiler.compile_slide(BoundaryExample())
    move = next(
        e for e in sequence.animation.builds[0].effects if "key:c:" in e.identity
    )
    assert move.animation == Animation.discrete()


def test_default_fallback_rejects_unsupported_content_change(compiler):
    @dataclass(frozen=True)
    class ChangingText(Slide):
        def timeline(self):
            return SlideTimeline.advance_through(
                State(text="Before"), State(text="After")
            )

        def body(self, context):
            return Text(context.state["text"]).key("text").animation(Animation.smooth())

    sequence = compiler.compile_slide(ChangingText())
    try:
        plan_slide(sequence)
    except PptxLoweringError as error:
        assert "Visual content changed" in str(error)
    else:
        raise AssertionError("unsupported content change should fail")


def test_keyed_previews_keep_their_own_animation_slot(compiler, tmp_path):
    from pptx import Presentation

    from deckkit.animation._playback import Playback
    from deckkit.backends import pptx
    from deckkit.drawables import DrawableText

    class Reveal(Slide, BuildAnimatedView[int]):
        def timeline(self):
            return SlideTimeline.steps(2)

        def build_state(self, context):
            return context.state["step"]

        def body(self, context):
            return VStack(BuildSlot("a", "First"), BuildSlot("b", "Second"))

        def animate_build(self, change, context):
            return LocalAnimation(
                (
                    LocalStep(
                        (
                            SetSlot("a", Text("Left").key("tmp")),
                            SetSlot("b", Text("Right").key("tmp")),
                        )
                    ),
                    LocalStep(
                        (SetSlot("a", Endpoint.AFTER), SetSlot("b", Endpoint.AFTER)),
                        AfterPrevious(0.3),
                    ),
                )
            )

    compiled = compiler.compile_slide(Reveal())
    frame = Playback(compiled, 100).frame(200)
    assert [
        node.text for node in frame.drawable.walk() if isinstance(node, DrawableText)
    ] == ["Left", "Right"]
    output = tmp_path / "parallel.pptx"
    pptx.render(CompiledDeck((compiled,)), output)
    slide = Presentation(output).slides[0]
    previews = [s for s in slide.shapes if s.text in {"Left", "Right"}]
    assert len(previews) == 2
    for preview in previews:
        assert (
            len(
                slide.element.xpath(
                    f'.//p:set/p:cBhvr/p:tgtEl/p:spTgt[@spid="{preview.shape_id}"]'
                )
            )
            == 2
        )


def test_hidden_leaf_remains_visible_during_its_exit_fade(compiler):
    from deckkit.animation._playback import Playback
    from deckkit.drawables import DrawableText

    class Fade(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            return (
                Text("Label")
                .key("label")
                .transition(Transition.fade(0.3))
                .hidden(when=context.state["step"] == 1)
            )

    playback = Playback(compiler.compile_slide(Fade()), click_hold_ms=100)
    frame = playback.frame(200)
    (label,) = (n for n in frame.drawable.walk() if isinstance(n, DrawableText))
    assert frame.placements[label.identity].opacity == pytest.approx(20 / 27)
    assert not any(
        isinstance(n, DrawableText) for n in playback.frame(400).drawable.walk()
    )


@pytest.mark.parametrize("seconds", [float("nan"), float("inf"), -1, True])
@pytest.mark.parametrize(
    "make",
    [
        Animation.smooth,
        lambda seconds: Animation.discrete(delay=seconds),
        WithPrevious,
        AfterPrevious,
    ],
)
def test_timing_is_validated_at_declaration(make, seconds):
    with pytest.raises(TypeError if isinstance(seconds, bool) else ValueError):
        make(seconds)


def test_exiting_layers_retain_their_order_among_surviving_siblings(compiler):
    from deckkit.animation._playback import Playback
    from deckkit.drawables import DrawableText
    from deckkit.views import ZStack

    class Fade(Slide):
        def timeline(self):
            return SlideTimeline.steps(2)

        def body(self, context):
            return ZStack(
                *(
                    Text(letter).key(letter).transition(Transition.fade(0.4))
                    for letter in ("BD" if context.state["step"] else "ABCDE")
                )
            )

    playback = Playback(compiler.compile_slide(Fade()), 100)

    def order(t):
        return "".join(
            n.text
            for n in playback.frame(t).drawable.walk()
            if isinstance(n, DrawableText)
        )

    assert order(0) == order(300) == "ABCDE"
    assert order(500) == "BD"


def test_distinct_factory_classes_never_exchange_build_models(compiler):
    from deckkit.views import CompositeView

    changes = []

    def make_component(value):
        class Component(CompositeView, BuildAnimatedView[object]):
            def body(self, context):
                return Text(str(value))

            def build_state(self, context):
                return value

            def animate_build(self, change, context):
                changes.append((change.before, change.after))

        return Component

    first, second = make_component("first"), make_component(2)

    class Replacement(Slide):
        def timeline(self):
            return SlideTimeline.steps(3)

        def body(self, context):
            component = (first, second, first)[context.state["step"]]
            return component().key("metric").transition(Transition.fade())

    slide = compiler.compile_slide(Replacement())
    assert changes == [("first", None), (None, 2), (2, None), (None, "first")]
    for build in slide.animation.builds:
        assert {e.kind for e in build.effects} == {EffectKind.INSERT, EffectKind.REMOVE}
        assert len({e.identity for e in build.effects}) == 2
    assert slide.states[0].drawable == slide.states[2].drawable


@pytest.mark.parametrize("destination", ["A", "C"])
def test_pending_replacement_cannot_overwrite_a_later_build(
    compiler, tmp_path, destination
):
    from pptx import Presentation

    from deckkit.animation._playback import Playback
    from deckkit.backends import pptx
    from deckkit.drawables import DrawableText

    class Status(Slide):
        def timeline(self):
            return SlideTimeline(
                State(text="A"),
                (
                    TimelineStep(
                        State(text="B"), animation=Animation.discrete(delay=0.5)
                    ),
                    TimelineStep(
                        State(text=destination),
                        WithPrevious(0.1),
                        Animation.discrete(delay=0.05),
                    ),
                ),
            )

        def body(self, context):
            return Text(context.state["text"]).key("status")

    slide = compiler.compile_slide(Status())
    playback = Playback(slide, 100)

    def texts(ms):
        return [
            n.text
            for n in playback.frame(ms).drawable.walk()
            if isinstance(n, DrawableText)
        ]

    assert texts(240) == ["A"]
    assert texts(250) == texts(600) == [destination]
    assert not plan_slide(slide).builds[0].behaviors
    path = tmp_path / "status.pptx"
    pptx.render(CompiledDeck((slide,)), path)
    page = Presentation(path).slides[0]
    assert [s.text for s in page.shapes] == (
        ["A"] if destination == "A" else ["A", "C"]
    )
    if destination != "A":
        assert page.element.xpath(".//p:cTn[@grpId]/p:stCondLst/p:cond/@delay") == [
            "150",
            "150",
        ]


def test_active_effect_cannot_be_interrupted_by_another_build_on_same_target(compiler):
    from deckkit.animation._playback import Playback

    class Moving(Slide):
        def timeline(self):
            return SlideTimeline(
                State(x=0),
                (
                    TimelineStep(State(x=10), animation=Animation.smooth(0.4)),
                    TimelineStep(State(x=20), WithPrevious(0.1)),
                ),
            )

        def body(self, context):
            return Text("Hello").key("label").offset(x=pt(context.state["x"]))

    slide = compiler.compile_slide(Moving())
    with pytest.raises(
        PptxLoweringError, match="Overlapping animations.*label.*steps 1 and 2"
    ):
        plan_slide(slide)
    with pytest.raises(
        ValueError, match="Overlapping animations.*label.*steps 1 and 2"
    ):
        Playback(slide, 100)


@pytest.mark.parametrize("fallback", [FallbackPolicy.DISCRETE, FallbackPolicy.ERROR])
def test_after_previous_uses_duration_of_resolved_move(compiler, fallback):
    from deckkit.animation._playback import Playback

    class Status(Slide):
        def timeline(self):
            return SlideTimeline(
                State(text="Ready", x=0),
                (
                    TimelineStep(
                        State(text="Wait", x=0), animation=Animation.discrete(delay=0.5)
                    ),
                    TimelineStep(
                        State(text="Ready", x=120),
                        WithPrevious(0.1),
                        Animation.linear(0.8, fallback=fallback),
                    ),
                    TimelineStep(
                        State(text="Ready", x=120, done=True), AfterPrevious(0.1)
                    ),
                ),
            )

        def body(self, context):
            return VStack(
                Text(context.state["text"])
                .key("status")
                .offset(x=pt(context.state["x"])),
                Text("Done")
                .key("done")
                .hidden(when=not context.state.get("done", False)),
            )

    slide = compiler.compile_slide(Status())
    first, move, done = plan_slide(slide).builds
    assert not first.behaviors
    assert move.behaviors[0].kind is PptxBehaviorKind.MOTION
    assert done.start_ms == 1000
    playback = Playback(slide, 100)
    assert playback.starts == [0, 100, 200, 1100]
    assert playback.ends[-2] == 1000
