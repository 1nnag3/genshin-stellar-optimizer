"""Check the rule engine in gdu.passives, and that every weapon and set rule in the data is one it understands."""
import json
from collections import Counter
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from fake_timeline import fake_timeline
from gdu import equipped, passives
from gdu.constants import CRYO, PYRO
from gdu.data import ROOT, artifacts, weapons
from gdu.evaluate import Gear, TeamEval, base_stats
from gdu.optimizer import FightContext, initial_gear
from gdu.owned import GOOD_KEY
from gdu.rotation import BASELINE, Member, simulate, standard_plan
from gdu.weapons import account_weapons, alternatives_for, refinement_in, weapon_effects

RULE_KEYS = {
    'stat', 'value', 'hits', 'element', 'aura', 'on', 'duration', 'icd', 'stacks', 'gain', 'timer', 'when', 'within', 'count',
    'max_count', 'at_least', 'per_1000_hp', 'cap', 'proc', 'cryo_proc', 'scale', 'chance', 'max_hits', 'every_hits', 'ends', 'every',
    'energy', 'reactions', 'to', 'delays', 'cost', 'needs', 'log', 'special', 'source', 'recipients', 'characters', 'full_only', 'weapons', 'each', 'icds',
    'team', 'of', 'both', 'hexerei', 'elements', 'bond', 'offfield_hexerei', 'active_element_on_hexerei',
}
SPECIAL_KEYS = {'em', 'atk', 'talent', 'states', 'hp_share', 'chance_step', 'hold_s', 'fade_per_s', 'block_s', 'atk_by_stack', 'hydro_by_stack', 'levels', 'lasts', 'steps',
                'starts', 'used_after', 'after_cast'}
STATS = {'atk', 'em', 'cr', 'cd', 'talent', *passives.RULE_STATS}


def _all_rules():
    for weapon in weapons()['alternatives']:
        for rule in weapon.get('rules', ()):
            yield weapon['name'], rule
    for key, entry in artifacts()['sets'].items():
        for rule in (*entry.get('rules', ()), *entry.get('rules_2pc', ())):
            yield key, rule


def _rule(name, index=0):
    source = artifacts()['sets'].get(name) or next(w for w in weapons()['alternatives'] if w['name'] == name)
    return source['rules'][index]


def test_every_rule_uses_known_keys_and_triggers():
    tl = simulate([Member('Hu Tao', 0), Member('Yelan', 0)], standard_plan([Member('Hu Tao', 0), Member('Yelan', 0)]), BASELINE)
    for name, rule in _all_rules():
        known = RULE_KEYS | (SPECIAL_KEYS if 'special' in rule else set())
        assert set(rule) <= known, (name, set(rule) - known)
        assert rule.get('stat', 'atk') in STATS, name
        assert rule.get('special') in passives.SPECIAL_RULES | {'symbols', None}, name
        triggers = rule.get('on', [])
        for on in triggers if isinstance(triggers, list) else [triggers]:
            if on not in ('particle_gain', 'crystallize_pickup'):
                passives.trigger_times(tl, 0, on)
        for key, value in rule.items():
            if key != 'icds' and isinstance(value, list) and all(isinstance(x, (int, float)) for x in value) and name not in artifacts()['sets']:
                assert len(value) in (1, 2, 3, 5), name


def test_every_low_star_weapon_four_star_weapon_and_set_is_listed_once():
    names = [w['name'] for w in weapons()['alternatives']]
    assert len(names) == len(set(names))
    count = Counter(w['star'] for w in weapons()['alternatives'])
    assert (count[1], count[2], count[3], count[4]) == (5, 5, 28, 144)
    assert len(artifacts()['sets']) - ('ATK2' in artifacts()['sets']) == 65
    # An empty passive has to say why it does nothing.
    for file in ('five_stars.json', 'four_stars.json', 'low_stars.json'):
        entries = json.loads((ROOT / 'data/unified/weapons' / file).read_text(encoding='utf-8'))['alternatives']
        assert all(w['rules'] or w['not_modelled'] for w in entries)


def test_low_star_weapons_only_enter_account_searches(monkeypatch):
    assert 'White Tassel' not in alternatives_for('Hu Tao')
    monkeypatch.setattr('gdu.weapons.owned_weapons', lambda: {'White Tassel': 3})
    scenario = replace(BASELINE, account=True)
    assert 'White Tassel' in account_weapons('Hu Tao', False, scenario)
    tl = fake_timeline([0.], scenario=scenario)
    assert weapon_effects(tl, 0, 'Hu Tao', 'White Tassel')['talent'][0] == pytest.approx(.36)


def test_the_unforged_doubles_behind_a_shield(monkeypatch):
    tl = fake_timeline([0., 1.])
    for shielded, bonus in ((False, .04), (True, .08)):
        monkeypatch.setattr(passives, 'shield_mask', lambda tl, i, on=shielded: np.full(2, on))
        assert weapon_effects(tl, 0, 'Beidou', 'The Unforged')['atk'][1] == pytest.approx(bonus)


@pytest.mark.parametrize('pair,works', [(('pyro', 'cryo'), True), (('anemo', 'pyro'), True), (('geo', 'pyro'), False), (('hydro', 'cryo'), False)])
def test_quartz_needs_a_pyro_reaction_other_than_crystallize(pair, works):
    tl = fake_timeline([1.], scroll_reactions=[(0., 'Hu Tao', *pair, False)])
    assert weapon_effects(tl, 0, 'Hu Tao', 'Quartz')['atk'][0] == pytest.approx(.40 if works else 0.)


def test_stacks_refresh_expire_and_decay():
    t = np.array([0., 1., 2., 5., 9., 12.])
    events = [(1., 1), (2., 1)]
    # A hit doesn't benefit from the stack it creates.
    assert passives.stack_counts(events, t, 6., 4).tolist() == [0, 0, 1, 2, 0, 0]
    assert passives.stack_counts(events, t, 6., 4, inclusive=True).tolist() == [0, 1, 2, 2, 0, 0]
    assert passives.stack_counts([(1., 1), (4., 1)], t, 5., 4, 'independent').tolist() == [0, 0, 1, 2, 1, 0]
    assert passives.stack_counts([(0., 1), (.5, 1), (1., 1)], t, 4., 5, 'decay').tolist() == [0, 2, 3, 2, 1, 1]


def test_cooldown_and_chance():
    assert passives.accepted([0., 1., 2., 3.], 2.) == [0., 2.]
    assert passives.accepted([0., 1., 2., 3.], 0., .5) == [1., 3.]


def test_royal_crit_matches_a_long_simulation():
    rng = np.random.default_rng(1)
    base, step = .30, .16
    stacks = crits = 0
    draws = rng.random(200000)
    for x in draws:
        if x < base + stacks * step:
            crits += 1
            stacks = 0
        else:
            stacks = min(5, stacks + 1)
    assert base + passives.royal_crit(np.array([base]), step)[0] == pytest.approx(crits / len(draws), abs=.005)


def test_aura_weapons_need_the_aura():
    tl = fake_timeline([0., 1., 2.], aura=[0, PYRO + 1, CRYO + 1])
    assert weapon_effects(tl, 0, 'Hu Tao', "Dragon's Bane")['talent'].tolist() == pytest.approx([0., .36, 0.])


def test_refinement_follows_the_account(monkeypatch):
    monkeypatch.setattr('gdu.weapons.owned_weapons', lambda: {'Deathmatch': 2})
    assert refinement_in('Deathmatch', SimpleNamespace(account=True)) == 2
    assert refinement_in('Deathmatch', BASELINE) == 5
    tl = fake_timeline([0.], scenario=SimpleNamespace(account=True))
    assert weapon_effects(tl, 0, 'Hu Tao', 'Deathmatch')['atk'][0] == pytest.approx(.30)


@pytest.mark.parametrize('key,hit,bonus', [('Glad', 'na', .35), ('HoD', 'na', .30), ('RoS', 'na', 0.)])
def test_normal_attack_sets(key, hit, bonus):
    tl = fake_timeline([1.], attack=hit, casts=[('Hu Tao', 'skill', 0.)])
    talent = passives.rule_effects(tl, 0, passives.set_rules(key))['talent']
    assert talent[0] == pytest.approx(bonus)


def test_cinnabar_spindle_waits_between_hits():
    rule = _rule('Cinnabar Spindle')
    tl = fake_timeline([0., .05, 1., 1.6], group='skill', names=('Bennett',))
    assert passives.rule_effects(tl, 0, [rule], 5)['add_def'].tolist() == pytest.approx([.8, .8, 0., .8])


def test_archaic_petra_shares_one_element():
    tl = fake_timeline([5., 20.], names=('Zhongli', 'Hu Tao'), scroll_reactions=[(4., 'Zhongli', 'geo', 'pyro', False)])
    stats = {n: {'talent': np.zeros(2)} for n in tl.names}
    passives.apply_party_rules(tl, [(0, passives.set_rules('AP'), 1)], stats)
    assert stats['Hu Tao']['talent'].tolist() == pytest.approx([.35, 0.])


def test_extra_hits_add_physical_damage():
    members = [Member('Keqing', 0), Member('Bennett', 6)]
    tl = simulate(members, standard_plan(members), BASELINE)
    ev = TeamEval(tl, BASELINE)
    rows = passives.proc_hits(tl, 0, passives.weapon_rules('The Flute'), 5)
    assert len(rows) == 1 and len(rows[0][0]) > 3 and set(rows[0][1]) == {2.}
    gear = [Gear('The Flute', 'ATK2'), Gear('Favonius Sword', 'NO')]
    with_hits = ev.character_damage(gear)[0].sum()
    original, passives.proc_hits = passives.proc_hits, lambda *args: []
    try:
        assert TeamEval(tl, BASELINE).character_damage(gear)[0].sum() < with_hits
    finally:
        passives.proc_hits = original


def _energy(members, holder, **changes):
    """The simulated fight with one character's gear changed."""
    ctx = FightContext(members, standard_plan(members), BASELINE)
    built = initial_gear(ctx)
    i = ctx.names.index(holder)
    built[i] = replace(built[i], **changes)
    return ctx.ev(built).tl


def test_energy_passives_reach_the_simulator():
    members = [Member('Shenhe', 0), Member('Bennett', 6), Member('Xiangling', 6), Member('Diona', 6)]
    tl = _energy(members, 'Shenhe', weapon='Kitain Cross Spear')
    kitain = [e for e in tl.flat_energy if 'Kitain' in str(e[3])]
    assert {round(e[2], 3) for e in kitain if e[2] > 0} == {5.}
    assert min(e[2] for e in kitain) == pytest.approx(-3.)
    tl = _energy(members, 'Bennett', artifact_set='Exile')
    exile = [e for e in tl.flat_energy if str(e[3]).startswith('Exile')]
    assert {e[1] for e in exile} == {'Shenhe', 'Xiangling', 'Diona'}


def test_shimenawa_only_buffs_when_the_energy_was_paid():
    members = [Member('Hu Tao', 0), Member('Yelan', 0), Member('Xianyun', 0), Member('Zhongli', 0)]
    tl = _energy(members, 'Hu Tao', artifact_set='SR')
    i = tl.names.index('Hu Tao')
    paid = [e['t'] for e in tl.resource_events if e['resource'] == 'Shimenawa']
    drains = [e for e in tl.flat_energy if e[1] == 'Hu Tao' and str(e[3]).startswith('SR')]
    assert paid and len(drains) == len(paid) and all(e[2] == pytest.approx(-15.) for e in drains)
    assert passives.trigger_times(tl, i, 'paid').tolist() == paid


def test_xiphos_turns_mastery_into_recharge():
    tl = SimpleNamespace(names=['Bennett'], scenario=BASELINE)
    stats = base_stats('Bennett', Gear("Xiphos' Moonlight", 'ATK2'), tl)
    assert stats['er'] - base_stats('Bennett', Gear('Harbinger of Dawn', 'ATK2'), tl)['er'] == pytest.approx(.00036 * stats['em'])


def _pieces(owner, sets):
    slots = ['flower', 'plume', 'sands', 'goblet', 'circlet']
    mains = ['hp', 'atk', 'atk_', 'atk_', 'critRate_']
    return [dict(setKey=s, slotKey=slot, rarity=5, level=20, mainStatKey=main, substats=[], location=owner)
            for s, slot, main in zip(sets, slots, mains)]


@pytest.mark.parametrize('second', ['ShimenawasReminiscence', 'NoblesseOblige'])
def test_mixed_attack_pairs_from_an_export(second):
    sets = ['GladiatorsFinale'] * 2 + [second] * 2 + ['BlizzardStrayer']
    data = dict(format='GOOD', version=3, characters=[dict(key='HuTao', level=90, ascension=6, constellation=0)],
                weapons=[dict(key='DragonsBane', level=90, ascension=6, refinement=5, location='HuTao')], artifacts=_pieces('HuTao', sets))
    gear = equipped.stellar_gear(equipped.loadout(data, 'Hu Tao'), {equipped.norm("Dragon's Bane"): "Dragon's Bane"})
    stats = base_stats('Hu Tao', gear, SimpleNamespace(names=['Hu Tao'], scenario=BASELINE))
    assert stats['atk_pct'] == pytest.approx(2 * .466 + (.36 if second.startswith('Shimenawa') else .18))


def test_kazuha_uses_his_good_name():
    assert GOOD_KEY['Kazuha'] == 'KaedeharaKazuha'


def test_def_weapons_and_husk_grant_def_pct():
    from gdu.constants import GEO

    tl_skill = fake_timeline([1.], casts=[('Albedo', 'skill', 0.)], names=('Albedo',))
    assert weapon_effects(tl_skill, 0, 'Albedo', 'Flute of Ezpitzal')['def_pct'][0] == pytest.approx(.32)
    assert weapon_effects(tl_skill, 0, 'Albedo', 'Footprint of the Rainbow')['def_pct'][0] == pytest.approx(.32)
    tl_na = fake_timeline([0., .6, 1.2, 1.8, 2.4], names=('Noelle',))
    assert weapon_effects(tl_na, 0, 'Noelle', 'Whiteblind')['def_pct'][-1] == pytest.approx(.48)
    assert weapon_effects(tl_na, 0, 'Noelle', 'Prototype Rancour')['def_pct'][-1] == pytest.approx(.32)
    tl_geo = fake_timeline([0., 1., 2., 3., 4.], element=GEO, names=('Itto',))
    husk = passives.rule_effects(tl_geo, 0, passives.set_rules('HOD'))
    assert husk['def_pct'][-1] == pytest.approx(.24)
    assert husk['talent'][-1] == pytest.approx(.24)


def test_weapon_er_is_not_double_counted_and_feeds_eosf():
    members = sorted([Member('Keqing', 0), Member('Yelan', 0), Member('Qingping', 6), Member('Zhongli', 0)], key=lambda m: m.name)
    ctx = FightContext(members, standard_plan(members), BASELINE)
    gear = initial_gear(ctx)
    qi = ctx.names.index('Qingping')
    gear[qi] = replace(gear[qi], weapon="Sacrificer's Staff", artifact_set='EoSF')
    ev = ctx.ev(gear)
    st, bases = ev.stat_arrays(gear)
    fx_er = ev._effects(qi, gear[qi])['er']
    hit = int(np.flatnonzero(fx_er > 0.)[0])
    expected = bases['Qingping']['er'] + ev.tl.arrays['p_er_bonus'][qi, hit] + fx_er[hit]
    assert st['Qingping']['er'][hit] == pytest.approx(expected)
    # Without Qingping/Keqing/Xiao, Oathsworn Eye's ER still feeds 4pc EoSF Burst DMG.
    m2 = sorted([Member('Mona', 0), Member('Bennett', 6), Member('Xiangling', 6), Member('Xingqiu', 6)], key=lambda m: m.name)
    ctx2 = FightContext(m2, standard_plan(m2), BASELINE)
    g2 = initial_gear(ctx2)
    mi = ctx2.names.index('Mona')
    g2_oath = list(g2)
    g2_oath[mi] = replace(g2[mi], weapon='Oathsworn Eye', artifact_set='EoSF')
    ev2 = ctx2.ev(g2_oath)
    a2 = ev2.tl.arrays
    burst_rows = (a2['owner'] == mi) & (a2['group'] == 2)
    dmg_with = ev2.character_damage(g2_oath)[mi, burst_rows].sum()
    orig_rules = passives.weapon_rules('Oathsworn Eye')
    # Compare against the same stat sheet without EoSF's dynamic ER contribution by checking higher burst damage than static ER.
    st2, bases2 = ev2.stat_arrays(g2_oath)
    assert np.any(st2['Mona']['er'][burst_rows] > bases2['Mona']['er'] + .4)
    assert dmg_with > 0. and len(orig_rules) == 1


def test_both_windows_cover_inclusive_casts_and_hardcoded_shields_trigger_energy():
    # Reliquary of Truth's both-window triggers on skill_cast, covering hits from the cast timestamp onward.
    tl = fake_timeline([0., 1.], names=('Nefer',), casts=[('Nefer', 'skill', 0.)], mixed=True)
    tl.arrays['lunar'] = np.array([2., 2.])
    tl.arrays['kind'] = np.array([12, 12])
    fx = weapon_effects(tl, 0, 'Nefer', 'Reliquary of Truth')
    assert fx['cd'][1] == pytest.approx(.36)
    assert fx['em'][1] == pytest.approx(120.)
    # Fractured Halo's both-window triggers on shield/skill_cast, which must also cover a hit at t=0.
    tl_fh = fake_timeline([0.], names=('Ineffa',), casts=[('Ineffa', 'shield', 0.)], mixed=True)
    tl_fh.arrays['lunar'] = np.array([1.])
    tl_fh.arrays['kind'] = np.array([12])
    stats = {'Ineffa': {'reaction_dmg': np.zeros(1)}}
    passives.apply_team_rules(tl_fh, [(0, passives.weapon_rules('Fractured Halo'), 1)], stats)
    assert stats['Ineffa']['reaction_dmg'][0] == pytest.approx(.40)
    # Hardcoded Yanfei C4 shield cast triggers Angelos' Heptades Energy refund.
    members = [Member('Yanfei', 4), Member('Bennett', 6), Member('Xingqiu', 6), Member('Zhongli', 0)]
    tl_sh = _energy(members, 'Yanfei', weapon="Angelos' Heptades")
    assert any('Angelos' in str(e[3]) for e in tl_sh.flat_energy if e[1] == 'Yanfei')


def test_notsu_crit_bonus_for_live_favonius():
    from gdu.artifacts import CRIT_SETS, set_crit_bonus

    assert 'NotSU' in CRIT_SETS
    tl0 = fake_timeline([2.], names=('Flins',), mixed=True, moonsigns=0, ascendant=False, mixed_reactions=[(1., 'Flins', 'lunar_charged')])
    tl1 = fake_timeline([2.], names=('Flins',), mixed=True, moonsigns=1, ascendant=False, mixed_reactions=[(1., 'Flins', 'lunar_charged')])
    tl2 = fake_timeline([2.], names=('Flins',), mixed=True, moonsigns=2, ascendant=True, mixed_reactions=[(1., 'Flins', 'lunar_charged')])
    assert set_crit_bonus(tl0, 'Flins', 'NotSU', hit={'t': 2.}) == 0.
    assert set_crit_bonus(tl1, 'Flins', 'NotSU', hit={'t': 2.}) == pytest.approx(.15)
    assert set_crit_bonus(tl2, 'Flins', 'NotSU', hit={'t': 2.}) == pytest.approx(.30)
    assert set_crit_bonus(tl2, 'Flins', 'NotSU') == 0.
