"""Score the equipped loadouts in a GOOD snapshot, plus "Artifacts vs optimal" table rows."""
from collections import Counter
from dataclasses import asdict

from . import calibration, equipped, hydro, lunar, owned, planner as E
from .data import weapons
from .rotation import Member, Plan, default_plan
from .weapons import refinement, weapon_data


FLINS = ('Flins', 'Ineffa', 'Columbina', 'Sucrose')
NEUVILLETTE = ('Neuvillette', 'Furina', 'Citlali', 'Escoffier')
SANDRONE = ('Sandrone', 'Odette', 'Yae', 'Vody')
# Recorded clears and the exact Flins / Neuvillette loadouts they used come from your calibration file
# (data/account/calibration.json, git-ignored); without one these presets are simply not offered.
RECORDED_DIRE = tuple((tuple(r['team']), r['boss'], r['seconds']) for r in calibration.personal().get('recorded_clears', []))
SETUPS = {carry: tuple(tuple(x) for x in rows) for carry, rows in calibration.personal().get('equipped_presets', {}).items()}
TEAM_TYPE = {'Flins': 'lunar', 'Neuvillette': 'hydro'}


def check_preset(carry, loadouts):
    if carry not in SETUPS:
        raise ValueError(f'No {carry} preset in your calibration file (data/account/calibration.json).')
    for name, cons, weapon, rank, set_name in SETUPS[carry]:
        row = loadouts[name]
        if (row.constellation, row.weapon['key'], row.weapon.get('refinement')) != (cons, weapon, rank) or row.sets[set_name] < 4:
            raise ValueError(f'The {carry} preset expects {name} C{cons}, {weapon} R{rank} and four pieces of {set_name}.')


def boss_row(name, outcome, share, team_type='stellar'):
    kill = outcome['kill']
    real = calibration.real_time(kill, team_type=team_type)
    return dict(version='7.2', boss=name, model=kill, real=real, share=min(1., share),
                verdict='Fails' if real is None else 'Clears' if real <= E.LIMIT_S else 'Tight', note='')


def stellar(loadouts, *, plan=None):
    table = weapons()
    names = {equipped.norm(w['name']): w['name'] for w in table['alternatives']}
    names.update({equipped.norm(w): w for w in table['signature_weapons']})
    rows = sorted(loadouts.values(), key=lambda row: row.name)
    gear = [equipped.stellar_gear(row, names) for row in rows]
    members = [Member(r.name, r.constellation, g.weapon == E.signature(r.name)) for r, g in zip(rows, gear)]
    serialized = [[m.name, m.cons, m.signature] for m in members]
    key = E.key(serialized)
    if plan is None:
        saved = E.my_builds().get(key) or E.library()['teams'].get(key)
        if saved:
            plan = Plan(**{k: v for k, v in saved['plan'].items() if k in Plan.__dataclass_fields__})
        elif {'Sandrone', 'Vesna'} & loadouts.keys():
            plan = default_plan(members)
        else:
            plan = E.carry_start_plan(members)
    build = dict(members=serialized, plan=asdict(plan), gear=[asdict(g) for g in gear])
    by_owner = {r['character']: r['dps'] for r in E.breakdown(build)}
    return by_owner, E.boss_times(build), build['plan'], build


def format_sets(counts):
    """Render active 2pc/4pc set bonuses from GOOD set counts cleanly."""
    active = sorted(((n, count) for n, count in counts.items() if count >= 2), key=lambda item: (-item[1], item[0]))
    if not active:
        return 'Mixed'
    parts = [f'{4 if count >= 4 else 2}pc {E.readable_set(name)}' for name, count in active]
    return ' + '.join(parts)


def export_characters(export):
    """Sorted list of supported characters with valid level-90 loadouts in this GOOD export."""
    out = []
    for name in E.CHARACTERS:
        try:
            equipped.loadout(export, name)
        except ValueError:
            continue
        out.append(name)
    return out


def default_equipped_team(available):
    """Choose a sensible 4-character default lineup from characters available in a GOOD export."""
    avail = set(available)
    presets = (
        SANDRONE,
        ('Vesna', 'Odette', 'Faruzan', 'Vody'),
        ('Tsaritsa', 'Odette', 'Yae', 'Vody'),
        ('Mitya', 'Odette', 'Valeriy', 'CMC'),
    )
    for preset in presets:
        if set(preset).issubset(avail):
            return list(preset)
    carry = next((n for n in E.CARRY_PRIORITY if n in avail), None)
    if carry:
        picked = [carry]
        protector = next((n for n in available if n in E.PROTECTORS and n not in picked), None)
        if protector:
            picked.append(protector)
        for n in available:
            if len(picked) == 4:
                break
            if n not in picked and {carry, n} != {'Sandrone', 'Vesna'}:
                picked.append(n)
        if len(picked) == 4:
            return picked
    return list(available[:4]) if len(available) >= 4 else []


def score(export, lineup, *, plan=None):
    equipped.validate_good(export)
    if len(lineup) != 4 or len(set(lineup)) != 4:
        raise ValueError('Choose four different characters.')
    loadouts = {n: equipped.loadout(export, n) for n in lineup}
    if loadouts.keys() == set(FLINS):
        check_preset('Flins', loadouts)
        fight = lunar.Fight(sets={'Ineffa': 'SMS', 'Columbina': 'Aubade'})
        builds = {n: lunar.Build(r.main('sands'), r.main('goblet'), r.main('circlet'), artifact_stats=r.stats)
                  for n, r in loadouts.items()}
        boss = calibration.wavebinder()
        result = calibration.wavebinder_lunar(fight, builds, boss, damage_scale=1.)
        by_owner = dict(zip(FLINS, fight.damage(builds, by_owner=True).sum(axis=1) / E.LIMIT_S))
        bosses = [boss_row('Wavebinder: Stormfang', result, result['damage'] / boss.hp, 'lunar')]
        plan = asdict(fight.plan)
    elif loadouts.keys() == set(NEUVILLETTE):
        check_preset('Neuvillette', loadouts)
        assumptions = hydro.Assume(crab_hit_share=calibration.EMPEROR_CRAB_HIT_SHARE)
        fight = hydro.Team(NEUVILLETTE[1:], assumptions, artifact_stats={n: r.stats for n, r in loadouts.items()},
                           starcaller_refinement=loadouts['Citlali'].weapon['refinement'])
        result = fight.fight()
        by_owner = fight.dummy_dps(by_owner=True)
        bosses = [boss_row('Emperor of Fire and Iron', result, result['share'], 'hydro')]
        plan = asdict(assumptions)
    else:
        by_owner, bosses, plan, stellar_build = stellar(loadouts, plan=plan)
    builds = [dict(character=E.display(n), constellation=r.constellation, weapon=E.readable_weapon(r.weapon['key']),
                   refinement=r.weapon['refinement'], pieces=len(r.pieces),
                   sets=format_sets(r.sets),
                   sands=E.STAT_SHORT.get(r.main('sands'), r.main('sands')),
                   goblet=E.STAT_SHORT.get(r.main('goblet'), r.main('goblet')),
                   circlet=E.STAT_SHORT.get(r.main('circlet'), r.main('circlet')),
                   dps=float(by_owner[n]))
              for n, r in loadouts.items()]
    out = dict(dps=sum(r['dps'] for r in builds), builds=builds, bosses=bosses, plan=plan)
    if loadouts.keys() not in (set(FLINS), set(NEUVILLETTE)):
        out['build'] = stellar_build   # the engine build (exact equipped stats) for Tune rotation
    return out


def score_engine_build(build, base_result=None):
    """Turn a tuned-rotation or @inventory engine build into the same display dict score() returns."""
    by_owner = {r['character']: r['dps'] for r in E.breakdown(build)}
    bosses = E.boss_times(build)
    if base_result is not None:
        key_by_disp = {E.display(m[0]): m[0] for m in build['members']}
        builds = [dict(row, dps=float(by_owner.get(key_by_disp.get(row['character'], row['character']), row['dps'])))
                  for row in base_result['builds']]
    else:
        own = owned.weapons()
        pieces_by_char = {}
        for p in build.get('pieces', []):
            pieces_by_char.setdefault(p['character'], []).append(p)
        builds = []
        for m, g in zip(build['members'], build['gear']):
            name, cons = m[0], int(m[1])
            wname = g['weapon']
            try:
                rank = own.get(wname, refinement(weapon_data(wname))) if own else refinement(weapon_data(wname))
            except KeyError:
                rank = 1
            char_pieces = pieces_by_char.get(name, [])
            sets_text = (format_sets(Counter(p['set'] for p in char_pieces))
                         if char_pieces else E.SET_NAMES.get(g.get('artifact_set', ''), g.get('artifact_set') or 'Mixed'))
            builds.append(dict(
                character=E.display(name), constellation=cons, weapon=E.readable_weapon(wname), refinement=rank,
                pieces=len(char_pieces) if char_pieces else 5, sets=sets_text,
                sands=E.STAT_SHORT.get(g.get('sands', '—'), g.get('sands', '—')),
                goblet=E.STAT_SHORT.get(g.get('goblet', '—'), g.get('goblet', '—')),
                circlet=E.STAT_SHORT.get(g.get('circlet', '—'), g.get('circlet', '—')),
                dps=float(by_owner.get(name, 0.)),
            ))
    out = dict(dps=sum(r['dps'] for r in builds), builds=builds, bosses=bosses, plan=build['plan'], build=build)
    if 'pieces' in build:
        out['pieces'] = build['pieces']
    if 'start_dps' in build:
        out['start_dps'] = build['start_dps']
    return out


def _rolls_text(rolls):
    """'CRIT DMG 10 · CRIT Rate 6 · ER% 4': the free rolls on top of the two fixed rolls of every substat."""
    return ' · '.join(f'{E.STAT_SHORT.get(stat, stat)} {count}' for stat, count in rolls.items()) or '—'


def _main_text(stat, name):
    if stat == 'elemental':
        return f'{E.element(name)} DMG'
    return E.STAT_SHORT.get(stat, stat)


def artifact_gap_rows(result, gap):
    """Table rows for the 'Artifacts vs optimal' tab, from score() and engine.artifact_gap() output."""
    real = {row['character']: row for row in result['builds']}
    rows = []
    for row in gap['rows']:
        name = row['name']
        mine = real.get(E.display(name), {})
        optimal = row['optimal']
        mains = ' / '.join(_main_text(optimal[slot], name) for slot in ('sands', 'goblet', 'circlet'))
        your_mains = ' / '.join(str(mine.get(slot, '—')) for slot in ('sands', 'goblet', 'circlet'))
        # The percentages come first so they stay on screen; the artifact descriptions follow.
        out = {
            'Character': E.display(name),
            'Team DPS: yours vs optimal': round(row['team_change'], 1),
            'Own DPS: yours vs optimal': round(row['own_change'], 1),
        }
        if 'reverse_change' in row:
            out['Team DPS, yours on all-optimal team'] = round(row['reverse_change'], 1)
        out['Your artifacts'] = f"{mine.get('sets', '—')} · {your_mains}"
        out['Optimal artifacts'] = f"4pc {E.readable_set(optimal['set'])} · {mains}"
        out['Optimal rolls'] = _rolls_text(optimal['rolls'])
        out['Team DPS with optimal'] = round(row['optimal_team_dps'])
        rows.append(out)
    return rows


def recorded_dire(export):
    equipped.validate_good(export)
    for key in ('weapons', 'artifacts'):
        assigned_ids = [item['id'] for item in export.get(key, []) if item.get('location') and item.get('id')]
        if len(set(assigned_ids)) != len(assigned_ids):
            raise ValueError(f'The export contains a duplicate equipped item ID in {key}.')
    rows = []
    for lineup, name, seconds in RECORDED_DIRE:
        try:
            bosses = score(export, lineup)['bosses']
            boss = next(row for row in bosses if row['boss'] == name)
            model, real, note = boss['model'], boss['real'], boss['note']
        except ValueError as error:
            model, real, note = None, None, str(error)
        rows.append(dict(team=lineup[0], boss=name, actual=seconds, model=model, real=real, note=note))
    return rows
