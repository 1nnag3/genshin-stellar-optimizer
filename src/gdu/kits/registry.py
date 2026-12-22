"""Declarative character kit registry for the shared Simulator.

Replaces manual 31-class multiple inheritance and per-character init/dispatch chains in
gdu.rotation with a single registry that validates against method name collisions.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class KitSpec:
    """Registration entry for one character kit module (covering one or more characters)."""
    names: tuple[str, ...]
    actions: type
    init_method: str | None = None
    always_init: bool = False
    base_rank: dict[str, int] = field(default_factory=dict)
    carry_turn: dict[str, str] = field(default_factory=dict)


KIT_SPECS: list[KitSpec] = []
KIT_BY_NAME: dict[str, KitSpec] = {}


def register_kit(names, actions: type, *, init_method: str | None = None,
                 always_init: bool = False, base_rank: dict[str, int] | None = None,
                 carry_turn: dict[str, str] | None = None) -> KitSpec:
    """Register a character kit class and its optional init/turn/ranking metadata."""
    name_tuple = (names,) if isinstance(names, str) else tuple(names)
    spec = KitSpec(
        names=name_tuple,
        actions=actions,
        init_method=init_method,
        always_init=always_init,
        base_rank=dict(base_rank or {}),
        carry_turn=dict(carry_turn or {}),
    )
    KIT_SPECS.append(spec)
    for name in name_tuple:
        if name in KIT_BY_NAME:
            raise ValueError(f'Duplicate kit registration for {name!r}.')
        KIT_BY_NAME[name] = spec
    return spec


def bind_kits(simulator_cls: type, specs=None) -> type:
    """Attach all registered kit methods directly onto simulator_cls, failing fast on name collisions."""
    source_specs = KIT_SPECS if specs is None else specs
    bound_from: dict[str, str] = {}
    for spec in source_specs:
        cls = spec.actions
        for attr, value in cls.__dict__.items():
            if attr.startswith('__') and attr.endswith('__'):
                continue
            if attr in bound_from:
                raise ValueError(
                    f'Kit method collision on {attr!r} between {bound_from[attr]} and {cls.__name__}.'
                )
            existing = simulator_cls.__dict__.get(attr)
            if existing is not None and existing is not value:
                raise ValueError(f'Kit {cls.__name__} collides with Simulator.{attr!r}.')
            setattr(simulator_cls, attr, value)
            bound_from[attr] = cls.__name__
    return simulator_cls


def init_kits(sim) -> None:
    """Run registered kit initializers for active team members (and always_init kits)."""
    for spec in KIT_SPECS:
        if not spec.init_method:
            continue
        if spec.always_init or any(name in sim.members for name in spec.names):
            getattr(sim, spec.init_method)()


def turn_method(name: str, plan) -> str:
    """Resolve the Simulator turn method name for character `name` under `plan`."""
    spec = KIT_BY_NAME.get(name)
    if spec is not None and plan.carry_mode == name and name in spec.carry_turn:
        return spec.carry_turn[name]
    return f"turn_{name.lower().replace(' ', '_')}"


def base_ranks() -> dict[str, int]:
    """Combined default rotation ordering ranks across all registered character kits."""
    out: dict[str, int] = {}
    for spec in KIT_SPECS:
        out.update(spec.base_rank)
    return out
