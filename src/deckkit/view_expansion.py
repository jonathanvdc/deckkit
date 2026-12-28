"""Expand author views into an identity-preserving hierarchy ready for layout."""

from __future__ import annotations

from dataclasses import fields, is_dataclass, replace
from math import prod
from typing import TYPE_CHECKING, Any, Literal

from .effects import resolve_shadow
from .expanded_views import (
    ExpandedComponent,
    ExpandedLayout,
    ExpandedMetadata,
    ExpandedView,
)
from .identity import KeyScope, ScopedKey, TypeNames, ViewIdentity, qualified_name
from .layout import ChildRole
from .layout.policies import PassthroughLayout
from .views import (
    CompositeView,
    Context,
    LayoutView,
    PrimitiveView,
    View,
)
from .views.build_animation import BuildAnimatedView, BuildSlot
from .views.modifier_views import Layered
from .views.semantic.semantic_view import SemanticView

if TYPE_CHECKING:
    from .variables import Occurrence


def _layer_count(value: View | None) -> int:
    count = 0
    while isinstance(value, Layered) and not any(
        modifier[0] == "key" for modifier in value._modifiers
    ):
        count += 1
        value = value.children[0]
    return count


def expand_view(
    view: View,
    context: Context,
    *,
    occurrences: list[Occurrence[Any]] | None = None,
    root: ViewIdentity | None = None,
    names: TypeNames | None = None,
) -> ExpandedView:
    """Expand composite bodies, select theme styles and attach layout policies."""
    keys: dict[ScopedKey, ViewIdentity] = {}
    type_names = names or TypeNames()

    def record_occurrences(value: View, adaptive: bool) -> None:
        for modifier in value._modifiers:
            if modifier[0] != "variable_occurrence":
                continue
            if adaptive:
                raise ValueError(
                    f"Variable occurrence {modifier[1].key!r} inside a layout alternative. "
                    "Attach the occurrence to the ViewThatFits wrapper and read its value "
                    "inside the alternatives. Variables resolve before layout."
                )
            if occurrences is not None:
                occurrences.append(modifier[1])

    def record_authored_subtree(value: View, adaptive: bool) -> None:
        record_occurrences(value, adaptive)
        if isinstance(value, LayoutView):
            for child in value.children:
                if child is not None:
                    record_authored_subtree(child, adaptive)
        elif isinstance(value, SemanticView) and is_dataclass(value):
            for item in fields(value):
                child = getattr(value, item.name)
                if isinstance(child, View):
                    record_authored_subtree(child, adaptive)

    def visit(
        value: View,
        parent: ViewIdentity,
        slot: str | int,
        context: Context,
        key_scope: KeyScope,
        depth: int = 0,
        *,
        child_role: ChildRole = ChildRole.CONTENT,
        role: Literal["active", "reference", "adaptive"] = "active",
        scope_contents: bool = False,
        decoration_slot: tuple[ViewIdentity, str | int, int] | None = None,
    ) -> ExpandedView:
        if depth > 100:
            raise ValueError("Composite body recursion exceeds 100 levels")
        if isinstance(value, PrimitiveView):
            value = value._presentation()
        adaptive = role == "adaptive"
        if role != "reference":
            record_occurrences(value, adaptive)
        modifiers = tuple(
            modifier
            for modifier in value._modifiers
            if modifier[0] not in ("variable_occurrence", "tags")
        )
        mods: dict[str, Any] = dict(modifiers)
        view_type = value._identity_type
        typename = qualified_name(view_type)
        ordinal = type_names.ordinal(view_type)
        key: str | None = None
        content_slot = None
        if "key" in mods:
            key = mods["key"]
            reference = ScopedKey(key_scope, key)
            if reference in keys:
                raise ValueError(f"Duplicate key {key!r} in scope {key_scope.owner}")
            identity = key_scope.owner.keyed(key, view_type, ordinal=ordinal)
            keys[reference] = identity
        else:
            structural_parent, structural_slot, layers = decoration_slot or (
                parent,
                slot,
                0,
            )
            identity = structural_parent.child(
                structural_slot, view_type, ordinal=ordinal
            )
            if isinstance(value, Layered):
                # Number layers from the content outward so adding an outer
                # decoration preserves the content and existing inner layers.
                inner_layers = layers - 1 if layers else _layer_count(value.children[0])
                if inner_layers:
                    identity = identity.child(
                        f"layer:{inner_layers}", view_type, ordinal=ordinal
                    )
                content_slot = (structural_parent, structural_slot, inner_layers)
        environment = context.environment
        for modifier in modifiers:
            if modifier[0] == "tokens":
                environment = environment.with_tokens(modifier[1])
        local_context = replace(context, environment=environment)
        animation = mods.get("animation")
        transition = mods.get("transition")
        boundary = mods.get("boundary", False)
        metadata = ExpandedMetadata(
            identity,
            key,
            key_scope,
            modifiers,
            animation,
            transition,
            boundary,
            hidden=value._layout_hidden,
            opacity=prod(m[1] for m in value._modifiers if m[0] == "opacity"),
            shadow=resolve_shadow(mods.get("shadow"), environment),
            role=child_role,
            grouped=mods.get("grouped", False),
            name=mods.get("name"),
            link=mods.get("link"),
            tags=frozenset(
                name for m in value._modifiers if m[0] == "tags" for name in m[1]
            ),
        )
        expanded: ExpandedView
        if isinstance(value, PrimitiveView):
            expanded = value.expand(local_context, metadata)
        elif isinstance(value, LayoutView):
            child_scope = (
                KeyScope(identity)
                if scope_contents or value._scope_children
                else key_scope
            )
            children = tuple(
                visit(
                    c,
                    identity,
                    i,
                    local_context,
                    child_scope,
                    depth + 1,
                    role=role,
                    scope_contents=value._scope_child_contents,
                    decoration_slot=content_slot if i == 0 else None,
                )
                for i, c in enumerate(value.children)
                if c is not None
            )

            def resolve_key(key: str) -> ViewIdentity:
                try:
                    return keys[ScopedKey(child_scope, key)]
                except KeyError:
                    raise ValueError(
                        f"Unknown key {key!r} in annotation scope {child_scope.owner}"
                    ) from None

            layout = value.resolve_layout(resolve_key)
            alternatives = tuple(
                visit(
                    option,
                    identity,
                    f"{kind.name.lower()}:{i}",
                    local_context,
                    KeyScope(
                        identity.child(
                            f"{kind.name.lower()}:{i}", view_type, ordinal=ordinal
                        )
                    ),
                    depth + 1,
                    child_role=kind,
                    role="reference"
                    if kind is ChildRole.REFERENCE or role == "reference"
                    else "adaptive",
                )
                for kind, options in (
                    (ChildRole.REFERENCE, value.references),
                    (ChildRole.ALTERNATIVE, value.alternatives),
                )
                for i, option in enumerate(options)
            )
            expanded = ExpandedLayout(
                metadata,
                layout,
                children,
                value._expanded_spacing,
                value.resolve_presentation(),
                alternatives,
            )
        elif isinstance(value, CompositeView):
            semantic: tuple[tuple[str, Any], ...] = ()
            if is_dataclass(value):
                semantic = tuple(
                    (f.name, getattr(value, f.name)) for f in fields(value)
                )

            def record_authored_slots() -> None:
                # Recipes may rearrange or omit directly authored view slots.
                for _, child in semantic:
                    if isinstance(child, View):
                        record_authored_subtree(child, adaptive)

            if (
                role != "reference"
                and occurrences is not None
                and isinstance(value, SemanticView)
            ):
                body = value._resolve_body(
                    local_context, on_theme_override=record_authored_slots
                )
            else:
                body = value._resolve_body(local_context)
            if not isinstance(body, View):
                raise TypeError(f"{typename}.body() must return a View")
            animated = value if isinstance(value, BuildAnimatedView) else None
            expanded = ExpandedComponent(
                metadata,
                PassthroughLayout(
                    forwarded_preferences=value.forwarded_layout_preferences,
                    forwarded_values=value.forwarded_layout_values,
                ),
                (
                    visit(
                        body,
                        identity,
                        "body",
                        local_context,
                        KeyScope(identity),
                        depth + 1,
                        role=role,
                    ),
                ),
                typename,
                semantic,
                animated.build_state(local_context) if animated is not None else None,
                animated.animate_build if animated is not None else None,
                local_context
                if animated is not None or isinstance(value, BuildSlot)
                else None,
            )
        else:
            raise TypeError(
                f"Unsupported view type: {typename}; inherit CompositeView for body-based composition or LayoutView for custom layout"
            )
        return expanded

    parent = ViewIdentity.root("slide") if root is None else root
    return visit(view, parent, 0, context, KeyScope(parent))
