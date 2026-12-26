import pytest

from deckkit.animation import (
    AfterPrevious,
    Animation,
    NamedStep,
    NamedSteps,
    OnAdvance,
    SlideTimeline,
    TimelineStep,
    WithPrevious,
)
from deckkit.drawables import DrawableText
from deckkit.views import Slide, State, Text, VStack


def test_named_steps_are_immutable_and_follow_declaration_order():
    steps = NamedSteps("source", "match", "apply")
    start, match, end = steps
    assert steps.names == ("source", "match", "apply")
    assert len(steps) == 3 and steps.timeline().advance_count == 2
    assert match.steps is steps
    assert match == steps.at("match")
    assert match.is_at("match") and not match.is_at("apply")
    assert match.is_at("apply", "match")
    assert start.before("match") and not match.before("match")
    assert (
        not start.reached("match") and match.reached("match") and end.reached("match")
    )
    assert end.after("match") and not match.after("match")
    assert steps.at("source").index == 0
    assert NamedSteps("opening").timeline().advance_count == 0
    with pytest.raises(AttributeError):
        match.index = 2


def test_named_steps_rejects_ambiguous_and_unknown_names():
    with pytest.raises(ValueError, match="opening"):
        NamedSteps()
    for name in ("", " ", " end"):
        with pytest.raises(ValueError, match="nonempty"):
            NamedSteps(name)
    with pytest.raises(TypeError, match="strings"):
        NamedSteps(1)
    with pytest.raises(ValueError, match="Duplicate.*'start'"):
        NamedSteps("start", "end", "start")
    steps = NamedSteps("start")
    with pytest.raises(IndexError, match="index"):
        NamedStep(steps, -1)
    with pytest.raises(ValueError, match="Unknown.*'typo'"):
        steps.at("typo")
    with pytest.raises(ValueError, match="Unknown.*'typo'"):
        steps.at("start").is_at("start", "typo")


def test_named_positions_work_with_an_independent_numbered_timeline():
    steps = NamedSteps("source", "match", "apply")
    timeline = SlideTimeline.steps(3)
    states = (timeline.initial, *(step.state for step in timeline.subsequent))
    assert [steps.current(state) for state in states] == list(steps)
    assert steps[1] == steps.at("match")
    assert steps.current(State(step=1, build="unrelated")) == steps[1]
    assert NamedSteps("a", "b").current(states[1]).name == "b"


def test_step_lookup_rejects_missing_invalid_and_out_of_range_positions():
    steps = NamedSteps("source", "match")
    with pytest.raises(KeyError, match="step"):
        steps.current(State())
    for invalid in (True, 1.0, "1", None):
        with pytest.raises(TypeError, match="integer"):
            steps.current(State(step=invalid))
    for index in (-1, 2):
        with pytest.raises(IndexError, match="index"):
            steps[index]
        with pytest.raises(IndexError, match="index"):
            steps.current(State(step=index))


def test_compiler_accepts_only_a_materialized_timeline(compiler):
    class Unconverted(Slide):
        def timeline(self):
            return NamedSteps("first", "second")

    with pytest.raises(TypeError, match="must return SlideTimeline"):
        compiler.compile_slide(Unconverted("hello"))


@pytest.mark.parametrize("use_named_timeline", [True, False])
def test_named_steps_compile_as_snapshots_and_preserve_shared_inputs(
    compiler, use_named_timeline
):
    steps = NamedSteps("start", "answer", "detail")

    class Question(Slide):
        def timeline(self):
            if use_named_timeline:
                return steps.timeline()
            return SlideTimeline.steps(len(steps))

        def body(self, context):
            step = steps.current(context.state)
            assert context.state["build"] == "other"
            assert context.state["step"] == step.index
            return VStack(
                Text(context.state["question"]),
                Text(step.name).hidden(when=step.before("answer")),
            )

    timeline = steps.timeline()
    assert isinstance(timeline, SlideTimeline)
    assert timeline == SlideTimeline.steps(len(steps))
    assert all(isinstance(s.trigger, OnAdvance) for s in timeline.subsequent)
    compiled = compiler.compile_slide(
        Question(), State(question="Why?", step=99, build="other")
    )
    assert [
        [n.text for n in s.drawable.walk() if isinstance(n, DrawableText)]
        for s in compiled.states
    ] == [["Why?"], ["Why?", "answer"], ["Why?", "detail"]]
    assert len(compiled.animation.builds) == timeline.advance_count


def test_build_is_an_ordinary_state_key_in_every_step():
    steps = NamedSteps("start", "answer")
    timeline = steps.timeline(
        initial=State(build="source"),
        overrides={"answer": TimelineStep(State(build="binary"))},
    )
    assert dict(timeline.initial) == {"step": 0, "build": "source"}
    assert dict(timeline.subsequent[0].state) == {"step": 1, "build": "binary"}
    assert steps.current(timeline.initial).name == "start"


def test_latest_uses_declaration_order_even_when_previewing_out_of_order():
    steps = NamedSteps("initial", "match", "expand", "pause", "add", "end")

    def count(step):
        return step.latest(add=2, initial=0, expand=1)

    assert count(steps.at("pause")) == 1
    assert [count(step) for step in steps] == [0, 0, 1, 1, 2, 2]
    assert [count(step) for step in NamedSteps("initial", "expand", "add")] == [0, 1, 2]
    assert steps.at("end").latest(initial="x", match=None) is None
    assert steps.at("match").latest(initial="x", match=False) is False
    changes = {"start": 0, "apply match": 4}
    assert NamedSteps(*changes).at("apply match").latest(**changes) == 4


def test_latest_validates_the_opening_step_and_even_future_changes():
    steps = NamedSteps("start", "middle", "end")
    with pytest.raises(ValueError, match="opening step 'start'"):
        steps.at("end").latest(middle="a")
    with pytest.raises(ValueError, match="Unknown step 'typo'"):
        steps.at("start").latest(start=0, typo=1)


def test_named_timing_preserves_snapshots_triggers_and_animation(compiler):
    timing = Animation.discrete(delay=0.25)
    options = {
        "compare": TimelineStep(State(other=2), WithPrevious(0.1)),
        "explain": TimelineStep(State(note="because"), AfterPrevious(0.5), timing),
    }
    steps = NamedSteps("start", "answer", "explain", "compare", "end")
    timeline = steps.timeline(initial=State(question="why"), overrides=options)
    options.clear()
    assert steps.timeline() == SlideTimeline.steps(5)
    assert timeline.initial["question"] == "why"
    answer, explain, compare, end = timeline.subsequent
    assert "question" not in answer.state
    assert explain.animation == timing and explain.state["note"] == "because"
    assert compare.state["other"] == 2 and "note" not in compare.state
    assert end.state["step"] == 4 and steps.current(end.state).name == "end"
    assert len(steps) == 5 and timeline.advance_count == 2

    class Demo(Slide):
        def timeline(self):
            return timeline

        def body(self, context):
            return Text(steps.current(context.state).name)

    compiled = compiler.compile_slide(Demo())
    assert [b.trigger for b in compiled.animation.builds] == [
        OnAdvance(),
        AfterPrevious(0.5),
        WithPrevious(0.1),
        OnAdvance(),
    ]


def test_named_timing_rejects_invalid_overrides():
    with pytest.raises(TypeError, match="overrides"):
        NamedSteps("a").timeline(overrides=[])
    with pytest.raises(ValueError, match="opening step"):
        NamedSteps("a").timeline(overrides={"a": TimelineStep(State())})
    with pytest.raises(ValueError, match="Unknown step"):
        NamedSteps("a").timeline(overrides={"typo": TimelineStep(State())})
    with pytest.raises(TypeError, match="TimelineStep"):
        NamedSteps("a", "b").timeline(overrides={"b": AfterPrevious()})
    with pytest.raises(ValueError, match="supplies"):
        NamedSteps("a").timeline(initial=State(step=2))
    with pytest.raises(ValueError, match="supplies"):
        NamedSteps("a", "b").timeline(overrides={"b": TimelineStep(State(step=2))})
