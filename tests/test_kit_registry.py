"""Verify the declarative KitRegistry, collision checks, Simulator composition, and Plan key round-tripping."""
from dataclasses import fields

import pytest

from gdu.constants import ELEMENT
from gdu.data import scripted_names
from gdu.kits import KIT_BY_NAME, KitSpec, bind_kits, turn_method
from gdu.optimizer import plan_from_key, plan_key
from gdu.reactions import ReactionEvents
from gdu.rotation import Plan, Simulator


def test_every_element_character_is_registered_and_simulator_has_single_base():
    assert set(ELEMENT) == set(KIT_BY_NAME)
    assert Simulator.__bases__ == (ReactionEvents,)
    for name in ELEMENT:
        if name in scripted_names():
            continue  # played by ScriptedActions.scripted_turn
        method = turn_method(name, Plan(order=[name], ca_beams=[]))
        assert hasattr(Simulator, method), f'Missing {method} on Simulator'
    assert hasattr(Simulator, 'scripted_turn')
    assert turn_method('CMC', Plan(order=['CMC'], ca_beams=[], carry_mode='CMC')) == 'turn_cmc_field'


def test_bind_kits_rejects_method_collisions():
    class KitA:
        def shared_helper(self):
            return 1

    class KitB:
        def shared_helper(self):
            return 2

    class DummySim:
        pass

    with pytest.raises(ValueError, match='collision'):
        bind_kits(DummySim, [KitSpec(('A',), KitA), KitSpec(('B',), KitB)])


def test_plan_key_tracks_every_dataclass_field_and_round_trips():
    plan = Plan(
        order=['Odette', 'Tsaritsa', 'Vesna', 'Vody'],
        ca_beams=[3, 3],
        q_every={'Odette': 0, 'Tsaritsa': 1, 'Vesna': 1, 'Vody': 0},
        opening_order=['Odette', 'Vody', 'Tsaritsa', 'Vesna'],
        carry_mode='Xiao',
        carry_field_s=15.,
        catch_wait=('Odette', 12),
    )
    key = plan_key(plan)
    assert len(key) == len(fields(Plan))
    rebuilt = plan_from_key(key)
    assert rebuilt == plan
    assert plan_key(rebuilt) == key
