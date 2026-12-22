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
EFFECTS = {'hit', 'open', 'close', 'count', 'clear', 'move', 'scale', 'cast', 'hasten', 'spend', 'particles', 'energy', 'heal', 'hp',
           'bond', 'do', 'burst_cores', 'harmony'}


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
