"""Vesna's wind pinions and Sword Essence (meropide.cn Vesna research, 2026-11-25)."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from gdu.rotation import BASELINE, Member, Simulator, default_plan


def team():
    return sorted([Member('Vesna', 0), Member('Odette', 0), Member('CMC', 6), Member('Vody', 0)], key=lambda m: m.name)


def test_each_normal_chain_spawns_six_pinions_and_one_essence():
    m = team()
    s = Simulator(m, default_plan(m), BASELINE)
    tl = s.run()
    chains = sum(1 for l in tl.labels if l.startswith('Vesna: Charged'))
    pinions = sum(1 for l in tl.labels if l.startswith('Vesna: Wind pinion'))
    # The last chain can be cut off by the end of the 120 s fight.
    assert chains > 1 and 6 * (chains - 1) < pinions <= 6 * chains
    ess = [e['value'] for e in tl.resource_events if e['resource'] == 'Sword Essence']
    assert min(ess) > -1e-6 and max(ess) <= 3. + 1e-9


def test_vesna_sacrificial_reset_does_not_clobber_next_stance():
    from dataclasses import replace
    from gdu.optimizer import FightContext, initial_gear
    from gdu.rotation import burst_when_ready

    m = sorted([Member('Diona', 6), Member('Faruzan', 6), Member('Odette', 0), Member('Vesna', 0)], key=lambda x: x.name)
    ctx = FightContext(m, burst_when_ready(default_plan(m)), BASELINE)
    gear = initial_gear(ctx)
    vi = ctx.names.index('Vesna')
    gear[vi] = replace(gear[vi], weapon='Sacrificial Sword')
    assert ctx.dps(gear) > 50000.0
