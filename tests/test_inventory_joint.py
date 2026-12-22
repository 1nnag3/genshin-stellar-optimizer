"""Exercise the inventory search with synthetic GOOD snapshots. No account files are read or written."""
from dataclasses import replace
from itertools import product

import pytest

from gdu import inventory as inv
from gdu.optimizer import FightContext
from gdu.owned import GOOD_KEY
from gdu.rotation import BASELINE, WHEN_AVAILABLE, Member, Plan


def test_er_frontier_keeps_mixed_two_piece_bonuses_and_off_piece():
    pieces = []
    for slot in inv.SLOTS:
        for key, er, atk in [('DDS', .05, .1), ('ES', .03, .05), ('EoSF', .02, .04)]:
            if slot == 'sands' and key == 'ES':
                er = .518
            pieces.append(inv.Piece(key + slot, slot, '', key, 'er', (('er', er), ('atk_pct', atk)), '', 20))
    table = inv._loadouts(pieces, {'atk_pct': 1.}, {'DDS', 'ES', 'EoSF'})
    assert inv._at_er(table['DDS'], .719) is None
    four = inv._at_er(table['DDS'], .718)
    assert inv.gear_for('Favonius Sword', four).artifact_set == 'DDS'
    assert four[2].id == 'ESsands'
    mixed = inv._at_er(table[''], 1.038)
    assert inv.gear_for('Favonius Sword', mixed).artifact_stats['er'] == pytest.approx(1.038)


def _piece(name, slot, main, er=0, cr=14):
    subs = [{'key': 'critRate_', 'value': cr}] if slot != 'circlet' else []
    if er:
        subs.append({'key': 'enerRech_', 'value': er})
    return dict(id=name + slot, slotKey=slot, location=GOOD_KEY.get(name, name), mainStatKey=main, substats=subs,
                setKey='DisenchantmentInDeepShadow', rarity=5, level=20)


@pytest.fixture
def team(monkeypatch):
    members = [Member('Alyosha', 6), Member('Diona', 6), Member('Odette', 2), Member('Tsaritsa', 2, True)]
    plan = Plan(['Odette', 'Alyosha', 'Diona', 'Tsaritsa'], [],
                {m.name: int(m.name == 'Tsaritsa') for m in members}, tsaritsa_mode='honor', honor_pre=2, honor_tail=10)
    scenario = replace(BASELINE, account=True, free_beams=True)
    weapons = ['Staff of Homa', 'The Stringless', 'Favonius Sword', 'Silverdawn']
    options = {m.name: [w] for m, w in zip(members, weapons)}
    options['Odette'].append('Primordial Jade Cutter')
    monkeypatch.setattr(inv, 'account_weapons', lambda n, sig, sc: options[n])
    mains = ['hp', 'atk', 'atk_', 'atk_', 'critRate_']
    pieces = [_piece(m.name, slot, main, er=14 if m.name == 'Tsaritsa' and slot == 'plume' else 0)
              for m in members for slot, main in zip(inv.SLOTS, mains)]
    pieces.extend([_piece('', 'flower', 'hp', er=11, cr=12), _piece('YaeMiko', 'flower', 'hp', er=15, cr=16)])
    return members, plan, scenario, {'artifacts': pieces}, weapons


def test_losing_favonius_refits_the_carry_during_the_sword_trial(team):
    members, plan, scenario, export, weapons = team
    pieces = {p.id: p for p in inv.inventory(export)}
    # Without the extra ER, switching only Odette's weapon loses Tsaritsa's opening Burst.
    ctx = FightContext(members, plan, scenario)
    seed = [inv.gear_for(w, [p for p in pieces.values() if p.location == GOOD_KEY.get(m.name, m.name)]) for m, w in zip(members, weapons)]
    assert not ctx.ev(seed).tl.burst_missed
    seed[2] = replace(seed[2], weapon='Primordial Jade Cutter')
    assert ctx.ev(seed).tl.burst_missed
    result = inv.optimise(members[::-1], plan, scenario, export, weapons[::-1], fixed_rotation=True, allow_others=False)
    assert result['gear'][2].weapon == 'Primordial Jade Cutter'
    assert result['gear'][3].artifact_stats['er'] == pytest.approx(.25)
    assert result['plan'] == plan
    assert result['dps'] > result['start_dps']
    assert len({x['id'] for x in result['pieces']}) == 20
    for m, gear in zip(members, result['gear']):
        row = [pieces[x['id']] for x in result['pieces'] if x['character'] == m.name]
        assert all(p.location != 'YaeMiko' for p in row)
        assert gear == inv.gear_for(gear.weapon, row)
    fresh = FightContext(members, result['plan'], scenario)
    assert not fresh.ev(result['gear']).tl.burst_missed
    assert result['dps'] == pytest.approx(fresh.dps(result['gear']))


def test_fixed_weapons_and_flexible_burst_are_preserved(team):
    members, plan, scenario, export, weapons = team
    plan = replace(plan, q_every={**plan.q_every, 'Diona': WHEN_AVAILABLE})
    result = inv.optimise(members, plan, scenario, export, weapons, fixed_rotation=True, fixed_weapons=True)
    assert result['plan'].q_every['Diona'] == WHEN_AVAILABLE
    assert [g.weapon for g in result['gear']] == weapons
    assert result['dps'] > 0
    with pytest.raises(ValueError, match='legal weapon'):
        inv.optimise(members, plan, scenario, export, weapons[::-1], fixed_weapons=True)


def test_gear_converges_again_after_rotation_change(team, monkeypatch):
    members, plan, scenario, export, weapons = team
    improved = replace(plan, honor_pre=4)
    monkeypatch.setattr(inv, 'rotation_trials', lambda *args, **kwargs: [improved])
    sweeps = []
    result = inv.optimise(members, plan, scenario, export, weapons, fixed_weapons={'Odette': 'Favonius Sword'},
                          progress=lambda step, i, score: sweeps.append((step, i)))
    assert result['plan'] == improved
    assert result['gear'][2].weapon == 'Favonius Sword'
    assert set(sweeps) == {(step, i) for step in (0, 1) for i in range(4)}
    assert result['dps'] == pytest.approx(FightContext(members, improved, scenario).dps(result['gear']))


def test_fixed_infeasible_plan_does_not_return_a_zero_score(team):
    members, plan, scenario, export, weapons = team
    plan = replace(plan, q_every={**plan.q_every, 'Diona': 1})
    with pytest.raises(ValueError, match='No inventory fit'):
        inv.optimise(members, plan, scenario, export, weapons, fixed_weapons=True, fixed_rotation=True)


def test_two_piece_swaps_find_the_best_crit_balance(team, monkeypatch):
    """CRIT Rate and CRIT DMG multiply, so fixed stat weights overshoot and pick all of one."""
    members, plan, scenario, export, weapons = team
    mains = dict(zip(inv.SLOTS, ['hp', 'atk', 'atk_', 'atk_', 'critRate_']))
    for slot, main in mains.items():
        for tag, sub in (('rate', ('critRate_', 24)), ('damage', ('critDMG_', 40)), ('both', ('critRate_', 9))):
            piece = _piece('', slot, main)
            piece['id'] = tag + slot
            piece['substats'] = [{'key': sub[0], 'value': sub[1]}]
            if tag == 'both':
                piece['substats'].append({'key': 'critDMG_', 'value': 21})
            export['artifacts'].append(piece)
    kwargs = dict(fixed_rotation=True, fixed_weapons=True, set_handoffs=False)
    result = inv.optimise(members, plan, scenario, export, weapons, **kwargs)
    # Exhaustive check: no loadout of the carry, given everyone else's pieces, does better.
    pieces = {p.id: p for p in inv.inventory(export)}
    taken = {x['id'] for x in result['pieces'] if x['character'] != 'Tsaritsa'}
    ctx = FightContext(members, plan, replace(scenario, require_bursts=True))
    scores = []
    for row in product(*([p for p in pieces.values() if p.slot == s and p.id not in taken] for s in inv.SLOTS)):
        gear = list(result['gear'])
        gear[3] = inv.gear_for(weapons[3], row)
        scores.append(ctx.dps(gear))
    assert result['dps'] == pytest.approx(max(scores))
    monkeypatch.setattr(inv._Refit, 'swaps', lambda self, i, build: build)
    assert inv.optimise(members, plan, scenario, export, weapons, **kwargs)['dps'] < result['dps']


def test_rotations_are_tried_after_each_gear_sweep(team, monkeypatch):
    members, plan, scenario, export, weapons = team
    sweeps, calls = [], []

    def trials(*args, **kwargs):
        calls.append(len(sweeps))
        return []

    monkeypatch.setattr(inv, 'rotation_trials', trials)
    inv.optimise(members, plan, scenario, export, weapons, progress=lambda step, i, score: sweeps.append(step))
    assert calls[0] == len(members)
    assert calls == [len(members) * (n + 1) for n in range(len(calls))]


def test_weapon_shortlist_keeps_the_held_weapon_and_favonius(monkeypatch):
    ranked = ['Best', 'Second', 'Third', 'Favonius Sword', 'Held']
    search = inv._Refit.__new__(inv._Refit)
    search.build = inv._Build([inv.gear_for('Held', ())], [()], (0.,), 0)
    monkeypatch.setattr(inv._Refit, 'screen', lambda self, i, weapons: ranked)
    assert search.shortlist(0, sorted(ranked)) == ['Best', 'Second', 'Favonius Sword', 'Held']
    assert search.shortlist(0, ['Held', 'Third']) == ['Held', 'Third']
