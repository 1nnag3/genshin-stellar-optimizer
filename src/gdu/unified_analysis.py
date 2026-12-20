"""Named common sensitivities and matched investment comparisons."""
import copy, json
from dataclasses import replace, asdict
from concurrent.futures import ProcessPoolExecutor
from .rotation import BASELINE, HIGHEST_ONLY, Scenario, Plan
from .data import RESULTS
from .characters import Allocation, violations
from .optimizer import FightContext, refine, normalize_gear, _result, search_gear
from .evaluate import optimize_rolls
from .artifacts import budget
from .weapons import weapons_for
from .unified_pipeline import load_primary, lower_priority, restore, record

SCENARIOS = {
 'baseline': BASELINE,
 'jubilee_highest': HIGHEST_ONLY,
 'particles_low': replace(BASELINE, name='particles_low', particle_factor=.8),
 'particles_high': replace(BASELINE, name='particles_high', particle_factor=1.2),
 'animations_slower': replace(BASELINE, name='animations_slower', timing_scale=1.1),
 'animations_faster': replace(BASELINE, name='animations_faster', timing_scale=.9),
 'cryo_slower': replace(BASELINE, name='cryo_slower', cryo_interval_factor=1.2),
 'cryo_faster': replace(BASELINE, name='cryo_faster', cryo_interval_factor=.8),
 'crown_no_icd': replace(BASELINE, name='crown_no_icd', crown_icd_free=True),
 'double_alternate_application': replace(BASELINE, name='double_alternate_application', odette_double_every=2),
 'fav_seed_1': replace(BASELINE, name='fav_seed_1', fav_mode='seeded', seed=1),
 'fav_seed_2': replace(BASELINE, name='fav_seed_2', fav_mode='seeded', seed=2),
 'fav_seed_3': replace(BASELINE, name='fav_seed_3', fav_mode='seeded', seed=3),
 'accolades_plus_share': replace(BASELINE, name='accolades_plus_share', accolade='share_plus_triple'),
 'tsaritsa_a4_reaction_only': replace(BASELINE, name='tsaritsa_a4_reaction_only', tsaritsa_swirl_a4='reaction_only'),
 'lament_off': replace(BASELINE, name='lament_off', lament='off'),
 'lament_cumulative': replace(BASELINE, name='lament_cumulative', lament='cumulative'),
 'polestar_6s': replace(BASELINE, name='polestar_6s', field_duration=6.),
 'elevation_product': replace(BASELINE, name='elevation_product', elevation='multiplicative'),
 'quills_no_triggered_ssw': replace(BASELINE, name='quills_no_triggered_ssw', quill_reactions=False),
 'quills_special_scaling': replace(BASELINE, name='quills_special_scaling', quill_special=True),
 'weak_artifacts': replace(BASELINE, name='weak_artifacts'),
 'freezeable_enemy': replace(BASELINE, name='freezeable_enemy', freezeable=True),
 'no_battle_pass': replace(BASELINE, name='no_battle_pass', allow_battle_pass=False),
 'weapon_phase_10': replace(BASELINE, name='weapon_phase_10', weapon_phase=10.),
 'weapon_phase_20': replace(BASELINE, name='weapon_phase_20', weapon_phase=20.),
 'c1_prism_inclusive': replace(BASELINE, name='c1_prism_inclusive', sandrone_prism_threshold='inclusive'),
 'joint_conservative': replace(BASELINE, name='joint_conservative', particle_factor=.8, timing_scale=1.1, cryo_interval_factor=1.2, fav_mode='seeded', seed=2, lament='off'),
}


def scenario_job(job):
    rec, key = job
    scenario = SCENARIOS[key]
    quality = 'weak' if key == 'weak_artifacts' else 'high'
    seed = restore(rec, scenario, quality)
    gear = copy.deepcopy(seed.gear)
    for m, g in zip(sorted(seed.allocation.as_members(), key=lambda m: m.name), gear):
        allowed = weapons_for(m.name, m.signature, scenario.allow_battle_pass)
        if g.weapon not in allowed:
            g.weapon = allowed[0]
    ctx = FightContext(seed.allocation.as_members(), seed.plan, scenario, quality)
    ev = ctx.ev(gear)
    return dict(target=rec['target'], id=rec['id'], configuration=rec['configuration'], scenario=key,
        dps=ev.dps(gear), baseline_dps=rec['dps'], change=ev.dps(gear) / rec['dps'] - 1,
        character_dps=dict(zip(ev.tl.names, (ev.character_damage(gear).sum(axis=1) / 120).tolist())),
        burst_counts={n: r['cast'] for n, r in __import__('gdu.energy', fromlist=['burst_summary']).burst_summary(ev.tl).items()},
        artifact_quality=quality, scope='finalists_and_core_best; fixed plans/builds, legal quality/weapon adaptation')


def scenarios(workers=8):
    selected = {}
    baseline = {}
    full_alternate = []
    for target in ('Sandrone', 'Vesna'):
        directory = RESULTS / target.lower()
        records = load_primary(directory)
        alternate = json.loads((directory / 'ranked_highest.json').read_text())
        baseline[target] = records
        cores = {}
        for r in records:
            cores.setdefault(tuple(r['names']), r)
        for r in records[:25] + list(cores.values()):
            selected[(target, r['id'])] = r
        # Highest-only favoured investments are always evaluated under every scenario.
        for r in alternate[:10]:
            primary = next(x for x in records if x['id'] == r['id'])
            selected[(target, r['id'])] = primary
        full_alternate.extend(alternate)
    jobs = [(r, k) for r in selected.values() for k in SCENARIOS]
    rows = []
    with ProcessPoolExecutor(max_workers=min(8, workers), initializer=lower_priority) as pool:
        for i, row in enumerate(pool.map(scenario_job, jobs, chunksize=4), 1):
            rows.append(row)
            if i % 100 == 0:
                print(f'Common sensitivities {i}/{len(jobs)}', flush=True)
    winners = []
    for target in baseline:
        for key in SCENARIOS:
            winner = max((r for r in rows if r['target'] == target and r['scenario'] == key), key=lambda r: r['dps'])
            # The highest-only scenario also has its own full-allocation search/refinement.
            if key == 'jubilee_highest':
                r = max((r for r in full_alternate if r['target'] == target), key=lambda r: r['dps'])
                if r['dps'] > winner['dps']:
                    winner = dict(target=target, id=r['id'], configuration=r['configuration'], scenario=key, dps=r['dps'], baseline_dps=None, change=None, artifact_quality='high', scope='all_allocations_screened; finalists refined')
            winners.append(winner)
    (RESULTS / 'sensitivity.json').write_text(json.dumps(rows, indent=2))
    (RESULTS / 'scenario_winners.json').write_text(json.dumps(winners, indent=2))
    return rows, winners


def investment_efficiency():
    rows = []
    for target in ('Sandrone', 'Vesna'):
        records = load_primary(RESULTS / target.lower())
        best = records[0]
        seed = restore(best)
        for i, (name, c, sig) in enumerate(seed.allocation.members):
            options = []
            if sig:
                options.append((c, False, 'signature'))
            if c > 0 and name not in ('CMC', 'Faruzan', 'Alyosha', 'Yae'):
                options.append((c - 1, sig, f'C{c}'))
            for cons, s, upgrade in options:
                members = list(seed.allocation.members)
                members[i] = (name, cons, s)
                if violations(members):
                    continue
                alloc = Allocation(tuple(members))
                gear = copy.deepcopy(seed.gear)
                names = seed.tl.names
                g = gear[names.index(name)]
                allowed = weapons_for(name, s)
                if g.weapon not in allowed:
                    g.weapon = allowed[0]
                ctx = FightContext(alloc.as_members(), seed.plan)
                initial = _result(alloc, ctx, gear, 'investment')
                result = refine(alloc, initial, deep=False)
                rows.append(dict(target=target, character=name, upgrade=upgrade, before_gold=alloc.gold, after_gold=8,
                    before_dps=result.dps, after_dps=seed.dps, marginal_dps=seed.dps - result.dps,
                    fractional_gain=seed.dps / result.dps - 1, interpretation='Remove one gold from primary leader; lower endpoint reoptimized. Bounded search, not a universal upgrade value.'))
                print('Investment comparison', target, name, upgrade, flush=True)
    (RESULTS / 'investment_efficiency.json').write_text(json.dumps(rows, indent=2))
    return rows


def replay_vody_scores(workers=8):
    """Apply the single-1U Vortex correction to every affected saved fight."""
    from .unified_pipeline import rescore_job, fingerprint
    for target in ('Sandrone', 'Vesna'):
        directory = RESULTS / target.lower()
        for filename in ('screening.json', 'refined.json', 'ranked.json', 'ranked_highest.json'):
            path = directory / filename
            payload = json.loads(path.read_text())
            groups = [payload] if isinstance(payload, list) else [payload['results']] + ([payload['alternate_results']] if 'alternate_results' in payload else [])
            for records in groups:
                touched = [r for r in records if 'Vody' in r['names']]
                if touched:
                    with ProcessPoolExecutor(max_workers=min(8, workers), initializer=lower_priority) as pool:
                        changed = {r['id']: r for r in pool.map(rescore_job, touched, chunksize=4)}
                    records[:] = sorted([changed.get(r['id'], r) for r in records], key=lambda r: -r['dps'])
            if isinstance(payload, dict):
                payload['fingerprint'] = fingerprint()
            path.write_text(json.dumps(payload, indent=2))
        print(target, 'final Vortex ownership / 1U replay complete', flush=True)


def er_variant(g, er_count):
    """Keep the offense split proportional while moving paid rolls into ER."""
    g = copy.deepcopy(g)
    off = {k: v for k, v in g.rolls.items() if k != 'er' and v > 0}
    if not off:
        off = {'cr': 1, 'cd': 1}
    left = 20 - er_count
    total = sum(off.values())
    counts = {k: min(10, int(v * left / total)) for k, v in off.items()}
    while sum(counts.values()) < left:
        candidates = [k for k in counts if counts[k] < 10] or ['atk_pct']
        k = max(candidates, key=lambda k: off.get(k, 0) * left / total - counts.get(k, 0))
        counts[k] = counts.get(k, 0) + 1
    g.rolls = {**{k: v for k, v in counts.items() if v}, **({'er': er_count} if er_count else {})}
    return g


def fine_energy_job(rec):
    scenario = Scenario(**rec['scenario'])
    seed = restore(rec)
    alloc = seed.allocation
    members = alloc.as_members()
    best = seed
    target = rec['target']
    baseplan = seed.plan
    # Jointly test carry Burst policy and each legal integer ER-roll allocation.
    for cadence in (0, 1, 2):
        plan = replace(baseplan, q_every={**baseplan.q_every, target: cadence})
        ctx = FightContext(members, plan, scenario)
        gear = copy.deepcopy(seed.gear)
        i = ctx.names.index(target)
        for er in range(11):
            gear[i] = er_variant(seed.gear[i], er)
            r = _result(alloc, ctx, gear, 'B energy')
            if r.dps > best.dps:
                best = r
    ctx = FightContext(members, best.plan, scenario)
    gear = copy.deepcopy(best.gear)
    for i, n in enumerate(ctx.names):
        original = copy.deepcopy(gear[i])
        chosen = original
        value = ctx.dps(gear)
        for er in range(11):
            gear[i] = er_variant(original, er)
            score = ctx.dps(gear)
            if score > value:
                value = score
                chosen = copy.deepcopy(gear[i])
        gear[i] = chosen
    rolled = copy.deepcopy(gear)
    before = ctx.dps(gear)
    optimize_rolls(ctx.ev(rolled), rolled)
    if ctx.dps(rolled) > before:
        gear = rolled
    result = _result(alloc, ctx, gear, 'B energy')
    if result.dps < best.dps:
        result = best
    return record(result, scenario)


def fine_energy(workers=8, limit=20):
    for target in ('Sandrone', 'Vesna'):
        directory = RESULTS / target.lower()
        for filename in ('ranked.json', 'ranked_highest.json'):
            records = json.loads((directory / filename).read_text())
            merged = {r['id']: r for r in records}
            with ProcessPoolExecutor(max_workers=min(8, workers), initializer=lower_priority) as pool:
                for i, r in enumerate(pool.map(fine_energy_job, records[:limit], chunksize=1), 1):
                    if r['dps'] > merged[r['id']]['dps']:
                        merged[r['id']] = r
                    print(f'{target} fine ER {i}/{limit} {r["scenario"]["base_bonus"]}: {r["dps"]:,.0f}', flush=True)
            (directory / filename).write_text(json.dumps(sorted(merged.values(), key=lambda r: -r['dps']), indent=2))


def tradeoff_job(job):
    rec, cadence = job
    seed = restore(rec)
    target = rec['target']
    plan = replace(seed.plan, q_every={**seed.plan.q_every, target: cadence})
    ctx = FightContext(seed.allocation.as_members(), plan)
    gear = copy.deepcopy(seed.gear)
    i = ctx.names.index(target)
    rows = []
    for er in range(11):
        gear[i] = er_variant(seed.gear[i], er)
        ev = ctx.ev(gear)
        tl = ev.tl
        from .energy import burst_summary
        summary = burst_summary(tl)[target]
        rows.append(dict(target=target, configuration=rec['configuration'], carry_burst_policy=cadence, er_rolls=er,
            er_built=ev.total_er(target, gear[i]), team_dps=ev.dps(gear), carry_dps=float(ev.character_damage(gear)[i].sum() / 120),
            bursts_cast=summary['cast'], missed_requests=summary['missed'], first_burst=summary['first_cast'],
            note='Fixed winning equipment/plan except carry ER roll split and Burst policy; chronological 120s replay.'))
    return rows


def energy_tradeoff(workers=4):
    jobs = []
    for target in ('Sandrone', 'Vesna'):
        best = json.loads((RESULTS / target.lower() / 'ranked.json').read_text())[0]
        jobs.extend((best, q) for q in (0, 1, 2))
    rows = []
    with ProcessPoolExecutor(max_workers=min(8, workers), initializer=lower_priority) as pool:
        for result in pool.map(tradeoff_job, jobs, chunksize=1):
            rows.extend(result)
    (RESULTS / 'er_tradeoff.json').write_text(json.dumps(rows, indent=2))
    print('Saved 66 live carry Burst / ER tradeoff cases', flush=True)
    return rows
