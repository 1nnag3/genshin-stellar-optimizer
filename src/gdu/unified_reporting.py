"""Numerical CSVs, one review workbook payload, and reconciliation reports."""
import csv, json, hashlib, math
from pathlib import Path
from collections import defaultdict
from dataclasses import asdict
import numpy as np
from .constants import *
from .data import ROOT, RESULTS, DATA, character, artifacts, weapons
from .rotation import BASELINE
from .optimizer import FightContext
from .unified_pipeline import load_primary, restore, fingerprint


def save_csv(path, rows, fields=None):
    fields = fields or (list(rows[0]) if rows else ['status'])
    with path.open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: json.dumps(v, separators=(',', ':')) if isinstance(v, (dict, list, tuple)) else v for k, v in row.items()})


def conditional_er(tl, name, actual):
    """Minimum ER for the *recorded successful* cast times, holding inflows fixed.

    It does not promise to fulfill the originally missed requests or reproduce a
    new adaptive fight after changing the build.
    """
    capacity = character(name)['energy_cost']
    events = [e for e in tl.energy_events if e['character'] == name]
    if not any(e['event'] == 'burst' for e in events):
        return 1.
    def feasible(er):
        state = 0.
        for e in events:
            if e['event'] == 'burst':
                if state + 1e-7 < capacity:
                    return False
                state -= capacity
            elif e['amount'] > 0:
                incoming = e['amount']
                if e['event'] == 'particle':
                    bonus = e.get('er_bonus_energy', 0.)
                    incoming = (incoming - bonus) * er / actual + bonus
                state = min(capacity, state + incoming)
        return True
    lo = 0.
    hi = max(actual, 1.)
    for _ in range(35):
        mid = (lo + hi) / 2
        if feasible(mid):
            hi = mid
        else:
            lo = mid
    return max(1., hi)


def diagnostics(rec, rank):
    result = restore(rec)
    ctx = FightContext(result.allocation.as_members(), result.plan)
    ev = ctx.ev(result.gear)
    matrix, stats, base = ev.character_damage(result.gear, True)
    tl = ev.tl
    a = tl.arrays
    assert abs(matrix.sum() / 120 - rec['dps']) < 1e-6
    damage = []
    packets = []
    builds = []
    energy = []
    events = []
    timeline = []
    bursts = []
    resources = []
    for i, (name, g) in enumerate(zip(tl.names, result.gear)):
        own = a['owner'] == i
        x = stats[name]
        b = base[name]
        total = float(matrix[i].sum())
        fields = dict(target=rec['target'], rank=rank, configuration=rec['configuration'], character=name, total_damage=total,
            dps=total / 120, share=total / matrix.sum(), ordinary_dps=float(matrix[i, a['kind'] == TALENT].sum() / 120),
            direct_conduct_dps=float(matrix[i, (a['kind'] == STELLAR) & (a['reaction'] == 0)].sum() / 120),
            direct_swirl_dps=float(matrix[i, (a['kind'] == STELLAR) & (a['reaction'] == 1)].sum() / 120),
            triggered_swirl_dps=float(matrix[i, a['kind'] == SWIRL_REACTION].sum() / 120),
            vortex_dps=float(matrix[i, a['kind'] == VORTEX].sum() / 120), ordinary_swirl_dps=float(matrix[i, a['kind'] == ORDINARY_SWIRL].sum() / 120))
        damage.append(fields)
        groups = defaultdict(float)
        for j, value in enumerate(matrix[i]):
            if value > 0:
                groups[(str(tl.labels[j]), int(a['kind'][j]), ELEMENT_NAMES[int(a['element'][j])])] += float(value)
        for (label, kind, element), value in groups.items():
            packets.append(dict(target=rec['target'], rank=rank, character=name, attack=label, damage_kind=kind, element=element, total_damage=value, dps=value / 120))
        builds.append(dict(target=rec['target'], rank=rank, character=name, constellation=tl.members[name].cons,
            weapon=g.weapon, refinement=1 if __import__('gdu.weapons', fromlist=['weapon_data']).weapon_data(g.weapon)['star'] == 5 else 5,
            artifact_set=artifacts()['sets'][g.artifact_set]['name'], sands=g.sands, goblet=g.goblet, circlet=g.circlet, rolls=g.rolls,
            er=b['er'], mean_atk=float(x['atk'][own].mean()), mean_hp=float(x['hp'][own].mean()), mean_em=float(x['em'][own].mean()),
            mean_crit_rate=float(np.clip(x['cr'][own], 0, 1).mean()), mean_crit_damage=float((x['cd'] + x['stellar_cd'])[own].mean())))
        named = [e for e in tl.energy_events if e['character'] == name]
        cast = [e['t'] for e in named if e['event'] == 'burst']
        gained = sum(e['amount'] for e in named if e['amount'] > 0)
        wasted = sum(e['wasted'] for e in named)
        assert abs(gained - wasted - len(cast) * character(name)['energy_cost'] - tl.end_energy[name]) < 1e-5
        energy.append(dict(target=rec['target'], rank=rank, character=name, starting_energy=0., capacity=character(name)['energy_cost'],
            er_built=b['er'], minimum_er_for_recorded_successful_casts=conditional_er(tl, name, b['er']),
            burst_count=len(cast), missed_energy_requests=sum(e['event'] == 'missed_burst' for e in named), first_burst=cast[0] if cast else None,
            burst_times=cast, end_energy=tl.end_energy[name], energy_received=gained, energy_wasted=wasted,
            interpretation='Conditional ER holds this recorded inflow/cast schedule fixed; missed requests are not assumed affordable.'))
    for e in tl.energy_events:
        event = dict(target=rec['target'], rank=rank, **e)
        event.setdefault('er_bonus_energy', 0.)
        events.append(event)
        if e['event'] in ('burst', 'missed_burst'):
            bursts.append(dict(target=rec['target'], rank=rank, **e))
    for e in tl.actions:
        timeline.append(dict(target=rec['target'], rank=rank, event='field_turn', character=e['character'], start=e['start'], end=e['end'], action='on field', cycle=e['cycle']))
    for n, tag, t in tl.casts:
        if 0 <= t < 120:
            timeline.append(dict(target=rec['target'], rank=rank, event='cast', character=n, start=t, end=None, action=tag, cycle=None))
    for e in tl.resource_events:
        resources.append(dict(target=rec['target'], rank=rank, **e))
    return dict(damage=damage, packets=packets, builds=builds, energy=energy, events=events, timeline=sorted(timeline, key=lambda e: e['start']), bursts=bursts, resources=resources)


def reconciliation_rows():
    return [
      ('Ordinary damage', 'Same underlying DEF/CRIT/RES equation', 'One shared vector/scalar kernel; level 90 against level 100, 10% initial RES.', 'verified formula'),
      ('Direct Stellar', 'Separate ordinary and Stellar paths already existed', 'One kernel for SSC and SSW; no ordinary DMG% or DEF; explicit reaction multiplier, Jubilee, additive damage and Elevation.', 'documented equation'),
      ('Triggered SSC versus SSW', 'Sandrone had Polestar; Vesna had Vortex/contributors', 'One reaction module. SSC triggers create/refresh a Field and deal no reaction damage. SSW retains trigger/Vortex damage with 0.60/0.30/0.05/0.05 weights.', 'documented mechanics'),
      ('Jubilee', 'Both earlier primary rankings assumed additive holders', 'Additive primary; highest-only alternative is fully screened/refined for BOTH targets. Additive is best supported but has not been measured for Stellar.', 'unresolved interpretation'),
      ('Talent multipliers', 'Odette and Tsaritsa differed between folders', 'Keep separate SSC and SSW talent entries, not conflicting averages. Odette Coda 5.50 SSC / 8.26 SSW; Tsaritsa Crown 0.72 SSC / 1.08 SSW.', 'transcribed inputs'),
      ('Energy', 'Vesna scheduled Bursts then checked repeated-loop ER', 'One zero-start capped chronological ledger. Never reset at rotations. Only successful energy-paid Burst casts create their damage/buffs. Exact [0,120) scoring.', 'mandatory conditions'),
      ('Favonius', 'Sandrone used elemental particles, 12s and off-field fixed hit credit', 'R5: 3 neutral particles, 6s cooldown, on-field hits only. Actual build CR affects deterministic mean-hit credit; three seeded Bernoulli alternatives quantify proc variability.', 'verified rule / assumed expectation'),
      ('Artifacts', 'Sandrone could put 12 liquid rolls on top of 2 fixed', 'Both now enforce 2 fixed + <=10 liquid per type, 20 total liquid. Weak: 10 liquid total, <=6 per type above fixed.', 'mandatory budget correction'),
      ('Weapons', 'Two partially overlapping pools/passive handlers', 'One merged acquisition/refinement database. Corrected Prospector\'s Drill from craftable to excluded weapon-banner four-star. No saved build used it. Conditional passives share one evaluator.', 'policy / conditional approximations'),
      ('CMC', 'Old Vesna timeline substituted eight Frostglow after the first loop', 'Frostglow starts zero and comes from actual crystal hits; Burst consumes actual stacks, including C6 team buff. Refunds enter the same ledger.', 'resource correction'),
      ('Vody', 'Skill clock also limited quills and drove Anemo shred', '25 Lead / 10 Chorus shared pools last 30s. Anemo shred is tied to Wandering Vortex generation/explosion. A Vortex applies one Cryo unit, not one per contributor.', 'sourced corrections'),
      ('Odette', 'Sandrone locked Double eligibility at Coda-end Radiance', 'Coda unlocks extra moves; each Double checks current Radiance, including Radiance gained later. One shared support implementation for both carries.', 'sourced correction'),
      ('Danica', 'A4 was evaluated at three stacks from fight start', 'Own ATK stacks ramp from actual Maid entries, starting at zero. This also changes her flat ATK support buff.', 'opening correction'),
      ('Sandrone C1 / C2', 'C1 upgrade checks missed generic published 8-10%', 'C1+ rankings use a locked 6+6 by player choice. Other beam plans, including a short hold past 50 Decoding Power, were audited separately. C2 per-beam CRIT DMG is explicitly propagated into the unified participant arrays and tested.', 'verified C2 wiring / C1 uncertainty'),
      ('Stacking and snapshots', 'Different duplicate-set and recipient bookkeeping', 'Union duplicate team-set windows. Shared per-recipient buff states, elemental resistance/CRIT scope, and dynamic stats. Unmeasured snapshot exceptions remain a limitation.', 'common policy / provisional snapshots'),
      ('Scheduling and optimization', 'Fixed Vesna loops versus adaptive Sandrone turns', 'One event queue, one field schedule, 11 character action modules. Opening order, carry Burst skip/alternation, weapons, sets, mains and ER are searched. All saved scores are replayed after material corrections.', 'unified implementation'),
    ]


def export():
    sensitivity = json.loads((RESULTS / 'sensitivity.json').read_text())
    winners = json.loads((RESULTS / 'scenario_winners.json').read_text())
    investment = json.loads((RESULTS / 'investment_efficiency.json').read_text())
    validation = json.loads((RESULTS / 'validation.json').read_text())
    controls = json.loads((RESULTS / 'legacy_controls.json').read_text())
    c1 = json.loads((RESULTS / 'c1_investigation.json').read_text())
    tradeoff = json.loads((RESULTS / 'er_tradeoff.json').read_text())
    payload = dict(rankings={}, all=[], cores=[], damage=[], packets=[], builds=[], energy=[], events=[], timeline=[], bursts=[], resources=[],
                 sensitivity=sensitivity, scenario_winners=winners, investment=investment, er_tradeoff=tradeoff, legacy_controls=controls, c1=c1, validation=validation)
    full = {}
    alternates = {}
    mechanics = set(r['scenario'] for r in sensitivity) - {'weak_artifacts', 'freezeable_enemy', 'no_battle_pass', 'jubilee_highest'}
    for target in ('Sandrone', 'Vesna'):
        directory = RESULTS / target.lower()
        records = load_primary(directory)
        full[target] = records
        alternate = json.loads((directory / 'ranked_highest.json').read_text())
        alternates[target] = alternate
        ranking = []
        compact = []
        details = {k: [] for k in ('damage', 'packets', 'builds', 'energy', 'events', 'timeline', 'bursts', 'resources')}
        for rank, r in enumerate(records, 1):
            cases = [x['dps'] for x in sensitivity if x['id'] == r['id'] and x['scenario'] in mechanics]
            row = dict(rank=rank, target=target, configuration=r['configuration'], gold=r['gold'], total_damage=r['total_damage'], fight_seconds=120.,
                     team_dps=r['dps'], scenario_low=min(cases or [r['dps']]), scenario_high=max(cases or [r['dps']]),
                     rotation_seconds=r['rotation_seconds'], stage=r['stage'], burst_plan=r['plan']['q_every'])
            compact.append(row)
            if rank <= 20:
                ranking.append(row)
                d = diagnostics(r, rank)
                for k in details:
                    details[k].extend(d[k])
        save_csv(directory / 'rankings.csv', ranking)
        save_csv(directory / 'all_allocations.csv', compact)
        save_csv(directory / 'rankings_highest.csv', [dict(rank=i + 1, configuration=r['configuration'], gold=8, team_dps=r['dps'], fight_seconds=120, stage=r['stage']) for i, r in enumerate(alternate[:20])])
        for k, filename in [('damage', 'character_damage.csv'), ('packets', 'damage_breakdown.csv'), ('builds', 'builds.csv'), ('energy', 'energy.csv'), ('events', 'energy_events.csv'), ('timeline', 'rotations.csv'), ('bursts', 'bursts.csv'), ('resources', 'resources.csv')]:
            save_csv(directory / filename, details[k])
            payload[k].extend(details[k])
        payload['rankings'][target] = ranking
        payload['all'].extend(compact)
        cores = {}
        for r in records:
            cores.setdefault(tuple(r['names']), r)
        core_rows = [dict(target=target, core=' / '.join(r['names']), configuration=r['configuration'], team_dps=r['dps']) for r in cores.values()]
        payload['cores'].extend(core_rows)
        save_csv(directory / 'best_by_core.csv', core_rows)
        save_csv(directory / 'sensitivity.csv', [r for r in sensitivity if r['target'] == target])
    payload['reconciliation'] = [dict(topic=t, previous=p, resolution=r, evidence=e) for t, p, r, e in reconciliation_rows()]
    payload['assumptions'] = [
      dict(parameter='Fight length', value=120., unit='seconds', status='user-mandated', source='User Stygian specification'),
      dict(parameter='Starting energy', value=0., unit='all characters', status='user-mandated', source='User Stygian specification'),
      dict(parameter='Enemy energy', value=0., unit='drops', status='user-mandated', source='User Stygian specification'),
      dict(parameter='Enemy level', value=100, unit='level', status='user-mandated', source='User Stygian specification'),
      dict(parameter='Initial resistance', value=.10, unit='fraction', status='user-mandated', source='User Stygian specification'),
      dict(parameter='Jubilee primary', value='additive', unit='holder aggregation', status='best supported, not measured for Stellar; highest-only retained', source='https://keqingmains.com/misc/stellar-reaction-guide/'),
      dict(parameter='Particle travel', value=1., unit='seconds', status='assumed', source='data/unified/mechanics/frames.json'),
      dict(parameter='Aura / ICD', value='0.8 aura tax; shared named ICDs; one Cryo/Electro/Hydro aura, Anemo consumption; primary non-freezeable', unit='model scope', status='approximation', source='gdu/reactions.py'),
      dict(parameter='Favonius primary', value='one proc when accumulated on-field CRIT probability credit reaches one; 6s CD; actual neutral particles arrive after travel', unit='expected-hit approximation', status='assumed deterministic expectation; seeded alternatives', source='gdu/rotation.py'),
      dict(parameter='Snapshots', value='Dynamic stats and buffs; timing is evaluated per recipient at every event', unit='common convention', status='unmeasured exceptions unresolved', source='gdu/evaluate.py'),
      dict(parameter='Artifact high', value='2 fixed/type + 20 liquid; total cap 12/type', unit='aggregate rolls', status='user-mandated; not a five-piece inventory', source='data/unified/artifacts/artifacts.json'),
      dict(parameter='Artifact weak', value='2 fixed/type + 10 liquid; total cap 8/type', unit='aggregate rolls', status='user-mandated sensitivity', source='data/unified/artifacts/artifacts.json'),
      dict(parameter='Action timing', value=json.loads((DATA / 'vesna_assumptions.json').read_text())['timing_seconds'], unit='seconds', status='assumed; shared timing sensitivity', source='data/unified/vesna_assumptions.json'),
      dict(parameter='Particles', value='Vesna 3+2; CMC 3; Vody 4; Tsaritsa 4 + 1/4 crowns; Odette 5 / 12s; Faruzan 2 / collapse, 5.5s ICD', unit='counts', status='several assumed counts; +/-20% common scenarios', source='character modules / frames.json'),
      dict(parameter='Modes outside search', value='Tsaritsa Honor mixed carry, Danica Battle Maid, Mitya on-field carry, CMC special charged attack routes', unit='not primary carry roles', status='bounded search limitation', source='character modules'),
      dict(parameter='Uninterrupted execution', value='No dodges, stagger, movement, enemy invulnerability, or incoming damage', unit='benchmark', status='assumed', source='Fight scenario'),
      dict(parameter='Excel refresh', value='Computed simulation snapshots. Rerun the Python simulator for changed mechanics; formulas summarize the exported damage.', unit='workflow', status='scientific export', source='scripts/run_unified.py'),
    ]
    payload['characters'] = [character(n) for n in ('Sandrone', 'Vesna', 'Tsaritsa', 'Odette', 'Danica', 'Mitya', 'Yae', 'Alyosha', 'CMC', 'Faruzan', 'Vody')]
    payload['equipment'] = weapons()
    payload['artifact_inputs'] = artifacts()
    payload['sources'] = [dict(title='KQM Stellar equations and reaction mechanics', url='https://keqingmains.com/misc/stellar-reaction-guide/', classification='community tested mechanics; multi-holder Jubilee unspecified'),
        dict(title='KQM Sandrone talent description', url='https://keqingmains.com/q/sandrone-quickguide/', classification='live guide; C1 Decoding and conditional team buff'),
        dict(title='KQM Odette talent documentation', url='https://library.keqingmains.com/characters/cryo/odette', classification='Coda/Double and separate SSC/SSW talent descriptions'),
        dict(title='KQM Vody guide', url='https://keqingmains.com/q/vodyanitsa-quickguide/', classification='shared Lead/Chorus, independent 30s duration, Wandering Vortex Anemo shred'),
        dict(title='KQM Cryo Traveler documentation', url='https://library.keqingmains.com/characters/cryo/traveler-cryo', classification='earned Frostglow and C6 other-party-member buff'),
        dict(title='KQM artifact documentation', url='https://library.keqingmains.com/equipment/artifacts', classification='VV Stellar bonus and on-field debuff condition'),
        dict(title='Published Sandrone upgrade estimates', url='https://mobalytics.gg/genshin-impact/characters/sandrone-build-guide', classification='Sep 21, 2026; generic C1 uplift, not matching Stygian fixture'),
        dict(title='Beta character/weapon database', url='https://gi.gachabase.net/', classification='v7.2.50 D49190139/R49190139; transcriptions remain provisional'),
        dict(title='HoYoWiki banner-only weapon category', url='https://wiki.hoyolab.com/pc/genshin/entry/4334?crawler=Googlebot', classification='Prospector\'s Drill excluded from R0 candidates')]
    save_csv(RESULTS / 'scenario_winners.csv', winners)
    save_csv(RESULTS / 'sensitivity.csv', sensitivity)
    save_csv(RESULTS / 'investment_efficiency.csv', investment)
    save_csv(RESULTS / 'legacy_controls.csv', controls)
    save_csv(RESULTS / 'c1_investigation.csv', c1)
    save_csv(RESULTS / 'er_tradeoff.csv', tradeoff)
    save_csv(RESULTS / 'reconciliation.csv', payload['reconciliation'])
    save_csv(RESULTS / 'assumptions.csv', payload['assumptions'])
    (RESULTS / 'workbook_data.json').write_text(json.dumps(payload, indent=2), encoding='utf-8')
    comparison = []
    for t in ('Sandrone', 'Vesna'):
        r = full[t][0]
        alt = alternates[t][0]
        comparison.append(dict(target=t, primary_configuration=r['configuration'], primary_dps=r['dps'], highest_configuration=alt['configuration'], highest_dps=alt['dps']))
    save_csv(RESULTS / 'comparison.csv', comparison)
    paired = []
    for case in dict.fromkeys(r['scenario'] for r in winners):
        rows = {r['target']: r for r in winners if r['scenario'] == case}
        s = rows['Sandrone']
        v = rows['Vesna']
        paired.append(dict(scenario=case, sandrone_dps=s['dps'], vesna_dps=v['dps'], vesna_relative_to_sandrone=v['dps'] / s['dps'] - 1,
            leading_target='Vesna' if v['dps'] > s['dps'] else 'Sandrone'))
    payload['cross_scenarios'] = paired
    save_csv(RESULTS / 'cross_scenarios.csv', paired)
    (RESULTS / 'workbook_data.json').write_text(json.dumps(payload, indent=2), encoding='utf-8')
    write_reports(full, alternates, payload, comparison)
    status = dict(status='unified_provisional_stygian_results', fight_seconds=120, starting_energy=0, enemy_drops=0,
        allocations={'Sandrone': 1526, 'Vesna': 876}, leaders=comparison, engine_fingerprint=fingerprint(),
        tests=validation['tests'], independent_absolute_dps_calibration=False)
    (RESULTS / 'status.json').write_text(json.dumps(status, indent=2))
    print(json.dumps(status, indent=2), flush=True)
    return payload


def md_table(headers, rows):
    return '| ' + ' | '.join(headers) + ' |\n| ' + ' | '.join('---' for _ in headers) + ' |\n' + '\n'.join('| ' + ' | '.join(str(x).replace('|', '/') for x in row) + ' |' for row in rows)


def write_reports(full, alternates, d, comparison):
    lead = md_table(['Target', 'Additive-Jubilee leader', 'DPS', 'Highest-only Jubilee leader', 'DPS'], [[r['target'], r['primary_configuration'], f"{r['primary_dps']:,.0f}", r['highest_configuration'], f"{r['highest_dps']:,.0f}"] for r in comparison])
    text = f"""# Unified Stygian comparison

November 5, 2026. Both targets now run through **one common event, damage, reaction, equipment and energy engine** in `src/gdu`. The original `src/gdo` and sibling `vesna` implementations and their outputs remain preserved. These are model-dependent estimates, not confirmed in-game DPS or proven global optima. See `audit/audit_report.md` for the mechanical audit behind them.

## Leading eight-gold configurations

{lead}

Each row is an independent eight-gold optimization. There is no simultaneous two-team or account-wide allocation here. **Additive Jubilee is the chosen primary convention. It is the best-supported reading but has not been measured for Stellar.** Highest-only stacking is independently screened across every allocation and refined for both targets. The relative carry ranking is therefore conditional on the interpretation.

## Identical fight conditions

Exactly 120 seconds, all characters at zero starting energy, no enemy energy, one level-100 enemy at 10% initial resistance, no pre-fight setup or pre-stacked combat buffs. Damage includes the entire opening and the final partial rotation. Every reported DPS equals actual damage in `[0,120)` divided by 120. Energy carries continuously, is capped by each character's Burst cost, and is spent only if the Burst is affordable. Failed energy requests grant no Burst damage or buffs. Particle arrival, active collector, off-field share, refunds and overflow are chronological.

Primary elemental handling assumes a non-freezeable target. A freezeable scenario is separate. Action animations, several particle counts, gauge/ICD groups and Vesna's resource timing are declared assumptions, varied in common sensitivity cases. No survival, interruption or enemy movement is simulated.

## Search and validation

All **1,526 Sandrone and 876 Vesna exact-eight allocations** were screened. Historical and audited builds were used only as legal starting points and were re-simulated. Builds are also shared between the two Jubilee readings after the deep search and again after the ER search. The first refinement covered 59 Sandrone and 56 Vesna allocation/scenario candidates. The leading eight per target in each Jubilee interpretation received deeper order/opening/gear searches. The leading twenty per target and interpretation then received every integer ER-roll count from zero through ten, including carry Burst policies every turn, alternate turns and never.

The shared engine retains bounded heuristic searches over weapons, sets, main stats and substats. It does not prove an optimum over every possible action sequence or real five-piece artifact inventory. A missed Burst can be optimal when offensive stats outweigh the cost of more ER. Top twenty primary fights per target were replayed and checked for energy, cooldown and field legality. Combined regression result: **{d['validation']['tests']['output']}**. Passing tests establish implementation consistency, not absolute in-game calibration.

The original projects' numerical scores were never accepted as new results. Final scores were replayed after the Odette Coda/Double correction. Vody fights were replayed after correcting single-unit Vortex application. `original_manifest.json`, `targeted_correction_audit.json` and `character_refactor_proof.json` record preservation and migration checks.

"""
    for target in ('Sandrone', 'Vesna'):
        best = full[target][0]
        rows = d['rankings'][target]
        section = '## ' + target + ' top twenty\n\n' + md_table(['Rank', 'Configuration', 'DPS', 'Mean loop (s)'], [[r['rank'], r['configuration'], f"{r['team_dps']:,.0f}", f"{r['rotation_seconds']:.2f}"] for r in rows]) + '\n\n'
        section += '### Winning builds and actual Bursts\n\n'
        buildrows = [r for r in d['builds'] if r['target'] == target and r['rank'] == 1]
        energies = {r['character']: r for r in d['energy'] if r['target'] == target and r['rank'] == 1}
        section += md_table(['Character', 'Weapon', 'Artifacts', 'Mains', 'ER built', 'Bursts', 'First Burst (s)'], [[r['character'], f"{r['weapon']} R{r['refinement']}", r['artifact_set'], f"{r['sands']} / {r['goblet']} / {r['circlet']}", f"{r['er']:.1%}", energies[r['character']]['burst_count'], 'skipped' if energies[r['character']]['first_burst'] is None else f"{energies[r['character']]['first_burst']:.2f}"] for r in buildrows]) + '\n\n'
        section += md_table(['Character', 'DPS', 'Share'], [[r['character'], f"{r['dps']:,.0f}", f"{r['share']:.1%}"] for r in d['damage'] if r['target'] == target and r['rank'] == 1]) + '\n\n'
        cases = [r for r in d['sensitivity'] if r['target'] == target and r['id'] == best['id'] and r['scenario'] not in ('weak_artifacts', 'freezeable_enemy', 'no_battle_pass', 'jubilee_highest')]
        section += f"For this fixed primary investment/build/plan, the named mechanics/timing/proc cases span **{min(r['dps'] for r in cases):,.0f}–{max(r['dps'] for r in cases):,.0f} DPS**. This deterministic scenario range is not a confidence interval. Most scenarios rerank leading and composition-best builds rather than conducting another global gear search. Weaker artifacts, freezeability, Battle Pass exclusion and highest-only Jubilee are separate comparisons.\n\n"
        (RESULTS / target.lower() / 'report.md').write_text('# ' + target + ' — unified 120-second results\n\n' + section + 'See `../comparison_report.md` and `../reconciliation.md` for common mechanics and limitations.\n', encoding='utf-8')
        text += section
    text += '## Cross-team sensitivity\n\n' + md_table(['Shared case', 'Sandrone DPS', 'Vesna DPS', 'Vesna relative to Sandrone'], [[r['scenario'], f"{r['sandrone_dps']:,.0f}", f"{r['vesna_dps']:,.0f}", f"{r['vesna_relative_to_sandrone']:+.1%}"] for r in d['cross_scenarios']]) + '\n\n'
    text += 'Each case compares both targets under the same parameter changes. Counts of scenario wins are not probabilities. Full winning configurations are in `scenario_winners.csv`.\n\n'
    text += '## Changes from earlier results\n\n' + md_table(['Sandrone reference flex', 'Earlier replay', 'Earlier with legal rolls', 'Unified same build, additive', 'Unified same build, highest'], [[r['flex'], f"{r['original_engine_replay']:,.0f}", f"{r['original_engine_legal_rolls']:,.0f}", f"{r['unified_same_build_additive']:,.0f}", f"{r['unified_same_build_highest']:,.0f}"] for r in d['legacy_controls']]) + '\n\n'
    text += 'The 455k / 453k / 440k figures supplied in the request are regression references, not targets. The table holds the selected historical plan and normalized equipment fixed, separating gear-budget changes from shared-engine changes and Jubilee interpretation. It is not a sequential ablation of every individual bug. Neutral/on-field Favonius, dynamic recipient buffs, live Danica ramp, proper conditional passives and the exact horizon also contribute.\n\n'
    old = next(r for r in full['Vesna'] if set(r['names']) == {'Vesna', 'CMC', 'Faruzan', 'Odette'} and any(n == 'Vesna' and c == 3 and s for n, c, s in r['members']) and any(n == 'Odette' and c == 2 and not s for n, c, s in r['members']))
    old_result = restore(old)
    far = old_result.bursts['Faruzan']
    text += f"The earlier Vesna 425,966 DPS used warmed-up, repeatable loops. Its C3R1 / CMC / Faruzan / Odette C2 allocation now scores **{old['dps']:,.0f} DPS**. Faruzan's first Burst in its optimized Stygian plan occurs at **{far['first_cast']}s**, with {far['cast']} successful Bursts in 120 seconds. She must earn all 80 energy, while CMC starts at zero Frostglow and must earn both stacks and energy. Vody's corrected quill duration, actual Vortex application, extended Radiance and legal TTDS transfer all matter. C3R1 Vesna is not assumed to remain optimal.\n\n"
    text += '### Vesna composition and free-support comparison\n\n' + md_table(['Core', 'Best investment', 'DPS'], [[r['core'], r['configuration'], f"{r['team_dps']:,.0f}"] for r in d['cores'] if r['target'] == 'Vesna']) + '\n\n'
    text += 'These are separately optimized eight-gold allocations. CMC supplies earned Frostglow, Cryo application and EM; Faruzan supplies Anemo resistance reduction and CRIT DMG after her energy-paid Burst. Their value changes with the opening, energy and Vody\'s Hydro application. Neither free support is universally superior.\n\n'
    text += '## Sandrone C1 investigation\n\n' + md_table(['Fixture flex', 'Sandrone C', 'DPS', 'Beam plan', 'Gain vs C0', 'C1 buff disabled', 'Inclusive 50% Prism threshold'], [[r['flex'], r['sandrone_c'], f"{r['dps']:,.0f}", r['ca_beams'], f"{r['team_gain_from_c0']:+.1%}", f"{r['c1_buff_removed_dps']:,.0f}", f"{r['inclusive_prism_dps']:,.0f}"] for r in d['c1']]) + '\n\n'
    text += 'These fixtures use the mandatory cold-start 120 seconds. **C1+ rankings use a locked 6+6, the rotation the player uses, with Burst timing still searched.** The audit tested free beam plans directly: on the teams it tested, 6+6 scored below the best free plan because the longer rotation costs the team more than the extra beams add, so locked C1+ scores are lower than a free search would give. In its sweep, Yae and Odette teams with unlimited energy gained about 6.6–8.1%, close to the generic published 8–10%, and much less from a zero-energy start. Mobalytics does not publish its team or build, so this explains the gap as far as the evidence allows. No multiplier was fitted to manufacture agreement. See `c1_investigation.csv` and `audit/audit_report.md`.\n\n'
    text += '## Investment efficiency\n\n' + md_table(['Target', 'Upgrade on leader', 'Seven-gold DPS', 'Eight-gold DPS', 'Marginal DPS'], [[r['target'], r['character'] + ' ' + r['upgrade'], f"{r['before_dps']:,.0f}", f"{r['after_dps']:,.0f}", f"{r['marginal_dps']:+,.0f}"] for r in d['investment']]) + '\n\n'
    text += 'These comparisons remove one gold from the primary leader and re-optimize the lower endpoint. They are local comparisons, not a full cheaper-allocation search or additive universal upgrade percentages.\n\n'
    text += '`er_tradeoff.csv` contains 66 complete 120-second replays of the two primary leaders, varying carry ER and Burst policy including never using Burst. Their missed Burst requests are scored as misses. `energy.csv` also gives the minimum ER for the recorded successful cast times with inflows held fixed; that conditional diagnostic does not promise to satisfy the missed requests or preserve the full adaptive rotation after changing gear.\n\n'
    text += '## Evidence and remaining uncertainty\n\n- **Documented mechanical facts:** ordinary versus Stellar formula categories, CRIT and resistance branches, no reaction damage from SSC triggers, SSW contributor weights, Vortex timing/application, and basic particle-energy rules. Sources include the [KQM Stellar guide](https://keqingmains.com/misc/stellar-reaction-guide/) and the linked character descriptions in the workbook inputs.\n- **Provisional inputs:** Version 7.3 beta talents, constellations, new weapons/artifacts and inferred newer R5 progression. Source labels are retained in `data/unified`. The SSC/SSW multiplier differences for shared characters are intentional reaction-specific values.\n- **Assumptions:** several particle counts/travel times, animation lengths/cancels, resource/ICD schedules, dynamic snapshot convention, deterministic expected-hit Favonius and random-song expectations. Minor physical weapon procs and enemy-HP-dependent weapon effects are omitted. Some newer conditional weapon stacks remain approximations.\n- **Unresolved interpretations:** multiple Jubilee holders, Tsaritsa A4/Accolade details, Elevation combinations, and exact Sandrone Decoding/Prism thresholds. Named cases share one implementation across both targets.\n- **Limits:** no independent complete beta damage log calibrates either absolute team DPS. The approximate single-aura model is not a complete general elemental-gauge solver. Only the carry/support modes listed in `assumptions.csv` are searched. Close rankings do not justify a definitive pull recommendation.\n\n'
    text += '## Reproduce and inspect\n\n`python scripts/run_unified.py all --workers 8` runs both searches and analysis. Stages `a`, `b`, `deep`, `scenarios`, `validate`, and `report` have saved checkpoints. `report` rebuilds CSV/Markdown/workbook data without repeating the search. The workbook builder summarizes calculated snapshots; changing a mechanic requires re-running Python.\n\nEach target folder contains top twenty and all-allocation rankings, character and attack damage, builds, chronological energy events, Bursts, resources and rotation traces. `rankings.xlsx` combines both targets. Original reports are historical references and are superseded for cross-target Stygian comparison. No original simulator or result was overwritten.\n'
    (RESULTS / 'comparison_report.md').write_text(text, encoding='utf-8')
    reconciliation = '# Mechanical reconciliation\n\n' + md_table(['Topic', 'Previous difference', 'Resolution', 'Evidence class'], [[r['topic'], r['previous'], r['resolution'], r['evidence']] for r in d['reconciliation']])
    reconciliation += '\n\nThe canonical executable is `scripts/run_unified.py`; production code is `src/gdu`. The eleven `kits/` modules use the same event queue, stat/equipment evaluator and zero-start energy ledger. Legacy engines are preserved only as historical references and cross-validation fixtures. Shared mechanical policies are explicit; unresolved physics is represented by named scenarios rather than claimed experimentally settled.\n'
    (RESULTS / 'reconciliation.md').write_text(reconciliation, encoding='utf-8')
