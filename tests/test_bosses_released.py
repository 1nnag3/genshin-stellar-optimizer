"""The released 7.2 Wavebinder rules (gdu.bosses.WAVEBINDER_N6_72), on hand-built hit lists."""
import numpy as np
import pytest
from dataclasses import replace
from types import SimpleNamespace
from gdu import stygian
from gdu.bosses import WAVEBINDER_N6_72 as B,valiant_windows_released,electro_effects,outcome
from gdu.constants import CRYO, TALENT
from gdu.rotation import BASELINE

T = np.arange(0.,120.,.5)
Z = np.zeros(len(T))


def test_no_electro_no_stellar_valiant_at_10s_for_40s_then_10s_later():
    w = valiant_windows_released(T,Z,Z,Z.astype(bool),B)
    assert w[0]==(10.,50.) and w[1]==(60.,100.) and w[2]==(110.,None)


def test_stellar_drink_fills_90_then_sip_24s_later():
    w = valiant_windows_released(T,Z,Z,np.ones(len(T),dtype=bool),B)
    assert w[0]==(34.,74.)


def test_electro_drain_can_stop_the_sip_from_filling():
    # 0.25% per applied unit: 40 applied hits between 10 s and 34 s drain 10%, leaving 80% + 31.5% = full.
    # Electro Stellar-Conduct hits drain 1% each: 25 of them leave 65% + 31.5% < 100%, so no Valiant at 34 s.
    el = np.ones(len(T),dtype=bool)
    sc = (T>=10)&(T<22.5)
    cut,drain = electro_effects(el&sc,np.zeros(len(T)),sc,B)
    w = valiant_windows_released(T,cut,drain,np.ones(len(T),dtype=bool),B)
    assert w==[] or w[0][0]>34.


def test_electro_hits_cut_valiant():
    # One applied Electro hit every 0.5 s cuts 0.8 s each: about 2.6 s of Valiant per second.
    el = np.ones(len(T),dtype=bool)
    cut,drain = electro_effects(el,np.ones(len(T)),np.zeros(len(T),dtype=bool),B)
    s,e = valiant_windows_released(T,cut,drain,Z.astype(bool),B)[0]
    assert s==10. and e-s==pytest.approx(40/(1+.8/.5),abs=.6)


def test_backlash_capped_at_15_percent():
    d = np.full(len(T),1e6)
    o = outcome(T,d,d,np.ones(len(T),dtype=bool),Z.astype(bool),Z.astype(bool),Z,B,cut=Z,drain=Z)
    assert o['backlash']==pytest.approx(2*.15*B.hp)


@pytest.mark.parametrize(('limit', 'damage'), [(120.0, 46_000.0), (30.0, 10_000.0)])
def test_stygian_wavebinder_uses_calibrated_released_rules(monkeypatch, limit, damage):
    t = np.array([14.0, 16.0, 56.0, 58.0, 119.0])
    zeros = np.zeros(len(t))
    timeline = SimpleNamespace(arrays=dict(
        t=t,
        element=np.full(len(t), CRYO),
        kind=np.full(len(t), TALENT),
        in_field=zeros,
        swirl_radiance=zeros,
        cryo_aura=zeros,
    ))
    ev = SimpleNamespace(tl=timeline, scenario=BASELINE, damage=lambda gear: np.full(len(t), 10_000.0))
    monkeypatch.setattr(stygian, 'BOSSES', {'Wavebinder': stygian.BOSSES['Wavebinder']})

    # The calibrated first Valiant window runs from 15 to 55 s.
    assert stygian.HP['Wavebinder'] == B.hp
    assert stygian.kill_times(ev, None, limit=limit)['Wavebinder'] == {
        'kill': None,
        'hp_share': pytest.approx(damage / B.hp),
    }
    assert ev.scenario is BASELINE
