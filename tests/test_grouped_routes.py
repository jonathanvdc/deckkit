"""Joint routing preserves independent connector geometry and dependencies."""

from dataclasses import dataclass

import pytest

from deckkit.annotations import (
    Anchor,
    Annotated,
    Connector,
    GroupedRoute,
    Label,
    PathAnchor,
)
from deckkit.geometry import Point, RelativePoint
from deckkit.graphs import NodeGroup, Port
from deckkit.units import pt
from deckkit.views import HStack, Rectangle, Text


@dataclass(frozen=True)
class Rungs(GroupedRoute):
    pitch: int = 10

    def route_group(self, requests):
        y = max(r.container.height for r in requests) + pt(10 * len(requests))
        return tuple(
            r.via(
                Point(r.start.point.x, y + pt(i * self.pitch)),
                Point(r.end.point.x, y + pt(i * self.pitch)),
            )
            for i, r in enumerate(requests)
        )


def row():
    return HStack(
        Rectangle().frame(width=pt(20), height=pt(20)).key("a"),
        Rectangle().frame(width=pt(20), height=pt(20)).key("b"),
        spacing=pt(80),
    )


def test_joint_routing_waits_for_all_inputs_and_keeps_order_across_layers(compiler):
    view = Annotated(
        row(),
        Label(PathAnchor("second"), "middle", key="sample"),
        Connector("a", "b", route=Rungs("pair"), key="first", gap=pt(2)),
        Connector("later", "b", route=Rungs("pair"), key="second", layer="background"),
        Connector("a", "b", route=Rungs("solo"), key="third"),
        Label(Anchor("a", RelativePoint.bottom), "X", key="later"),
    )
    layout = compiler.compile_view(view, inspect=True).layout
    first, second, third = (
        layout.find(key=k).path for k in ("first", "second", "third")
    )
    assert first.points[1].y == third.points[1].y + pt(10)
    assert first.points[1].y == second.points[1].y - pt(10)
    assert first.points[0].y == third.points[0].y + pt(2)
    assert layout.find(key="sample").bounds.center == second.sample(0.5).point


def test_hidden_routes_keep_slots_while_unavailable_routes_are_suppressed(compiler):
    group = NodeGroup(
        {"gone": Rectangle().hidden(), "keep": Text("a")}, reserve_hidden=False
    ).key("g")
    policy = Rungs("paths")
    view = Annotated(
        HStack(row(), group),
        Connector("a", "b", route=policy, visible=False, key="hidden"),
        Connector(Port("g", "gone"), "b", route=policy, key="removed"),
        Connector("a", "b", route=policy, key="visible"),
    )
    layout = compiler.compile_view(view, inspect=True).layout
    assert not layout.find(key="removed").anchors_available
    hidden, visible = (layout.find(key=k) for k in ("hidden", "visible"))
    assert hidden.hidden and visible.visible
    assert hidden.path.points[1].y + pt(10) == visible.path.points[1].y


def test_group_cycles_conflicts_and_invalid_results_are_actionable(compiler):
    class Broken(GroupedRoute):
        def route_group(self, requests):
            return ()

    with pytest.raises(ValueError, match="nonempty"):
        Rungs("  ")
    pair = Connector("a", "b", route=Rungs("pair"), key="first")
    for extra, reason in (
        (
            Connector(PathAnchor("first"), "b", route=Rungs("pair"), key="second"),
            "cycle.*pair.*second.*first",
        ),
        (Connector("b", "a", route=Rungs("pair", 99)), "Conflicting"),
        (Connector("a", "b", route=Broken("broken")), "0 paths for 1"),
    ):
        with pytest.raises(ValueError, match=reason):
            compiler.compile_view(Annotated(row(), pair, extra))


@pytest.mark.parametrize("forward", [False, True])
@pytest.mark.parametrize("available", [False, True])
def test_unavailable_waypoint_waits_for_endpoint_visibility(
    compiler, forward, available
):
    gone = Port("g", "gone")
    group = NodeGroup(
        {"gone": Rectangle().hidden(), "keep": Text("a")}, reserve_hidden=False
    ).key("g")

    class Guided(GroupedRoute):
        waypoints = (gone,)

        def route_group(self, requests):
            return tuple(r.via(*r.waypoints) for r in requests)

    policy = Guided("paths")
    caption = Label(Anchor("b") if available else gone, "cue", key="caption")
    pair = (
        Connector(gone, "a", route=policy),
        Connector("caption", "a", route=policy, key="return"),
    )
    items = (*pair, caption) if forward else (caption, *pair)
    view = Annotated(HStack(row(), group), *items)
    if available:
        with pytest.raises(ValueError, match="unavailable attachment"):
            compiler.compile_view(view)
    else:
        layout = compiler.compile_view(view, inspect=True).layout
        assert not layout.find(key="return").anchors_available


def test_unordered_routes_cannot_silently_reassign_connector_geometry(compiler):
    class Broken(GroupedRoute):
        def route_group(self, requests):
            return {r.via() for r in requests}

    policy = Broken("arrows")
    view = Annotated(
        row(), Connector("a", "b", route=policy), Connector("b", "a", route=policy)
    )
    with pytest.raises(TypeError, match="arrows.*ordered sequence"):
        compiler.compile_view(view)


@pytest.mark.parametrize("forward", [False, True])
@pytest.mark.parametrize("visible", [True, None, False])
def test_unavailable_waypoint_follows_hidden_endpoint_unless_forced(
    compiler, forward, visible
):
    from deckkit.annotations import Polyline

    group = NodeGroup(
        {"gone": Rectangle().hidden(), "keep": Text("a")}, reserve_hidden=False
    ).key("g")
    content = HStack(group, Text("Hidden").key("a").hidden(), Text("B").key("b"))
    route = Polyline(Port("g", "gone"))
    link = Connector(
        "caption" if forward else "a", "b", key="link", visible=visible, route=route
    )
    view = Annotated(content, link, Label(Anchor("a"), "foo", key="caption"))
    if visible:
        with pytest.raises(ValueError, match="unavailable attachment"):
            compiler.compile_view(view)
    else:
        layout = compiler.compile_view(view, inspect=True).layout
        assert not layout.find(key="link").anchors_available


def test_joint_routers_can_read_boxes_excluding_their_own_attachments(compiler):
    measured = []

    @dataclass(frozen=True)
    class Inspect(GroupedRoute):
        avoid_labels = True

        def route_group(self, requests):
            measured.append(tuple(len(r.label_obstacles) for r in requests))
            return [r.via() for r in requests]

    inspect = Inspect("inspect")
    view = Annotated(
        HStack(
            Rectangle().frame(width=pt(20), height=pt(20)).key("a"),
            Rectangle().frame(width=pt(20), height=pt(20)).key("b"),
            spacing=pt(180),
        ),
        Connector("a", "b", route=inspect),
        Connector("a", "tag", route=inspect),
        Connector("child", "b", route=inspect),
        Label(
            Anchor("next", offset_x=pt(30)),
            HStack(Rectangle().frame(width=pt(10), height=pt(10)).key("child")),
            key="tag",
        ),
        Label(
            Anchor("a", offset_x=pt(40)),
            Rectangle().frame(width=pt(20), height=pt(20)),
            key="next",
        ),
    )
    compiler.compile_view(view)
    assert measured and all(counts == (2, 1, 1) for counts in measured)


def test_mistyped_label_preference_does_not_accidentally_opt_in(compiler):
    class Wrong:
        def avoid_labels(self):
            return False

        def route(self, context):
            return context.via()

    with pytest.raises(TypeError, match="avoid_labels must be a boolean"):
        compiler.compile_view(Annotated(row(), Connector("a", "b", route=Wrong())))


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("force", [True, None])
def test_suppressing_a_route_can_suppress_other_group_members(compiler, reverse, force):
    group = NodeGroup(
        {"gone": Rectangle().hidden(), "keep": Text("a")}, reserve_hidden=False
    ).key("g")
    policy = Rungs("paths")
    links = (
        Connector(PathAnchor("uses"), "b", key="also", route=policy, visible=force),
        Connector(PathAnchor("removed"), "a", key="uses", route=policy),
        Connector(Port("g", "gone"), "b", key="removed", route=policy),
    )
    view = Annotated(HStack(row(), group), *(links[::-1] if reverse else links))
    if force:
        with pytest.raises(ValueError, match="unavailable attachment"):
            compiler.compile_view(view)
    else:
        layout = compiler.compile_view(view, inspect=True).layout
        for key in ("also", "uses", "removed"):
            assert not layout.find(key=key).anchors_available


def test_conflicting_policies_are_invalid_even_when_a_member_is_unavailable(compiler):
    group = NodeGroup(
        {"gone": Rectangle().hidden(), "keep": Text("a")}, reserve_hidden=False
    ).key("g")
    view = Annotated(
        HStack(row(), group),
        Connector(Port("g", "gone"), "a", route=Rungs("pair")),
        Connector("a", "b", route=Rungs("pair", 20)),
    )
    with pytest.raises(ValueError, match="Conflicting"):
        compiler.compile_view(view)


@pytest.mark.parametrize("forward", [False, True])
@pytest.mark.parametrize("late_owner", [False, True])
def test_validate_named_attachments_even_when_a_waypoint_suppresses_the_route(
    compiler, forward, late_owner
):
    from deckkit.annotations import Polyline

    group = NodeGroup(
        {"gone": Rectangle().hidden(), "keep": Text("a")}, reserve_hidden=False
    ).key("g")
    caption = Label(Anchor("a"), "title", key="caption", visible=False)
    owner = Label(Anchor("b"), "owner", key="later")
    link = Connector(
        "caption",
        Anchor.descendant("later" if late_owner else "a", "missing"),
        route=Polyline(Port("g", "gone")),
    )
    items = (link, caption, owner) if forward else (caption, owner, link)
    with pytest.raises(ValueError, match="Unknown attachment 'missing'"):
        compiler.compile_view(Annotated(HStack(row(), group), *items))


def test_outside_annotation_target_is_distinct_from_a_cycle(compiler):
    view = HStack(
        Text("elsewhere").key("external"), Annotated(row(), Connector("external", "a"))
    )
    with pytest.raises(ValueError, match="outside this Annotated.*external"):
        compiler.compile_view(view)


def test_many_forward_inputs_only_wake_the_group_once(compiler, monkeypatch):
    from deckkit.layout.policies.annotations._scope import AnchorScope

    probes = 0
    original = AnchorScope.state

    def count(scope, target):
        nonlocal probes
        probes += 1
        return original(scope, target)

    monkeypatch.setattr(AnchorScope, "state", count)
    count_links = 48
    policy = Rungs("collection")
    inputs = [f"caption{i}" for i in range(count_links)]
    links = [Connector(key, "b", route=policy) for key in inputs]
    labels = [
        Label(Anchor("a"), Rectangle().frame(width=pt(4), height=pt(4)), key=key)
        for key in inputs
    ]
    compiler.compile_view(Annotated(row(), *links, *labels))
    # Allow several checks per dependency, but no rescans of the whole group
    # as each successive label publishes.
    assert probes < count_links * 24
