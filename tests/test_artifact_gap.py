"""Real artifacts against the theorycrafted optimum (gdu.artifact_gap) and its app table (app/equipped_calc.py).

Uses a made-up Generic team; reads no account data and writes nothing."""
import sys
from pathlib import Path

import pytest

from gdu import artifact_gap as AG
from gdu.evaluate import Gear, base_stats
from gdu.optimizer import FightContext, initial_gear
from gdu.rotation import BASELINE, Member, default_plan

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
import equipped_calc as Q  # noqa: E402

MEMBERS = [Member('Odette', 2, False), Member('Sandrone', 2, True), Member('Vody', 2, True), Member('Yae', 1, False)]


def team():
    ctx = FightContext(MEMBERS, default_plan(MEMBERS), BASELINE)
    theory = initial_gear(ctx)
    real = [AG.as_stats(n, g, ctx.holder) for n, g in zip(ctx.names, theory)]
    return ctx, theory, real


def test_as_stats_keeps_every_stat_and_moves_elemental_to_the_element():
    ctx, theory, _ = team()
    for name, g in zip(ctx.names, theory):
        g = Gear(g.weapon, g.artifact_set, g.sands, 'elemental', g.circlet, dict(g.rolls))
        exact = AG.as_stats(name, g, ctx.holder)
        before = base_stats(name, g, ctx.holder)
        after = base_stats(name, exact, ctx.holder)
        element = {'Odette': 'cryo', 'Sandrone': 'cryo', 'Vody': 'hydro', 'Yae': 'electro'}[name]
        moved = before['elemental'] - after['elemental']   # the goblet (and any 2-piece) Elemental DMG Bonus
        assert moved > .4
        assert after[element] == pytest.approx(before.get(element, 0.) + moved)
        for key, value in before.items():
            if key not in ('elemental', element):
                assert after.get(key, 0.) == pytest.approx(value)
        assert exact.artifact_set == g.artifact_set and exact.weapon == g.weapon


@pytest.mark.slow
def test_optimum_never_loses_to_its_seed_and_keeps_the_weapon():
    ctx, theory, real = team()
    i = ctx.names.index('Odette')
    seed = Gear(theory[i].weapon, 'NO', 'er', 'em', 'cd', {'cd': 10, 'cr': 10})
    best, value = AG.optimal_artifacts(ctx, real, i, starts=[seed], sweeps=1)
    trial = list(real)
    trial[i] = AG.as_stats('Odette', seed, ctx.holder)
    assert value >= ctx.dps(trial) - 1e-6
    assert best.weapon == real[i].weapon and best.artifact_stats is None
    assert sum(best.rolls.values()) <= 20 and max(best.rolls.values()) <= 10


def test_compare_changes_one_character_at_a_time(monkeypatch):
    ctx, theory, real = team()
    swapped = {}

    def fake(ctx_, gear, i, starts=(), sweeps=3):
        g = Gear(gear[i].weapon, 'GD', 'em', 'em', 'em', {'em': 10})
        swapped[i] = g
        return g, AG._score(ctx_, gear, i, g)

    monkeypatch.setattr(AG, 'optimal_artifacts', fake)
    out = AG.compare(MEMBERS, default_plan(MEMBERS), BASELINE, real, workers=1)
    assert out['real_dps'] == pytest.approx(ctx.dps(real))
    for i, row in enumerate(out['rows']):
        trial = list(real)
        trial[i] = AG.as_stats(row['name'], swapped[i], ctx.holder)
        assert row['optimal_team_dps'] == pytest.approx(ctx.dps(trial))
        assert row['team_change'] == pytest.approx((out['real_dps'] / row['optimal_team_dps'] - 1) * 100)
        assert row['optimal']['set'] == 'GD'
    all_optimal = [AG.as_stats(n, swapped[i], ctx.holder) for i, n in enumerate(ctx.names)]
    assert out['all_optimal_dps'] == pytest.approx(ctx.dps(all_optimal))
    with pytest.raises(ValueError, match='real equipped stats'):
        AG.compare(MEMBERS, default_plan(MEMBERS), BASELINE, theory, workers=1)


def test_table_rows_show_both_sides_and_the_changes():
    result = dict(builds=[dict(character='Yae', sets='4pc Gilded Dreams', sands='EM', goblet='Electro DMG', circlet='CRIT Rate')])
    gap = dict(real_dps=1000., all_optimal_dps=1100., rows=[dict(
        name='Yae', optimal=dict(set='INS', sands='em', goblet='elemental', circlet='cr', rolls={'cr': 10, 'er': 4}),
        optimal_team_dps=1050., team_change=-4.76, own_change=12.3, reverse_change=-2.)])
    row = Q.artifact_gap_rows(result, gap)[0]
    assert row['Your artifacts'] == '4pc Gilded Dreams · EM / Electro DMG / CRIT Rate'
    assert row['Optimal artifacts'] == '4pc Instructor · EM / Electro DMG / CRIT Rate'
    assert row['Optimal rolls'] == 'CRIT Rate 10 · ER% 4'
    assert row['Team DPS: yours vs optimal'] == -4.8 and row['Own DPS: yours vs optimal'] == 12.3
    assert row['Team DPS, yours on all-optimal team'] == -2.
