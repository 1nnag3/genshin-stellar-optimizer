"""Check the characters played from data (gdu.kits.scripted): that every file runs, and that the engine follows its own rules."""
import numpy as np
import pytest

from gdu import kit_buffs
from gdu.constants import HEXEREI
from gdu.data import character, scripted_names
from gdu.optimizer import FightContext, initial_gear
from gdu.rotation import BASELINE, Member, simulate, standard_plan

FILLERS = ('Bennett', 'Xiangling', 'Zhongli', 'Furina')
LUNAR_TEAM = ('Flins', 'Ineffa', 'Columbina', 'Aino')
STEP_KEYS = {'do', 'if', 'times', 'cons', 'below'}
EFFECTS = {'hit', 'open', 'close', 'count', 'clear', 'move', 'scale', 'cast', 'hasten', 'particles', 'energy', 'heal', 'hp',
           'bond', 'do', 'burst_cores', 'remove_cores', 'harmony'}


def _team(name, cons=0):
    return [Member(name, cons)] + [Member(n, 6 if character(n)['rarity'] == 4 else 0) for n in FILLERS if n != name][:3]


def _simulate(names, cons=0):
    members = [Member(n, cons) for n in names]
    return simulate(members, standard_plan(members), BASELINE)


@pytest.mark.parametrize('name', scripted_names())
def test_every_character_fights_at_c0_and_c6(name):
    for cons in (0, 6):
        members = _team(name, cons)
        ctx = FightContext(members, standard_plan(members), BASELINE)
        gear, ev = ctx.fitted_eval(initial_gear(ctx))
        i = ctx.names.index(name)
        damage = ev.damage(gear)
        assert np.isfinite(damage).all()
        assert damage[ev.tl.arrays['owner'] == i].sum() > 0.
        assert {'skill', 'burst'} & {ability for who, ability, _ in ev.tl.casts if who == name}


@pytest.mark.parametrize('name', scripted_names())
def test_every_script_names_things_that_exist(name):
    data = character(name)
    script = data['script']
    actions = script['actions']
    for key in ('turn', 'carry_turn', 'loop', 'finish'):
        for step in script.get(key, ()):
            step = {'do': step} if isinstance(step, str) else step
            assert set(step) <= STEP_KEYS and step['do'] in actions, (key, step)
    effects = [effect for action in actions.values() for effect in action['do']]
    effects += [effect for trigger in script.get('on', ()) for effect in trigger['do']]
    labels = set()
    for effect in effects:
        assert set(effect) & EFFECTS, effect
        if 'do' in effect:
            assert effect['do'] in actions
        if 'hit' in effect:
            keys = effect['hit'] if isinstance(effect['hit'], list) else [effect['hit']]
            assert all(k in data['talent_group'] for k in keys), keys
            labels.add(effect.get('label') or data['labels'].get(keys[0], keys[0]))
            assert isinstance(effect.get('icd', ''), str)
    for buff in script.get('buffs', ()):
        for label in buff.get('labels', ()):
            assert label.startswith(('=', '*: ')) or label in labels, label


def test_ascendant_gleam_needs_two_moonsign_characters():
    assert _simulate(LUNAR_TEAM).ascendant
    assert not _simulate(('Flins', 'Bennett', 'Furina', 'Zhongli')).ascendant


def test_lunar_charged_replaces_electro_charged():
    kinds = {reaction for _, _, reaction in _simulate(LUNAR_TEAM).mixed_reactions}
    assert 'lunar_charged' in kinds
    assert 'electro_charged' not in kinds


def test_dendro_reactions_happen():
    kinds = {reaction for _, _, reaction in _simulate(('Alhaitham', 'Nahida', 'Kuki Shinobu', 'Yelan')).mixed_reactions}
    assert {'quicken', 'spread', 'hyperbloom'} <= kinds


def test_arcane_projections_belong_to_the_active_character():
    tl = _simulate(('Lohen', 'Nicole', 'Shenhe', 'Bennett'))
    rows = np.array([label.endswith(': Arcane Projection') for label in tl.labels])
    a = tl.arrays
    assert rows.any()
    assert (a['owner'][rows] != tl.names.index('Nicole')).any()


def test_party_counts():
    names = ('Durin', 'Klee', 'Bennett', 'Furina')
    assert kit_buffs.party_count(names, 'pyro') == 3
    assert kit_buffs.party_count(names, 'phec_types') == 2
    assert kit_buffs.party_count(names, 'phec_same') == 3
    assert kit_buffs.party_count(names, 'hexerei') == 2
    assert kit_buffs.party_count(names, 'cloud') is None


def test_hexerei_bonus_needs_a_second_member():
    def hexerei_mult(partner):
        members = [Member('Klee', 0), Member(partner, 0), Member('Bennett', 6), Member('Zhongli', 0)]
        tl = simulate(members, standard_plan(members), BASELINE)
        charged = np.array([label == 'Klee: Charged Attack' for label in tl.labels])
        return tl.arrays['mult'][charged].max()

    assert 'Durin' in HEXEREI
    assert hexerei_mult('Durin') > hexerei_mult('Dehya')


def test_arlecchinos_signature_adds_to_her_bond():
    names = ('Arlecchino', 'Bennett', 'Yelan', 'Zhongli')
    members = [Member(n, 0) for n in names]
    ctx = FightContext(members, standard_plan(members), BASELINE)
    gear = initial_gear(ctx)
    i = ctx.names.index('Arlecchino')
    peaks = []
    for weapon in ("Crimson Moon's Semblance", 'Favonius Lance'):
        gear[i].weapon = weapon
        _, ev = ctx.fitted_eval(gear)
        peaks.append(max(level for _, level in ev.tl.bond_levels['Arlecchino']))
    assert peaks[0] > peaks[1]


@pytest.mark.parametrize('names', [('Navia', 'Bennett', 'Xiangling', 'Zhongli'), ('Chiori', 'Nahida', 'Xiangling', 'Bennett')])
def test_crystallize_happens_at_most_once_per_second(names):
    times = sorted(t for t, _, first, second, _ in _simulate(names).scroll_reactions if 'geo' in (first, second))
    assert len(times) > 5
    assert np.diff(times).min() >= 1. - 1e-6


def test_iansan_and_nicole_atk_scaled_flat_atk_reaches_atk():
    for team, carry in ((('Varesa', 'Iansan', 'Chevreuse', 'Mavuika'), 'Varesa'),
                        (('Lohen', 'Nicole', 'Shenhe', 'Bennett'), 'Lohen')):
        members = sorted([Member(n, 6 if character(n)['rarity'] == 4 else 0) for n in team], key=lambda m: m.name)
        ctx = FightContext(members, standard_plan(members), BASELINE)
        gear = initial_gear(ctx)
        ev = ctx.ev(gear)
        stats, bases = ev.stat_arrays(gear)
        x, b = stats[carry], bases[carry]
        recomputed = b['base'] * (1. + x['atk_pct']) + x['flat']
        assert np.allclose(x['atk'], recomputed)
        assert np.max(x['flat'] - b['flat']) > 200.


def test_hit_quota_uses_counts_only_eligible_recipients():
    members = sorted([Member('Zibai', 0), Member('Illuga', 6), Member('Columbina', 0), Member('Albedo', 0)], key=lambda m: m.name)
    tl = simulate(members, standard_plan(members), BASELINE)
    for name, buff in kit_buffs.active_buffs(tl):
        if name == 'Illuga' and 'uses' in buff:
            s = kit_buffs.strength(tl, name, buff)
            if np.any(s > 0.):
                active = tl.arrays['owner'] == tl.arrays['active_owner']
                assert not np.any((s > 0.) & ~active)
                if buff['stat'] == 'reaction_add':
                    assert not np.any((s > 0.) & (tl.arrays['kind'] == 13))


def test_sms_gives_no_em_with_zero_moonsigns():
    from dataclasses import replace

    members = sorted([Member('Nahida', 0), Member('Xingqiu', 6), Member('Kuki Shinobu', 6), Member('Yelan', 0)], key=lambda m: m.name)
    ctx = FightContext(members, standard_plan(members), BASELINE)
    gear = initial_gear(ctx)
    yi = ctx.names.index('Yelan')
    gear_sms = list(gear)
    gear_sms[yi] = replace(gear[yi], artifact_set='SMS')
    em_base = ctx.ev(gear).stat_arrays(gear)[0]['Kuki Shinobu']['em']
    em_sms = ctx.ev(gear_sms).stat_arrays(gear_sms)[0]['Kuki Shinobu']['em']
    assert np.allclose(em_sms, em_base)


def test_mixed_aura_quicken_dendro_rate_and_lunar_horizon():
    from gdu.mixed_reactions import MixedAura

    aura = MixedAura()
    aura.application('dendro', 1., 0., 'Nahida')
    aura.application('electro', 1., .5, 'Fischl')
    assert aura.element == 'dendro' and aura.rate > 0.
    aura.application('dendro', 1., 1., 'Nahida')
    assert 'quicken' in aura.gauges and 'dendro' in aura.gauges
    aura.application('electro', 1., 1.5, 'Fischl')
    assert 'dendro' not in aura.gauges and 'quicken' in aura.gauges
    # Double Swirl records both swirled elements to scroll_reactions.
    aura2 = MixedAura()
    aura2.application('hydro', 1., 0., 'Xingqiu')
    aura2.application('electro', 1., .1, 'Fischl')
    main, _ = aura2.application('anemo', 1., .2, 'Sucrose')
    assert main == 'swirl_electro' and aura2.extra == ('swirl_hydro',) and aura2.partners['swirl_hydro'] == 'hydro'
    # lunar_hit at or past fight horizon must not mutate the previous row.
    from gdu.rotation import Simulator

    members = sorted([Member(n, 0) for n in LUNAR_TEAM], key=lambda m: m.name)
    sim = Simulator(members, standard_plan(members), BASELINE)
    sim.run()
    before = dict(sim.tl.rows[-1]) if sim.tl.rows else None
    sim.now = sim.tl.fight
    sim.tl.rows.append({'label': 'Sentinel', 'lunar': 0.})
    sim.lunar_hit('Thundercloud', 1, 1.8, 'charged', {'Flins', 'Columbina'})
    assert sim.tl.rows[-1] == {'label': 'Sentinel', 'lunar': 0.}
    assert before is None or 'label' in before


def test_team_buffs_work_without_scripted_characters():
    # Hardcoded Hydro+Electro teams enable mixed aura with tl.scripted == (); team_buffs must not index tl.scripted[0].
    members = sorted([Member('Keqing', 0), Member('Yelan', 0), Member('Furina', 0), Member('Zhongli', 0)], key=lambda m: m.name)
    tl = simulate(members, standard_plan(members), BASELINE)
    assert tl.mixed and tl.scripted == ()
    assert list(kit_buffs.active_buffs(tl)) == []
    # Two-Geo team_buffs also work when tl.scripted is empty.
    from gdu.mixed_reactions import team_buffs
    from types import SimpleNamespace

    fake = SimpleNamespace(names=['Zhongli', 'Albedo'], scripted=(), windows={})
    geo_buffs = list(team_buffs(fake))
    assert len(geo_buffs) == 2 and geo_buffs[0][0] == 'Zhongli'


def test_hasten_updates_multi_charge_skill_timers():
    from gdu.rotation import Simulator

    members = [Member('Navia', 0), Member('Bennett', 6)]
    sim = Simulator(members, standard_plan(members), BASELINE)
    sim.now = 0.
    sim.script_cooldown('Navia', 'skill', 0., {'cd': 9., 'charges': 2})
    sim.script_cooldown('Navia', 'skill', 1., {'cd': 9., 'charges': 2})
    assert sorted(sim.script_charges['Navia', 'skill']) == [9., 18.]
    sim.now = 2.
    sim.script_effect('Navia', {'hasten': 'skill', 'by': 3.}, 2., 'test')
    assert sorted(sim.script_charges['Navia', 'skill']) == [6., 15.]
    assert sim.cooldown_ready['Navia', 'skill'] == 6.
