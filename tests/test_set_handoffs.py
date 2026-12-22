"""Check coordinated four-piece changes against in-memory GOOD exports. No file output."""
from dataclasses import replace

import pytest

from gdu import inventory as inv
from gdu.optimizer import FightContext, allowed_sets
from gdu.rotation import BASELINE, WHEN_AVAILABLE, Member, default_plan


def _case():
    members = [Member('Odette', 2), Member('Sandrone', 2, True), Member('Vody', 2, True), Member('Yae', 1)]
    weapons = ['The Flute', 'A Teaspoon of Transcendence', 'Hymn of the Maelstrom', 'The Widsith']
    plan = replace(default_plan(members), q_every=dict(Odette=WHEN_AVAILABLE, Sandrone=WHEN_AVAILABLE,
                                                     Vody=WHEN_AVAILABLE, Yae=0))
    sets = ['TenacityOfTheMillelith', 'DisenchantmentInDeepShadow', 'HeartOfTheFurnace', 'GoldenTroupe']
    pieces = []
    for m, key in zip(members, sets):
        mains = ('hp', 'atk', 'hp_', 'hp_', 'hp_') if m.name == 'Odette' else ('hp', 'atk', 'atk_', 'atk_', 'critRate_')
        for slot, main in zip(inv.SLOTS, mains):
            subs = [dict(key='critDMG_', value=12.4), dict(key='enerRech_', value=5.2)]
            pieces.append(dict(id=key + slot, slotKey=slot, mainStatKey=main, rarity=5, level=20,
                               substats=subs, location=inv.location_key(m.name), setKey=key))
    return members, plan, replace(BASELINE, account=True, require_bursts=True), {'artifacts': pieces}, weapons


@pytest.mark.parametrize('boss', ['', 'Guardian'])
def test_handoff_breaks_single_wearer_stalemate(boss):
    members, plan, scenario, export, weapons = _case()
    scenario = replace(scenario, boss=boss)
    # Every piece is taken. Neither support can change alone, but exchanging
    # Heart of the Furnace and Tenacity gives Vody the HP build and Odette ATK.
    result = inv.optimise_joint(members, plan, scenario, export, weapons, fixed_rotation=True, fixed_weapons=True)
    assert result['dps'] > result['start_dps']
    gear = result['gear']
    assert gear[0].artifact_set == 'HotF'
    assert gear[2].artifact_set == 'ToM'
    assert [g.weapon for g in gear] == weapons
    assert result['plan'] == plan
    pieces = {p.id: p for p in inv.inventory(export)}
    assert {p['id'] for p in result['pieces']} == set(pieces)
    for m, g in zip(members, gear):
        chosen = [pieces[p['id']] for p in result['pieces'] if p['character'] == m.name]
        assert g == inv.gear_for(g.weapon, chosen)
        assert not g.artifact_set or g.artifact_set in allowed_sets(m.name, scenario)
    ev = FightContext(members, plan, scenario).ev(gear)
    assert not ev.missed_bursts()
    assert not ev.unreliable_favonius()
    assert ev.dps(gear) == pytest.approx(result['dps'])


def test_handoff_reversed_seed_and_opt_out():
    members, plan, scenario, export, weapons = _case()

    def search(**options):
        return inv.optimise_joint(members, plan, scenario, export, weapons, fixed_rotation=True, fixed_weapons=True,
                                  **options)

    base = search(set_handoffs=False)
    assert base['dps'] == pytest.approx(base['start_dps'])
    assert search(passes=0)['dps'] == pytest.approx(base['dps'])
    improved = search(set_handoffs=True)
    for item in export['artifacts']:
        if item['location'] == inv.location_key('Odette'):
            item['location'] = inv.location_key('Vody')
        elif item['location'] == inv.location_key('Vody'):
            item['location'] = inv.location_key('Odette')
    reversed_seed = search(set_handoffs=True)
    assert improved['dps'] == pytest.approx(reversed_seed['dps'])
    assert reversed_seed['dps'] >= reversed_seed['start_dps']


def test_displaced_member_cannot_take_illegal_set_or_other_characters_reserved_pieces():
    members, plan, scenario, export, weapons = _case()
    # Odette's HP pieces would benefit Vody, but Vody cannot equip a four-piece
    # Blizzard Strayer. An apparently free ATK set is reserved by another team.
    for item in export['artifacts']:
        if item['location'] == inv.location_key('Odette'):
            item['setKey'] = 'BlizzardStrayer'
        elif item['location'] == inv.location_key('Vody'):
            item['setKey'] = 'TenacityOfTheMillelith'
    reserve = [dict(p, id='reserve' + p['slotKey'], location='Bennett', setKey='HeartOfTheFurnace')
               for p in export['artifacts'][:5]]
    export['artifacts'].extend(reserve)
    result = inv.optimise_joint(members, plan, scenario, export, weapons, fixed_rotation=True, fixed_weapons=True,
                                allow_others=False, set_handoffs=True)
    assert all(not p['id'].startswith('reserve') for p in result['pieces'])
    assert result['gear'][2].artifact_set != 'BS'
    assert len({p['id'] for p in result['pieces']}) == 20


def test_handoff_cannot_trade_a_required_burst_for_more_damage():
    members, plan, scenario, export, weapons = _case()
    plan = replace(plan, q_every={**plan.q_every, 'Odette': 1})
    for item in export['artifacts']:
        if item['location'] == inv.location_key('Odette'):
            if item['slotKey'] == 'sands':
                item['mainStatKey'] = 'enerRech_'
                item['substats'].pop()
            else:
                item['substats'][1]['value'] = 20.
    ctx = FightContext(members, plan, scenario)
    pieces = inv.inventory(export)
    worn = [inv.gear_for(w, [p for p in pieces if p.location == inv.location_key(m.name)])
            for w, m in zip(weapons, members)]
    swapped = list(worn)
    swapped[0] = replace(worn[2], weapon=weapons[0])
    swapped[2] = replace(worn[0], weapon=weapons[2])
    assert not ctx.ev(worn).counted_misses()
    assert ctx.ev(swapped).counted_misses()
    assert ctx.ev(swapped).damage(swapped).sum() > ctx.ev(worn).damage(worn).sum()
    result = inv.optimise_joint(members, plan, scenario, export, weapons, fixed_rotation=True, fixed_weapons=True,
                                set_handoffs=True)
    assert result['dps'] >= result['start_dps']
    assert not ctx.ev(result['gear']).counted_misses()
