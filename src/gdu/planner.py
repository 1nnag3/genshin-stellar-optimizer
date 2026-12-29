"""High-level planner facade: team lookup, gold cost, team rules, build optimization, and boss kill times.

Teams come from the local build library (scripts/build_library.py), adapted from a saved build of the same four
characters, or built from scratch, in that order. Optimised teams are kept in data/account/my_builds.json so the
next lookup is instant.
"""
from __future__ import annotations

import copy
import json
import re
import time
from dataclasses import replace
from pathlib import Path

from .account import FREE_FIXED, PROTECTORS, STANDARD_GENERIC_CONS, STANDARD_WITH_SIGNATURE, has_protection
from .calibration import overhead as _overhead
from .characters import Allocation
from .constants import CRYO, ELECTRO, ELEMENT, ELEMENT_NAMES
from .data import ROOT, artifacts, character, free_constellation, scripted_names, weapons, write_json_atomic
from .evaluate import Gear
from .optimizer import FightContext, _result, normalize_gear, refine, screen
from .owned import invalidate as _invalidate_owned, norm as _norm
from .rotation import BASELINE, LIYUE_CARRIES, Member, Plan
from .weapons import account_weapons

DATA = ROOT / 'data/account'
LIBRARY = DATA / 'library.json'
MY_BUILDS = DATA / 'my_builds.json'
ACCOUNT = DATA / 'account.json'
SCENARIO = replace(BASELINE, account=True, free_beams=True, name='account')
# Fight settings: (label, seconds, start at full Energy). Builds are optimised and saved per setting; Stygian is the default.
FIGHTS = {'stygian': ('Stygian: 120 s from 0 Energy', 120., False),
          'full120': ('120 s from full Energy (Abyss)', 120., True),
          'full60': ('60 s from full Energy (showcase run)', 60., True)}


# Generic mode: a hypothetical account (scripts/carry_ladder.py's rules): nothing owned, gold from scratch, talents 10.
GENERIC = replace(BASELINE, free_beams=True, name='generic')
# Free characters' fixed constellations in Generic mode (gdu.characters.char_gold).
# Alyosha and Valeriy are C6 beside Odette C2+ / Mitya C2+, otherwise C2 (gdu.account.partner_cons; shown here at C6).
GENERIC_FIXED = {'CMC': 6, 'Alyosha': 6, 'Valeriy': 6, 'Faruzan': 6, 'Diona': 6, 'Beidou': 6, 'Sucrose': 6, 'Qiqi': 2,
                 'Qingping': 6, 'Yanfei': 6, 'Chongyun': 6, 'Keqing': 0}
GENERIC_FIXED.update({n: free_constellation(n) for n in scripted_names() if n in FREE_FIXED})
# Standard five-stars with a limited signature (Mizuki): constellation fixed (owned, or Generic C0), signature buyable for 1 gold.
STANDARD_SIG = set(STANDARD_WITH_SIGNATURE)
GENERIC_STANDARD = dict(STANDARD_GENERIC_CONS)


def scenario_of(build):
    """The scenario a saved build belongs to: Generic builds carry mode='generic'; non-Stygian builds carry fight."""
    if build.get('mode') == 'generic':
        return GENERIC
    fight = build.get('fight', 'stygian')
    return fight_scenario(fight) if fight in FIGHTS else SCENARIO


def boss_scenario_of(build):
    """Boss clear times always use Stygian Onslaught (120 s from 0 Energy) in the build's account/generic mode."""
    return GENERIC if build.get('mode') == 'generic' else SCENARIO


def fight_scenario(fight='stygian'):
    _, seconds, full = FIGHTS[fight]
    return replace(SCENARIO, fight_seconds=seconds, start_full_energy=full, name=f'account_{fight}')


CHARACTERS = sorted(ELEMENT)
FREE = set(FREE_FIXED)
LIMITED_CAP = 2
LIMIT_S = 120.


def real_play_overhead(team_type='stellar'):
    """Configured execution overhead multiplier (1.0 when no personal calibration file exists)."""
    return _overhead(team_type)


REAL_PLAY = real_play_overhead()
DISPLAY = {'CMC': 'Cryo Traveler', 'Vody': 'Vodyanitsa (Vody)'}
SHORT_DISPLAY = {'CMC': 'Cryo Traveler', 'Vody': 'Vody'}
CARRY_PRIORITY = ('Sandrone', 'Vesna', 'Tsaritsa', 'Mitya', 'Mizuki', 'Wriothesley', 'Cyno', 'Ayaka') + LIYUE_CARRIES + ('Mavuika', 'CMC')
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
_WEAPON_DISPLAY = {'pingmo_sig': 'Pingmo Signature', 'zhongli_sig': 'Zhongli Signature'}
_SET_MAP = {_norm(name): name for name in SET_NAMES.values()}


def readable_weapon(name_or_key):
    """Map a GOOD weapon key or internal name to its proper display name."""
    if not name_or_key:
        return ''
    name = _WEAPON_MAP.get(_norm(name_or_key)) or _humanize_good_key(name_or_key)
    return _WEAPON_DISPLAY.get(name, name)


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
        from gdu import owned
        return {n: dict(cons=c, signature=s) for n, (c, s) in owned.characters().items()}


def load_account():
    try:
        return json.loads(ACCOUNT.read_text(encoding='utf-8'))
    except Exception:
        return default_account()


def save_account(acc):
    write_json_atomic(ACCOUNT, acc, indent=1)
    _invalidate_owned()


def gold_cost(members, acc, max_cons=None):
    """Extra gold over the account for a team, or (None, reason) when it can't be reached."""
    g = 0
    for n, c, s in members:
        have = acc.get(n)
        if n in STANDARD_SIG:
            if not have:
                return None, f'{display(n)} is not in your roster'
            if c != have['cons']:
                return None, f'{display(n)} is set to C{have["cons"]} in My Account'
            if have['signature'] and not s:
                return None, f'{display(n)} already has the signature'
            g += int(s and not have['signature'])
            continue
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
    if require_protector and not has_protection(members):
        options = ', '.join(short_display(n) for n in sorted(PROTECTORS))
        out.append(f'No healer or shielder in this team (available: {options}, Yanfei C4+).')
    if 'Sandrone' in names and 'Vesna' in names:
        out.append('Sandrone and Vesna both fight on field; the simulator has no shared rotation for both.')
    if 'Mizuki' in names and names & {'Sandrone', 'Vesna'}:
        out.append('Mizuki fights on field in Dreamdrifter; the simulator has no shared rotation with Sandrone or Vesna.')
    return out


def default_team(acc):
    """Pick a valid 4-character default team: owned synergy team if available, else the starter team."""
    presets = (
        DEFAULT_STARTER,
        ('Vesna', 'Odette', 'Faruzan', 'Vody'),
        ('Tsaritsa', 'Odette', 'Yae', 'Vody'),
        ('Mitya', 'Odette', 'Valeriy', 'CMC'),
    )
    for preset in presets:
        if all(n in acc for n in preset):
            return preset
    owned = [n for n in CHARACTERS if n in acc]
    carry = next((n for n in CARRY_PRIORITY if n in acc), None)
    if carry in (None, 'CMC') and acc.get('Pingmo', {}).get('cons', 0) >= 6:
        carry = 'Pingmo'
    protectors = [n for n in owned if n != carry and has_protection([(n, acc[n]['cons'])])]
    if carry and (protectors or has_protection([(carry, acc[carry]['cons'])])):
        picked = [carry] + protectors[:1]
        if carry == 'Vesna':
            cryo = [n for n in owned if ELEMENT[n] == CRYO and n not in picked]
            if cryo:
                picked.append(cryo[0])
        elif carry in ('Sandrone', 'Tsaritsa', 'Mitya'):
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


def _ladder_builds():
    """Saved teams from the local generic_ladder.json, if built (a fallback when library.json is absent)."""
    out = {}
    ladder = generic_ladder() or {}
    for entries in ladder.get('carries', {}).values():
        for rec in entries.values():
            if isinstance(rec, dict) and 'members' in rec and 'gear' in rec and 'plan' in rec:
                out.setdefault(key(rec['members']), rec)
            for alt in (rec.get('runners_up') or []) if isinstance(rec, dict) else ():
                if isinstance(alt, dict) and 'members' in alt and 'gear' in alt and 'plan' in alt:
                    out.setdefault(key(alt['members']), alt)
    return out


def saved_build_count():
    keys = set(library().get('teams', {})) | {k for k in my_builds() if '@' not in k}
    if not keys:
        keys = set(_ladder_builds())
    return len(keys)


def _ctx_gear(b):
    mem = [Member(*m) for m in b['members']]
    plan = Plan(**{k: v for k, v in b['plan'].items() if k in Plan.__dataclass_fields__})
    gear = [Gear(**g) for g in b['gear']]
    return mem, plan, [g if g.artifact_stats is not None else normalize_gear(g) for g in gear]


def _legal(mem, gear):
    from gdu.account import weapon_copies_available
    names = [g.weapon for g in gear]
    enough = all(names.count(w) <= weapon_copies_available(w) for w in set(names))
    return enough and all(g.weapon in account_weapons(m.name, m.signature, SCENARIO) for m, g in zip(mem, gear))


def _clamp_plan_beams(mem, plan):
    """Clamp Sandrone's Charged Attack beams to the maximum her constellation allows (3 at C0, 6 at C1+)."""
    san = next((m for m in mem if m.name == 'Sandrone'), None)
    if san is None or not plan.ca_beams:
        return plan
    from gdu.data import frame
    cap = float(frame('sandrone', 'ca_beams_c1') if san.cons >= 1 else frame('sandrone', 'ca_beams_c0'))
    clamped = [min(float(b), cap) for b in plan.ca_beams]
    if clamped == list(plan.ca_beams):
        return plan
    return replace(plan, ca_beams=clamped)


def _adapt(members, src, sc=SCENARIO):
    """A saved build of the same four characters moved to these constellations, with illegal weapons replaced."""
    from gdu.optimizer import weapon_room
    mem = [Member(*m) for m in sorted(members)]
    _, plan, gear = _ctx_gear(src)
    plan = _clamp_plan_beams(mem, plan)
    for i, (m, g) in enumerate(zip(mem, gear)):
        ok = account_weapons(m.name, m.signature, SCENARIO)
        sig = signature(m.name)
        if sig in ok and m.signature and g.weapon != sig and weapon_room(sig, gear, i, SCENARIO):
            gear[i] = replace(g, weapon=sig)
            continue
        if g.weapon not in ok or not weapon_room(g.weapon, gear, i, SCENARIO):
            alt = [w for w in ok if weapon_room(w, gear, i, SCENARIO)]
            if not alt:
                return None
            gear[i] = replace(g, weapon=alt[0])
    try:
        v = FightContext(mem, plan, sc).dps(gear)
    except Exception:
        return None
    plan_out = dict(src['plan'])
    if plan.ca_beams != src['plan'].get('ca_beams'):
        plan_out['ca_beams'] = list(plan.ca_beams)
    out = dict(dps=v, members=[[m.name, m.cons, m.signature] for m in mem], gear=[g.__dict__ for g in gear], plan=plan_out)
    if src.get('fight'):
        out['fight'] = src['fight']
    return out


def find_build(members, fight='stygian'):
    """(build, source) for the best re-scored saved build, or a fresh screen.

    For a fight other than Stygian: a build optimised for that fight if you have one, else the Stygian build re-scored
    under it (same gear and rotation, so usually a little low until you optimise for that fight)."""
    if fight != 'stygian':
        sc = fight_scenario(fight)
        mine = my_builds().get(key(members) + '@' + fight)
        if mine:
            scored = _adapt(members, mine, sc=sc)
            if scored is not None:
                scored['fight'] = fight
                return scored, 'optimised'
        b, src = find_build(members)
        mem, plan, gear = _ctx_gear(b)
        return dict(b, dps=FightContext(mem, plan, sc).dps(gear), fight=fight), 're-scored'
    k = key(members)
    # Saved builds are re-scored under today's rules (your talents, weapons you own); an unowned weapon is swapped out.
    mine = my_builds().get(k)
    lib = library()['teams']
    names = sorted(m[0] for m in members)
    rel = sorted((b for key_, b in lib.items() if key_ != k and sorted(m[0] for m in b['members']) == names),
                 key=lambda b: -b['dps'])[:3]
    candidates = [(mine, 'optimised'), (lib.get(k), 'saved')]
    candidates.extend((build, 'adapted') for build in rel)
    best = None
    for build, source in candidates:
        if build is not None:
            scored = _adapt(members, build)
            if scored is not None and (best is None or scored['dps'] > best[0]['dps']):
                best = scored, source
    if best is not None:
        return best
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
    """The usual plan of a team led by anyone but Sandrone or Vesna."""
    from gdu.rotation import carry_plan, honor_plan, mitya_plan, scripted_carry
    names = [m.name for m in mem]
    if 'Mizuki' in names:
        from gdu.rotation import mizuki_plan
        return mizuki_plan(mem)
    for c in ('Wriothesley', 'Cyno', 'Ayaka', *LIYUE_CARRIES):
        if c in names:
            return carry_plan(mem, c)
    if any(m.name == 'Pingmo' and m.cons >= 6 for m in mem):
        return carry_plan(mem, 'Pingmo')
    strong = scripted_carry(names, 'carry', low=5)
    if strong:
        return carry_plan(mem, strong)
    if 'Mitya' in names:
        return mitya_plan(mem)
    if 'Tsaritsa' in names:
        return honor_plan(mem)
    if 'Mavuika' in names:
        return carry_plan(mem, 'Mavuika')
    if 'CMC' in names:
        return carry_plan(mem, 'CMC')
    if 'Yelan' in names:
        return carry_plan(mem, 'Yelan')
    carry = scripted_carry(names, 'carry') or scripted_carry(names, 'driver')
    if carry:
        return carry_plan(mem, carry)
    raise ValueError('Choose an on-field carry such as Sandrone, Hu Tao, Ganyu, Yelan, Cryo Traveler or Pingmo C6.')


def optimise(members, deep=True, fight='stygian'):
    """Refines a team's gear and rotation for the dummy and the chosen fight (about a minute) and keeps the result."""
    sc = fight_scenario(fight)
    b, _ = find_build(members, fight)
    mem, plan, gear = _ctx_gear(b)
    alloc = Allocation(tuple(sorted((n, c, s) for n, c, s in members)))
    seed = _result(alloc, FightContext(mem, plan, sc), gear, 'seed')
    r = refine(alloc, seed, sc, deep=deep)
    if _legal(mem, seed.gear) and (r.dps < seed.dps or not _legal(mem, r.gear)):
        r = seed
    out = dict(dps=r.dps, members=[list(m) for m in alloc.members], gear=[copy.deepcopy(g.__dict__) for g in r.gear],
               plan=copy.deepcopy(r.plan.__dict__), fight=fight, when=time.strftime('%Y-%m-%d %H:%M'))
    d = my_builds()
    d[key(members) + ('' if fight == 'stygian' else '@' + fight)] = out
    write_json_atomic(MY_BUILDS, d)
    return out


def weapon_label(weapon, generic=False):
    """'Name R5'. Generic: the Generic refinement rules. Account: the refinement you own; a weapon you don't own is a
    signature bought in the plan (R1). Without an imported account, Account mode uses the Generic rules too."""
    from gdu import owned
    from gdu.weapons import refinement, weapon_data
    try:
        own = {} if generic else owned.weapons()
        r = own.get(weapon, 1) if own else refinement(weapon_data(weapon))
    except KeyError:
        return weapon
    return f'{readable_weapon(weapon)} R{r}'


def weapons_line(members, gear, generic=False):
    """'Vesna: Beyond the Chrysalis R1 · Odette: New Bough R1 · …' for a table cell."""
    return ' · '.join(f"{short_display(m[0])}: {weapon_label(g['weapon'] if isinstance(g, dict) else g.weapon, generic)}"
                      for m, g in zip(members, gear))


def breakdown(b):
    """DPS per character and the gear, for display."""
    mem, plan, gear = _ctx_gear(b)
    ev = FightContext(mem, plan, scenario_of(b)).ev(gear)
    per = dict(zip(ev.tl.names, ev.character_damage(gear).sum(axis=1) / ev.tl.fight))
    generic = b.get('mode') == 'generic'
    return [dict(character=m.name, constellation=f'C{m.cons}', weapon=weapon_label(g.weapon, generic), artifacts=SET_NAMES.get(g.artifact_set, g.artifact_set),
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
    ('7.5', 'Devourer', 'Devourer'),
    ('7.4', 'Undying Derivative', 'Derivative'),
    ('7.4', 'Rulers of the Chizhang Mountains', 'Chizhang'),
    ('7.4', 'Calamity-Spawned Ancient Tree', 'Ancient Tree'),
    ('7.3', 'Chimeric Shellspinner', 'Shellspinner'),
    ('7.3', 'Guardian Blade', 'Guardian'),
    ('7.3', 'Glacial Wolf', 'Glacial Wolf'),
    ('7.2', 'Wavebinder: Stormfang', 'Wavebinder'),
    ('7.2', 'Radiant Moongecko', 'Moongecko'),
    ('older', 'Pioneer', 'Pioneer'),
    ('older', 'Winged Lion', 'Lion'),
    ('older', 'Domovoy', 'Domovoy'),
]
BOSS_NOTES = {
    'Devourer': ('Unconfirmed 7.5 leak (predicted 45.3M HP). Assumes 15 s reaction paralyze per summon cycle.'),
    'Derivative': ('7.4 beta 2 research notes (38.4M HP), one source. Assumes 0 hits taken per shield and a 4 s finisher.'),
    'Shellspinner': ('Pre-release 7.3. Assumes all Cryo Stellar hits grant 10 Rage, a 1 s windup '
                     'and a 6 s spin that Radiance can interrupt.'),
    'Glacial Wolf': ('7.3 Dire (20.2M HP). Shield break calibrated to Electro/Pyro Swirl guide (~40 s).'),
    'Chizhang': ('Based on an unconfirmed 7.4 leak. Charge and shield timing are estimated. '
                 'Listed area attacks contribute 50% damage to the second ruler, using the same simulated reactions.'),
    'Ancient Tree': ('Based on an unconfirmed 7.4 leak. Geo ward depletion is estimated. '
                     'The model assumes the player stays close to suppress shield regeneration.'),
}


def timing_report(build, boss=''):
    """Replay the displayed build at several swap delays, without refitting its gear."""
    from gdu.robustness import verify_timing

    members, plan, gear = _ctx_gear(build)
    scenario = replace(boss_scenario_of(build), boss=boss) if boss else scenario_of(build)
    return verify_timing(FightContext(members, plan, scenario), gear)


def boss_times(b, older=False):
    """One row per boss of BOSS_LIST. older adds the bosses of gdu.stygian_older."""
    from gdu import stygian as S, moongecko as M
    from gdu.calibration import MOONGECKO_WARD_S
    from gdu.stygian_older import older_bosses
    bosses = list(BOSS_LIST)
    notes = dict(BOSS_NOTES)
    if older:
        bosses += [(boss['versions'][-1], key, key) for key, boss in older_bosses().items()]
        notes.update({key: boss['confidence_note'] for key, boss in older_bosses().items()})
    mem, plan, gear = _ctx_gear(b)
    ev = FightContext(mem, plan, boss_scenario_of(b)).ev(gear)
    rows = []
    for ver, name, k in bosses:
        try:
            if k == 'Moongecko':
                r = M.evaluate(ev, gear, M.default_case(ev, ward_s=MOONGECKO_WARD_S))
                kill, share = r['kill'], min(1., r['share'])
            else:
                r = S.BOSSES[k](ev, gear)
                kill, share = r['kill'], min(1., r['damage'] / S.HP[k])
        except Exception as e:
            rows.append(dict(version=ver, boss=name, verdict='not available', model=None, real=None, share=None, note=str(e)[:80]))
            continue
        real = kill * real_play_overhead() if kill else None
        verdict = 'Clears' if real and real <= LIMIT_S else 'Tight' if kill else 'Fails'
        rows.append(dict(version=ver, boss=name, verdict=verdict, model=kill, real=real, share=share,
                         note=notes.get(k, '')))
    return rows


# ---------------------------------------------------------------- cheapest clear


def boss_time(b, boss_key):
    """(modelled kill or None, share) for one boss key from BOSS_LIST."""
    from gdu import stygian as S, moongecko as M
    from gdu.calibration import MOONGECKO_WARD_S
    mem, plan, gear = _ctx_gear(b)
    ev = FightContext(mem, plan, boss_scenario_of(b)).ev(gear)
    if boss_key == 'Moongecko':
        r = M.evaluate(ev, gear, M.default_case(ev, ward_s=MOONGECKO_WARD_S))
        return r['kill'], min(1., r['share'])
    r = S.BOSSES[boss_key](ev, gear)
    return r['kill'], min(1., r['damage'] / S.HP[boss_key])


def _matches_carry(members, plan, carry):
    names = {m[0] for m in members}
    if carry not in names:
        return False
    if carry_of(members) == carry:
        return True
    p = plan or {}
    if carry == 'Tsaritsa' and p.get('tsaritsa_mode') == 'honor':
        return True
    if carry == 'Mitya' and p.get('mitya_mode') == 'overload':
        return True
    if p.get('carry_mode') == carry:
        return True
    return False


def cheapest_clear(carry, boss_key, acc, max_gold=8, per_gold=8, progress=None,
                   require_protector=True, max_cons=LIMITED_CAP):
    """Per gold level, the fastest of the strongest library teams with this carry that obey the rules.
    Search-limited: only saved teams are tried."""
    cands = {}
    pool = {}
    lib_teams = library().get('teams', {})
    mine = {k: b for k, b in my_builds().items() if '@' not in k}
    if not lib_teams and not mine:
        lib_teams = _ladder_builds()
    for b in lib_teams.values():
        pool.setdefault(key(b['members']), []).append(b)
    for k, b in mine.items():
        pool.setdefault(k, []).append(b)
    for builds in pool.values():
        b = max(builds, key=lambda x: x.get('dps', 0.))
        ms = b['members']
        if not _matches_carry(ms, b.get('plan'), carry) or rule_problems(ms, require_protector=require_protector):
            continue
        g, _ = gold_cost(ms, acc, max_cons=max_cons)
        if g is None or g > max_gold:
            continue
        cands.setdefault(g, []).append(builds)
    jobs = []
    for g in sorted(cands):
        ranked = sorted(cands[g], key=lambda bs: -max(x.get('dps', 0.) for x in bs))[:per_gold]
        jobs.extend((g, bs) for bs in ranked)
    rows = []
    overhead = real_play_overhead()
    for i, (g, bs) in enumerate(jobs):
        best_b = None
        for raw in bs:
            scored = _adapt(raw['members'], raw)
            if scored is not None and (best_b is None or scored['dps'] > best_b['dps']):
                best_b = scored
        if best_b is not None:
            try:
                kill, share = boss_time(best_b, boss_key)
            except Exception:
                kill, share = None, 0.
            else:
                real = kill * overhead if kill else None
                rows.append(dict(gold=g, team=label(best_b['members']), short_team=short_label(best_b['members']),
                                 members=best_b['members'], dps=best_b['dps'], model=kill, real=real, share=share,
                                 verdict='Clears' if real and real <= LIMIT_S else 'Tight' if kill else 'Fails'))
        if progress:
            progress((i + 1) / len(jobs))
    return rows



# ---------------------------------------------------------------- best teams on the account

CARRY_ORDER = ('Sandrone', 'Vesna', 'Mizuki', 'Tsaritsa', 'Mitya') + LIYUE_CARRIES + ('CMC',)


def carry_of(members):
    roster = {n: cons for n, cons, _ in members}
    carry = next((c for c in CARRY_ORDER if c in roster), None)
    if carry in (None, 'CMC') and roster.get('Pingmo', 0) >= 6:
        return 'Pingmo'
    return carry or min(roster)


def roster_teams(acc, require_protector=True):
    """Every legal four-character team from the roster, at the constellations and signatures owned (no extra gold)."""
    from itertools import combinations
    owned = [n for n in CHARACTERS if n in acc]
    out = []
    for combo in combinations(owned, 4):
        members = [[n, acc[n]['cons'], bool(acc[n]['signature'])] for n in sorted(combo)]
        if not rule_problems(members, require_protector=require_protector):
            out.append(members)
    return out


def best_account_teams(acc=None, top=10, require_protector=True, include_unsaved=True, progress=None):
    """The strongest teams you can field today (Account mode, no extra gold), by dummy DPS.

    Teams with a saved build are re-scored under today's rules. Teams without one get a quick estimate only when
    include_unsaved is True (slower). Optimise the leaders afterwards for exact numbers."""
    acc = acc or load_account()
    lib = library()['teams']
    mine = my_builds()
    carries = set(CARRY_ORDER)
    teams = [team for team in roster_teams(acc, require_protector)
             if any(n in carries or (n == 'Pingmo' and c >= 6) for n, c, _ in team)]
    rows, skipped = [], 0
    for i, members in enumerate(teams):
        k = key(members)
        saved = k in mine or k in lib
        if progress:
            progress(i + 1, len(teams))
        if not saved and not include_unsaved:
            skipped += 1
            continue
        try:
            build, source = find_build(members)
        except Exception:
            continue
        rows.append(dict(members=members, team=label(members), carry=carry_of(members), dps=build['dps'], source=source,
                         weapons=weapons_line(build['members'], build['gear'])))
    rows.sort(key=lambda r: -r['dps'])
    return dict(rows=rows[:top], checked=len(rows), skipped=skipped, total=len(teams))


# ---------------------------------------------------------------- gear from your artifact inventory

def _members_and_start(members):
    from gdu.rotation import Member
    build, _ = find_build(members)
    mem, plan, gear = _ctx_gear(build)
    return mem, plan, [g.weapon for g in gear]


def saved_inventory_build(members):
    """Saved real-artifact optimization (@inventory) for these members, or None."""
    return my_builds().get(key(members) + '@inventory')


def _equipped_weapons_from_export(mem, export, fallback):
    """Each member's equipped weapon in export when valid and supported, else the fallback weapon."""
    from gdu import equipped
    from gdu.data import weapons as weapon_table
    table = weapon_table()
    names = {equipped.norm(w['name']): w['name'] for w in table['alternatives']}
    names.update({equipped.norm(w): w for w in table['signature_weapons']})
    out = list(fallback)
    for i, m in enumerate(mem):
        try:
            row = equipped.loadout(export, m.name)
            wname = names.get(equipped.norm(row.weapon['key']))
            if wname and wname in account_weapons(m.name, m.signature, SCENARIO):
                out[i] = wname
        except ValueError:
            continue
    return out


def optimise_from_inventory(members, allow_others=True, progress=None, build=None):
    """Best real artifacts, weapons and rotation for a team from your GOOD export (Account mode)."""
    from gdu import inventory as INV
    from gdu.equipped import available_export
    snapshot = available_export()
    if snapshot is None:
        raise ValueError('Import a Genshin Optimizer export on My Account first.')
    export = json.loads(Path(snapshot).read_text(encoding='utf-8-sig'))
    if build is not None:
        mem, plan, start_gear = _ctx_gear(build)
        weapons = [g.weapon for g in start_gear]
    else:
        mem, plan, fallback = _members_and_start(members)
        weapons = _equipped_weapons_from_export(mem, export, fallback)
    r = INV.optimise(mem, plan, SCENARIO, export, weapons=weapons, allow_others=allow_others, progress=progress)
    members_out = [[m.name, m.cons, m.signature] for m in mem]
    out = dict(dps=r['dps'], start_dps=r['start_dps'], members=members_out,
               gear=[copy.deepcopy(g.__dict__) for g in r['gear']], plan=copy.deepcopy(r['plan'].__dict__),
               pieces=r['pieces'], when=time.strftime('%Y-%m-%d %H:%M'), source='inventory')
    d = my_builds()
    d[key(members_out) + '@inventory'] = out
    write_json_atomic(MY_BUILDS, d)
    return out


def artifact_gap(build, progress=None):
    """Each character's real artifacts against the theorycrafted optimum for that spot (gdu.artifact_gap).

    build: an Equipped Gear build (every member with exact stats). Only one character's artifacts change at a time; the
    team, constellations, talents, weapons, rotation and fight stay as scored. Each search is seeded with the saved
    Theorycrafted build of the same team when there is one."""
    from gdu import artifact_gap as AG
    mem, plan, gear = _ctx_gear(build)
    starts = {}
    try:
        theory, _ = find_build(build['members'])
        _, _, theory_gear = _ctx_gear(theory)
        starts = {m[0]: [g] for m, g in zip(sorted(theory['members']), theory_gear) if g.artifact_stats is None}
    except Exception:
        starts = {}
    return AG.compare(mem, plan, scenario_of(build), gear, starts=starts, workers=8, progress=progress)


def tune_rotation(build):
    """Re-tune only the rotation for a build's fixed gear (e.g. exactly what is equipped)."""
    from gdu import inventory as INV
    mem, plan, gear = _ctx_gear(build)
    r = INV.rotation_only(mem, plan, SCENARIO, gear)
    return dict(build, dps=r['dps'], plan=copy.deepcopy(r['plan'].__dict__)), r['start_dps']



# ---------------------------------------------------------------- Generic mode (a hypothetical account)

def generic_gold(members):
    """Gold from scratch under the Generic rules, or (None, reason)."""
    from gdu.characters import char_gold
    from gdu.account import partner_rule_ok
    if not partner_rule_ok(members):
        return None, 'Valeriy is C6 only with Mitya C2+, and Alyosha C6 only with Odette C2+; otherwise C2.'
    try:
        return sum(char_gold(n, c, s) for n, c, s in members), None
    except ValueError as error:
        return None, str(error)


GENERIC_CARRIES = ('Sandrone', 'Vesna', 'Mizuki', 'Tsaritsa', 'Mitya')


def _generic_saved():
    """Generic builds from earlier searches (scripts/best_team_by_gold.py, carry_ladder.py), best per team."""
    import glob
    out = {}
    pats = ['results/unified/**/targets_*.json', 'results/unified/carry_ladder/state*.json', 'results/unified/best_team_by_gold/*.json']
    for pat in pats:
        for f in glob.glob(str(ROOT / pat), recursive=True):
            try:
                d = json.loads(Path(f).read_text(encoding='utf-8'))
            except Exception:
                continue
            for r in (d.values() if isinstance(d, dict) else d):
                if isinstance(r, dict) and 'members' in r and 'gear' in r and 'plan' in r and not (r.get('scenario') or {}).get('account'):
                    k = key(r['members'])
                    if k not in out or r.get('dps', 0) > out[k].get('dps', 0):
                        out[k] = r
    return out


_GENERIC_CACHE = {}
GENERIC_LADDER = DATA / 'generic_ladder.json'


def generic_ladder():
    """The local Generic ladder (scripts/generic_ladder.py, git-ignored): best team per carry at 1-12 gold, or None."""
    try:
        return json.loads(GENERIC_LADDER.read_text(encoding='utf-8'))
    except Exception:
        return None


def generic_saved():
    if 'rows' not in _GENERIC_CACHE:
        rows = _generic_saved()
        # The local ladder too, if built, so a copy without results/ still finds those teams' builds.
        for carry in ((generic_ladder() or {}).get('carries') or {}).values():
            for r in carry.values():
                k = key(r['members'])
                if k not in rows or r['dps'] > rows[k].get('dps', 0):
                    rows[k] = r
        _GENERIC_CACHE['rows'] = rows
    return _GENERIC_CACHE['rows']


def _generic_plan(mem):
    from gdu.rotation import default_plan, honor_plan, mitya_plan, mizuki_plan, scripted_carry
    names = [m.name for m in mem]
    if 'Sandrone' in names or 'Vesna' in names:
        return default_plan(mem)
    if 'Mizuki' in names:
        return mizuki_plan(mem)
    if any(n in names for n in ('Wriothesley', 'Cyno', 'Ayaka', *LIYUE_CARRIES)):
        return carry_start_plan(mem)
    if scripted_carry(names, 'carry', low=5):
        return carry_start_plan(mem)
    carry = next((c for c in GENERIC_CARRIES if c in names), None)
    return {'Tsaritsa': honor_plan, 'Mitya': mitya_plan, 'Mizuki': mizuki_plan}.get(carry, carry_start_plan)(mem)


def _generic_rescore(members, b):
    """A saved Generic build re-scored under today's data, weapons made legal for Generic mode."""
    from gdu.weapons import weapons_for
    mem = [Member(*m) for m in sorted(members)]
    _, plan, gear = _ctx_gear(b)
    for i, (m, g) in enumerate(zip(mem, gear)):
        ok = weapons_for(m.name, m.signature)
        if g.weapon not in ok:
            gear[i] = replace(g, weapon=ok[0])
    v = FightContext(mem, plan, GENERIC).dps(gear)
    return dict(dps=v, members=[[m.name, m.cons, m.signature] for m in mem], gear=[g.__dict__ for g in gear], plan=b['plan'], mode='generic')


def find_build_generic(members):
    """(build, source) in Generic mode: your Generic optimisation, a saved Generic search result, or a quick estimate."""
    k = key(members)
    mine = my_builds().get(k + '@generic')
    if mine:
        return _generic_rescore(members, mine), 'optimised'
    saved = generic_saved().get(k)
    if saved:
        return _generic_rescore(members, saved), 'saved'
    alloc = Allocation(tuple(sorted((n, c, s) for n, c, s in members)))
    if names_has(members, 'Sandrone', 'Vesna'):
        r, _ = screen(alloc, scenario=GENERIC)
    else:
        from gdu.optimizer import initial_gear
        mem = alloc.as_members()
        ctx = FightContext(mem, _generic_plan(mem), GENERIC)
        r = _result(alloc, ctx, initial_gear(ctx), 'A')
    return dict(dps=r.dps, members=[list(m) for m in alloc.members], gear=[g.__dict__ for g in r.gear], plan=r.plan.__dict__, mode='generic'), 'quick estimate'


def optimise_generic(members, deep=True):
    """Refine a team's gear and rotation under the Generic rules and keep it (key '@generic')."""
    b, _ = find_build_generic(members)
    mem, plan, gear = _ctx_gear(b)
    alloc = Allocation(tuple(sorted((n, c, s) for n, c, s in members)))
    seed = _result(alloc, FightContext(mem, plan, GENERIC), gear, 'seed')
    r = refine(alloc, seed, GENERIC, deep=deep)
    if r.dps < seed.dps:
        r = seed
    out = dict(dps=r.dps, members=[list(m) for m in alloc.members], gear=[copy.deepcopy(g.__dict__) for g in r.gear],
               plan=copy.deepcopy(r.plan.__dict__), when=time.strftime('%Y-%m-%d %H:%M'), mode='generic')
    d = my_builds()
    d[key(members) + '@generic'] = out
    write_json_atomic(MY_BUILDS, d)
    return out
