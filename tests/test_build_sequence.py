import pytest

from deckkit.animation import (
    AfterPrevious,
    Animation,
    Build,
    BuildSequence,
    OnAdvance,
    SlideTimeline,
    TimelineStep,
    WithPrevious,
)
from deckkit.drawables import DrawableText
from deckkit.views import Slide, State, Text, VStack


def test_build_positions_are_immutable_and_follow_declaration_order():
    sequence = BuildSequence("source", "match", "apply")
    start, match, end = sequence
    assert sequence.names == ("source", "match", "apply")
    assert len(sequence) == 3 and sequence.advances == 2
    assert match == sequence.at("match")
    assert match.is_one_of("apply", "match")
    assert start.before("match") and not match.before("match")
    assert (
        not start.reached("match") and match.reached("match") and end.reached("match")
    )
    assert end.after("match") and not match.after("match")
    assert sequence.at("source").index == 0
    assert BuildSequence("opening").advances == 0
    with pytest.raises(AttributeError):
        match.index = 2


def test_build_sequence_rejects_ambiguous_and_unknown_names():
    with pytest.raises(ValueError, match="opening"):
        BuildSequence()
    for name in ("", " ", " end"):
        with pytest.raises(ValueError, match="nonempty"):
            BuildSequence(name)
    with pytest.raises(TypeError, match="strings"):
        BuildSequence(1)
    with pytest.raises(ValueError, match="Duplicate.*'start'"):
        BuildSequence("start", "end", "start")
    sequence = BuildSequence("start")
    with pytest.raises(IndexError, match="index"):
        Build(sequence, -1)
    with pytest.raises(ValueError, match="Unknown.*'typo'"):
        sequence.at("typo")
    with pytest.raises(ValueError, match="Unknown.*'typo'"):
        sequence.at("start").is_one_of("start", "typo")


def test_named_positions_work_with_an_independent_numbered_timeline():
    sequence = BuildSequence("source", "match", "apply")
    timeline = SlideTimeline.steps(3)
    states = (timeline.initial, *(step.state for step in timeline.subsequent))
    assert [sequence.current(state) for state in states] == list(sequence)
    assert sequence[1] == sequence.at("match")
    assert sequence.current(State(step=1, build="unrelated")) == sequence[1]
    assert BuildSequence("a", "b").current(states[1]).name == "b"


def test_step_lookup_rejects_missing_invalid_and_out_of_range_positions():
    sequence = BuildSequence("source", "match")
    with pytest.raises(KeyError, match="step"):
        sequence.current(State())
    for invalid in (True, 1.0, "1", None):
        with pytest.raises(TypeError, match="integer"):
            sequence.current(State(step=invalid))
    for index in (-1, 2):
        with pytest.raises(IndexError, match="index"):
            sequence[index]
        with pytest.raises(IndexError, match="index"):
            sequence.current(State(step=index))


def test_compiler_accepts_only_a_materialized_timeline(compiler):
    class Unconverted(Slide):
        def timeline(self):
            return BuildSequence("first", "second")

    with pytest.raises(TypeError, match="must return SlideTimeline"):
        compiler.compile_slide(Unconverted("hello"))


@pytest.mark.parametrize("use_named_timeline", [True, False])
def test_named_builds_compile_as_snapshots_and_preserve_shared_inputs(
    compiler, use_named_timeline
):
    sequence = BuildSequence("start", "answer", "detail")

    class Question(Slide):
        def timeline(self):
            if use_named_timeline:
                return sequence.timeline()
            return SlideTimeline.steps(len(sequence))

        def body(self, context):
            build = sequence.current(context.state)
            assert context.state["build"] == "other"
            assert context.state["step"] == build.index
            return VStack(
                Text(context.state["question"]),
                Text(build.name).hidden(when=build.before("answer")),
            )

    timeline = sequence.timeline()
    assert isinstance(timeline, SlideTimeline)
    assert timeline == SlideTimeline.steps(len(sequence))
    assert all(isinstance(s.trigger, OnAdvance) for s in timeline.subsequent)
    compiled = compiler.compile_slide(
        Question(), State(question="Why?", step=99, build="other")
    )
    assert [
        [n.text for n in s.drawable.walk() if isinstance(n, DrawableText)]
        for s in compiled.states
    ] == [["Why?"], ["Why?", "answer"], ["Why?", "detail"]]
    assert len(compiled.animation.builds) == sequence.advances


def test_build_is_an_ordinary_state_key_in_every_phase():
    sequence = BuildSequence(
        "start",
        "answer",
        initial=State(build="source"),
        steps={"answer": TimelineStep(State(build="binary"))},
    )
    timeline = sequence.timeline()
    assert dict(timeline.initial) == {"step": 0, "build": "source"}
    assert dict(timeline.subsequent[0].state) == {"step": 1, "build": "binary"}
    assert sequence.current(timeline.initial).name == "start"


def test_values_persist_by_sequence_order_not_call_or_evaluation_order():
    sequence = BuildSequence("initial", "match", "expand", "pause", "add", "end")

    def phase(build):
        return build.value(add=2, initial=0, expand=1)

    assert phase(sequence.at("pause")) == 1
    assert [phase(b) for b in sequence] == [0, 0, 1, 1, 2, 2]
    assert [phase(b) for b in BuildSequence("initial", "expand", "add")] == [0, 1, 2]
    assert sequence.at("end").value(initial="x", match=None) is None
    assert sequence.at("match").value(initial="x", match=False) is False
    changes = {"start": 0, "apply match": 4}
    assert BuildSequence(*changes).at("apply match").value(**changes) == 4


def test_values_validate_the_opening_phase_and_even_future_changes():
    sequence = BuildSequence("start", "middle", "end")
    with pytest.raises(ValueError, match="opening build 'start'"):
        sequence.at("end").value(middle="a")
    with pytest.raises(ValueError, match="Unknown build name 'typo'"):
        sequence.at("start").value(start=0, typo=1)


def test_named_timing_preserves_snapshots_triggers_and_animation(compiler):
    timing = Animation.discrete(delay=0.25)
    options = {
        "compare": TimelineStep(State(other=2), WithPrevious(0.1)),
        "explain": TimelineStep(State(note="because"), AfterPrevious(0.5), timing),
    }
    sequence = BuildSequence(
        "start",
        "answer",
        "explain",
        "compare",
        "end",
        initial=State(question="why"),
        steps=options,
    )
    options.clear()
    timeline = sequence.timeline()
    assert timeline.initial["question"] == "why"
    answer, explain, compare, end = timeline.subsequent
    assert "question" not in answer.state
    assert explain.animation == timing and explain.state["note"] == "because"
    assert compare.state["other"] == 2 and "note" not in compare.state
    assert end.state["step"] == 4 and sequence.current(end.state).name == "end"
    assert sequence.advances == 2

    class Demo(Slide):
        def timeline(self):
            return sequence.timeline()

        def body(self, context):
            return Text(sequence.current(context.state).name)

    compiled = compiler.compile_slide(Demo())
    assert [b.trigger for b in compiled.animation.builds] == [
        OnAdvance(),
        AfterPrevious(0.5),
        WithPrevious(0.1),
        OnAdvance(),
    ]


def test_named_timing_rejects_invalid_overrides():
    with pytest.raises(ValueError, match="opening phase"):
        BuildSequence("a", steps={"a": TimelineStep(State())})
    with pytest.raises(ValueError, match="Unknown build name"):
        BuildSequence("a", steps={"typo": TimelineStep(State())})
    with pytest.raises(TypeError, match="TimelineStep"):
        BuildSequence("a", "b", steps={"b": AfterPrevious()})
    with pytest.raises(ValueError, match="supplies"):
        BuildSequence("a", initial=State(step=2))
    with pytest.raises(ValueError, match="supplies"):
        BuildSequence("a", "b", steps={"b": TimelineStep(State(step=2))})
