"""Check fixed-set artifact proposals with synthetic in-memory pieces and teams."""
from copy import deepcopy
from dataclasses import replace
from itertools import product

import pytest

from gdu import artifact_dp as dp, inventory as inv
from gdu.evaluate import Gear
from gdu.optimizer import FightContext
from gdu.rotation import BASELINE, Member, Plan


def piece(slot, key='EoSF', label='', **stats):
    return inv.Piece(f'{slot}-{key}-{label}', slot, '', key, 'atk_pct', tuple(stats.items()), '', 20)


def test_linear_frontier_matches_exhaustive_search_with_any_off_piece():
    slots = [[piece(s, cr=.03), piece(s, label='er', er=.055, cr=.01),
              piece(s, 'NO', er=.1, cr=.04)] for s in inv.SLOTS]
    table = dp.fixed_set([p for slot in slots for p in slot], 'EoSF', {'cr': 1.})
    # The two-piece ER bonus applies once. Two off-pieces would break the four-piece set.
    assert table[0][0] == pytest.approx(.52)
    assert inv._at_er(table, .521) is None
    stats = [inv.gear_for('Favonius Sword', row).artifact_stats for row in product(*slots)
             if sum(p.set_key == 'EoSF' for p in row) >= 4]
    for goal in (0., .3, .35, .45, .52):
        best = max(s['cr'] for s in stats if s['er'] >= goal - 1e-8)
        selected = inv._at_er(table, goal)
        assert sum(dict(p.stats)['cr'] for p in selected) == pytest.approx(best)


@pytest.mark.parametrize('width', [0, 16])
def test_exactly_five_slots_and_no_reused_ids(width):
    pool = [piece(s) for s in inv.SLOTS]
    assert dp.fixed_set(pool[:-1], 'EoSF', {}, width) == []
    assert dp.fixed_set(pool, 'NO', {}, width) == []
    assert dp.fixed_set(pool, 'EoSF', {}, width) == [(.2, 0., tuple(pool))]
    with pytest.raises(ValueError, match='Duplicate'):
        dp.fixed_set(pool + [replace(pool[0], slot='sands')], 'EoSF', {}, width)


@pytest.mark.parametrize('width', [1, 2, 16])
@pytest.mark.parametrize('prefer_high', [True, False])
def test_pruning_preserves_max_er_without_duplicates_even_if_already_best(width, prefer_high):
    pool = [piece(s) for s in inv.SLOTS if s != 'flower']
    pool.extend(piece('flower', label=str(i), er=i * .001, cd=(i if prefer_high else 40-i) * .01)
                for i in range(41))
    table = dp.fixed_set(pool, 'EoSF', {'cd': 1.}, width=width)
    assert len({pieces for _, _, pieces in table}) == len(table) == width
    assert max(er for er, _, _ in table) == pytest.approx(.24)
    if width > 1:
        assert max(value for _, value, _ in table) == pytest.approx(.4)


def test_width_keeps_alternatives_with_same_er_and_uses_nonlinear_score():
    pool = [piece(s) for s in inv.SLOTS if s != 'flower']
    pool.extend([piece('flower', cr=.2), piece('flower', label='pair', cr=.1, cd=.1)])

    def rank(state):
        _, cr, cd, _, value, _ = state
        return value + cr * cd

    weights = {'cr': 1., 'cd': 1.}
    assert len(dp.fixed_set(pool, 'EoSF', weights)) == 1
    table = dp.fixed_set(pool, 'EoSF', weights, 16, rank)
    assert len(table) == 2
    assert max(value for _, value, _ in table) == pytest.approx(.21)


def test_proxy_uses_real_element_keys_and_accounts_for_crit_interaction_and_cap():
    members = [Member('Alyosha', 6), Member('Diona', 6), Member('Odette', 2), Member('Tsaritsa', 2, True)]
    plan = Plan(['Odette', 'Alyosha', 'Diona', 'Tsaritsa'], [],
                {m.name: int(m.name == 'Tsaritsa') for m in members}, tsaritsa_mode='honor', honor_pre=2)
    ctx = FightContext(members, plan, replace(BASELINE, boss='Shellspinner'))
    weapons = ['Staff of Homa', 'The Stringless', 'Primordial Jade Cutter', 'Silverdawn']
    gear = [Gear(w, 'DDS', artifact_stats=dict(cr=.2, cd=.4, er=.5)) for w in weapons]
    before = deepcopy(gear)
    w, rank = dp.proxy(ctx, gear, 2)
    assert w['cryo'] > 0 and w['cr'] > 0
    assert w.get('pyro', 0.) == 0
    assert gear == before

    def score(cr, cd):
        return rank((0., cr, cd, 0., cr * w['cr'] + cd * w['cd'], ()))

    assert score(.3, .5) - score(.3, .4) > score(.2, .5) - score(.2, .4)
    assert score(.9, .5) == pytest.approx(score(.95, .5))
    assert ctx.scenario.boss == 'Shellspinner'


def test_pruning_inside_one_cell_uses_the_crit_cap():
    pool = [piece(s) for s in inv.SLOTS if s != 'flower']
    pool.extend([piece('flower', cr=.010, cd=.001), piece('flower', label='capped', cr=.015)])

    def rank(state):
        return min(state[1], .01) + state[2]

    table = dp.fixed_set(pool, 'EoSF', {'cr': 1., 'cd': 1.}, 16, rank)
    assert len(table) == 1
    assert table[0][1] == pytest.approx(.011)


@pytest.mark.parametrize('stat,weights,low,high', [
    ('hp_pct', {'hp_pct': 1000., 'atk_pct': 100.}, .05, .20),
    # EM roll size (~19.75) makes 10/EM worth more per roll than 100/ATK% (~4.98).
    ('em', {'em': 10., 'atk_pct': 100.}, 20., 80.),
])
def test_width_tracks_highest_per_roll_scaling_stat_for_cell_diversity(stat, weights, low, high):
    pool = [piece(s) for s in inv.SLOTS if s != 'flower']
    pool.extend([
        piece('flower', label='low', **{stat: low}),
        piece('flower', label='high', **{stat: high}),
    ])
    seen_fourth = []

    def rank(state):
        seen_fourth.append(state[3])
        return state[4]

    table = dp.fixed_set(pool, 'EoSF', weights, width=16, rank=rank)
    assert len(table) == 2
    assert any(value == pytest.approx(high) for value in seen_fourth)
    assert any(value == pytest.approx(low) for value in seen_fourth)


def test_width_defaults_to_atk_pct_axis_when_no_scaling_stat_is_weighted():
    pool = [piece(s) for s in inv.SLOTS if s != 'flower']
    pool.extend([
        piece('flower', label='low', atk_pct=.05),
        piece('flower', label='high', atk_pct=.20),
    ])
    table = dp.fixed_set(pool, 'EoSF', {'cr': 1., 'cd': 1.}, width=16)
    assert len(table) == 2
