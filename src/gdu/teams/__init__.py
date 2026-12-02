"""Specialized team models used by the Team Calculator and by scripted comparisons."""
from __future__ import annotations

from dataclasses import dataclass, replace

from .gear import Build, build_from_good, default_build, gear_variants, validate_build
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


__all__ = ['Build', 'TEAMS', 'build_from_good', 'default_builds', 'lineup', 'optimize', 'simulate']
