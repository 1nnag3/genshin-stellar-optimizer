"""Exercise GOOD assignment and opening policy with synthetic pieces in memory."""
from dataclasses import replace
from itertools import product

import pytest

from gdu import inventory as inv
from gdu.optimizer import FightContext
from gdu.owned import GOOD_KEY
from gdu.rotation import BASELINE, Member, Plan


@pytest.fixture
def account(monkeypatch):
    members = [Member('Alyosha', 6), Member('Diona', 6), Member('Odette', 2), Member('Tsaritsa', 2, True)]
    weapons = ['Staff of Homa', 'The Stringless', 'Primordial Jade Cutter', 'Silverdawn']
    owned = {m.name: [w] for m, w in zip(members, weapons)}
    monkeypatch.setattr(inv, 'account_weapons', lambda n, sig, sc: owned[n])
    plan = Plan(['Odette', 'Alyosha', 'Diona', 'Tsaritsa'], [], {m.name: 0 for m in members},
                tsaritsa_mode='honor', honor_pre=2)
    mains = ['hp', 'atk', 'atk_', 'atk_', 'critRate_']
    items = [dict(id=m.name + slot, slotKey=slot, mainStatKey=main, rarity=5, level=20,
                  location=GOOD_KEY.get(m.name, m.name), setKey='DisenchantmentInDeepShadow', substats=[])
             for m in members for slot, main in zip(inv.SLOTS, mains)]
    return members, plan, replace(BASELINE, account=True), {'artifacts': items}, weapons


def test_no_bursts_still_requires_a_full_unique_assignment(account):
    members, plan, scenario, export, weapons = account
    items = export['artifacts']
    for pool in ([], items[:-1], items[:-1] + [items[0]]):
        with pytest.raises(ValueError, match='Not enough artifacts|Duplicate artifact IDs'):
            inv.optimise(members, plan, scenario, {'artifacts': pool}, weapons, fixed_rotation=True)
    pieces = inv.inventory(export)
    assert inv._loadouts(pieces[:4], {}, {'DDS'}) == {}
    with pytest.raises(ValueError, match='unique ID'):
        inv._validate_rows([pieces[:5], pieces[:5]])
    with pytest.raises(ValueError, match='one artifact'):
        inv._validate_rows([pieces[:4] + [pieces[5]]])


def test_incomplete_seed_loses_even_if_the_score_does_not_increase(account, monkeypatch):
    members, plan, scenario, export, weapons = account
    export['artifacts'][-1]['location'] = ''
    monkeypatch.setattr(inv.optimizer, '_score_build', lambda ctx, gear: (1., 0.))
    result = inv.optimise_joint(members, plan, scenario, export, weapons, fixed_rotation=True)
    assert {p['id'] for p in result['pieces']} == {p['id'] for p in export['artifacts']}


def test_mixed_frontier_keeps_legal_alternatives_before_pruning():
    slots = [[inv.Piece(str(key) + slot, slot, '', key, '', (('cr', value), ('er', er)), '', 20)
              for key, value, er in [('VV', .10, .04), (None, .09, .04), ('EoSF', .08, .03)]]
             for slot in inv.SLOTS]
    table = inv._loadouts([p for choices in slots for p in choices], {'cr': 1.}, allowed={'EoSF'})
    for floor in (0., .3):
        row = inv._at_er(table[''], floor)
        assert sum(p.set_key == 'VV' for p in row) == 3
        legal = [inv.gear_for('Favonius Sword', r) for r in product(*slots) if sum(p.set_key == 'VV' for p in r) < 4]
        expected = max(g.artifact_stats['cr'] for g in legal if g.artifact_stats['er'] >= floor)
        assert inv.gear_for('Favonius Sword', row).artifact_stats['cr'] == pytest.approx(expected)


def test_inventory_shortage_cannot_excuse_an_affordable_strict_opening(account):
    members, plan, scenario, export, weapons = account
    plan = replace(plan, q_every={**plan.q_every, 'Tsaritsa': 2})
    pieces = inv.inventory(export)
    gear = [inv.gear_for(w, [p for p in pieces if p.location == GOOD_KEY.get(m.name, m.name)]) for m, w in zip(members, weapons)]
    ctx = inv._InventoryContext(members, plan, replace(scenario, require_bursts=True))
    theory = [replace(g, artifact_stats=None) for g in gear]
    assert ctx.er_cap(gear) == FightContext(members, plan, scenario).er_cap(theory)
    replay = FightContext(members, plan, ctx.scenario)
    assert replay.er_cap(gear) == ctx.er_cap(gear)
    assert replay.ev(gear).counted_misses() == ctx.ev(gear).counted_misses()
    assert replay.ev(gear).dps(gear) == 0.
    assert ctx.targets(gear)[3] > 0.
    with pytest.raises(ValueError, match='No inventory fit'):
        inv.optimise_joint(members, plan, scenario, export, weapons, fixed_rotation=True, fixed_weapons=True)

    caps = {m.name: 1. for m in members}
    result = inv.optimise_joint(members, plan, scenario, export, weapons, fixed_rotation=True,
                                fixed_weapons=True, opening_caps=caps)
    assert result['dps'] > 0.
    assert result['plan'] == plan
