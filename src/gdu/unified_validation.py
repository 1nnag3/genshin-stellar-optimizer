"""Numerical invariants, original regressions, preserved-file checks and engine controls."""
import copy, csv, hashlib, json, os, subprocess, sys
from dataclasses import replace
from pathlib import Path
import numpy as np
from .data import ROOT, RESULTS, character
from .rotation import BASELINE, HIGHEST_ONLY, Scenario, Plan, default_plan
from .optimizer import FightContext, initial_gear, _result, refine, normalize_gear
from .characters import Allocation, violations
from .unified_pipeline import restore, record, key
from .evaluate import Gear
from .weapons import weapons_for


def check_timeline(result):
    tl = result.tl
    caps = {n: character(n)['energy_cost'] for n in tl.names}
    last = -1.
    for e in tl.energy_events:
        assert 0 <= e['t'] < 120 and e['t'] >= last - 1e-8
        last = e['t']
        assert -1e-8 <= e['after'] <= caps[e['character']] + 1e-8
        if e['event'] == 'burst':
            assert e['before'] + 1e-8 >= e.get('cost', caps[e['character']])
    previous_end = 0.
    previous_start = -1e9
    for start, end, name in tl.on_field:
        assert start + 1e-8 >= previous_end
        assert start - previous_start >= 1. - 1e-8
        previous_end = end
        previous_start = start
    cast_times = {}
    short = {(e['t'], e['character']) for e in tl.energy_events if 'cost' in e}
    for n, ability, t in tl.casts:
        assert 0 <= t < 120
        if ability == 'burst' and (t, n) in short:
            continue   # a cheaper Burst has no cooldown
        cd = character(n)['burst_cd'] if ability == 'burst' else character(n)['skill_cd'] if ability == 'skill' else None
        if cd is not None:
            if n == 'Yae' and ability == 'skill':
                previous = cast_times.setdefault((n, ability), [])
                if len(previous) >= 3:
                    assert t - previous[-3] >= cd - 1e-7
                previous.append(t)
                continue
            previous = cast_times.get((n, ability), -1e9)
            assert t - previous >= cd - 1e-7, (n, ability, previous, t, cd)
            cast_times[(n, ability)] = t
    assert tl.window == (0., 120.)


def historical_controls():
    """Hold legal equipment and plans equal to separate scoring from optimization (optional legacy gdo cross-check)."""
    try:
        from gdo.rotation import simulate as old_sim, Plan as OldPlan, Member as OldMember, BASELINE as OLD
        from gdo.evaluate import Gear as OldGear, TeamEval as OldEval, base_stats as old_stats
        from gdo.rotation import ENERGY_WEAPONS as OLD_ENERGY
    except ImportError:
        return []
    from types import SimpleNamespace
    seeds = []
    old_rows = json.loads((ROOT / 'results/intermediate/stage_b.json').read_text())
    # Exact named user references plus the actual latest saved Mitya leader.
    references = [('Mitya', 454672.), ('Danica', 453134.), ('Yae', 440000.)]
    for flex, published in references:
        desired = {'Sandrone', 'Tsaritsa', 'Odette', flex}
        candidates = [r for r in old_rows if set(r['names']) == desired and any(n == 'Tsaritsa' and c == 2 for n, c, s in r['members']) and any(n == 'Odette' and c == 2 for n, c, s in r['members']) and any(n == 'Sandrone' and c == 0 for n, c, s in r['members'])]
        old = max(candidates, key=lambda r: r['dps'])
        members = [OldMember(n, c, s) for n, c, s in old['members']]
        names = old['names']
        plan = OldPlan(old['order'], old['ca_beams'], old['q_every'], old.get('sandrone_q_after', 0))
        raw = [OldGear(**g) for g in old['gear']]
        holder = SimpleNamespace(names=names)
        original_profile = {n: (old_stats(n, g, holder)['er'], g.weapon if g.weapon in OLD_ENERGY else None) for n, g in zip(names, raw)}
        old_value = OldEval(old_sim(sorted(members, key=lambda m: m.name), plan, OLD, original_profile), OLD).dps(raw)
        gear = [normalize_gear(Gear(**g)) for g in old['gear']]
        legal = [OldGear(**vars(g)) for g in gear]
        profile = {n: (old_stats(n, g, holder)['er'], g.weapon if g.weapon in OLD_ENERGY else None) for n, g in zip(names, legal)}
        normalized = OldEval(old_sim(sorted(members, key=lambda m: m.name), plan, OLD, profile), OLD).dps(legal)
        alloc = Allocation(tuple(tuple(x) for x in old['members']))
        p = Plan(old['order'], old['ca_beams'], old['q_every'], old.get('sandrone_q_after', 0))
        high = FightContext(alloc.as_members(), p, HIGHEST_ONLY).dps(gear)
        stack = FightContext(alloc.as_members(), p, BASELINE).dps(gear)
        seeds.append(dict(flex=flex, user_rounded_reference=published, saved_report_dps=old['dps'], original_engine_replay=old_value,
            original_engine_legal_rolls=normalized, unified_same_build_additive=stack, unified_same_build_highest=high,
            explanation='Same normalized builds/plan. Differences also include neutral on-field CR-based Favonius, passive timing, live Danica ramp, dynamic Jubilee, exact horizon and per-character buff snapshots.'))
    (RESULTS / 'legacy_controls.json').write_text(json.dumps(seeds, indent=2))
    return seeds


def c1_investigation():
    rows = []
    for flex, odette in (('Alyosha', 2), ('Mitya', 1)):
        results = []
        for c in (0, 1):
            alloc = Allocation((('Sandrone', c, False), ('Odette', odette, False), ('Yae', 1, False), (flex, 6 if flex == 'Alyosha' else 0, False)))
            ctx = FightContext(alloc.as_members(), default_plan(alloc.as_members()))
            g = initial_gear(ctx)
            first = _result(alloc, ctx, g, 'C1 fixture')
            result = refine(alloc, first, deep=False)
            results.append(result)
        for result in results:
            ctx = FightContext(result.allocation.as_members(), result.plan)
            ev = ctx.ev(result.gear)
            a = ev.tl.arrays
            nameidx = ev.tl.names.index('Sandrone')
            own = a['owner'] == nameidx
            no_bonus = FightContext(result.allocation.as_members(), result.plan, replace(BASELINE, sandrone_c1=False)).dps(result.gear)
            inclusive = FightContext(result.allocation.as_members(), result.plan, replace(BASELINE, sandrone_prism_threshold='inclusive')).dps(result.gear)
            rows.append(dict(flex=flex, odette_c=odette, sandrone_c=next(c for n, c, s in result.allocation.members if n == 'Sandrone'),
                dps=result.dps, ca_beams=list(result.plan.ca_beams), charged_attacks=sum(n == 'Sandrone' and tag == 'charged' for n, tag, t in ev.tl.casts),
                stellar_beams=int(np.sum(own & (ev.tl.labels == 'Sandrone: Condensed beam'))),
                sandrone_personal_dps=float(ev.character_damage(result.gear)[nameidx].sum() / 120),
                q_casts=result.bursts['Sandrone']['cast'], c1_buff_removed_dps=no_bonus, inclusive_prism_dps=inclusive,
                team_gain_from_c0=result.dps / results[0].dps - 1, published_generic_gain_low=.08, published_generic_gain_high=.10,
                finding='120s zero-energy fixture, not the published long-run team/build. C1 changes beam/Prism density; 50% threshold is varied. No tuning to force 8-10%.'))
        print('C1 investigation complete', flex, flush=True)
    (RESULTS / 'c1_investigation.json').write_text(json.dumps(rows, indent=2))
    return rows


def validate(run_tests=True):
    verification = []
    for target, count in (('Sandrone', 1526), ('Vesna', 876)):
        records = json.loads((RESULTS / target.lower() / 'ranked.json').read_text())
        assert len(records) == count and len({r['id'] for r in records}) == count
        assert all(r['gold'] == 8 and not violations(r['members']) and np.isfinite(r['dps']) and r['dps'] > 0 for r in records)
        for r in records:
            inv = {n: (c, s) for n, c, s in r['members']}
            for n, g in zip(r['names'], r['gear']):
                assert g['weapon'] in weapons_for(n, inv[n][1])
        checked = []
        for r in records[:20]:
            result = restore(r)
            assert abs(result.dps - r['dps']) < 1e-6
            check_timeline(result)
            ev = FightContext(result.allocation.as_members(), result.plan).ev(result.gear)
            per = ev.character_damage(result.gear).sum(axis=1) / 120
            assert abs(sum(per) - r['dps']) < 1e-6
            checked.append(dict(id=r['id'], dps=result.dps, energy_events=len(result.tl.energy_events), casts=len(result.tl.energy_requests)))
        verification.append(dict(target=target, all_legal_allocations=count, top_twenty_full_replays=checked))
    original = json.loads((RESULTS / 'original_manifest.json').read_text())
    changed = []
    for name, digest in original.items():
        p = ROOT.parent / name
        if hashlib.sha256(p.read_bytes()).hexdigest() != digest:
            changed.append(name)
    assert not changed, changed
    test_result = {}
    if run_tests:
        env = dict(os.environ)
        env['PYTHONPATH'] = os.pathsep.join((str(ROOT / 'src'), str(ROOT.parent)))
        run = subprocess.run([sys.executable, '-m', 'pytest', '-q', str(ROOT / 'tests')], cwd=ROOT.parent, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace')
        (RESULTS / 'combined_tests.txt').write_text(run.stdout, encoding='utf-8')
        print(run.stdout, flush=True)
        if run.returncode:
            raise AssertionError('Combined regression tests failed')
        test_result = dict(passed=True, output=run.stdout.strip().splitlines()[-1])
    historical_controls()
    c1_investigation()
    result = dict(fight_seconds=120, starting_energy=0, enemy_drops=0, enemy_level=100, initial_resistance=.10,
        original_files_preserved=len(original), original_files_changed=changed, tests=test_result, checks=verification,
        independently_calibrated_absolute_dps=False)
    (RESULTS / 'validation.json').write_text(json.dumps(result, indent=2))
    return result
