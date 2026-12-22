"""Check the rule engine in gdu.passives, and that every weapon and set rule in the data is one it understands."""
from dataclasses import replace

import numpy as np
import pytest

from fake_timeline import fake_timeline
from gdu import passives
from gdu.data import artifacts, weapons
from gdu.optimizer import FightContext, initial_gear
from gdu.rotation import BASELINE, Member, simulate, standard_plan

RULE_KEYS = {
    'stat', 'value', 'hits', 'element', 'aura', 'on', 'duration', 'icd', 'stacks', 'gain', 'timer', 'when', 'within', 'count',
    'max_count', 'at_least', 'per_1000_hp', 'cap', 'proc', 'cryo_proc', 'scale', 'chance', 'max_hits', 'every_hits', 'ends', 'every',
    'energy', 'reactions', 'to', 'delays', 'cost', 'needs', 'log', 'special', 'source', 'recipients', 'characters', 'full_only', 'weapons', 'each', 'icds',
    'team', 'of', 'both', 'hexerei', 'elements', 'bond', 'offfield_hexerei',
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


@pytest.mark.parametrize('key,hit,bonus', [('Glad', 'na', .35), ('HoD', 'na', .30), ('RoS', 'na', 0.)])
def test_normal_attack_sets(key, hit, bonus):
    tl = fake_timeline([1.], attack=hit, casts=[('Hu Tao', 'skill', 0.)])
    talent = passives.rule_effects(tl, 0, passives.set_rules(key))['talent']
    assert talent[0] == pytest.approx(bonus)


def test_archaic_petra_shares_one_element():
    tl = fake_timeline([5., 20.], names=('Zhongli', 'Hu Tao'), scroll_reactions=[(4., 'Zhongli', 'geo', 'pyro', False)])
    stats = {n: {'talent': np.zeros(2)} for n in tl.names}
    passives.apply_party_rules(tl, [(0, passives.set_rules('AP'), 1)], stats)
    assert stats['Hu Tao']['talent'].tolist() == pytest.approx([.35, 0.])


def _energy(members, holder, **changes):
    """The simulated fight with one character's gear changed."""
    ctx = FightContext(members, standard_plan(members), BASELINE)
    built = initial_gear(ctx)
    i = ctx.names.index(holder)
    built[i] = replace(built[i], **changes)
    return ctx.ev(built).tl


def test_shimenawa_only_buffs_when_the_energy_was_paid():
    members = [Member('Hu Tao', 0), Member('Yelan', 0), Member('Xianyun', 0), Member('Zhongli', 0)]
    tl = _energy(members, 'Hu Tao', artifact_set='SR')
    i = tl.names.index('Hu Tao')
    paid = [e['t'] for e in tl.resource_events if e['resource'] == 'Shimenawa']
    drains = [e for e in tl.flat_energy if e[1] == 'Hu Tao' and str(e[3]).startswith('SR')]
    assert paid and len(drains) == len(paid) and all(e[2] == pytest.approx(-15.) for e in drains)
    assert passives.trigger_times(tl, i, 'paid').tolist() == paid
