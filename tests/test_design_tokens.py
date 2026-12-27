from __future__ import annotations

from dataclasses import replace

import pytest

from deckkit.drawables import DrawableRectangle, DrawableText
from deckkit.fonts import Font
from deckkit.themes import (
    AccentColor,
    BaseFontSize,
    BodyTextStyle,
    ClarityTheme,
    Color,
    DesignToken,
    PrimaryColor,
    SurfaceColor,
    TitleTextStyle,
    TokenDependencyCycle,
    TokenResolver,
    TypeScale,
)
from deckkit.units import pt
from deckkit.views import CompositeView, Context, Rectangle, Text, View, VStack
from deckkit.views.semantic import Card


def test_computed_tokens_recompute_in_child_scopes():
    base = DesignToken[int]("example.base", lambda values: 2)
    doubled = DesignToken[int]("example.doubled", lambda values: values[base] * 2)
    root = TokenResolver()
    child = root.with_tokens({base: base.set(5)})

    assert root[doubled] == 4
    assert child[doubled] == 10
    assert root[doubled] == 4


def test_literal_overrides_mix_with_assignments_and_keep_dependencies_live(compiler):
    scale = DesignToken[int]("scale", value_type=int)
    alias = DesignToken[int]("alias")
    doubled = DesignToken[int]("doubled", lambda v: 2 * v[alias])
    inputs = {
        scale: 3,
        alias: alias.alias(scale),
        doubled: doubled.derive(lambda n: n + 1),
    }
    resolver = TokenResolver(inputs)
    inputs[scale] = 99
    assert resolver[doubled] == 7
    assert resolver.with_token(scale, 4)[doubled] == 9
    assert resolver.with_tokens({scale: scale.set(5)})[doubled] == 11
    assert compiler.environment.with_tokens(inputs)[doubled] == 199
    assert compiler.environment.with_token(scale, 0)[scale] == 0
    theme = ClarityTheme({BaseFontSize: pt(27)})
    assert theme.token_resolver()[BodyTextStyle].size == pt(27)


def test_literal_overrides_validate_keys_and_resolved_types():
    with pytest.raises(TypeError, match="DesignToken"):
        Text("Hello").with_defaults({"accent": Color("#000000")})
    with pytest.raises(TypeError, match="DesignToken"):
        TokenResolver({"base": 1})
    with pytest.raises(TypeError, match="requires Color"):
        TokenResolver({AccentColor: "blue"})[AccentColor]


def test_defaults_surround_local_modifiers_without_changing_the_source(compiler):
    color = Color("#125733")
    supplied = {PrimaryColor: color, AccentColor: AccentColor.alias(PrimaryColor)}
    original = Text("Result").key("result").foreground_style(AccentColor)
    styled = original.with_defaults(supplied)
    supplied[PrimaryColor] = Color("#ABCDEF")
    local = Color("#004488")
    views = (
        styled,
        original.with_token(PrimaryColor, local).with_defaults(supplied),
        original.with_defaults(supplied).with_token(PrimaryColor, local),
        original,
    )
    for view, expected in zip(
        views, (color, local, local, compiler.environment[AccentColor])
    ):
        node = compiler.compile_view(view).drawable.children[0]
        assert node.color == expected.hex
        assert "key:result:" in node.identity


def test_defaults_preserve_nested_derivations(compiler):
    size = DesignToken[int]("size", lambda values: 4)

    class Report(CompositeView):
        def body(self, context):
            return Text(str(context.environment[size]))

    report = (
        Report()
        .with_token(size, size.derive(lambda n: n * 2))
        .with_defaults({size: size.derive(lambda n: n + 1)})
        .with_defaults({size: 5})
    )
    nodes = compiler.compile_view(report).drawable.walk()
    assert [node.text for node in nodes if isinstance(node, DrawableText)] == ["12"]


def test_inherited_transform_keeps_computed_dependencies_live():
    base = DesignToken[int]("example.transform-base", lambda values: 2)
    computed = DesignToken[int](
        "example.transformed-computed", lambda values: values[base] * 3
    )
    themed = TokenResolver({computed: computed.derive(lambda value: value + 1)})

    assert themed[computed] == 7
    assert themed.with_tokens({base: base.set(5)})[computed] == 16


def test_transform_can_compute_from_other_tokens():
    text_size = DesignToken[int]("example.text-size", lambda values: 20)
    title_size = DesignToken[int]("example.title-size")
    themed = TokenResolver(
        {title_size: title_size.transform(lambda values: values[text_size] * 2)}
    )

    assert themed[title_size] == 40
    assert themed.with_token(text_size, text_size.set(24))[title_size] == 48


def test_inherited_transforms_compose_across_multiple_scopes():
    base = DesignToken[int]("example.base", lambda values: 2)
    size = DesignToken[int]("example.size", lambda values: values[base])
    outer = TokenResolver({size: size.derive(lambda value: value + 3)})
    inner = outer.with_token(size, size.derive(lambda value: value * 4))

    assert inner[size] == 20
    assert inner.with_token(base, base.set(5))[size] == 32


def test_tokens_support_aliases_transforms_and_cycles():
    source = DesignToken[int]("example.source", lambda values: 3)
    alias = DesignToken[int]("example.alias")
    resolver = TokenResolver({alias: alias.alias(source)})

    assert resolver[alias] == 3
    assert (
        resolver.with_tokens({source: source.derive(lambda value: value + 4)})[alias]
        == 7
    )

    first: DesignToken[int]
    second: DesignToken[int]
    first = DesignToken("example.first", lambda values: values[second])
    second = DesignToken("example.second", lambda values: values[first])
    with pytest.raises(TokenDependencyCycle, match="example.first -> example.second"):
        TokenResolver()[first]


def test_theme_foundations_drive_computed_typography():
    theme = ClarityTheme(font=Font("Inter"))
    values = theme.token_resolver()

    assert values[BodyTextStyle].font == Font("Inter")
    assert values[TitleTextStyle].font == Font("Inter")
    assert values[TitleTextStyle].size == values[BodyTextStyle].size * (
        1.6 * values[TypeScale]
    )


def test_colors_round_trip_and_interpolate():
    navy = Color.from_hex("#183153")

    assert navy == Color("#183153")
    assert navy.to_hex() == "#183153"
    assert Color(0, 0, 0).mix(Color(1, 1, 1)).to_hex() == "#808080"
    assert navy.interpolate(Color("#FFFFFF"), 0) == navy

    with pytest.raises(ValueError, match="zero through one"):
        Color(1.1, 0, 0)
    with pytest.raises(ValueError, match="interpolation amount"):
        navy.mix(Color("#FFFFFF"), 2)


def test_view_token_scope_recomputes_derived_values(compiler):
    observed: list[str] = []
    emphasis = DesignToken[str](
        "example.emphasis",
        lambda values: f"{values[AccentColor].hex}:{values[PrimaryColor].hex}",
    )

    class ReadsEmphasis(CompositeView):
        def body(self, context: Context) -> View:
            observed.append(context.environment[emphasis])
            return Text("Value")

    compiler.compile_view(
        VStack(
            ReadsEmphasis(),
            ReadsEmphasis().with_tokens(
                {
                    AccentColor: AccentColor.set(Color("#777777")),
                    PrimaryColor: PrimaryColor.set(Color("#333333")),
                }
            ),
        )
    )

    assert observed == [
        f"{compiler.environment[AccentColor].hex}:{compiler.environment[PrimaryColor].hex}",
        "#777777:#333333",
    ]


def test_component_style_can_be_partially_derived_in_a_subtree(compiler):
    square_card = Card(Text("Content")).style(corner_radius=pt(0))
    result = compiler.compile_view(square_card)
    background = next(
        node for node in result.drawable.walk() if isinstance(node, DrawableRectangle)
    )

    assert background.corner_radius == pt(0)


def test_component_styles_resolve_their_token_dependencies(compiler):
    inherited = compiler.environment[Card.style_token]
    recolored = compiler.environment.with_token(
        SurfaceColor, SurfaceColor.set(Color("#ABCDEF"))
    )

    assert inherited.background == compiler.environment[SurfaceColor]
    assert recolored[Card.style_token].background == Color("#ABCDEF")


def test_component_style_can_be_replaced_in_a_subtree(compiler):
    inherited = compiler.environment[Card.style_token]
    compact = Card(Text("Content")).style(
        replace(inherited, padding=pt(3), corner_radius=pt(1))
    )
    result = compiler.compile_view(compact)
    background = next(
        node for node in result.drawable.walk() if isinstance(node, DrawableRectangle)
    )

    assert background.corner_radius == pt(1)


def test_partial_component_style_rejects_invalid_usage(compiler):
    card = Card(Text("Content"))
    inherited = compiler.environment[Card.style_token]

    with pytest.raises(TypeError, match="unexpected keyword"):
        compiler.compile_view(card.style(unknown=pt(1)))
    with pytest.raises(TypeError, match="either a complete style or keyword fields"):
        card.style(inherited, padding=pt(1))


def test_standard_color_modifiers_use_the_active_token_scope(compiler):
    result = compiler.compile_view(
        Rectangle()
        .foreground_style(AccentColor)
        .with_token(AccentColor, AccentColor.set(Color("#AA00CC")))
    )

    assert result.drawable.children[0].color == "#AA00CC"


def test_inherited_values_are_validated_before_they_reach_transformations(compiler):
    from deckkit.themes import CodeFont

    token = DesignToken[int]("size", value_type=int)
    broken = TokenResolver({token: "bad"}).with_token(
        token, token.derive(lambda n: n + 2)
    )
    with pytest.raises(TypeError, match="'size' requires int"):
        broken[token]
    with pytest.raises(TypeError, match="requires Typography"):
        compiler.compile_view(Text("x").font(CodeFont, weight="bold"))


def test_inherited_default_cannot_reenter_outer_assignment():
    from deckkit.themes import TokenError

    size = DesignToken[int]("size", lambda values: values.inherited(size))
    resolver = TokenResolver({size: size.derive(lambda n: n + 1)})
    with pytest.raises(TokenError, match="no active assignment"):
        resolver[size]


@pytest.mark.parametrize("reverse", [False, True])
def test_dependency_cannot_read_a_callers_inherited_value(reverse):
    from deckkit.themes import TokenError

    a = DesignToken[int]("a", lambda _: 1)
    b = DesignToken[int]("b", lambda values: values.inherited(a))
    resolver = TokenResolver({a: a.transform(lambda values: values[b] + 1)})
    for token in (a, b) if reverse else (b, a):
        with pytest.raises(TokenError, match="no active assignment"):
            resolver[token]
