from enum import auto
from operator import ge, gt, le, lt

import pytest

from deckkit.animation import (
    AfterPrevious,
    Animation,
    OnAdvance,
    SlideTimeline,
    StepEnum,
    TimelineStep,
    WithPrevious,
)
from deckkit.drawables import DrawableText
from deckkit.views import Slide, State, Text, VStack


class Reveal(StepEnum):
    PROMPT = auto()
    RESULT = auto()
    EXPLAIN = auto()


class Version(StepEnum):
    SOURCE = "source"
    MATCH = "match"
    APPLY = "apply"

    @property
    def simplified(self):
        return self >= Version.APPLY


def test_indices_and_order_follow_declarations_independently_of_values():
    assert Version.SOURCE.value == "source"
    assert [s.index for s in Version] == [0, 1, 2]
    assert Version.SOURCE < Version.MATCH <= Version.APPLY
    assert Version.APPLY > Version.MATCH >= Version.SOURCE
    assert Version.MATCH <= Version.MATCH and Version.MATCH >= Version.MATCH
    assert not Version.MATCH.simplified and Version.APPLY.simplified
    assert sorted([Version.MATCH, Version.APPLY, Version.SOURCE]) == list(Version)
    assert Reveal.PROMPT.index == 0 and Reveal.PROMPT.value == 1
    assert Reveal.RESULT in (Reveal.PROMPT, Reveal.RESULT)


def test_position_lookups_do_not_iterate_over_the_enum(monkeypatch):
    def unexpected_iteration(cls):
        pytest.fail("Step order should already be known")

    monkeypatch.setattr(type(Reveal), "__iter__", unexpected_iteration)
    step = Reveal.current(State(step=1))
    assert step is Reveal.RESULT and step.index == 1
    assert Reveal.PROMPT < step < Reveal.EXPLAIN
    assert step.latest({Reveal.PROMPT: 1}) == 1
    assert Reveal.timeline() == SlideTimeline.steps(3)
    with pytest.raises(AttributeError):
        step.index = 0


def test_functional_enum_declarations_also_cache_positions_and_reject_aliases():
    Steps = StepEnum("Steps", ["A", "B"])
    assert Steps.current(State(step=1)) is Steps.B
    assert Steps.B.index == 1
    with pytest.raises(ValueError, match="duplicate"):
        StepEnum("Ambiguous", {"A": 1, "B": 1})


def test_from_values_keeps_data_separate_from_member_names():
    labels = [
        "timeline",
        "current",
        "index",
        "_private_",
        "__init__",
        "apply match",
        "v1.2",
    ]
    Walkthrough = StepEnum.from_values("Walkthrough", iter(labels))
    assert Walkthrough.__name__ == "Walkthrough"
    assert [member.value for member in Walkthrough] == labels
    assert Walkthrough.timeline() == SlideTimeline.steps(len(labels))
    step = Walkthrough.current(State(step=2))
    assert step is Walkthrough("index")
    assert step.index == 2 and step > Walkthrough("current")
    assert step.latest({Walkthrough("timeline"): 1, Walkthrough("apply match"): 2}) == 1


def test_from_values_supports_non_string_data_and_per_use_overrides():
    Years = StepEnum.from_values("Years", {2025: 7, 2020: 3, 2021: 9})
    assert Years(2025) < Years(2020)
    assert Years(2025).index == 0
    timeline = Years.timeline(
        overrides={Years(2021): TimelineStep(State(), AfterPrevious())}
    )
    assert timeline.advance_count == 1
    assert Years.current(timeline.subsequent[-1].state).value == 2021
    assert StepEnum.from_values("One", [0]).timeline().advance_count == 0


def test_from_values_requires_a_nonempty_sequence_of_distinct_values():
    with pytest.raises(ValueError, match="opening"):
        StepEnum.from_values("Empty", iter(()))
    for values in (["a", "a"], [1, True], [(1, 2), (1, 2)]):
        with pytest.raises(ValueError, match="duplicate"):
            StepEnum.from_values("Duplicate", values)


def test_from_values_cannot_silently_skip_or_transform_data():
    for special in (lambda: 1, auto()):
        with pytest.raises(TypeError, match="enum data"):
            StepEnum.from_values("Unstable", [0, special])


def test_duplicate_values_are_rejected_at_declaration():
    with pytest.raises(ValueError, match="duplicate"):

        class Ambiguous(StepEnum):
            FIRST = "a"
            SECOND = "a"


def test_ordering_and_keys_are_local_to_one_enum():
    class Other(StepEnum):
        OPENING = auto()

    assert len({Reveal.PROMPT, Other.OPENING, 1}) == 3
    for other in (Other.OPENING, 1, "PROMPT"):
        for compare in (lt, le, gt, ge):
            with pytest.raises(TypeError):
                compare(Reveal.PROMPT, other)
        with pytest.raises(ValueError, match="Unknown step"):
            Reveal.timeline(overrides={other: TimelineStep(State())})
        with pytest.raises(ValueError, match="Unknown step"):
            Reveal.PROMPT.latest({Reveal.PROMPT: 0, other: 1})


def test_current_accepts_independent_numbered_states_and_validates_indices():
    timeline = SlideTimeline.steps(len(Reveal))
    assert Reveal.timeline() == timeline
    assert Reveal.current(timeline.initial) is Reveal.PROMPT
    assert Reveal.current(timeline.subsequent[1].state) is Reveal.EXPLAIN
    with pytest.raises(KeyError, match="step"):
        Reveal.current(State())
    for invalid in (False, "1", 1.0, Reveal.PROMPT):
        with pytest.raises(TypeError, match="integer"):
            Reveal.current(State(step=invalid))
    for invalid in (-1, len(Reveal)):
        with pytest.raises(IndexError, match="index"):
            Reveal.current(State(step=invalid))


def test_latest_uses_member_order_and_requires_an_opening_value():
    changes = {Reveal.EXPLAIN: None, Reveal.PROMPT: "prompt"}
    assert Reveal.EXPLAIN.latest(changes) is None
    assert Reveal.RESULT.latest(changes) == "prompt"
    with pytest.raises(ValueError, match="opening step"):
        Reveal.RESULT.latest({Reveal.RESULT: "result"})


def test_timeline_settings_are_per_use_and_preserve_numbered_snapshots():
    animation = Animation.smooth(0.3)
    explain = TimelineStep(State(answer=42), AfterPrevious(0.5), animation)
    timeline = Reveal.timeline(
        initial=State(question=True), overrides={Reveal.EXPLAIN: explain}
    )
    assert dict(timeline.initial) == {"step": 0, "question": True}
    result, detail = timeline.subsequent
    assert dict(result.state) == {"step": 1}
    assert dict(detail.state) == {"step": 2, "answer": 42}
    assert detail.animation == animation and detail.trigger == explain.trigger
    assert timeline.advance_count == 1
    assert Reveal.timeline() == SlideTimeline.steps(3)
    with pytest.raises(ValueError, match="opening step"):
        Reveal.timeline(overrides={Reveal.PROMPT: explain})
    with pytest.raises(ValueError, match="supplies"):
        Reveal.timeline(overrides={Reveal.RESULT: TimelineStep(State(step=3))})


def test_nested_enum_compiles_through_an_ordinary_slide_timeline(compiler):
    class Demo(Slide):
        class Step(StepEnum):
            FIRST = auto()
            SECOND = auto()

        def timeline(self):
            return self.Step.timeline()

        def body(self, context):
            step = self.Step.current(context.state)
            return Text("before" if step is self.Step.FIRST else "after")

    compiled = compiler.compile_slide(Demo())
    assert [
        node.text
        for state in compiled.states
        for node in state.drawable.walk()
        if isinstance(node, DrawableText)
    ] == ["before", "after"]


def test_compiler_accepts_only_a_materialized_timeline(compiler):
    class Unconverted(Slide):
        def timeline(self):
            return Reveal

    with pytest.raises(TypeError, match="must return SlideTimeline"):
        compiler.compile_slide(Unconverted("hello"))


@pytest.mark.parametrize("use_enum_timeline", [True, False])
def test_data_steps_compile_as_snapshots_and_preserve_shared_inputs(
    compiler, use_enum_timeline
):
    steps = StepEnum.from_values("Quiz", ["start", "answer", "detail"])

    class Question(Slide):
        def timeline(self):
            if use_enum_timeline:
                return steps.timeline()
            return SlideTimeline.steps(len(steps))

        def body(self, context):
            step = steps.current(context.state)
            assert context.state["build"] == "other"
            assert context.state["step"] == step.index
            return VStack(
                Text(context.state["question"]),
                Text(step.value).hidden(when=step < steps("answer")),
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
    steps = StepEnum.from_values("Build", ["start", "answer"])
    timeline = steps.timeline(
        initial=State(build="source"),
        overrides={steps("answer"): TimelineStep(State(build="binary"))},
    )
    assert dict(timeline.initial) == {"step": 0, "build": "source"}
    assert dict(timeline.subsequent[0].state) == {"step": 1, "build": "binary"}
    assert steps.current(timeline.initial).value == "start"


def test_data_steps_keep_false_values_and_support_out_of_order_previews():
    steps = StepEnum.from_values(
        "Count", ["start", "pause", "increment", "review", "end"]
    )
    changes = {steps("increment"): 1, steps("end"): False, steps("start"): 0}
    assert steps("review").latest(changes) == 1
    assert steps("end").latest(changes) is False
    assert [step.latest(changes) for step in steps] == [0, 0, 1, 1, False]


def test_enum_timing_preserves_snapshots_triggers_and_animation(compiler):
    timing = Animation.discrete(delay=0.25)
    steps = StepEnum.from_values(
        "Timing", ["start", "answer", "explain", "compare", "end"]
    )
    options = {
        steps("compare"): TimelineStep(State(other=2), WithPrevious(0.1)),
        steps("explain"): TimelineStep(
            State(note="because"), AfterPrevious(0.5), timing
        ),
    }
    timeline = steps.timeline(initial=State(question="why"), overrides=options)
    options.clear()
    assert steps.timeline() == SlideTimeline.steps(5)
    assert timeline.initial["question"] == "why"
    answer, explain, compare, end = timeline.subsequent
    assert "question" not in answer.state
    assert explain.animation == timing and explain.state["note"] == "because"
    assert compare.state["other"] == 2 and "note" not in compare.state
    assert end.state["step"] == 4 and steps.current(end.state).value == "end"
    assert len(steps) == 5 and timeline.advance_count == 2

    class Demo(Slide):
        def timeline(self):
            return timeline

        def body(self, context):
            return Text(steps.current(context.state).value)

    compiled = compiler.compile_slide(Demo())
    assert [b.trigger for b in compiled.animation.builds] == [
        OnAdvance(),
        AfterPrevious(0.5),
        WithPrevious(0.1),
        OnAdvance(),
    ]


def test_timeline_rejects_invalid_overrides_and_reserved_state():
    with pytest.raises(TypeError, match="overrides"):
        Reveal.timeline(overrides=[])
    with pytest.raises(TypeError, match="TimelineStep"):
        Reveal.timeline(overrides={Reveal.RESULT: AfterPrevious()})
    with pytest.raises(ValueError, match="supplies"):
        Reveal.timeline(initial=State(step=2))
