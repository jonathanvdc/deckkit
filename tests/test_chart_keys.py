import pytest

from deckkit.annotations import Anchor, Annotated, Label, PathAnchor
from deckkit.charts import Chart, LineMark, PointMark, SeriesKeys, value
from deckkit.drawables import DrawableText


def test_user_ids_are_escaped_per_component():
    assert SeriesKeys("R/datum:a").datum("b") != SeriesKeys("R").datum("a/datum:b")
    assert SeriesKeys("R").datum("a%2Fb") != SeriesKeys("R").datum("a/b")
    assert SeriesKeys("R/group:'A'").run() != SeriesKeys("R", group="A").run()


def test_attach_to_grouped_series_and_its_label(compiler):
    line = LineMark(
        [1, 2],
        x=value("x", float),
        y=value("y", float),
        key=str,
        color=value("team", lambda _: "A/B"),
        series="cost",
        label=True,
    )
    keys = SeriesKeys("cost", group="A/B")
    view = Annotated(
        Chart(line).key("plot"),
        Label(PathAnchor.descendant("plot", keys.run("1")), "Halfway"),
        Label(Anchor.descendant("plot", keys.end(part="label")), "Cost"),
    )
    assert {
        n.text
        for n in compiler.compile_view(view).drawable.walk()
        if isinstance(n, DrawableText)
    } >= {"Halfway", "Cost"}


def test_keyed_point_uses_channel_label_when_series_is_omitted(compiler):
    point = PointMark(
        [1], x=value("x", float), y=value("Count", float), key=lambda _: "x/y"
    )
    key = SeriesKeys("Count").datum("x/y")
    compiler.compile_view(
        Annotated(
            Chart(point).key("plot"), Label(Anchor.descendant("plot", key), "Here")
        )
    )


def test_unknown_parts_rejected():
    with pytest.raises(ValueError, match="part"):
        SeriesKeys("cost").datum(0, part="foo")
    with pytest.raises(ValueError, match="part"):
        SeriesKeys("cost").end(part="missing")


def test_numeric_groups_share_identity_and_explicit_none_is_distinct():
    assert SeriesKeys("a", 1).run() == SeriesKeys("a", 1.0).run()
    assert SeriesKeys("a", 1) == SeriesKeys("a", 1.0)
    assert SeriesKeys("a", None).run() != SeriesKeys("a").run()
    with pytest.raises(ValueError, match="empty"):
        SeriesKeys("a").datum("")


def test_falsey_key_callback_still_declares_datum_name(compiler):
    class Key:
        def __bool__(self):
            return False

        def __call__(self, value):
            return "a"

    point = PointMark([1], x=value("x", float), y=value("Cost", float), key=Key())
    name = SeriesKeys(point.series).datum("a")
    plot = Chart(point).key("plot")
    scene = compiler.compile_view(
        Annotated(plot, Label(Anchor.descendant("plot", name), "Here"))
    )
    assert any(
        isinstance(n, DrawableText) and n.text == "Here" for n in scene.drawable.walk()
    )


@pytest.mark.parametrize("kind", [PointMark, LineMark])
def test_grouped_keys_reject_ambiguous_representations(kind):
    from dataclasses import dataclass, field

    @dataclass(frozen=True)
    class Team:
        code: int = field(repr=False)

    with pytest.raises(ValueError, match="Distinct chart groups"):
        kind(
            [1, 2],
            x=value("x", float),
            y=value("y", float),
            color=value("team", lambda n: Team(n)),
            key=str,
        ).prepare()
    with pytest.raises(TypeError, match="hashable"):
        SeriesKeys("Team", group=([],))
