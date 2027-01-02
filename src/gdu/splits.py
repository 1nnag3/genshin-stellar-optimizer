"""Mixed multi-team Stygian Dire split evaluator and artifact fitter.

Combines Stellar teams (gdu.rotation + gdu.translation) and specialized teams (gdu.teams) in one
disjoint multi-boss evaluation, sharing no characters, no artifact pieces, and no over-allocated weapons.
Reads in-memory GOOD exports; writes no files.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
from typing import Sequence

from . import calibration, equipped as EQ, inventory as INV, moongecko as MG, owned, stygian as ST, teams as TM, translation as TR
from .account import weapon_copies_available
from .data import weapons as weapon_table
from .optimizer import FightContext, standard_rotation
from .rotation import BASELINE, Member
from .teams.stygian import dire_estimates
from .upgrades import ensure_artifact_ids
from .weapons import account_weapons


SPECIALIZED_TEAM_TYPE = {
    'flins': 'lunar',
    'nefer': 'lunar',
    'zibai': 'lunar',
    'mavuika': 'stellar',
    'skirk': 'stellar',
    'neuvillette': 'hydro',
}


@dataclass(frozen=True)
class TeamSpec:
    """One slot in a Stygian split: either a Stellar 4-tuple or a specialized gdu.teams archetype."""
    kind: str  # 'stellar' or 'specialized'
    target: tuple[str, ...] | str
    boss: str
    supports: tuple[str, ...] | None = None
    combo: str | None = None

    def member_names(self) -> tuple[str, ...]:
        if self.kind == 'specialized':
            return TM.lineup(self.target, self.supports)
        return tuple(self.target)


def parse_team_spec(text: str) -> TeamSpec:
    """Parse 'TeamSpec=Boss' CLI string, e.g. 'Odette,Tsaritsa,Vesna,Vody=Shellspinner' or 'flins=Glacial Wolf'."""
    if '=' not in text:
        raise ValueError(f'Expected TEAM=BOSS specification, got {text!r}.')
    left, boss = (part.strip() for part in text.split('=', 1))
    if not boss:
        raise ValueError(f'Missing boss name in {text!r}.')
    if ',' in left:
        names = tuple(n.strip() for n in left.split(',') if n.strip())
        if len(names) != 4 or len(set(names)) != 4:
            raise ValueError(f'Stellar team needs 4 distinct characters: {left!r}.')
        return TeamSpec('stellar', names, boss)
    parts = [p.strip() for p in left.split(':')]
    model = parts[0].lower()
    if model not in TM.TEAMS:
        raise ValueError(f'Unknown specialized team {model!r}. Choices: {", ".join(sorted(TM.TEAMS))}.')
    supports = tuple(parts[1].split('+')) if len(parts) > 1 and parts[1] else None
    combo = parts[2] if len(parts) > 2 and parts[2] else None
    return TeamSpec('specialized', model, boss, supports=supports, combo=combo)


def _score_stellar_boss(ev, gear, boss_key: str, limit: float = 120.) -> tuple[float | None, float]:
    if boss_key == 'Moongecko':
        outcome = MG.evaluate(ev, gear, MG.default_case(ev, ward_s=calibration.MOONGECKO_WARD_S))
        return outcome['kill'], min(1., outcome['share'])
    if boss_key not in ST.BOSSES:
        raise ValueError(f'Unknown Stellar boss {boss_key!r}. Choices: {", ".join(sorted(ST.BOSSES))}.')
    outcome = ST.BOSSES[boss_key](ev, gear, limit=limit)
    return outcome['kill'], min(1., outcome['damage'] / ST.HP[boss_key])


def _weapon_name_map():
    table = weapon_table()
    names = {EQ.norm(w['name']): w['name'] for w in table['alternatives']}
    names.update({EQ.norm(w): w for w in table['signature_weapons']})
    return names


def _locations(name: str) -> set[str]:
    return {INV.location_key(name)} | ({'traveler'} if name == 'CMC' else set())


def evaluate_split(specs: Sequence[TeamSpec], export: dict, *, fit: bool = False,
                   fixed_weapons: dict[str, str] | None = None, scenario=None, limit: float = 120.) -> dict:
    """Evaluate (and optionally fit real GOOD pieces across) a disjoint multi-team Stygian Dire split."""
    if not specs:
        raise ValueError('Provide at least one team in the split.')
    clean = ensure_artifact_ids(EQ.validate_good(export))

    all_names = [n for spec in specs for n in spec.member_names()]
    if len(set(all_names)) != len(all_names):
        dups = sorted(n for n, c in Counter(all_names).items() if c > 1)
        raise ValueError(f'Characters cannot appear on multiple teams: {", ".join(dups)}.')

    spec_results: dict[int, dict] = {}
    used_ids: set[str] = set()
    used_weapons = Counter()

    # 1. Specialized teams first: score or fit real pieces via gdu.teams, reserving their pieces & weapons.
    for idx, spec in enumerate(specs):
        if spec.kind != 'specialized':
            continue
        if fit:
            fitted = TM.optimize_good(spec.target, clean, supports=spec.supports, combo=spec.combo,
                                      banned_ids=used_ids, seconds=limit)
            res = fitted['result']
            builds = fitted['builds']
            pieces = fitted['pieces']
            used_ids |= fitted['used_ids']
            start_dps = fitted['start_dps']
        else:
            names = spec.member_names()
            builds = tuple(TM.build_from_good(clean, n) for n in names)
            combo = spec.combo or TM.TEAMS[spec.target].combos[0]
            res = TM.simulate(spec.target, builds, combo=combo, seconds=limit)
            start_dps = res.dps
            pieces = []
            for n in names:
                loc = EQ.norm(owned.GOOD_KEY.get(n, n))
                for p in clean['artifacts']:
                    if EQ.norm(p.get('location', '')) == loc:
                        used_ids.add(p['id'])
        for b in builds:
            used_weapons[b.weapon] += 1
        boss_map = dire_estimates(res)
        if spec.boss not in boss_map:
            raise ValueError(f'Boss {spec.boss!r} is not supported for specialized team {spec.target!r}. '
                             f'Available: {", ".join(sorted(boss_map))}.')
        outcome = boss_map[spec.boss]
        kill = outcome['kill']
        team_type = SPECIALIZED_TEAM_TYPE.get(spec.target, 'stellar')
        est = calibration.real_time(kill, team_type=team_type)
        verdict = 'Fails' if est is None else ('Clears' if est <= limit else 'Tight')
        spec_results[idx] = {
            'kind': 'specialized',
            'team': TM.TEAMS[spec.target].title,
            'members': list(spec.member_names()),
            'boss': spec.boss,
            'dps': float(res.dps),
            'start_dps': float(start_dps),
            'model_s': kill,
            'est_s': est,
            'hp_share': float(outcome['share']),
            'verdict': verdict,
            'weapons': {b.name: f'{b.weapon} R{b.refinement}' for b in builds},
            'moves': [p for p in pieces if p.get('move')],
        }

    # 2. Stellar teams: score equipped or fit simultaneously with translation.optimise_from_theory.
    stellar_indices = [i for i, s in enumerate(specs) if s.kind == 'stellar']
    if stellar_indices:
        roster = owned.characters()
        wmap = _weapon_name_map()
        base_sc = scenario if scenario is not None else replace(BASELINE, account=True, free_beams=True)
        banned_weapons = tuple(
            (*base_sc.banned_weapons, *(w for w, c in used_weapons.items() if c >= weapon_copies_available(w)))
        )
        sc = replace(base_sc, banned_weapons=banned_weapons)
        stellar_teams = []
        for idx in stellar_indices:
            names = specs[idx].member_names()
            members = []
            for n in sorted(names):
                if n in roster:
                    cons, sig = roster[n]
                else:
                    ld = EQ.loadout(clean, n)
                    cons, sig = ld.constellation, False
                members.append(Member(n, cons, sig))
            stellar_teams.append((idx, members, standard_rotation(members, sc)))

        if fit:
            stock = {
                'artifacts': [a for a in clean['artifacts'] if a['id'] not in used_ids],
                'weapons': list(clean.get('weapons', [])),
            }
            worn_w = {
                EQ.norm(w.get('location') or ''): wmap[EQ.norm(w['key'])]
                for w in clean.get('weapons', [])
                if w.get('location') and EQ.norm(w['key']) in wmap
            }
            held = {}
            for _, members, _ in stellar_teams:
                for m in members:
                    w = next((worn_w[k] for k in _locations(m.name) if k in worn_w), None)
                    if w in account_weapons(m.name, m.signature, sc):
                        held[m.name] = w
            extra = {'fixed_weapons': fixed_weapons} if fixed_weapons else {}
            fitted_list = TR.optimise_from_theory(
                [(members, plan) for _, members, plan in stellar_teams],
                sc,
                stock,
                worn_weapons=held,
                **extra,
            )
            for (idx, members, _), res in zip(stellar_teams, fitted_list):
                ctx = FightContext(members, res['plan'], sc)
                ev = ctx.ev(res['gear'])
                kill, share = _score_stellar_boss(ev, res['gear'], specs[idx].boss, limit=limit)
                est = calibration.real_time(kill, team_type='stellar')
                verdict = 'Fails' if est is None else ('Clears' if est <= limit else 'Tight')
                spec_results[idx] = {
                    'kind': 'stellar',
                    'team': ' / '.join(m.name for m in members),
                    'members': [m.name for m in members],
                    'boss': specs[idx].boss,
                    'dps': float(res['dps']),
                    'start_dps': float(res['start_dps']),
                    'model_s': kill,
                    'est_s': est,
                    'hp_share': float(share),
                    'verdict': verdict,
                    'weapons': {m.name: g.weapon for m, g in zip(members, res['gear'])},
                    'moves': [p for p in res['pieces'] if p.get('move')],
                }
        else:
            for idx, members, plan in stellar_teams:
                gear = [EQ.stellar_gear(EQ.loadout(clean, m.name), wmap) for m in members]
                ctx = FightContext(members, plan, sc)
                ev = ctx.ev(gear)
                dps = float(ev.dps(gear))
                kill, share = _score_stellar_boss(ev, gear, specs[idx].boss, limit=limit)
                est = calibration.real_time(kill, team_type='stellar')
                verdict = 'Fails' if est is None else ('Clears' if est <= limit else 'Tight')
                spec_results[idx] = {
                    'kind': 'stellar',
                    'team': ' / '.join(m.name for m in members),
                    'members': [m.name for m in members],
                    'boss': specs[idx].boss,
                    'dps': dps,
                    'start_dps': dps,
                    'model_s': kill,
                    'est_s': est,
                    'hp_share': float(share),
                    'verdict': verdict,
                    'weapons': {m.name: g.weapon for m, g in zip(members, gear)},
                    'moves': [],
                }

    ordered = [spec_results[i] for i in range(len(specs))]
    all_clear = all(r['verdict'] == 'Clears' for r in ordered)
    est_times = [r['est_s'] for r in ordered if r['est_s'] is not None]
    bottleneck = max(est_times) if len(est_times) == len(ordered) else None
    total = sum(est_times) if len(est_times) == len(ordered) else None
    return {
        'teams': ordered,
        'all_clear': all_clear,
        'bottleneck_est_s': bottleneck,
        'total_est_s': total,
    }
