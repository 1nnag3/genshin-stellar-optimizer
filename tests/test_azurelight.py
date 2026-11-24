"""Azurelight (R1): +24% ATK for 12 s after an Elemental Skill (Odette's Coda counts); at 0 Energy in that window,
+24% more ATK and +40% CRIT DMG. The 0-Energy part reads the fight's energy ledger."""
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'app'), str(ROOT / 'src')]

from gdu.weapons import SKILL_ABILITIES, weapon_data, zero_energy_mask  # noqa: E402


def test_data_has_both_parts():
    e = weapon_data('Azurelight')['effect']
    assert e == {'skill_window_s': 12.0, 'skill_atk_pct': 0.24, 'zero_energy_atk_pct': 0.24, 'zero_energy_cd': 0.40}
    assert 'coda' in SKILL_ABILITIES and 'skill' in SKILL_ABILITIES


def test_zero_energy_mask_follows_ledger():
    events = [dict(t=1.0, character='Odette', after=20.0), dict(t=5.0, character='Odette', after=0.0),
              dict(t=8.0, character='Odette', after=4.0), dict(t=2.0, character='Vody', after=0.0)]
    tl = SimpleNamespace(energy_events=events, scenario=SimpleNamespace(start_full_energy=False))
    got = zero_energy_mask(tl, 'Odette', np.array([0.5, 1.0, 4.9, 5.0, 7.9, 8.0]))
    assert got.tolist() == [True, False, False, True, True, False]


def test_zero_energy_mask_without_ledger_is_off():
    tl = SimpleNamespace(energy_events=[], scenario=None)
    assert not zero_energy_mask(tl, 'Odette', np.array([0., 10.])).any()


def test_full_energy_start():
    tl = SimpleNamespace(energy_events=[dict(t=3.0, character='Odette', after=0.0)], scenario=SimpleNamespace(start_full_energy=True))
    assert zero_energy_mask(tl, 'Odette', np.array([1.0, 3.0])).tolist() == [False, True]


import pytest  # noqa: E402


@pytest.mark.skipif(not (ROOT / 'app/data/library.json').exists(), reason='needs a locally built app library')
def test_odette_team_uses_the_window():
    import engine as E
    from gdu.optimizer import FightContext
    from gdu.weapons import weapon_effects
    b = E.library()['teams']['CMC:6:0|Odette:2:0|Vesna:2:1|Vody:2:1']
    mem, plan, gear = E._ctx_gear(b)
    ev = FightContext(mem, plan, E.SCENARIO).ev(gear)
    i = ev.tl.names.index('Odette')
    own = ev.tl.arrays['owner'] == i
    fx = weapon_effects(ev.tl, i, 'Odette', 'Azurelight', True)
    share = (fx['atk'][own] >= 0.24 - 1e-9).mean()
    assert 0.3 < share <= 1.0
