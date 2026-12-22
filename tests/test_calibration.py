"""gdu.calibration reproduces the player's actual boss-1 clear (95 s) with the Flins team."""
import json
from pathlib import Path
import pytest
from gdu import calibration as K
from gdu.lunar import Fight,Build

ROOT = Path(__file__).resolve().parents[1]


def test_real_time_scales_and_keeps_none():
    assert K.real_time(100., 1.13) == pytest.approx(113.) and K.real_time(None) is None
    assert K.real_time(100.) == pytest.approx(100. * K.overhead('stellar'))


WB = ROOT/'results/unified/boss_wavebinder_72/results.json'
NEEDS_RESULTS = pytest.mark.skipif(not WB.exists(),reason='needs locally generated results/')
NEEDS_LIBRARY = pytest.mark.skipif(not (ROOT / 'data/account/library.json').exists(), reason='needs a locally built library')


@NEEDS_RESULTS
def test_flins_boss1_matches_the_actual_95s():
    r = [x for x in json.loads((ROOT/'results/unified/boss_wavebinder_72/results.json').read_text()) if x['team'].endswith('Sucrose')][0]
    f = Fight(sets=r['sets'])
    b = {n:Build(**v) for n,v in r['builds'].items()}
    assert K.wavebinder_lunar(f,b)['kill']==pytest.approx(95.,abs=1.5)


@NEEDS_RESULTS
def test_flins_boss1_has_three_valiant_phases_before_the_kill():
    # The player recalls one Valiant phase fewer than the uncalibrated model's four.
    r = [x for x in json.loads((ROOT/'results/unified/boss_wavebinder_72/results.json').read_text()) if x['team'].endswith('Sucrose')][0]
    f = Fight(sets=r['sets'])
    b = {n:Build(**v) for n,v in r['builds'].items()}
    o = K.wavebinder_lunar(f,b)
    assert len([w for w in o['windows'] if w[0]<o['kill']])==3


def test_wavebinder_lunar_synthetic():
    from gdu.lunar import default_builds

    fight = Fight()
    out = K.wavebinder_lunar(fight, default_builds(), damage_scale=1.0)
    assert out['damage'] > 0
    assert out['windows']
    assert out['kill'] is None or 0 < out['kill'] <= fight.plan.fight_s


def test_overhead_is_per_team_type_with_a_neutral_default(monkeypatch):
    monkeypatch.setattr(K, 'personal', lambda: {'execution_overhead': {'stellar': 1.1}})
    assert K.overhead('stellar') == 1.1 and K.overhead('hydro') == 1.0


def test_chart_2026_11_19_sucrose_gap_closed():
    fe = K.CHART_2026_11_19_OVER_MODEL_FE
    # After the 2026-11-20 Sucrose fixes, Sandrone/Tsaritsa Sucrose teams sit within ~6% of their non-Sucrose peers.
    assert abs(fe['Sandrone + Sucrose'] / fe['Sandrone'] - 1.0) < 0.08
    assert abs(fe['Tsaritsa + Sucrose'] / fe['Tsaritsa'] - 1.0) < 0.08
