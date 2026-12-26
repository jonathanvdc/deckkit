import pytest

from deckkit.animation import Build, BuildSequence, OnAdvance, SlideTimeline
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
    with pytest.raises(ValueError, match="index"):
        Build(sequence, -1)
    with pytest.raises(ValueError, match="Unknown.*'typo'"):
        sequence.at("typo")
    with pytest.raises(ValueError, match="Unknown.*'typo'"):
        sequence.at("start").is_one_of("start", "typo")


def test_named_builds_compile_as_snapshots_and_preserve_shared_inputs(compiler):
    sequence = BuildSequence("start", "answer", "detail")

    class Question(Slide):
        def timeline(self):
            return sequence

        def body(self, context):
            build = context.build
            assert context.state["step"] == build.index
            return VStack(
                Text(context.state["question"]),
                Text(build.name).hidden(when=build.before("answer")),
            )

    timeline = sequence.timeline()
    assert isinstance(timeline, SlideTimeline)
    assert timeline.initial["build"] == sequence.at("start")
    assert all(isinstance(s.trigger, OnAdvance) for s in timeline.subsequent)
    compiled = compiler.compile_slide(
        Question(), State(question="Why?", step=99, build="other")
    )
    assert [
        [n.text for n in s.drawable.walk() if isinstance(n, DrawableText)]
        for s in compiled.states
    ] == [["Why?"], ["Why?", "answer"], ["Why?", "detail"]]
    assert len(compiled.animation.builds) == sequence.advances


def test_build_access_reports_missing_named_sequence(compiler):
    class Plain(Slide):
        def body(self, context):
            return Text(context.build.name)

    with pytest.raises(TypeError, match="BuildSequence"):
        compiler.compile_slide(Plain())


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
