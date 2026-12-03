"""Checkpointed shared search; old records are starting builds, never accepted scores."""
import os
from pathlib import Path
import copy, json, time, hashlib
from dataclasses import asdict, replace
from concurrent.futures import ProcessPoolExecutor
from .data import ROOT, RESULTS, write_json_atomic
from .characters import Allocation, enumerate_allocations
from .rotation import Plan, Scenario, BASELINE, HIGHEST_ONLY, default_plan
from .evaluate import Gear
from .optimizer import screen, refine, FightContext, _result, normalize_gear


def lower_priority():
    try:
        if os.name == 'nt':
            import ctypes
            from ctypes import wintypes
            kernel = ctypes.windll.kernel32
            kernel.GetCurrentProcess.restype = wintypes.HANDLE
            kernel.SetPriorityClass.argtypes = (wintypes.HANDLE, wintypes.DWORD)
            kernel.SetPriorityClass(kernel.GetCurrentProcess(), 0x4000)  # BELOW_NORMAL_PRIORITY_CLASS
        else:
            os.nice(10)
    except (OSError, AttributeError):
        pass


def key(members):
    return '|'.join(f'{n}:{c}:{int(s)}' for n, c, s in sorted(members))


def load_primary(directory):
    """The additive primary ranking. Older ranked.json files hold highest-only, so they are refused."""
    records = json.loads((Path(directory) / 'ranked.json').read_text())
    if records and records[0]['scenario']['base_bonus'] != 'stack':
        raise ValueError(f'{directory} predates the additive Jubilee default; rerun the stages with --refresh')
    return records


def fingerprint():
    h = hashlib.sha256()
    numerical = {'data.py', 'constants.py', 'rotation.py', 'reactions.py', 'energy.py', 'damage.py', 'evaluate.py', 'artifacts.py', 'weapons.py', 'characters.py', 'new_characters.py', 'optimizer.py'}
    for directory in (ROOT / 'src/gdu', ROOT / 'data/unified'):
        for p in sorted(directory.rglob('*')):
            if p.is_file() and p.suffix in ('.py', '.json') and (directory.name != 'gdu' or p.name in numerical or 'kits' in p.parts):
                h.update(str(p.relative_to(ROOT)).encode())
                h.update(p.read_bytes())
    return h.hexdigest()


def record(result, scenario=BASELINE):
    names = result.tl.names
    ev = FightContext(result.allocation.as_members(), result.plan, scenario).ev(result.gear)
    damage = ev.character_damage(result.gear)
    # Under Scenario.require_bursts a rotation whose ER threshold the build can't meet scores 0 (burst_shortfall says how
    # many Bursts failed); its damage per character is kept for reference.
    return dict(id=key(result.allocation.members), target='Vesna' if 'Vesna' in names else 'Sandrone',
        members=[list(x) for x in result.allocation.members], configuration=result.allocation.label(), gold=result.allocation.gold,
        burst_shortfall=ev.burst_shortfall() if scenario.require_bursts else 0,
        dps=float(damage.sum() / 120) * ev.burst_factor(), total_damage=float(damage.sum()), character_dps=dict(zip(names, (damage.sum(axis=1) / 120).tolist())),
        names=names, gear=[asdict(g) for g in result.gear], plan=asdict(result.plan), scenario=asdict(scenario),
        fight_seconds=120, rotation_seconds=result.tl.avg_rotation, bursts=result.bursts, er_built=result.er_built,
        end_energy=result.tl.end_energy, stage=result.stage)


def restore(rec, scenario=None, quality='high'):
    alloc = Allocation(tuple((n, int(c), bool(s)) for n, c, s in rec['members']))
    plan = Plan(**rec['plan'])
    gear = [normalize_gear(Gear(**g), quality) for g in rec['gear']]
    ctx = FightContext(alloc.as_members(), plan, scenario or Scenario(**rec['scenario']), quality)
    return _result(alloc, ctx, gear, rec.get('stage', 'A'))


def audited_seeds(target):
    """Best builds from the independent audit, for either Jubilee reading. Starting points only."""
    ans = {}
    for mode in ('ranked_additive', 'ranked'):
        path = RESULTS / 'audit/rescreen' / f'{target.lower()}_{mode}_final.json'
        if not path.exists():
            continue
        for r in json.loads(path.read_text()):
            ans.setdefault(r['id'], []).append((Plan(**r['plan']), [Gear(**g) for g in r['gear']]))
    return ans


def historical_seeds(target):
    """Starting builds per allocation. Every candidate is re-simulated under both readings."""
    return _merge_seeds(_legacy_seeds(target), audited_seeds(target))


def _merge_seeds(legacy, audited):
    out = {k: [v] for k, v in legacy.items()}
    for k, seeds in audited.items():
        out.setdefault(k, []).extend(seeds)
    return out


def _legacy_seeds(target):
    ans = {}
    if target == 'Sandrone':
        for stage in ('stage_a', 'stage_b'):
            for r in json.loads((ROOT / f'results/intermediate/{stage}.json').read_text()):
                if r['gold'] != 8:
                    continue
                p = Plan(r['order'], r['ca_beams'], r['q_every'], r.get('sandrone_q_after', 0))
                gear = [Gear(**g) for g in r['gear']]
                ans[key(r['members'])] = (p, gear)
    else:
        path = ROOT.parent / 'vesna/results/all_simulated.json'
        for r in json.loads(path.read_text()):
            members = [(m['character'], m['constellation'], m['signature']) for m in r['team_specs']]
            names = sorted(n for n, c, s in members)
            old = r['plan']
            order = list(old['support_order']) or [n for n in ('Odette', 'Tsaritsa', 'Faruzan', 'CMC', 'Vody') if n in names]
            p = Plan(order + ['Vesna'], [], {n: old.get(n.lower() + '_q', 1) for n in names}, vesna_q_early=old['q_early'])
            gear = []
            for n in names:
                b = copy.deepcopy(r['builds'][n])
                b['rolls'] = dict(b['rolls'])
                if b['weapon'] == 'Amos Bow':
                    b['weapon'] = "Amos' Bow"
                gear.append(Gear(**b))
            ans[key(members)] = (p, gear)
    return ans


def screen_job(job):
    members, seeds = job
    alloc = Allocation(tuple(tuple(x) for x in members))
    result, alternate = screen(alloc, seeds or [])
    return record(result), record(alternate, HIGHEST_ONLY)


def stage_a(target, workers=8, resume=True):
    lower_priority()
    directory = RESULTS / target.lower()
    directory.mkdir(parents=True, exist_ok=True)
    file = directory / 'screening.json'
    sig = fingerprint()
    completed = {}
    alternates = {}
    if resume and file.exists():
        saved = json.loads(file.read_text())
        if saved['fingerprint'] != sig:
            raise ValueError('Screen checkpoint inputs changed; rerun with --refresh')
        completed = {r['id']: r for r in saved['results']}
        alternates = {r['id']: r for r in saved['alternate_results']}
    seeds = historical_seeds(target)
    allocations = list(enumerate_allocations(exact=True, target=target))
    jobs = [(a.members, seeds.get(key(a.members))) for a in allocations if key(a.members) not in completed]
    started = time.monotonic()
    with ProcessPoolExecutor(max_workers=min(8, workers), initializer=lower_priority) as pool:
        for i, (primary, alternate) in enumerate(pool.map(screen_job, jobs, chunksize=2), 1):
            completed[primary['id']] = primary
            alternates[alternate['id']] = alternate
            if i % 25 == 0 or i == len(jobs):
                payload = dict(fingerprint=sig, complete=len(completed) == len(allocations), results=sorted(completed.values(), key=lambda r: -r['dps']), alternate_results=sorted(alternates.values(), key=lambda r: -r['dps']))
                write_json_atomic(file, payload, indent=2)
                leader = payload['results'][0]
                print(f'{target} A {len(completed)}/{len(allocations)}; {leader["dps"]:,.0f} DPS; {time.monotonic()-started:.1f}s', flush=True)
    return sorted(completed.values(), key=lambda r: -r['dps'])


def refinement_job(job):
    rec, deep = job
    scenario = Scenario(**rec['scenario'])
    seed = restore(rec)
    result = refine(seed.allocation, seed, scenario, deep=deep)
    return record(result, scenario)


def stage_b(target, workers=8, resume=True, limit=30):
    lower_priority()
    directory = RESULTS / target.lower()
    screened = json.loads((directory / 'screening.json').read_text())
    if screened['fingerprint'] != fingerprint() or not screened['complete']:
        raise ValueError('Complete current Stage A required')
    primary = screened['results']
    alternate = screened['alternate_results']
    selected = {}
    for group, count in ((primary, limit), (alternate, 20)):
        best_core = {}
        for r in group:
            best_core.setdefault(tuple(sorted(r['names'])), r)
        for r in group[:count] + list(best_core.values()):
            selected[(r['id'], r['scenario']['base_bonus'])] = r
    file = directory / 'refined.json'
    completed = {}
    if resume and file.exists():
        old = json.loads(file.read_text())
        if old['fingerprint'] != fingerprint():
            raise ValueError('Refinement checkpoint changed; use --refresh')
        completed = {(r['id'], r['scenario']['base_bonus']): r for r in old['results']}
    jobs = [(r, False) for k, r in selected.items() if k not in completed]
    started = time.monotonic()
    with ProcessPoolExecutor(max_workers=min(8, workers), initializer=lower_priority) as pool:
        for i, r in enumerate(pool.map(refinement_job, jobs, chunksize=1), 1):
            completed[(r['id'], r['scenario']['base_bonus'])] = r
            write_json_atomic(file, dict(fingerprint=fingerprint(), results=list(completed.values())), indent=2)
            print(f'{target} B {i}/{len(jobs)} {r["scenario"]["base_bonus"]}: {r["dps"]:,.0f}; {time.monotonic()-started:.1f}s', flush=True)
    for mode, group in (('stack', primary), ('highest', alternate)):
        merged = {r['id']: r for r in group}
        for (rid, m), r in completed.items():
            if m == mode and r['dps'] > merged[rid]['dps']:
                merged[rid] = r
        final = sorted(merged.values(), key=lambda r: -r['dps'])
        write_json_atomic(directory / ('ranked.json' if mode == 'stack' else 'ranked_highest.json'), final, indent=2)
    return json.loads((directory / 'ranked.json').read_text())


def deepen(target, workers=8, count=5):
    directory = RESULTS / target.lower()
    for filename in ('ranked.json', 'ranked_highest.json'):
        records = json.loads((directory / filename).read_text())
        merged = {r['id']: r for r in records}
        with ProcessPoolExecutor(max_workers=min(8, workers), initializer=lower_priority) as pool:
            for r in pool.map(refinement_job, [(r, True) for r in records[:count]], chunksize=1):
                if r['dps'] > merged[r['id']]['dps']:
                    merged[r['id']] = r
                print(f'{target} deep {r["scenario"]["base_bonus"]}: {r["dps"]:,.0f} {r["configuration"]}', flush=True)
                write_json_atomic(directory / filename, sorted(merged.values(), key=lambda r: -r['dps']), indent=2)


def share_job(job):
    rec, scenario = job
    return record(restore(rec, Scenario(**scenario)), Scenario(**scenario))


def share_readings(target, workers=8):
    """Scores every build found under one Jubilee reading under the other, and keeps any that win."""
    lower_priority()
    directory = RESULTS / target.lower()
    readings = (('ranked.json', 'ranked_highest.json', BASELINE), ('ranked_highest.json', 'ranked.json', HIGHEST_ONLY))
    for filename, other, scenario in readings:
        rows = {r['id']: r for r in json.loads((directory / filename).read_text())}
        builds = json.loads((directory / other).read_text())
        improved = 0
        with ProcessPoolExecutor(max_workers=min(8, workers), initializer=lower_priority) as pool:
            for r in pool.map(share_job, [(b, asdict(scenario)) for b in builds], chunksize=16):
                if r['dps'] > rows[r['id']]['dps'] + 1e-6:
                    rows[r['id']] = r
                    improved += 1
        final = sorted(rows.values(), key=lambda r: -r['dps'])
        write_json_atomic(directory / filename, final, indent=2)
        print(f'{target} shared into {filename}: {improved} improved; leader {final[0]["dps"]:,.0f} {final[0]["configuration"]}', flush=True)


def reconcile_screen_corrections(workers=8):
    """Replay exactly the allocations touched by the C2/Vody transcription fixes.

    This migration is restricted to these audited branches. It is not a general
    bypass of checkpoint invalidation. Unaffected saved fights are also replayed.
    """
    log = []
    for target in ('Sandrone', 'Vesna'):
        path = RESULTS / target.lower() / 'screening.json'
        old = json.loads(path.read_text())
        if not old['complete']:
            raise ValueError('Initial full screening must finish first')
        def affected(r):
            return any(n == 'Sandrone' and c >= 2 or n == 'Vody' for n, c, s in r['members'])
        unaffected = [r for r in old['results'] if not affected(r)]
        for r in unaffected[:10]:
            checked = restore(r)
            if abs(checked.dps - r['dps']) > 1e-6:
                raise AssertionError('Unaffected score changed')
        seeds = historical_seeds(target)
        jobs = [(tuple(tuple(x) for x in r['members']), seeds.get(r['id'])) for r in old['results'] if affected(r)]
        primary = {r['id']: r for r in old['results']}
        alternate = {r['id']: r for r in old['alternate_results']}
        with ProcessPoolExecutor(max_workers=min(8, workers), initializer=lower_priority) as pool:
            for i, (a, b) in enumerate(pool.map(screen_job, jobs, chunksize=2), 1):
                primary[a['id']] = a
                alternate[b['id']] = b
                if i % 50 == 0:
                    print(f'{target} targeted correction {i}/{len(jobs)}', flush=True)
        write_json_atomic(path, dict(fingerprint=fingerprint(), complete=True, results=sorted(primary.values(), key=lambda r: -r['dps']), alternate_results=sorted(alternate.values(), key=lambda r: -r['dps'])), indent=2)
        log.append(dict(target=target, replayed=len(jobs), unchanged_by_audited_branch=len(unaffected), unchanged_fights_checked=min(10, len(unaffected)),
                        corrections='Sandrone C2 per-beam CRIT DMG propagated into participant arrays; Vody 30s charges, vortex-only Anemo shred, Skill/Burst talent scaling and Burst-specific bonus.'))
    write_json_atomic(RESULTS / 'targeted_correction_audit.json', log, indent=2)


def rescore_job(rec):
    scenario = Scenario(**rec['scenario'])
    return record(restore(rec), scenario)


def final_rescore(workers=8):
    """Replay every saved allocation/build after the final common Coda rule review.

    No old numerical score is retained. The strongest saved screened/refined
    candidate is kept, then the leaders receive another optimization pass.
    """
    for target in ('Sandrone', 'Vesna'):
        directory = RESULTS / target.lower()
        a = json.loads((directory / 'screening.json').read_text())
        b = json.loads((directory / 'refined.json').read_text())
        sizes = (len(a['results']), len(a['alternate_results']), len(b['results']))
        sources = a['results'] + a['alternate_results'] + b['results']
        rows = []
        with ProcessPoolExecutor(max_workers=min(8, workers), initializer=lower_priority) as pool:
            for i, r in enumerate(pool.map(rescore_job, sources, chunksize=4), 1):
                rows.append(r)
                if i % 200 == 0:
                    print(f'{target} consistent final replay {i}/{len(sources)}', flush=True)
        x, y, z = sizes
        a['results'] = sorted(rows[:x], key=lambda r: -r['dps'])
        a['alternate_results'] = sorted(rows[x:x + y], key=lambda r: -r['dps'])
        a['fingerprint'] = fingerprint()
        write_json_atomic(directory / 'screening.json', a, indent=2)
        refined = rows[x + y:]
        write_json_atomic(directory / 'refined.json', dict(fingerprint=fingerprint(), results=refined), indent=2)
        for mode, group, file in (('stack', a['results'], 'ranked.json'), ('highest', a['alternate_results'], 'ranked_highest.json')):
            merged = {r['id']: r for r in group}
            for r in refined:
                if r['scenario']['base_bonus'] == mode and r['dps'] > merged[r['id']]['dps']:
                    merged[r['id']] = r
            final = sorted(merged.values(), key=lambda r: -r['dps'])
            write_json_atomic(directory / file, final, indent=2)
            print(target, mode, 'fully rescored leader', round(final[0]['dps']), flush=True)
