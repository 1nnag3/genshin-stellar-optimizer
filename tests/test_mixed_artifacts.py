"""Verify mixed artifact sets in frozen theory and joint searches using synthetic GOOD pieces."""
import json
from collections import Counter
from dataclasses import asdict, replace
from itertools import product

import pytest

from gdu import artifact_dp, inventory as inv, optimizer as opt, translation as tr
from gdu.data import artifacts
from gdu.evaluate import Gear
from gdu.owned import GOOD_KEY
from gdu.rotation import BASELINE, WHEN_AVAILABLE, Member, Plan


def _row(name, keys):
    mains = ['hp', 'atk', 'atk_', 'atk_', 'critDMG_']
    return [dict(id=name + slot, location=GOOD_KEY.get(name, name), slotKey=slot, mainStatKey=main,
                 setKey=artifacts()['sets'][key]['name'].split(' (ID')[0], rarity=5, level=20,
                 substats=[dict(key='enerRech_', value=11.)] if slot == 'plume' else [])
            for slot, main, key in zip(inv.SLOTS, mains, keys)]


def _team(**cadences):
    members = [Member('Alyosha', 6), Member('Diona', 6), Member('Odette', 2), Member('Tsaritsa', 2, True)]
    plan = Plan(['Odette', 'Alyosha', 'Diona', 'Tsaritsa'], [],
                {m.name: cadences.get(m.name, 0) for m in members}, tsaritsa_mode='honor', honor_tail=10)
    return members, plan, replace(BASELINE, account=True, require_bursts=True)


@pytest.mark.parametrize('handoffs', [False, True])
def test_mixed_er_bonuses_cannot_excuse_a_payable_opening(handoffs):
    members, plan, sc = _team(Tsaritsa=1, Diona=WHEN_AVAILABLE)
    weapons = ['Favonius Lance', 'The Stringless', 'The Flute', 'Sacrificial Bow']
    pieces = _row('Alyosha', ['NO'] * 5) + _row('Diona', ['ToM'] * 5) + _row('Odette', ['HotF'] * 5)
    tsaritsa = _row('Tsaritsa', ['EoSF', 'EoSF', 'ES', 'ES', 'NO'])
    for piece in tsaritsa:
        if piece['slotKey'] != 'sands':
            piece['substats'] = [dict(key='enerRech_', value=11.)]
    spare = dict(tsaritsa[2], id='spare', location='', mainStatKey='enerRech_')
    export = dict(artifacts=pieces + tsaritsa + [spare])
    stock = inv.inventory(export)
    gear = [inv.gear_for(w, [p for p in stock if p.location == GOOD_KEY.get(m.name, m.name)]) for m, w in zip(members, weapons)]
    ctx = inv._InventoryContext(members, plan, sc)
    assert ctx.er_cap(gear)['Tsaritsa'] == pytest.approx(2.884)
    assert ctx.ev(gear).tl.er_profile['Tsaritsa'] == pytest.approx(2.146)
    assert ctx.ev(gear).counted_misses() == [(6.15, 'Tsaritsa')]
    explicit = dict(ctx.er_cap(gear), Tsaritsa=2.484)
    assert inv._InventoryContext(members, plan, sc, opening_caps=explicit).er_cap(gear) == explicit

    # A four-piece handoff can remove the two ER pairs. That lower ceiling
    # must not turn the paid 6.15 s Burst into an exempt opening miss.
    result = inv.optimise_joint(members, plan, sc, export, weapons, fixed_rotation=True, fixed_weapons=True,
                                set_handoffs=handoffs)
    ev = ctx.ev(result['gear'])
    assert result['gear'][-1].sands == 'er'
    assert ev.tl.er_profile['Tsaritsa'] == pytest.approx(2.664)
    assert (6.15, 'Tsaritsa') in ev.tl.energy_requests
    assert not ev.counted_misses()


@pytest.mark.parametrize('keys,bonus', [
    (['EoSF', 'EoSF', 'NO', 'ToM', 'HotF'], .2),
    (['EoSF'] * 5, .2),
    (['EoSF', 'ES', 'NO', 'ToM', 'HotF'], 0.),
])
def test_opening_cap_counts_each_active_er_pair_once(keys, bonus):
    members, plan, sc = _team()
    ctx = inv._InventoryContext(members, plan, sc)
    gear = opt.initial_gear(ctx)
    gear[-1] = inv.gear_for('Sacrificial Bow', inv.inventory(dict(artifacts=_row('Tsaritsa', keys))))
    assert ctx.er_cap(gear)['Tsaritsa'] == pytest.approx(2.484 + bonus)


def test_atk_pairs_translate_replay_and_avoid_competing_four_piece_sets():
    members, plan, sc = _team()
    ctx = opt.FightContext(members, plan, sc)
    theory = [Gear('Favonius Lance', 'ATK2'), Gear('The Stringless', 'ToM'),
              Gear('The Flute', 'HotF'), Gear('Silverdawn', 'DDS')]
    target = tr.freeze_theory(ctx, theory)
    pieces = _row('Alyosha', ['DDS', 'DDS', 'HotF', 'HotF', 'NO'])
    for m, g in zip(members[1:], theory[1:]):
        pieces.extend(_row(m.name, [g.artifact_set] * 5))
    stock = tr.ArtifactInventory(dict(artifacts=pieces))
    assert not stock.check([target])
    assert stock.max_er('ATK2') == pytest.approx(.11)
    team, = tr.translate_artifacts([target], stock).teams
    assert team.gear[0].artifact_set == 'ATK2'
    assert team.gear[0].artifact_stats['atk_pct'] == pytest.approx(2 * .466 + .36)
    assert tr.replay_artifacts([target], stock, team.ids) == (team,)

    # One four-piece bonus cannot substitute for the two distinct pairs on replay.
    extras = _row('spare', ['DDS'] * 5)
    more = tr.ArtifactInventory(dict(artifacts=pieces + extras))
    bad = [p['id'] for p in extras]
    with pytest.raises(ValueError, match='frozen ATK2'):
        tr.replay_artifacts([target], more, dict(team.ids, Alyosha=bad))

    # Enough pieces to form each set on its own, but Odette needs four
    # of the five remaining HotF pieces.
    scarce = tr.ArtifactInventory(dict(artifacts=extras + pieces[5:]))
    assert scarce.max_er('ATK2') is not None
    assert any('ATK2' in issue for issue in scarce.check([target]))


def test_atk_pairs_frontier_matches_exhaustive_slot_search():
    options = [[inv.Piece(slot + k, slot, '', k, 'atk_pct', (('er', er), ('cr', cr)), '', 20)
                for k, er, cr in [('HotF', .1, .02), ('DDS', .05, .08), ('SP', .0, .12), ('NO', .15, .1)]]
               for slot in inv.SLOTS]
    pool = [p for group in options for p in group]
    valid = []
    for row in product(*options):
        counts = Counter(p.set_key for p in row)
        if sum(counts[k] >= 2 for k in ('HotF', 'DDS', 'SP')) == 2:
            valid.append(inv.gear_for('The Flute', row).artifact_stats)
    table = artifact_dp.fixed_set(pool, 'ATK2', {'cr': 1.})
    assert table[0][0] == pytest.approx(max(x['er'] for x in valid))
    for floor in (0., .2, .35, .45):
        best = max(x['cr'] for x in valid if x['er'] >= floor - 1e-8)
        selected = inv._at_er(table, floor)
        assert inv.gear_for('The Flute', selected).artifact_stats['cr'] == pytest.approx(best)
    bounded = artifact_dp.fixed_set(pool, 'ATK2', {'cr': 1.}, width=4)
    assert max(er for er, _, _ in bounded) == pytest.approx(table[0][0])
    assert all(inv.gear_for('The Flute', row).artifact_set == 'ATK2' for _, _, row in bounded)
    # Two sets competing for exactly the same two slots cannot make two pairs.
    short = [p for p in pool if p.slot in ('sands', 'goblet') or p.set_key == 'NO']
    assert artifact_dp.fixed_set(short, 'ATK2', {}) == []


def test_joint_search_scores_two_atk_pairs_when_every_loose_piece_looks_stronger():
    pieces = _row('Bennett', ['BS', 'VV', 'GT', 'ToM', 'NO'])
    for piece in pieces[:4]:
        piece['substats'].append(dict(key='critRate_', value=2.7))
    pieces.extend(_row('', ['DDS', 'DDS', 'SP', 'SP', 'NO'])[:4])
    sc = replace(BASELINE, account=True, fight_seconds=5.)
    plan = Plan(['Bennett'], [], {'Bennett': 0})
    result = inv.optimise_joint([Member('Bennett', 2)], plan, sc, dict(artifacts=pieces),
                                ['Favonius Sword'], fixed_rotation=True, fixed_weapons=True)
    assert result['gear'][0].artifact_set == 'ATK2'
    assert result['dps'] > result['start_dps']


def test_mixed_pairs_restore_energy_and_conditional_damage_without_four_piece_effects():
    members = [Member('Bennett', 6), Member('Mavuika', 2)]
    plan = Plan(['Bennett', 'Mavuika'], [], dict(Bennett=0, Mavuika=0), carry_mode='Mavuika')
    ctx = inv._InventoryContext(members, plan, replace(BASELINE, fight_seconds=13.))
    pieces = _row('Bennett', ['Scroll', 'Scroll', 'GT', 'GT', 'GT'])
    pieces.extend(_row('Mavuika', ['MH', 'MH', 'OC', 'OC', 'NO']))
    stock = inv.inventory(dict(artifacts=pieces))
    gear = [inv.gear_for('Favonius Sword', stock[:5]), inv.gear_for('Favonius Greatsword', stock[5:])]
    assert not any(g.artifact_set for g in gear)
    # Reload through JSON, which turns the tuple of conditional sets into a list.
    gear = [Gear(**json.loads(json.dumps(asdict(g)))) for g in gear]
    ev = ctx.ev(gear)
    refunds = [e for e in ev.tl.energy_events if e['source'] == 'Scroll 2pc']
    assert [(e['character'], e['amount']) for e in refunds] == [('Bennett', 6.)]
    plain = [replace(g, mixed_pairs=()) for g in gear]
    assert all(e['source'] != 'Scroll 2pc' for e in ctx.ev(plain).tl.energy_events)

    # Compare the same hits through one evaluator, including its effects cache.
    base, _ = ev.stat_arrays(plain)
    stats, _ = ev.stat_arrays(gear)
    skill = ev.tl.labels == 'Bennett: Passion Overload'
    spins = ev.tl.labels == 'Mavuika: Flamestrider Charged Spin'
    assert skill.any() and spins.any()
    assert (stats['Bennett']['talent'] - base['Bennett']['talent'])[skill] == pytest.approx(.20)
    assert (stats['Mavuika']['talent'] - base['Mavuika']['talent'])[spins] == pytest.approx(.15)
    assert (stats['Mavuika']['common'] - base['Mavuika']['common'])[spins] == pytest.approx(.15)
    assert stats['Mavuika']['cr'] == pytest.approx(base['Mavuika']['cr'])


@pytest.mark.parametrize('keys', [
    ['EoSF', 'EoSF', 'Scroll', 'Scroll', 'NO'],
    ['GT', 'MH', 'GT', 'MH', 'NO'],
    ['DDS', 'DDS', 'SP', 'SP', 'NO'],
])
def test_equipped_snapshot_matches_the_same_inventory_pieces(keys):
    from gdu import equipped

    pieces = _row('Bennett', keys)
    snapshot = dict(characters=[dict(key='Bennett', level=90, ascension=6, constellation=6)],
                    weapons=[dict(key='FavoniusSword', location='Bennett', level=90, ascension=6, refinement=5)],
                    artifacts=pieces)
    row = equipped.loadout(snapshot, 'Bennett')
    direct = equipped.stellar_gear(row, {'favoniussword': 'Favonius Sword'})
    assert direct == inv.gear_for('Favonius Sword', inv.inventory(snapshot))


def test_equipped_and_inventory_need_scroll_for_the_same_bennett_burst():
    from gdu import equipped

    pieces = _row('Bennett', ['EoSF', 'EoSF', 'Scroll', 'Scroll', 'NO'])
    pieces[2]['mainStatKey'] = 'enerRech_'
    snapshot = dict(characters=[dict(key='Bennett', level=90, ascension=6, constellation=6)],
                    weapons=[dict(key='FavoniusSword', location='Bennett', level=90, ascension=6, refinement=5)],
                    artifacts=pieces)
    direct = equipped.stellar_gear(equipped.loadout(snapshot, 'Bennett'), {'favoniussword': 'Favonius Sword'})
    selected = inv.gear_for('Favonius Sword', inv.inventory(snapshot))
    members = [Member('Bennett', 6), Member('Mavuika', 2)]
    plan = Plan(['Bennett', 'Mavuika'], [], dict(Bennett=3, Mavuika=0), carry_mode='Mavuika')
    # He starts empty, so the Burst on his first turn is out of reach for any build and only the next one counts.
    sc = replace(BASELINE, require_bursts=True, fight_seconds=18.)
    teammate = Gear('Prototype Archaic', 'OC')

    def replay(context, bennett):
        ctx = context(members, plan, sc)
        gear = [bennett, teammate]
        ev = ctx.ev(gear)
        assert ctx.er_cap(gear)['Bennett'] == pytest.approx(3.258)
        assert ev.tl.er_profile['Bennett'] == pytest.approx(2.708)
        assert [e['amount'] for e in ev.tl.energy_events if e['source'] == 'Scroll 2pc'] == [6.]
        assert [t for t, n in ev.tl.energy_requests if n == 'Bennett'] == pytest.approx([16.29])
        assert not ev.counted_misses()
        return ev.dps(gear)

    score = replay(opt.FightContext, direct)
    assert score > 0.
    assert replay(inv._InventoryContext, selected) == pytest.approx(score)

    # The particles alone grant 57.27 of the required 60 Energy. Keep Emblem and remove only Scroll.
    without_scroll = [replace(selected, mixed_pairs=()), teammate]
    failed = opt.FightContext(members, plan, sc).ev(without_scroll)
    # Without a single Burst in the fight, both of his requests count as failed.
    assert failed.burst_shortfall('Bennett') == 2
    assert failed.dps(without_scroll) == 0.


def test_scroll_refund_at_full_energy_does_not_fund_bennetts_second_burst():
    from gdu import equipped

    pieces = _row('Bennett', ['EoSF', 'EoSF', 'Scroll', 'Scroll', 'NO'])
    pieces[0]['substats'] = [dict(key='enerRech_', value=5.8)]
    snapshot = dict(characters=[dict(key='Bennett', level=90, ascension=6, constellation=6)],
                    weapons=[dict(key='TheFlute', location='Bennett', level=90, ascension=6, refinement=5)],
                    artifacts=pieces)
    direct = equipped.stellar_gear(equipped.loadout(snapshot, 'Bennett'), {'theflute': 'The Flute'})
    selected = inv.gear_for('The Flute', inv.inventory(snapshot))
    members = [Member('Bennett', 6), Member('Mavuika', 2)]
    # The opening Skill triggers Scroll at full Energy. Allow time for the next refund to fund the second Burst.
    plan = Plan(['Bennett', 'Mavuika'], [], dict(Bennett=4, Mavuika=0), carry_mode='Mavuika')
    sc = replace(BASELINE, require_bursts=True, start_full_energy=True, fight_seconds=24.)
    teammate = Gear('Prototype Archaic', 'OC')

    def replay(context, bennett):
        ctx = context(members, plan, sc)
        gear = [bennett, teammate]
        ev = ctx.ev(gear)
        assert ctx.er_cap(gear)['Bennett'] == pytest.approx(2.645)
        assert ev.tl.er_profile['Bennett'] == pytest.approx(1.635)
        refunds = [e for e in ev.tl.energy_events if e['source'] == 'Scroll 2pc']
        assert [e['amount'] for e in refunds] == [6., 6.]
        assert [e['before'] for e in refunds] == pytest.approx([60., 55.917])
        assert [t for t, n in ev.tl.energy_requests if n == 'Bennett'] == pytest.approx([.42, 22.03])
        assert not ev.counted_misses()
        return ev.dps(gear)

    score = replay(opt.FightContext, direct)
    assert score > 0.
    assert replay(inv._InventoryContext, selected) == pytest.approx(score)

    # Keep Emblem and remove only Scroll. The particles alone leave Bennett short of 60 Energy.
    without_scroll = [replace(selected, mixed_pairs=()), teammate]
    failed = opt.FightContext(members, plan, sc).ev(without_scroll)
    assert [e['before'] for e in failed.tl.energy_events if e['event'] == 'missed_burst'] == pytest.approx([55.917])
    assert failed.burst_shortfall('Bennett') == 1
    assert failed.dps(without_scroll) == 0.
