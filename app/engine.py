"""What the app asks of the optimizer, in one place: team lookup, gold cost, team rules and boss kill times.

Nothing here changes the engine (src/gdu). Teams come from the library (app/build_library.py), adapted from a saved
build of the same four characters, or built from scratch, in that order. Optimised teams are kept in
app/data/my_builds.json so the next lookup is instant.
"""
from __future__ import annotations

import copy, json, re, sys, time
from dataclasses import replace
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / 'src') not in sys.path:
    sys.path.insert(0, str(ROOT / 'src'))

from gdu.account import FREE_FIXED, OWNED, PROTECTORS
from gdu.calibration import overhead as _overhead
from gdu.characters import Allocation
from gdu.constants import CRYO, ELECTRO, ELEMENT, ELEMENT_NAMES
from gdu.data import artifacts, character, weapons
from gdu.evaluate import Gear
from gdu.optimizer import FightContext, _result, normalize_gear, refine, screen
from gdu.owned import norm as _norm
from gdu.rotation import BASELINE, Member, Plan
from gdu.weapons import account_weapons

DATA = ROOT / 'app/data'
LIBRARY = DATA / 'library.json'
MY_BUILDS = DATA / 'my_builds.json'
ACCOUNT = DATA / 'account.json'
SCENARIO = replace(BASELINE, account=True, free_beams=True, name='account')
# Fight settings: (label, seconds, start at full Energy). Builds are optimised and saved per setting; Stygian is the default.
FIGHTS = {'stygian': ('Stygian: 120 s from 0 Energy', 120., False),
          'full120': ('120 s from full Energy (Abyss)', 120., True),
          'full60': ('60 s from full Energy (showcase run)', 60., True)}


def fight_scenario(fight='stygian'):
    _, seconds, full = FIGHTS[fight]
    return replace(SCENARIO, fight_seconds=seconds, start_full_energy=full, name=f'account_{fight}')


CHARACTERS = sorted(ELEMENT)
FREE = set(FREE_FIXED)
LIMITED_CAP = 2
LIMIT_S = 120.


def real_play_overhead():
    """Configured execution overhead multiplier (1.0 when no personal calibration file exists)."""
    return _overhead('stellar')


REAL_PLAY = real_play_overhead()
DISPLAY = {'CMC': 'Cryo Traveler', 'Vody': 'Vodyanitsa (Vody)'}
SHORT_DISPLAY = {'CMC': 'Cryo Traveler', 'Vody': 'Vody'}
CARRY_PRIORITY = ('Sandrone', 'Vesna', 'Tsaritsa', 'Mitya', 'Danica', 'Wriothesley', 'Cyno', 'CMC')
DEFAULT_STARTER = ('Sandrone', 'Odette', 'Yae', 'Vody')
_MINOR_WORDS = frozenset({'of', 'in', 'the', 'to', 'and', 'for', 'on', 'with', 'from'})


def display(n):
    return DISPLAY.get(n, n)


def short_display(n):
    return SHORT_DISPLAY.get(n, n)


def key(members):
    return '|'.join(f'{n}:{c}:{int(s)}' for n, c, s in sorted(members))


def label(members):
    return ' / '.join(f'{display(n)} C{c}' + (' + signature' if s else '') for n, c, s in sorted(members))


def short_label(members):
    return ' / '.join(f'{short_display(n)} C{c}' + ('R1' if s else '') for n, c, s in sorted(members))


def element(name):
    return ELEMENT_NAMES[ELEMENT[name]]


def signature(name):
    return character(name).get('signature')


def _humanize_good_key(text):
    words = re.sub(r'(?<=[A-Z])(?=[A-Z][a-z])|(?<=[a-z])(?=[A-Z])', ' ', text).split()
    return ' '.join(w.lower() if i > 0 and w.lower() in _MINOR_WORDS else w for i, w in enumerate(words))


_SET_NAMES = {k: v.get('name', k).split(' (ID')[0] for k, v in artifacts()['sets'].items()}
SET_NAMES = _SET_NAMES


def _weapon_name_map():
    table = weapons()
    out = {_norm(w['name']): w['name'] for w in table['alternatives']}
    out.update({_norm(w): w for w in table['signature_weapons']})
    return out


_WEAPON_MAP = _weapon_name_map()
_SET_MAP = {_norm(name): name for name in SET_NAMES.values()}


def readable_weapon(name_or_key):
    """Map a GOOD weapon key or internal name to its proper display name."""
    if not name_or_key:
        return ''
    return _WEAPON_MAP.get(_norm(name_or_key)) or _humanize_good_key(name_or_key)


def readable_set(name_or_key):
    """Map a GOOD artifact set key or short code to its proper display name."""
    if not name_or_key:
        return ''
    if name_or_key in SET_NAMES:
        return SET_NAMES[name_or_key]
    return _SET_MAP.get(_norm(name_or_key)) or _humanize_good_key(name_or_key)


# ---------------------------------------------------------------- account


def default_account():
    """The shipped sample account (free characters only); your own comes from a GOOD import or the table."""
    try:
        return json.loads((DATA / 'account.sample.json').read_text(encoding='utf-8'))
    except Exception:
        return {n: dict(cons=c, signature=s) for n, (c, s) in OWNED.items()}


def load_account():
    try:
        return json.loads(ACCOUNT.read_text(encoding='utf-8'))
    except Exception:
        return default_account()


def save_account(acc):
    ACCOUNT.write_text(json.dumps(acc, indent=1), encoding='utf-8')


def gold_cost(members, acc, max_cons=None):
    """Extra gold over the account for a team, or (None, reason) when it can't be reached."""
    g = 0
    for n, c, s in members:
        have = acc.get(n)
        if n in FREE:
            if not have:
                return None, f'{display(n)} is not in your roster'
            if c != have['cons'] or (s and not have['signature']):
                return None, f'{display(n)} is set to C{have["cons"]} in My Account'
            continue
        if max_cons is not None and c > max_cons:
            return None, f'{display(n)} is above the C{max_cons} cap'
        if have:
            if c < have['cons'] or (have['signature'] and not s):
                return None, f'{display(n)} is already C{have["cons"]}' + (' with signature' if have['signature'] else '')
            g += (c - have['cons']) + int(s and not have['signature'])
        else:
            g += 1 + c + int(s)
    return g, None


def rule_problems(members, require_protector=True):
    """Return any team composition or simulator compatibility issues."""
    names = {m[0] for m in members}
    out = []
    if len(names) != 4:
        out.append('A team needs four different characters.')
    if require_protector and not names & PROTECTORS:
        options = ', '.join(short_display(n) for n in sorted(PROTECTORS))
        out.append(f'No healer or shielder in this team (available: {options}).')
    if 'Sandrone' in names and 'Vesna' in names:
        out.append('Sandrone and Vesna both fight on field; the simulator has no shared rotation for both.')
    return out


def default_team(acc):
    """Pick a valid 4-character default team: owned synergy team if available, else the starter team."""
    presets = (
        DEFAULT_STARTER,
        ('Vesna', 'Odette', 'Faruzan', 'Vody'),
        ('Tsaritsa', 'Odette', 'Yae', 'Vody'),
        ('Danica', 'Odette', 'Tsaritsa', 'Vody'),
        ('Mitya', 'Odette', 'Valeriy', 'CMC'),
    )
    for preset in presets:
        if all(n in acc for n in preset):
            return preset
    owned = [n for n in CHARACTERS if n in acc]
    carry = next((n for n in CARRY_PRIORITY if n in acc), None)
    protectors = [n for n in owned if n in PROTECTORS and n != carry]
    if carry and protectors:
        picked = [carry, protectors[0]]
        if carry == 'Vesna':
            cryo = [n for n in owned if ELEMENT[n] == CRYO and n not in picked]
            if cryo:
                picked.append(cryo[0])
        elif carry in ('Sandrone', 'Tsaritsa', 'Mitya', 'Danica'):
            need = ELECTRO if carry == 'Sandrone' else CRYO
            if all(ELEMENT[n] != need for n in picked):
                match = [n for n in owned if ELEMENT[n] == need and n not in picked]
                if match:
                    picked.append(match[0])
        for n in owned:
            if len(picked) == 4:
                break
            if n not in picked and not ({carry, n} == {'Sandrone', 'Vesna'}):
                picked.append(n)
        if len(picked) == 4:
            members = [[n, acc[n]['cons'], acc[n]['signature']] for n in picked]
            if not rule_problems(members):
                return tuple(picked)
    return DEFAULT_STARTER


# ---------------------------------------------------------------- builds

_LIB = None


def library():
    global _LIB
    if _LIB is None:
        try:
            _LIB = json.loads(LIBRARY.read_text(encoding='utf-8'))
        except Exception:
            _LIB = dict(built=None, teams={})
    return _LIB


def my_builds():
    try:
        return json.loads(MY_BUILDS.read_text(encoding='utf-8'))
    except Exception:
        return {}


def saved_build_count():
    return len(library().get('teams', {})) + sum(1 for k in my_builds() if '@' not in k)


def _ctx_gear(b):
    mem = [Member(*m) for m in b['members']]
    plan = Plan(**{k: v for k, v in b['plan'].items() if k in Plan.__dataclass_fields__})
    gear = [Gear(**g) for g in b['gear']]
    return mem, plan, [g if g.artifact_stats is not None else normalize_gear(g) for g in gear]


def _legal(mem, gear):
    return len({g.weapon for g in gear}) == 4 and all(g.weapon in account_weapons(m.name, m.signature, SCENARIO) for m, g in zip(mem, gear))


def _adapt(members, src):
    """A saved build of the same four characters moved to these constellations, with illegal weapons replaced."""
    mem = [Member(*m) for m in sorted(members)]
    _, plan, gear = _ctx_gear(src)
    used = {g.weapon for g in gear}
    for i, (m, g) in enumerate(zip(mem, gear)):
        ok = account_weapons(m.name, m.signature, SCENARIO)
        if signature(m.name) in ok and m.signature and g.weapon != signature(m.name) and signature(m.name) not in used:
            used.discard(g.weapon)
            gear[i] = replace(g, weapon=signature(m.name))
            used.add(gear[i].weapon)
            continue
        if g.weapon not in ok:
            alt = [w for w in ok if w not in used]
            if not alt:
                return None
            used.discard(g.weapon)
            gear[i] = replace(g, weapon=alt[0])
            used.add(alt[0])
    try:
        v = FightContext(mem, plan, SCENARIO).dps(gear)
    except Exception:
        return None
    return dict(dps=v, members=[[m.name, m.cons, m.signature] for m in mem], gear=[g.__dict__ for g in gear], plan=src['plan'])


def find_build(members, fight='stygian'):
    """(build, source) for a team: your optimised build, the library's, one adapted from a relative, or a fresh screen.

    For a fight other than Stygian: a build optimised for that fight if you have one, else the Stygian build re-scored
    under it (same gear and rotation, so usually a little low until you optimise for that fight)."""
    if fight != 'stygian':
        mine = my_builds().get(key(members) + '@' + fight)
        if mine:
            return mine, 'optimised'
        b, src = find_build(members)
        mem, plan, gear = _ctx_gear(b)
        return dict(b, dps=FightContext(mem, plan, fight_scenario(fight)).dps(gear)), 're-scored'
    k = key(members)
    mine = my_builds().get(k)
    if mine:
        return mine, 'optimised'
    lib = library()['teams']
    if k in lib:
        return lib[k], 'saved'
    names = sorted(m[0] for m in members)
    rel = sorted([b for b in lib.values() if sorted(m[0] for m in b['members']) == names], key=lambda b: -b['dps'])[:3]
    best = None
    for b in rel:
        x = _adapt(members, b)
        if x and (best is None or x['dps'] > best['dps']):
            best = x
    if best:
        return best, 'adapted'
    alloc = Allocation(tuple(sorted((n, c, s) for n, c, s in members)))
    if names_has(members, 'Sandrone', 'Vesna'):
        r, _ = screen(alloc, scenario=SCENARIO)
    else:
        # screen() plans around Sandrone or Vesna; other carries start from their own on-field plan.
        from gdu.optimizer import initial_gear
        mem = alloc.as_members()
        plan = carry_start_plan(mem)
        ctx = FightContext(mem, plan, SCENARIO)
        r = _result(alloc, ctx, initial_gear(ctx), 'A')
    return dict(dps=r.dps, members=[list(m) for m in alloc.members], gear=[g.__dict__ for g in r.gear], plan=r.plan.__dict__), 'quick estimate'


def names_has(members, *names):
    return any(m[0] in names for m in members)


def carry_start_plan(mem):
    from gdu.rotation import carry_plan, danica_plan, honor_plan, mitya_plan
    names = [m.name for m in mem]
    if 'Mitya' in names:
        return mitya_plan(mem)
    for c in ('Wriothesley', 'Cyno'):
        if c in names:
            return carry_plan(mem, c)
    if 'Tsaritsa' in names:
        return honor_plan(mem)
    if 'Danica' in names:
        return danica_plan(mem)
    if 'CMC' in names:
        return carry_plan(mem, 'CMC')
    raise ValueError('No on-field carry in this team (Sandrone, Vesna, Mitya, Tsaritsa, Danica, Cyno, Wriothesley or Cryo Traveler).')


def optimise(members, deep=True, fight='stygian'):
    """Refines a team's gear and rotation for the dummy and the chosen fight (about a minute) and keeps the result."""
    sc = fight_scenario(fight)
    b, _ = find_build(members, fight)
    mem, plan, gear = _ctx_gear(b)
    alloc = Allocation(tuple(sorted((n, c, s) for n, c, s in members)))
    seed = _result(alloc, FightContext(mem, plan, sc), gear, 'seed')
    r = refine(alloc, seed, sc, deep=deep)
    if r.dps < seed.dps or not _legal(mem, r.gear):
        r = seed
    out = dict(dps=r.dps, members=[list(m) for m in alloc.members], gear=[copy.deepcopy(g.__dict__) for g in r.gear], plan=copy.deepcopy(r.plan.__dict__), when=time.strftime('%Y-%m-%d %H:%M'))
    d = my_builds()
    d[key(members) + ('' if fight == 'stygian' else '@' + fight)] = out
    MY_BUILDS.write_text(json.dumps(d), encoding='utf-8')
    return out


def breakdown(b):
    """DPS per character and the gear, for display."""
    mem, plan, gear = _ctx_gear(b)
    ev = FightContext(mem, plan, SCENARIO).ev(gear)
    per = dict(zip(ev.tl.names, ev.character_damage(gear).sum(axis=1) / LIMIT_S))
    return [dict(character=m.name, constellation=f'C{m.cons}', weapon=g.weapon, artifacts=SET_NAMES.get(g.artifact_set, g.artifact_set),
                 sands=STAT_SHORT.get(g.sands, g.sands), goblet=STAT_SHORT.get(g.goblet, g.goblet),
                 circlet=STAT_SHORT.get(g.circlet, g.circlet), dps=float(per.get(m.name, 0.)))
            for m, g in zip(mem, gear)]


_EXTRA_STATS = {'anemo': 'Anemo DMG', 'cryo': 'Cryo DMG', 'dendro': 'Dendro DMG', 'electro': 'Electro DMG',
                'geo': 'Geo DMG', 'hydro': 'Hydro DMG', 'pyro': 'Pyro DMG', 'phys': 'Physical DMG', 'healing': 'Healing Bonus'}
STAT = {'atk_pct': 'ATK%', 'hp_pct': 'HP%', 'em': 'Elemental Mastery', 'er': 'Energy Recharge',
        'cr': 'CRIT Rate', 'cd': 'CRIT DMG', 'def_pct': 'DEF%', **_EXTRA_STATS}
STAT_SHORT = {'atk_pct': 'ATK%', 'hp_pct': 'HP%', 'em': 'EM', 'er': 'ER%',
              'cr': 'CRIT Rate', 'cd': 'CRIT DMG', 'def_pct': 'DEF%', **_EXTRA_STATS}


# ---------------------------------------------------------------- bosses

BOSS_LIST = [  # (version, name, short key)
    ('7.3', 'Chimeric Shellspinner', 'Shellspinner'), ('7.3', 'Guardian Blade', 'Guardian'),
    ('7.2', 'Wavebinder: Stormfang', 'Wavebinder'), ('7.2', 'Radiant Moongecko', 'Moongecko'),
    ('older', 'Pioneer', 'Pioneer'), ('older', 'Winged Lion', 'Lion'), ('older', 'Domovoy', 'Domovoy')]
NOT_MODELLED = ['7.3 Glacial Wolf (only modelled for Flins and Mavuika)', '7.2 Emperor of Fire and Iron (a Hydro boss; only Neuvillette is modelled)']


def boss_times(b):
    from gdu import stygian as S, moongecko as M
    from gdu.bosses import evaluate
    from gdu.calibration import MOONGECKO_WARD_S, wavebinder
    mem, plan, gear = _ctx_gear(b)
    ev = FightContext(mem, plan, SCENARIO).ev(gear)
    rows = []
    for ver, name, k in BOSS_LIST:
        try:
            if k == 'Wavebinder':
                bo = wavebinder()
                r = evaluate(ev, gear, bo)
                kill, share = r['kill'], min(1., r['damage'] / bo.hp)
            elif k == 'Moongecko':
                r = M.evaluate(ev, gear, M.Case(ward_s=MOONGECKO_WARD_S))
                kill, share = r['kill'], min(1., r['share'])
            else:
                r = S.BOSSES[k](ev, gear)
                kill, share = r['kill'], min(1., r['damage'] / S.HP[k])
        except Exception as e:
            rows.append(dict(version=ver, boss=name, verdict='not available', model=None, real=None, share=None, note=str(e)[:80]))
            continue
        real = kill * REAL_PLAY if kill else None
        verdict = 'Clears' if real and real <= LIMIT_S else 'Tight' if kill else 'Fails'
        rows.append(dict(version=ver, boss=name, verdict=verdict, model=kill, real=real, share=share, note=''))
    return rows


# ---------------------------------------------------------------- cheapest clear


def boss_time(b, boss_key):
    """(modelled kill or None, share) for one boss key from BOSS_LIST."""
    from gdu import stygian as S, moongecko as M
    from gdu.bosses import evaluate
    from gdu.calibration import MOONGECKO_WARD_S, wavebinder
    mem, plan, gear = _ctx_gear(b)
    ev = FightContext(mem, plan, SCENARIO).ev(gear)
    if boss_key == 'Wavebinder':
        bo = wavebinder()
        r = evaluate(ev, gear, bo)
        return r['kill'], min(1., r['damage'] / bo.hp)
    if boss_key == 'Moongecko':
        r = M.evaluate(ev, gear, M.Case(ward_s=MOONGECKO_WARD_S))
        return r['kill'], min(1., r['share'])
    r = S.BOSSES[boss_key](ev, gear)
    return r['kill'], min(1., r['damage'] / S.HP[boss_key])


def cheapest_clear(carry, boss_key, acc, max_gold=8, per_gold=8, progress=None,
                   require_protector=True, max_cons=LIMITED_CAP):
    """Per gold level, the fastest of the strongest library teams with this carry that obey the rules.
    Search-limited: only saved teams are tried."""
    cands = {}
    seen = {}
    for b in library()['teams'].values():
        seen[key(b['members'])] = b
    for k, b in my_builds().items():
        if '@' not in k:
            seen[k] = b
    for b in seen.values():
        ms = b['members']
        if carry not in [m[0] for m in ms] or rule_problems(ms, require_protector=require_protector):
            continue
        g, _ = gold_cost(ms, acc, max_cons=max_cons)
        if g is None or g > max_gold:
            continue
        cands.setdefault(g, []).append(b)
    jobs = [(g, b) for g in sorted(cands) for b in sorted(cands[g], key=lambda b: -b['dps'])[:per_gold]]
    rows = []
    for i, (g, b) in enumerate(jobs):
        kill, share = boss_time(b, boss_key)
        real = kill * REAL_PLAY if kill else None
        rows.append(dict(gold=g, team=label(b['members']), short_team=short_label(b['members']),
                         members=b['members'], dps=b['dps'], model=kill, real=real, share=share,
                         verdict='Clears' if real and real <= LIMIT_S else 'Tight' if kill else 'Fails'))
        if progress:
            progress((i + 1) / len(jobs))
    return rows
