"""Team-wide gear optimizer over a GOOD inventory (Account mode): real artifacts, owned weapons and the rotation.

The theorycrafted optimizer (gdu.optimizer) works with a standard substat budget. This one picks actual pieces from your
Genshin Optimizer export, so results reflect your artifacts.

Each weapon gets its own artifact search. Refit the team's ER from the particle ledger after each change, including
Favonius CRIT Rate. Repeat gear sweeps to convergence, then compare rotations on re-fitted gear. Return results in memory.

Limits: a piece can only be worn by one character; two-piece bonuses of sets the model doesn't know are not counted;
character and weapon levels are taken as 90.
"""
from __future__ import annotations

import copy
from collections import Counter
from dataclasses import dataclass, replace
from itertools import chain, combinations, product
from math import isfinite

from . import optimizer
from .constants import ELEMENT, ELEMENT_NAMES
from .data import artifacts
from .equipped import ATK_PAIR_SETS, SET_KEYS, STAT_KEYS, artifact_stats, gear_from_stats, norm
from .evaluate import Gear, TeamEval, base_stats
from .optimizer import FightContext, rotation_trials, weapon_room
from .rotation import WHEN_AVAILABLE
from .owned import GOOD_KEY, search_cache
from .weapons import account_weapons

SLOTS = ('flower', 'plume', 'sands', 'goblet', 'circlet')
# Finite-difference steps per stat (a little more than one average roll). Only stats that enter Stellar damage.
STEPS = {'atk_pct': .05, 'flat': 40., 'cr': .033, 'cd': .066, 'em': 20., 'er': .055, 'hp_pct': .05, 'hp_flat': 300.}
FOUR_STAR_SETS = frozenset(k for k, v in artifacts()['sets'].items() if v.get('rarity') == 4)


@dataclass(frozen=True)
class Piece:
    id: str
    slot: str
    set_good: str
    set_key: str | None   # the model's set key, None for sets the model doesn't know
    main: str
    stats: tuple
    location: str
    level: int


def inventory(export, min_rarity=5):
    """Every usable artifact in a GOOD export as Pieces (5-star by default, plus supported 4-star sets like Instructor)."""
    out = []
    for i, p in enumerate(export.get('artifacts', [])):
        set_good = p.get('setKey', '')
        set_key = SET_KEYS.get(norm(set_good))
        rarity = int(p.get('rarity', 0))
        if p.get('slotKey') not in SLOTS:
            continue
        if rarity < min_rarity and not (rarity == 4 and set_key in FOUR_STAR_SETS):
            continue
        try:
            stats = artifact_stats(p)
        except (ValueError, KeyError):
            continue
        pid = str(p.get('id') or f'artifact_{i}')
        out.append(Piece(pid, p['slotKey'], set_good, set_key, STAT_KEYS[p['mainStatKey']],
                         tuple(sorted(stats.items())), p.get('location', '') or '', int(p.get('level', 0))))
    return out


def location_key(name):
    return norm(GOOD_KEY.get(name, name))


def gear_for(weapon, pieces):
    """A Gear with exact stats for these pieces (two-piece bonuses of known sets included)."""
    stats = Counter()
    for p in pieces:
        stats.update(dict(p.stats))
    sets = Counter(p.set_key for p in pieces if p.set_key and p.set_key != 'ATK2')
    by_slot = {p.slot: p for p in pieces}
    main = {s: (by_slot[s].main if s in by_slot else 'atk_pct') for s in ('sands', 'goblet', 'circlet')}
    return gear_from_stats(weapon, stats, sets, **main)


def _dps(members, plan, scenario, gear, ctx=None):
    return (ctx or FightContext(members, plan, scenario)).dps(gear)


def stat_weights(members, plan, scenario, gear, i, base, ctx=None):
    """Team DPS per unit of each stat on character i (finite differences on the full simulation)."""
    ctx = ctx or FightContext(members, plan, scenario)
    name = members[i].name
    element = ELEMENT_NAMES[ELEMENT[name]].lower()
    steps = dict(STEPS, **{element: .058})
    out = {}
    for key, step in steps.items():
        trial = list(gear)
        stats = dict(gear[i].artifact_stats or {})
        stats[key] = stats.get(key, 0.) + step
        trial[i] = copy.deepcopy(gear[i])
        trial[i].artifact_stats = stats
        w = (ctx.dps(trial) - base) / step
        # Near the 100% CRIT Rate cap, a positive step reads 0; probe backward so CR isn't stripped off.
        if key == 'cr' and w <= 1e-6:
            stats_m = dict(gear[i].artifact_stats or {})
            stats_m['cr'] = max(0., stats_m.get('cr', 0.) - step)
            trial[i].artifact_stats = stats_m
            w = max(w, (base - ctx.dps(trial)) / step)
        # Vody's 40,000 HP floor (Quills / Hymn): probe a sands-sized jump when a small step sits below the threshold.
        if key == 'hp_pct' and name == 'Vody' and w <= 1e-6:
            big = .466
            stats_b = dict(gear[i].artifact_stats or {})
            stats_b['hp_pct'] = stats_b.get('hp_pct', 0.) + big
            trial[i].artifact_stats = stats_b
            w = max(w, (ctx.dps(trial) - base) / big)
        out[key] = w
    return out


def _score(piece, w):
    return sum(w.get(k, 0.) * v for k, v in piece.stats)


def candidates(pool, w, top_sets=None, sets=None):
    """Candidate five-piece loadouts: best four of each allowed set plus the best off-piece, and best-per-slot.

    sets: the 4-piece sets this character may use (the same per-element lists the theorycrafted optimizer uses).
    All allowed 4-piece sets are kept when top_sets is None so 4-piece bonuses aren't pruned before scoring."""
    by_slot = {s: sorted((p for p in pool if p.slot == s), key=lambda p: -_score(p, w)) for s in SLOTS}
    if any(not by_slot[s] for s in SLOTS):
        return []
    # Best piece per slot, but never four pieces of a set this character may not use as a 4-piece.
    rainbow, counts = [], Counter()
    for slot in SLOTS:
        pick = next((p for p in by_slot[slot] if not (p.set_key and sets is not None and p.set_key not in sets
                                                       and counts[p.set_key] >= 3)), by_slot[slot][0])
        rainbow.append(pick)
        counts[pick.set_key] += 1
    out = [rainbow]
    per_set = []
    for key in {p.set_key for p in pool if p.set_key and (sets is None or p.set_key in sets)}:
        best_of_set = {s: next((p for p in by_slot[s] if p.set_key == key), None) for s in SLOTS}
        options = []
        for off in SLOTS:
            if any(best_of_set[s] is None for s in SLOTS if s != off):
                continue
            pieces = [best_of_set[s] if s != off else by_slot[s][0] for s in SLOTS]
            options.append((sum(_score(p, w) for p in pieces), pieces))
        if options:
            per_set.append(max(options, key=lambda x: x[0]))
    per_set.sort(key=lambda x: -x[0])
    out += [pieces for _, pieces in (per_set[:top_sets] if top_sets is not None else per_set)]
    return out


# Search limits. Stop earlier on a fixed point.
MAX_GEAR_SWEEPS = 6
MAX_ENERGY_REFITS = 6
# Weapons per member and sweep that get a full artifact rebuild, besides the held one and Favonius.
WEAPON_REBUILDS = 2
# Two-slot swaps: pieces kept per slot (overall, and again from the worn set), and swaps replayed per round.
SWAP_PIECES = 4
SWAP_REPLAYS = 3


def _frontier(rows):
    """Keep each improvement in weighted damage as the ER constraint relaxes."""
    best = {}
    for er, score, row in rows:
        er = round(er, 8)
        if er not in best or score > best[er][0]:
            best[er] = score, row
    prev = float('-inf')
    out = []
    for er in sorted(best, reverse=True):
        score, row = best[er]
        if score > prev:
            out.append((er, score, row))
            prev = score
    return out


def _join(left, right, bonus=0.):
    for er, score, row in left:
        for extra, value, pieces in right:
            yield er + extra + bonus, score + value, row + pieces


def _mixed_frontier(slots, er_sets, restricted):
    """Track ER pairs and four-piece restrictions before discarding dominated rows."""
    states = {(): [(0., 0., ())]}
    remaining = Counter(k for slot in slots for k in slot)
    for slot in slots:
        remaining.subtract(slot.keys())
        groups = {k: _frontier(rows) for k, rows in slot.items() if k in er_sets or k in restricted}
        groups[None] = _frontier(row for k, rows in slot.items() if k not in groups for row in rows)
        following = {}
        for state, options in states.items():
            for key, group in groups.items():
                if not group:
                    continue
                counts = dict(state)
                count = counts.get(key, 0) + 1
                if key in restricted and count >= 4:
                    continue
                bonus = er_sets.get(key, 0.) if count == 2 else 0.
                if key:
                    counts[key] = count
                # Once four pieces are impossible, forget that restriction.
                # Retain ER pairs to prevent awarding their bonus twice.
                new = []
                for k, n in counts.items():
                    if k in restricted and n + remaining[k] >= 4:
                        new.append((k, n))
                    elif k in er_sets and remaining[k]:
                        new.append((k, min(n, 2)))
                following.setdefault(tuple(sorted(new)), []).extend(_join(options, group, bonus))
        states = {state: _frontier(rows) for state, rows in following.items()}
    return states.get((), [])


def _mixed_loadouts(slots, er_sets, allowed):
    """Only track disallowed sets that actually compete for the best rows."""
    restricted = set()
    while True:
        rows = _mixed_frontier(slots, er_sets, restricted)
        illegal = {k for _, _, row in rows for k, n in Counter(p.set_key for p in row).items()
                   if k and k not in allowed and n >= 4}
        if not illegal:
            return rows
        # Rebuild from the original pieces. Filtering the winning rows alone
        # could discard weaker legal alternatives with the same ER.
        restricted.update(illegal)


def _loadouts(pool, weights, allowed):
    """ER versus damage for each possible four-piece and a mixed set.

    For a four-piece we may use exactly one unrestricted slot. For mixed
    pieces we track progress towards each ER two-piece separately. The
    damage estimate only proposes rows. The live evaluation decides.
    """
    pool = tuple(pool)
    er_sets = {k: v['piece2']['er'] for k, v in artifacts()['sets'].items() if 'er' in v['piece2']}
    slots = {s: {} for s in SLOTS}
    for p in pool:
        tier = dict(p.stats).get('er', 0.)
        slots[p.slot].setdefault(p.set_key, []).append((tier, _score(p, weights), (p,)))
    if not all(slots.values()):
        return {}
    slots = list(slots.values())
    empty = [(0., 0., ())]
    available = set().union(*slots)
    unrestricted = [_frontier(row for rows in slot.values() for row in rows) for slot in slots]
    out = {'': _mixed_loadouts(slots, er_sets, allowed)}
    # ATK2 never appears on an individual piece. Keep its own frontier so
    # the mixed search cannot prune both pairs before the 36% ATK is scored.
    if 'ATK2' in allowed and sum(sum(k in slot for slot in slots) >= 2 for k in ATK_PAIR_SETS) >= 2:
        from .artifact_dp import fixed_set
        if pairs := fixed_set(pool, 'ATK2', weights):
            out['ATK2'] = pairs
    for key in sorted(available.intersection(allowed)):
        if sum(key in s for s in slots) < 4:
            continue
        same, off = empty, []
        for slot, any_piece in zip(slots, unrestricted):
            matching = _frontier(slot.get(key, ()))
            off = _frontier(chain(_join(off, matching), _join(same, any_piece)))
            same = _frontier(_join(same, matching))
        bonus = er_sets.get(key, 0.)
        out[key] = [(er + bonus, score, row) for er, score, row in off]
    return out


def _at_er(rows, required):
    """Best weighted real loadout meeting the artifact ER target."""
    return next((row for er, _, row in reversed(rows) if er + 1e-8 >= required), None)


def _free(pool, assigned, i):
    used = {p.id for j, row in enumerate(assigned) if i != j for p in row}
    return [p for p in pool if p.id not in used]


def _favonius_error(ev):
    """Identify the least reliable scheduled Burst and the two possible gear fixes."""
    failed = ev.unreliable_favonius()
    if not failed:
        return None
    window = min(failed, key=lambda w: w.probability)
    holders = ', '.join(window.holders)
    remedy = f'Raise CRIT Rate on {holders}'
    if isfinite(window.er_without_fav):
        remedy += f' or raise {window.character} to {window.er_without_fav:.2%} ER to pay without Favonius'
    return (f'Unreliable Favonius energy for {window.character} at {window.time:.2f}s '
            f'({window.probability:.2%} below {ev.scenario.min_fav_probability:.2%}). {remedy}.')


def _burst_failures(ev):
    return ev.missed_bursts() + len(ev.unreliable_favonius())


class _InventoryContext(FightContext):
    """Express the shared Burst requirements as ER targets for real artifacts."""

    def targets(self, gear):
        """Minimum ER from artifacts alone for each strict Burst plan."""
        needs = optimizer.energy_requirements(self, gear)
        # A deterministic proc may pay for a Burst too rarely. Try giving the
        # recipient enough ER to forgo it. Higher CR is tried on the holder.
        for window in self.ev(gear).unreliable_favonius():
            n = window.character
            if n in needs:
                needs[n] = max(needs[n], window.er_without_fav)
        return {i: needs[n] - base_stats(n, gear_for(g.weapon, ()), self.holder)['er']
                for i, (n, g) in enumerate(zip(self.names, gear)) if n in needs}


@dataclass
class _Build:
    gear: list
    rows: list
    score: tuple
    misses: int

    def improves(self, old):
        # A partial seed can score higher than a full loadout (e.g. by
        # missing a Burst). Fill empty slots before comparing scores.
        def rank(build):
            return sum(map(len, build.rows)), -build.misses, build.score

        return rank(self) > rank(old)


class _Refit:
    """Reuse teammates' piece choices across weapon and rotation trials."""

    def __init__(self, ctx, build, pool):
        self.pool = pool
        self.build = build
        self.cache = {}
        self.evaluations = 0
        self.ctx = ctx
        self.proxy = replace(ctx.scenario, require_bursts=False, boss='')

    def weights(self, i, gear):
        # Estimate continuous damage weights on the current hit list. A boss
        # kill frame or a missed Burst can otherwise make every weight zero.
        # All actual rows are replayed on their own Energy and Favonius profile.
        proxy = TeamEval(self.ctx.ev(gear).tl, self.proxy)
        w = stat_weights(self.ctx.members, self.ctx.plan, self.proxy, gear, i, proxy.dps(gear), proxy)
        self.evaluations += len(w) + 1
        return w

    def loadouts(self, i, gear, assigned, fav_cr=False):
        w = {'cr': 1.} if fav_cr else self.weights(i, gear)
        return _loadouts(_free(self.pool, assigned, i), w, optimizer.allowed_sets(self.ctx.names[i], self.proxy))

    def select(self, i, gear, rows, target, table=None):
        """Prefer keeping the wearer's set. Rebuild if an earlier fit took a piece."""
        if table is None:
            if i not in self.cache:
                self.cache[i] = self.loadouts(i, self.build.gear, self.build.rows)
            table = self.cache[i]

        def pick(options):
            current = options.get(gear[i].artifact_set, ())
            mixed = options.get('', ())
            return _at_er(current, target) or _at_er(mixed, target) or (mixed[0][2] if mixed else None)

        choice = pick(table)
        used = {p.id for j, row in enumerate(rows) if j != i for p in row}
        if choice and any(p.id in used for p in choice):
            choice = pick(self.loadouts(i, gear, rows))
        return choice

    def fit(self, ctx, gear, rows, changing=None, options=None):
        """Fit all strict requests, replaying after changes in particles, Favonius CR or timing."""
        gear, rows = list(gear), list(rows)
        for _ in range(MAX_ENERGY_REFITS):
            changed = False
            for i, target in ctx.targets(gear).items():
                if target <= gear[i].artifact_stats.get('er', 0.) + 1e-8:
                    continue
                row = self.select(i, gear, rows, target, options if i == changing else None)
                if row and row != rows[i]:
                    rows[i] = row
                    gear[i] = gear_for(gear[i].weapon, row)
                    changed = True
            if not changed:
                break
        self.evaluations += 1
        return _Build(gear, rows, optimizer._score_build(ctx, gear), _burst_failures(ctx.ev(gear)))

    def refund(self, ctx, build):
        """A new weapon or rotation may also free ER on other characters."""
        if build.misses:
            return build
        gear, rows = list(build.gear), list(build.rows)
        for i, target in ctx.targets(gear).items():
            current = gear[i].artifact_stats.get('er', 0.)
            if current <= max(0., target) + 1e-8:
                continue
            row = self.select(i, gear, rows, target)
            if row and row != rows[i]:
                candidate = gear_for(gear[i].weapon, row)
                if candidate.artifact_stats.get('er', 0.) < current:
                    gear[i], rows[i] = candidate, row
        if gear != build.gear:
            trial = self.fit(ctx, gear, rows)
            if trial.improves(build):
                return trial
        return build

    def screen(self, i, weapons):
        """Rank weapons on the incumbent pieces, best first.

        Rebuilding artifacts for a weapon replays many Energy profiles. This
        costs one fit per weapon. Teammates may still change pieces, so a
        weapon that takes Energy away is judged after the carry's ER refit.
        """
        ranked = []
        for weapon in weapons:
            gear = list(self.build.gear)
            gear[i] = replace(gear[i], weapon=weapon)
            trial = self.fit(self.ctx, gear, self.build.rows)
            ranked.append((-trial.misses, trial.score, weapon))
        ranked.sort(key=lambda row: row[:2], reverse=True)
        return [weapon for _, _, weapon in ranked]

    def shortlist(self, i, weapons):
        """The weapons worth a full artifact rebuild for this member.

        The held weapon and Favonius always stay: their value depends on the
        pieces around them (ER, CRIT Rate), which the screen keeps fixed.
        """
        if len(weapons) <= WEAPON_REBUILDS + 1:
            return list(weapons)
        held = self.build.gear[i].weapon
        ranked = self.screen(i, weapons)
        keep = set(ranked[:WEAPON_REBUILDS])
        return [w for w in ranked if w in keep or w == held or w.startswith('Favonius')]

    def weapon(self, i, weapon):
        """Consider the incumbent pieces, each feasible set and a high-CR Favonius alternative."""
        ctx = self.ctx
        gear = list(self.build.gear)
        gear[i] = replace(gear[i], weapon=weapon)
        rows = self.build.rows
        target = ctx.targets(gear).get(i, 0.)
        flexible = ctx.plan.q_every.get(ctx.names[i]) == WHEN_AVAILABLE
        seen = set()
        best = None
        for favor_cr in ([False, True] if weapon.startswith('Favonius') else [False]):
            table = self.loadouts(i, gear, rows, favor_cr)
            proposals = [rows[i]]
            for choices in table.values():
                if choices:
                    proposals.append(_at_er(choices, target) or choices[0][2])
                    if flexible:
                        proposals.append(choices[0][2])
            for row in proposals:
                if row in seen:
                    continue
                seen.add(row)
                trial, assigned = list(gear), list(rows)
                trial[i] = gear_for(weapon, row)
                assigned[i] = row
                result = self.fit(ctx, trial, assigned, i, table)
                if best is None or result.improves(best):
                    best = result
        return self.refund(ctx, best)

    def swap_rows(self, i, build):
        """Loadouts one or two pieces away from this member's, best estimate first.

        The set tables add up fixed stat weights, but CRIT Rate and CRIT DMG
        multiply: a row that trades one for the other can beat every table
        row. Score the swaps with the full damage formula on the current hit
        list. Only the best few need a replay on their own Energy profile.
        """
        ctx = self.ctx
        weights = self.weights(i, build.gear)
        allowed = optimizer.allowed_sets(ctx.names[i], self.proxy)
        target = ctx.targets(build.gear).get(i, 0.)
        weapon, worn = build.gear[i].weapon, build.gear[i].artifact_set
        now = {p.slot: p for p in build.rows[i]}
        free = sorted(_free(self.pool, build.rows, i), key=lambda p: -_score(p, weights))
        choices = {}
        for slot in SLOTS:
            here = [p for p in free if p.slot == slot]
            same = [p for p in here if p.set_key and p.set_key == worn]
            choices[slot] = list(dict.fromkeys([now[slot], *here[:SWAP_PIECES], *same[:SWAP_PIECES]]))
        rows = {tuple({**now, a: p, b: q}[s] for s in SLOTS)
                for a, b in combinations(SLOTS, 2) for p, q in product(choices[a], choices[b])}
        proxy = TeamEval(ctx.ev(build.gear).tl, self.proxy)
        ranked = []
        for row in rows:
            gear = list(build.gear)
            gear[i] = gear_for(weapon, row)
            if gear[i].artifact_set and gear[i].artifact_set not in allowed:
                continue
            if gear[i].artifact_stats.get('er', 0.) + 1e-8 < target:
                continue
            ranked.append((proxy.dps(gear), tuple(p.id for p in row), row))
        self.evaluations += len(ranked)
        ranked.sort(reverse=True, key=lambda x: x[:2])
        return [row for _, _, row in ranked]

    def swaps(self, i, build):
        """Repeat the best one or two-piece swap for this member until none helps."""
        while len(build.rows[i]) == len(SLOTS):
            best = build
            for row in self.swap_rows(i, build)[:SWAP_REPLAYS]:
                gear, rows = list(build.gear), list(build.rows)
                gear[i], rows[i] = gear_for(gear[i].weapon, row), row
                trial = self.fit(self.ctx, gear, rows)
                if trial.improves(best):
                    best = trial
            if best is build:
                break
            build = best
        return build

    def handoffs(self):
        """Move a shared buff and rebuild its old wearer in one trial.

        Screen a transfer for each ordered pair using the same starting team
        and no pieces on the displaced wearer. Rebuild the two most promising
        starts (a runtime budget), fixing the weapons and rotation. Only full
        assignments replayed after ER refits can replace the incumbent.
        """
        from .artifact_dp import fixed_set
        ctx = self.ctx
        best = self.build
        targets = ctx.targets(best.gear)
        weights = {}
        starts = []
        # Shared set bonuses include VV's resistance reduction. This screen
        # can favor donors with little personal damage. The provisional team
        # never competes against a fully equipped build.
        for donor, source in enumerate(self.build.gear):
            key = source.artifact_set
            if key not in optimizer.HANDOFF_SETS:
                continue
            for receiver, current in enumerate(self.build.gear):
                if key == current.artifact_set or key not in optimizer.allowed_sets(ctx.names[receiver], ctx.scenario):
                    continue
                rows = list(self.build.rows)
                rows[donor] = ()
                if receiver not in weights:
                    weights[receiver] = self.weights(receiver, self.build.gear)
                choices = fixed_set(_free(self.pool, rows, receiver), key, weights[receiver])
                if not choices:
                    continue
                rows[receiver] = _at_er(choices, targets.get(receiver, 0.)) or choices[0][2]
                gear = list(self.build.gear)
                gear[receiver] = gear_for(current.weapon, rows[receiver])
                gear[donor] = gear_for(source.weapon, ())
                seed = _Build(gear, rows, optimizer._score_build(ctx, gear), _burst_failures(ctx.ev(gear)))
                self.evaluations += 1
                starts.append((seed, donor))
        for seed, donor in sorted(starts, key=lambda pair: pair[0].score, reverse=True)[:2]:
            search = _Refit(ctx, seed, self.pool)
            trial = search.weapon(donor, seed.gear[donor].weapon)
            self.evaluations += search.evaluations
            if trial.improves(best) and optimizer.keeps_opening(ctx, self.build.gear, trial.gear):
                best = trial
        return best


def _validate_rows(rows):
    """Reject incomplete or overlapping inventory assignments."""
    if not rows or any(len(row) != len(SLOTS) or {p.slot for p in row} != set(SLOTS) for row in rows):
        raise ValueError('No complete inventory fit found. Each character needs one artifact in each slot.')
    ids = [p.id for row in rows for p in row]
    if not all(ids) or len(set(ids)) != len(ids):
        raise ValueError('Each artifact must have a unique ID and can be equipped only once.')


@search_cache()
def optimise_joint(members, plan, scenario, export, weapons=None, passes=6, allow_others=True, progress=None, *,
                   fixed_rotation=False, fixed_weapons=False, opening_caps=None, set_handoffs=True):
    """Optimize a GOOD snapshot. Return the exact pieces, gear, plan, start and final scores.

    Weapons follow the input member order. Set fixed_weapons=True to lock all
    seed weapons, or supply a mapping of names to required weapons.
    Each round sweeps the gear once per member (weapons, sets, then swaps of up
    to two pieces) and re-fits Energy for rotation trials. Rounds repeat until
    nothing improves, at most 'passes' times. A strict Burst plan must work
    with actual pieces.
    set_handoffs tries a final coordinated transfer of a team-buffing set.
    """
    if not members or len({m.name for m in members}) != len(members):
        raise ValueError('Choose distinct team members for the inventory search.')
    if weapons is not None and len(weapons) != len(members):
        raise ValueError('Provide one starting weapon per team member.')
    order = sorted(range(len(members)), key=lambda i: members[i].name)
    members = [members[i] for i in order]
    scenario = replace(scenario, require_bursts=True)
    options = [account_weapons(m.name, m.signature, scenario) for m in members]
    seed = [weapons[i] for i in order] if weapons is not None else None
    options, weapons = optimizer.weapon_choices(members, scenario, options, seed, fixed_weapons)
    homes = [{location_key(m.name)} | ({'traveler'} if m.name == 'CMC' else set()) for m in members]
    team = set().union(*homes)
    pool = [p for p in inventory(export) if allow_others or not p.location or norm(p.location) in team]
    if len({p.id for p in pool}) != len(pool):
        raise ValueError('Duplicate artifact IDs in the GOOD export.')
    counts = Counter(p.slot for p in pool)
    if any(counts[slot] < len(members) for slot in SLOTS):
        raise ValueError('Not enough artifacts to equip every character with one piece in each slot.')
    worn = []
    for locations in homes:
        by_slot = {}
        for piece in pool:
            if norm(piece.location) in locations:
                by_slot.setdefault(piece.slot, piece)
        worn.append(tuple(by_slot.values()))
    gear = [gear_for(w, row) for w, row in zip(weapons, worn)]
    start = _dps(members, plan, replace(scenario, require_bursts=False), gear)
    # A worn set outside the search pool can be used to report the start
    # score, but must not be accepted as the winning loadout.
    for i, g in enumerate(gear):
        if g.artifact_set and g.artifact_set not in optimizer.allowed_sets(members[i].name, scenario):
            worn[i] = ()
            gear[i] = gear_for(g.weapon, ())
    ctx = _InventoryContext(members, plan, scenario, opening_caps=opening_caps)
    ev = ctx.ev(gear)
    best = _Build(gear, worn, optimizer._score_build(ctx, gear), _burst_failures(ev))
    evaluations = 0
    settled = {}   # member -> the build its last visit could not improve
    # A rotation can favor different gear, so try rotations after every sweep.
    # Converging on gear first settles on pieces that only suit the old one.
    for step in range(MAX_GEAR_SWEEPS if fixed_rotation else passes):
        before = best
        shares = ctx.ev(best.gear).character_damage(best.gear).sum(axis=1)
        for i in sorted(range(len(members)), key=lambda j: -shares[j]):
            if settled.get(i) is best:
                if progress:
                    progress(step, i, best.score[0])
                continue
            search = _Refit(ctx, best, pool)
            legal = [w for w in options[i] if weapon_room(w, search.build.gear, i, scenario)]
            for weapon in search.shortlist(i, legal):
                trial = search.weapon(i, weapon)
                if trial.improves(best):
                    best = trial
            best = search.swaps(i, best)
            if best is search.build:
                settled[i] = best
            evaluations += search.evaluations
            if progress:
                progress(step, i, best.score[0])
        if not fixed_rotation:
            search = _Refit(ctx, best, pool)
            for trial_plan in rotation_trials(members, ctx.plan, openings=True, free_beams=scenario.free_beams):
                trial_ctx = _InventoryContext(members, trial_plan, scenario, opening_caps=opening_caps)
                trial = search.fit(trial_ctx, search.build.gear, search.build.rows)
                trial = search.refund(trial_ctx, trial)
                if trial.improves(best):
                    best, ctx = trial, trial_ctx
            evaluations += search.evaluations
        if best is before:
            break

    _validate_rows(best.rows)
    if set_handoffs and passes > 0:
        search = _Refit(ctx, best, pool)
        best = search.handoffs()
        evaluations += search.evaluations
        _validate_rows(best.rows)
    gear = [gear_for(g.weapon, row) for g, row in zip(best.gear, best.rows)]
    ev = _InventoryContext(members, ctx.plan, scenario, opening_caps=opening_caps).ev(gear)
    if ev.missed_bursts():
        raise ValueError('No inventory fit found for the requested Bursts. Try a less frequent Burst plan or more ER.')
    if error := _favonius_error(ev):
        raise ValueError(f'No inventory fit found. {error}')
    moves = []
    for i, m in enumerate(members):
        for p in sorted(best.rows[i], key=lambda p: SLOTS.index(p.slot)):
            moves.append(dict(character=m.name, slot=p.slot, set=p.set_good, main=p.main, level=p.level, id=p.id,
                              from_=p.location or '(unequipped)', move=norm(p.location) not in homes[i]))
    return dict(start_dps=start, dps=ev.dps(gear), gear=gear, plan=ctx.plan, pieces=moves, evaluations=evaluations)


# Compatibility for callers that search weapons, artifacts and rotation jointly.
# New callers translating a theory build should use gdu.translation.translate_artifacts.
optimise = optimise_joint


def rotation_only(members, plan, scenario, gear, *, energy_search=True):
    """Retune fixed gear, optionally following up with the winning plan's Energy trials."""
    start = _dps(members, plan, scenario, gear)

    def choose(best, best_plan, trials):
        for p in trials:
            d = _dps(members, p, scenario, gear)
            if d > best * 1.0001:
                best, best_plan = d, p
        return best, best_plan

    plans = rotation_trials(members, plan, openings=True, free_beams=scenario.free_beams)
    best, best_plan = choose(start, plan, plans)
    if energy_search:
        tl = FightContext(members, best_plan, scenario).ev(gear).tl
        best, best_plan = choose(best, best_plan, optimizer.energy_trials(best_plan, tl))
    return dict(start_dps=start, dps=best, plan=best_plan)
