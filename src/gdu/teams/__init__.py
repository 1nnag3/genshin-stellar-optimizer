"""Specialized team models used by the Team Calculator and by scripted comparisons."""
from __future__ import annotations

from dataclasses import dataclass, replace

from .gear import Build, build_from_good, build_from_pieces, default_build, gear_variants, validate_build
from .lunar import LunarCombat
from .lunar_carries import LunarCarries
from .standard import SKIRK_COMBOS, StandardCombat


@dataclass(frozen=True)
class Team:
    title: str
    lineup: tuple[str, ...]
    combos: tuple[str, ...]
    lunar_kind: str | None = None
    support_pool: tuple[str, ...] = ()
    default_sets: tuple[tuple[str, str], ...] = ()


TEAMS = {
    'flins': Team('Flins Lunar-Charged', ('Flins', 'Ineffa', 'Columbina', 'Sucrose'),
                  ('Short Bursts', 'Full Burst opener'), 'charged'),
    'nefer': Team('Nefer Lunar-Bloom', ('Nefer', 'Lauma', 'Columbina', 'Nilou'),
                  ('Dash cancels', 'Full Charged Attacks'), 'bloom'),
    'zibai': Team('Zibai Lunar-Crystallize', ('Zibai', 'Linnea', 'Columbina', 'Illuga'),
                  ('4 N4E strings', 'Front-loaded Lumi'), 'crystallize'),
    'mavuika': Team('Mavuika Melt', ('Mavuika', 'Bennett', 'Xilonen', 'Citlali'),
                    ('Jump cancel', 'Jump before spins', 'Continuous spins', 'Flamestrider normals'),
                    default_sets=(('Xilonen', 'ArchaicPetra'),)),
    'skirk': Team('Skirk Freeze', ('Skirk', 'Furina', 'Escoffier', 'Vody'), tuple(SKIRK_COMBOS),
                  support_pool=('Vody', 'Shenhe')),
    'neuvillette': Team('Neuvillette', ('Neuvillette', 'Furina', 'Citlali', 'Escoffier'),
                        ('Four beams', 'Refresh supports', 'Three beams'),
                        support_pool=('Vody', 'Escoffier', 'Furina', 'Kazuha', 'Xilonen', 'Citlali')),
}


def lineup(model, supports=None):
    team = TEAMS[model]
    if supports is None:
        return team.lineup
    supports = tuple(supports)
    if model == 'skirk' and len(supports) == 1 and supports[0] in team.support_pool:
        return team.lineup[:3] + supports
    if model == 'neuvillette' and len(supports) == 3 and len(set(supports)) == 3 and set(supports) <= set(team.support_pool):
        return team.lineup[:1] + supports
    raise ValueError(f'Choose valid supports for {team.title}.')


def default_builds(model, supports=None):
    team = TEAMS[model]
    overrides = dict(team.default_sets)
    out = []
    for name in lineup(model, supports):
        build = default_build(name)
        if name in overrides:
            build = replace(build, sets=((overrides[name], 4),))
        out.append(build)
    return tuple(out)


def _checked_builds(model, builds):
    team = TEAMS[model]
    builds = tuple(builds) if builds is not None else default_builds(model)
    names = tuple(build.name for build in builds)
    if len(names) != 4 or len(set(names)) != 4:
        raise ValueError('Choose exactly four different characters.')
    if model == 'skirk':
        expected = lineup(model, (name for name in team.support_pool if name in names))
    elif model == 'neuvillette':
        expected = lineup(model, (name for name in team.support_pool if name in names))
    else:
        expected = team.lineup
    if set(expected) != set(names):
        raise ValueError(f'The four characters do not match {team.title}.')
    roster = {build.name: build for build in builds}
    for build in builds:
        validate_build(build)
    return tuple(roster[name] for name in expected)


def simulate(model, builds=None, *, seconds=120., full_energy=False, freezeable=False, resistance=.10, combo=None):
    """Replay a supported rotation with a specific roster and return damage and event logs."""
    builds = _checked_builds(model, builds)
    team = TEAMS[model]
    selected = combo or team.combos[0]
    if selected not in team.combos:
        raise ValueError(f'{selected} is not a combo for {team.title}.')
    if team.lunar_kind:
        engine = LunarCombat if model == 'flins' else LunarCarries
        fight = engine(builds, seconds, full_energy, freezeable, resistance, kind=team.lunar_kind)
    else:
        fight = StandardCombat(builds, seconds, full_energy, freezeable, resistance)
    return fight.run(model, selected)


def optimize(model, builds=None, *, combo=None, seconds=120., full_energy=False, freezeable=False, resistance=.10):
    """One coordinate pass over combo, sets, mains and rolls, with the original weapons fixed."""
    builds = _checked_builds(model, builds)
    if any(b.exact is not None for b in builds):
        raise ValueError('Standard artifact search requires editable builds.')
    settings = dict(seconds=seconds, full_energy=full_energy, freezeable=freezeable, resistance=resistance)
    combos = TEAMS[model].combos
    current = combo or combos[0]
    best = simulate(model, builds, combo=current, **settings)
    for candidate_combo in combos:
        if candidate_combo == current:
            continue
        candidate = simulate(model, builds, combo=candidate_combo, **settings)
        if candidate.dps > best.dps:
            best, current = candidate, candidate_combo
    for i, build in enumerate(builds):
        for gear in gear_variants(build):
            variants = builds[:i] + (gear,) + builds[i + 1:]
            candidate = simulate(model, variants, combo=current, **settings)
            if candidate.dps > best.dps:
                best, builds = candidate, variants
    return builds, current, best


def optimize_good(model, export, *, supports=None, combo=None, banned_ids=None,
                  seconds=120., full_energy=False, freezeable=False, resistance=.10, max_sweeps=4):
    """Optimize real GOOD artifact pieces for any specialized gdu.teams archetype.

    Keeps each member's equipped weapon and active 4-piece set bonus (when wearing >= 4 pieces
    of a set) and runs single-piece slot swaps across eligible leveled pieces not in banned_ids.
    """
    from ..equipped import norm as _norm, validate_good
    from ..owned import GOOD_KEY
    from ..upgrades import ensure_artifact_ids

    clean = ensure_artifact_ids(validate_good(export))
    banned = {str(x) for x in (banned_ids or ())}
    names = lineup(model, supports)
    base_builds = tuple(build_from_good(clean, name) for name in names)
    slots = ('flower', 'plume', 'sands', 'goblet', 'circlet')
    arts = clean['artifacts']
    by_id = {p['id']: p for p in arts}

    def eligible(piece):
        if piece['id'] in banned or piece.get('slotKey') not in slots:
            return False
        rarity = int(piece.get('rarity', 0))
        level = int(piece.get('level', 0))
        if rarity == 5 and level == 20:
            return True
        if rarity == 4 and level == 16 and _norm(piece.get('setKey', '')) == 'instructor':
            return True
        return False

    free_pool = [p for p in arts if eligible(p)]
    worn = {}
    required_set = {}
    for name in names:
        loc_key = _norm(GOOD_KEY.get(name, name))
        mine = [p for p in arts if _norm(p.get('location', '')) == loc_key and p.get('slotKey') in slots and p['id'] not in banned]
        worn[name] = list(mine)
        counts = {}
        for p in mine:
            sk = p.get('setKey', '')
            if sk:
                counts[sk] = counts.get(sk, 0) + 1
        req = next((sk for sk, c in counts.items() if c >= 4), None)
        required_set[name] = req

    def legal(name, rows):
        if len({p['slotKey'] for p in rows}) != len(rows):
            return False
        req = required_set[name]
        if req is None:
            return True
        return sum(p.get('setKey') == req for p in rows) >= 4

    builds = list(build_from_pieces(b, worn[b.name]) for b in base_builds)
    settings = dict(seconds=seconds, full_energy=full_energy, freezeable=freezeable, resistance=resistance)
    selected_combo = combo or TEAMS[model].combos[0]
    best_res = simulate(model, tuple(builds), combo=selected_combo, **settings)
    start_dps = best_res.dps

    for _ in range(max_sweeps):
        before = best_res.dps
        for idx, name in enumerate(names):
            used_other = {p['id'] for other in names if other != name for p in worn[other]}
            for slot in slots:
                cur_other_slots = [p for p in worn[name] if p['slotKey'] != slot]
                cur_ids = {p['id'] for p in worn[name]}
                for cand in free_pool:
                    if cand['slotKey'] != slot or cand['id'] in used_other or cand['id'] in cur_ids:
                        continue
                    trial_rows = cur_other_slots + [cand]
                    if not legal(name, trial_rows):
                        continue
                    trial_builds = list(builds)
                    trial_builds[idx] = build_from_pieces(base_builds[idx], trial_rows)
                    res = simulate(model, tuple(trial_builds), combo=selected_combo, **settings)
                    if res.dps > best_res.dps * 1.00005:
                        best_res = res
                        builds = trial_builds
                        worn[name] = trial_rows
                        cur_other_slots = [p for p in trial_rows if p['slotKey'] != slot]
                        cur_ids = {p['id'] for p in trial_rows}
        if best_res.dps <= before * 1.0001:
            break

    pieces_out = []
    for name in names:
        loc_key = _norm(GOOD_KEY.get(name, name))
        for p in sorted(worn[name], key=lambda row: slots.index(row['slotKey'])):
            pieces_out.append({
                'character': name,
                'slot': p['slotKey'],
                'set': p.get('setKey', ''),
                'main': p.get('mainStatKey', ''),
                'level': int(p.get('level', 0)),
                'id': p['id'],
                'from_': p.get('location') or '(unequipped)',
                'move': _norm(p.get('location', '')) != loc_key,
            })
    return {
        'model': model,
        'combo': selected_combo,
        'start_dps': start_dps,
        'dps': best_res.dps,
        'builds': tuple(builds),
        'pieces': pieces_out,
        'used_ids': {p['id'] for rows in worn.values() for p in rows if p['id'] in by_id},
        'result': best_res,
    }


__all__ = ['Build', 'TEAMS', 'build_from_good', 'build_from_pieces', 'default_builds', 'lineup', 'optimize', 'optimize_good', 'simulate']
