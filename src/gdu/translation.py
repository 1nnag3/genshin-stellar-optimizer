"""Translate paid theory builds to distinct GOOD pieces for one or more simultaneous teams.

Read the account model, theory gear and an in-memory GOOD export. Return exact
loadouts and replay scores in memory. No account or result files are written.
"""
from collections import Counter
from dataclasses import dataclass, replace
from itertools import combinations, product

from . import inventory as inv, optimizer as opt, owned
from .account import weapon_copies_available
from .artifact_dp import fixed_set, proxy
from .artifacts import roll_value
from .evaluate import Gear, base_stats
from .rotation import Member, Plan, Scenario, WHEN_AVAILABLE
from .weapons import signature_of

_EPS = 1e-8


@dataclass(frozen=True)
class Requirement:
    name: str
    weapon: str
    artifact_set: str
    base_er: float
    floor: float | None
    opening_cap: float

    @property
    def artifact_er(self):
        return max(0., (self.floor or 1.) - self.base_er)


@dataclass(frozen=True)
class Target:
    """Immutable inputs from a paid theory replay, in FightContext member order."""
    members: tuple
    plan_key: tuple
    scenario: Scenario
    roll_budget: str
    requirements: tuple[Requirement, ...]
    account_key: tuple
    bursts: tuple
    turns: tuple
    flexible_timing: bool = False

    def rotation_error(self, ev):
        """Reject unpaid requests and any deviation from the actions actually taken in theory."""
        misses = ev.counted_misses()
        if misses:
            return f'Unpaid scheduled Bursts {misses}'
        if error := inv._favonius_error(ev):
            return error
        if self.flexible_timing:
            # Bursts cast when ready follow the real pieces' ER, which also shifts later turns.
            order = [name for name, *_ in self.turns]
            actual = [name for name, *_ in _turns(ev.tl)]
            shared = min(len(order), len(actual))
            return None if order[:shared] == actual[:shared] else 'Changed character order'
        bursts = tuple(ev.tl.energy_requests)
        if bursts != self.bursts:
            return f'Changed Burst schedule. Expected {self.bursts}, got {bursts}'
        if _turns(ev.tl) != self.turns:
            return 'Changed character order or field times'
        return None

    @property
    def floors(self):
        return {r.name: r.floor for r in self.requirements if r.floor is not None}

    @property
    def opening_caps(self):
        return {r.name: r.opening_cap for r in self.requirements}

    def context(self):
        """Rebuild the exact rotation with the theory opening policy, including for real gear."""
        if _account_key(self.scenario, self.requirements) != self.account_key:
            raise ValueError('Weapon refinements or talents changed. Re-run theory optimization.')
        return opt.FightContext([Member(*m) for m in self.members], opt.plan_from_key(self.plan_key),
                                self.scenario, self.roll_budget, opening_caps=self.opening_caps)


def _turns(tl):
    return tuple((a['character'], a['cycle'], a['start'], a['end']) for a in tl.actions)


def _account_key(scenario, requirements):
    if not scenario.account:
        return ()
    refs = owned.weapons()
    levels = owned.talents() if scenario.owned_talents else {}
    return tuple((refs.get(r.weapon), tuple(sorted(levels.get(r.name, {}).items()))) for r in requirements)


@owned.search_cache()
def freeze_theory(ctx, gear, *, flexible_timing=False):
    """Derive floors and opening caps from the supplied gear, without repairing any Bursts.

    flexible_timing keeps the character order but lets Bursts land at other times than in theory. Use it for
    plans that Burst when ready.
    """
    if len(gear) != len(ctx.members) or not gear or len(set(ctx.names)) != len(gear):
        raise ValueError('Expected one theory build per distinct team member.')
    if any(g.artifact_stats is not None for g in gear):
        raise ValueError('Expected theory gear before selecting real pieces.')
    sc = replace(ctx.scenario, require_bursts=True)
    ctx = opt.FightContext(ctx.members, ctx.plan, sc, ctx.roll_budget)
    for i, (m, g) in enumerate(zip(ctx.members, gear)):
        if g.weapon not in opt._weapon_pool(sc, m):
            raise ValueError(f'{m.name} cannot use {g.weapon} in this scenario.')
        if not opt.weapon_room(g.weapon, gear, i, sc):
            raise ValueError(f'Not enough copies of {g.weapon} at the simulated refinement.')
        if g.artifact_set not in opt.allowed_sets(m.name, sc):
            raise ValueError(f'{m.name} needs a legal theory artifact set.')
    ev = ctx.ev(gear)
    misses = ev.counted_misses()
    if misses:
        raise ValueError(f'Unpaid scheduled Bursts in theory gear {misses}. Re-run theory optimization.')
    if error := inv._favonius_error(ev):
        raise ValueError(f'{error} Re-run theory optimization.')
    caps = ctx.er_cap(gear)
    floors = opt.energy_requirements(ctx, gear)
    requirements = []
    for name, g in zip(ctx.names, gear):
        bare = base_stats(name, replace(g, artifact_stats={}), ctx.holder, ctx.roll_budget)
        requirements.append(Requirement(name, g.weapon, g.artifact_set, bare['er'], floors.get(name), caps[name]))
    return Target(ctx.cons_key, ctx.plan_key, sc, ctx.roll_budget, tuple(requirements),
                  _account_key(sc, requirements), tuple(ev.tl.energy_requests), _turns(ev.tl), flexible_timing)


class ArtifactInventory:
    """Use the same eligible pieces for feasibility checks, translation and replay."""

    def __init__(self, export, *, leveled_only=False, min_weapon_level=0):
        pool = inv.inventory(export)
        if len(set(p.id for p in pool)) != len(pool):
            raise ValueError('Duplicate artifact IDs in the GOOD export.')
        if leveled_only:
            pool = [p for p in pool if p.level == (16 if p.set_key in inv.FOUR_STAR_SETS else 20)]
        self.pool = tuple(pool)
        self.by_id = {p.id: p for p in pool}
        self.counts = Counter((p.set_key, p.slot) for p in pool)
        self._maxima = {}
        self._refs = owned.weapons()
        self._stock = None
        if 'weapons' in export or min_weapon_level:
            self._stock = owned.copies_from_good(export, min_level=min_weapon_level, refinements=self._refs)

    def max_er(self, key):
        """Highest ER from five real pieces including the requested set's two-piece bonus."""
        if key not in self._maxima:
            table = fixed_set(self.pool, key, {})
            self._maxima[key] = table[0][0] if table else None
        return self._maxima[key]

    def check(self, targets):
        """Report hard shortages. Passing these necessary checks does not guarantee a joint fit."""
        targets = tuple(targets)
        if not targets:
            raise ValueError('At least one frozen theory team is required.')
        needs = [r for target in targets for r in target.requirements]
        if len({r.name for r in needs}) != len(needs):
            raise ValueError('A character cannot play on two simultaneous teams.')
        problems = []
        for target in targets:
            target.context()  # guard against stale account data
        if len({t.scenario.account for t in targets}) > 1:
            raise ValueError('All simultaneous teams must use the same account mode.')
        copies = Counter(r.weapon for r in needs)
        if not targets[0].scenario.account:
            for weapon, count in copies.items():
                if count > 1 and weapon in opt.SINGLE_COPY_WEAPONS:
                    problems.append(f'{weapon} needs {count} copies, found 1')
        else:
            if self._stock is not None and owned.weapons() != self._refs:
                raise ValueError('The weapon inventory changed. Reload the GOOD snapshot.')
            planned = {signature_of(n) for t in targets for n, _, sig in t.members if sig}
            for weapon, count in copies.items():
                available = weapon_copies_available(weapon)
                if self._stock is not None:
                    bought = int(weapon in planned and weapon not in self._refs)
                    available = min(available, self._stock.get(weapon, 0) + bought)
                if available < count:
                    problems.append(f'{weapon} needs {count} eligible copies, found {available}')
        for slot, count in _slot_counts(self.pool).items():
            if count < len(needs):
                problems.append(f'{slot} needs {len(needs)} pieces, found {count}')
        demand = Counter(r.artifact_set for r in needs)
        for key, count in demand.items():
            if key == 'ATK2':
                # Reserve four slots per ordinary set wearer before bounding
                # how many distinct pairs can remain for the ATK2 wearers.
                pairs = 0
                for k in inv.ATK_PAIR_SETS:
                    usable = sum(min(count + demand[k], self.counts[k, s]) for s in inv.SLOTS)
                    pairs += min(count, max(0, usable - 4 * demand[k]) // 2)
                if pairs < 2 * count or self.max_er(key) is None:
                    names = ', '.join(r.name for r in needs if r.artifact_set == key)
                    problems.append(f'ATK2 for {names} requires two distinct 2-piece ATK bonuses per wearer')
                continue
            capacity = sum(min(count, self.counts[key, s]) for s in inv.SLOTS)
            if capacity < 4 * count:
                names = ', '.join(r.name for r in needs if r.artifact_set == key)
                problems.append(f'{key} requires {4 * count} on-set slots for {names}, found {capacity}')
        for r in needs:
            maximum = self.max_er(r.artifact_set)
            if maximum is not None and maximum + _EPS < r.artifact_er:
                problems.append(f'{r.name} on {r.artifact_set} needs {r.floor:.2%} ER, '
                                f'maximum {r.base_er + maximum:.2%}')
        return problems


def _slot_counts(pool):
    counts = Counter(p.slot for p in pool)
    return {s: counts[s] for s in inv.SLOTS}


@dataclass
class Loadout:
    """A complete replay. The gear and pieces follow the sorted member order."""
    plan: Plan
    gear: list[Gear]
    pieces: dict[str, tuple[inv.Piece, ...]]
    er: dict[str, float]
    score: float

    @property
    def ids(self):
        return {n: [p.id for p in row] for n, row in self.pieces.items()}


def _validate(targets, inventory):
    issues = inventory.check(targets)
    if issues:
        raise ValueError('Re-run theory optimization with available gear. ' + '. '.join(issues))


def _fits(r, gear):
    return gear.artifact_set == r.artifact_set and gear.artifact_stats.get('er', 0.) + _EPS >= r.artifact_er


@owned.search_cache()
def replay_artifacts(targets, inventory, ids):
    """Rebuild all pieces by ID and verify the frozen contracts in fresh fight contexts."""
    targets = tuple(targets)
    _validate(targets, inventory)
    return _replay(targets, inventory, ids)


def _replay(targets, inventory, ids):
    if set(ids) != {r.name for t in targets for r in t.requirements}:
        raise ValueError('Provide artifact IDs for exactly the requested characters.')
    used = set()
    teams = []
    for t in targets:
        ctx = t.context()
        gear = []
        pieces = {}
        for r in t.requirements:
            row = ids[r.name]
            if len(row) != 5 or len(set(row)) != 5 or used.intersection(row):
                raise ValueError(f'{r.name} needs five distinct, unshared pieces.')
            used.update(row)
            try:
                ps = tuple(inventory.by_id[pid] for pid in row)
            except KeyError as exc:
                raise ValueError(f'{r.name} has an ineligible artifact {exc}') from exc
            if {p.slot for p in ps} != set(inv.SLOTS):
                raise ValueError(f'{r.name} needs one piece in every slot.')
            g = inv.gear_for(r.weapon, ps)
            if not _fits(r, g):
                raise ValueError(f'{r.name} fails the frozen {r.artifact_set} set or ER requirement.')
            pieces[r.name] = ps
            gear.append(g)
        ev = ctx.ev(gear)
        error = t.rotation_error(ev)
        if error:
            raise ValueError(error)
        teams.append(Loadout(ctx.plan, gear, pieces, dict(ev.tl.er_profile), ev.dps(gear)))
    return tuple(teams)


def _seed_choices(pool, r, flexible, fav_er):
    """Try a useful ER-compliant row first, then free contested pieces on backtracking."""
    weights = {k: 1. / roll_value(k) for k in ('cr', 'cd', 'atk_pct', 'em')}
    if r.weapon.startswith('Favonius'):
        weights['cr'] *= 3.
    if flexible:
        weights['er'] = 1. / roll_value('er')

    table = fixed_set(pool, r.artifact_set, weights)
    first = inv._at_er(table, r.artifact_er)
    if not first:
        return
    yield first
    # These are alternatives for a failing starting assignment. The caller
    # populates fav_er from each failed replay before resuming this generator.
    seen = {first}
    if r.weapon.startswith('Favonius'):
        cr = inv._at_er(fixed_set(pool, r.artifact_set, {'cr': 1.}), r.artifact_er)
        if cr and cr not in seen:
            seen.add(cr)
            yield cr
    if r.name in fav_er:
        target = max(r.artifact_er, fav_er[r.name] - r.base_er)
        for row in (inv._at_er(table, target), table[0][2]):
            if row and row not in seen:
                seen.add(row)
                yield row
    for piece in first:
        free = [p for p in pool if p.id != piece.id]
        row = inv._at_er(fixed_set(free, r.artifact_set, weights), r.artifact_er)
        if row and row not in seen:
            seen.add(row)
            yield row


def _seed_rows(targets, pool):
    """Bound initialization work. A failed heuristic search is distinct from a proven shortage."""
    order = sorted((r for t in targets for r in t.requirements), key=lambda r: -r.artifact_er)
    flexible = {n for t in targets for n, every in opt.plan_from_key(t.plan_key).q_every.items()
                if every == WHEN_AVAILABLE}
    rows = {}
    # Check each room as soon as its last wearer has a row. Never score an
    # unpaid or shifted rotation, including during initialization.
    position = {r.name: i for i, r in enumerate(order)}
    completed = {max(position[r.name] for r in t.requirements): (t, t.context()) for t in targets}

    fav_er = {}
    fav_error = None

    def valid(index):
        nonlocal fav_error
        if index not in completed:
            return True
        target, ctx = completed[index]
        gear = [inv.gear_for(r.weapon, rows[r.name]) for r in target.requirements]
        ev = ctx.ev(gear)
        if target.rotation_error(ev) is None:
            return True
        # A missing proc can drop the cast entirely, leaving no realized
        # window to inspect. Offer that consumer maximum ER on backtracking.
        for _, name in ev.counted_misses():
            fav_er.setdefault(name, 0.)
        if failed := ev.unreliable_favonius():
            fav_error = inv._favonius_error(ev)
            for window in failed:
                n = window.character
                fav_er[n] = max(fav_er.get(n, 0.), window.er_without_fav)
        return False

    # Bound the number of rows tried, including dead ends where the next holder has no fit.
    remaining = 32 * len(order)

    def assign(index, free):
        nonlocal remaining
        if index == len(order):
            return True
        r = order[index]
        for row in _seed_choices(free, r, r.name in flexible, fav_er):
            remaining -= 1
            rows[r.name] = row
            used = {p.id for p in row}
            if valid(index) and assign(index + 1, [p for p in free if p.id not in used]):
                return True
            if remaining <= 0:
                break
        return False

    if not assign(0, pool):
        reason = 'Bounded search found no disjoint starting loadouts for the frozen sets, ER floors and cast schedule.'
        if fav_error:
            reason += f' One attempted assignment failed. {fav_error}'
        raise ValueError(reason)
    return rows


def _options(room, i, free, width, proposals):
    r = room.target.requirements[i]
    weights, rank = proxy(room.ctx, room.gear, i)
    frontier = fixed_set(free, r.artifact_set, weights, width, rank)
    paid = [x for x in frontier if x[0] + _EPS >= r.artifact_er]
    choices = {}
    # Keep a high-ER consumer alternative even when the deterministic floor
    # was already met. Its extra ER can free the holder to trade CR for damage.
    relies_on_fav = (room.ctx.scenario.min_fav_probability > 0 and
                     any(w.character == r.name for w in room.ctx.ev(room.gear).favonius_windows()))
    if paid and (room.ctx.plan.q_every.get(r.name) == WHEN_AVAILABLE or relies_on_fav):
        choices[max(paid, key=lambda x: x[0])[2]] = None
    for _, _, row in sorted(paid, key=lambda x: -x[1])[:proposals]:
        choices[row] = None
    if r.weapon.startswith('Favonius'):
        row = inv._at_er(fixed_set(free, r.artifact_set, {'cr': 1.}), r.artifact_er)
        if row:
            choices[row] = None
    choices.pop(room.rows[i], None)
    return choices


def _boss_hp(key):
    if not key:
        return 1.
    from . import bosses, stygian
    return bosses.BOSSES[key].hp if key in bosses.BOSSES else stygian.HP[key]


class _Room:
    def __init__(self, target, rows):
        self.target = target
        self.ctx = target.context()
        self.rows = [rows[n] for n in self.ctx.names]
        self.gear = [inv.gear_for(r.weapon, row) for r, row in zip(target.requirements, self.rows)]
        if error := target.rotation_error(self.ctx.ev(self.gear)):
            raise ValueError(error)
        self.score = opt._score_build(self.ctx, self.gear)
        self.hp = _boss_hp(target.scenario.boss)
        damage = self.ctx.ev(self.gear).character_damage(self.gear).sum(axis=1)
        self.order = sorted(range(len(self.gear)), key=lambda i: -damage[i])
        self.evaluations = 0

    def trial(self, updates):
        gear = list(self.gear)
        for i, row in updates.items():
            r = self.target.requirements[i]
            gear[i] = inv.gear_for(r.weapon, row)
            if not _fits(r, gear[i]):
                return None
        self.evaluations += 1
        if self.target.rotation_error(self.ctx.ev(gear)):
            return None
        return opt._score_build(self.ctx, gear), gear

    def accept(self, trial, updates):
        self.score, self.gear = trial
        for i, row in updates.items():
            self.rows[i] = row


def _joint_rank(rooms, trials):
    """Maximize the slower clear first. Normalize boss DPS by HP to compare different bosses."""
    rates = []
    tiebreak = 0.
    for room in rooms:
        score = trials[room][0] if room in trials else room.score
        rates.append(score[0] / room.hp)
        tiebreak += score[1]
    return min(rates), sum(rates), tiebreak


def _exchange(rooms):
    """Try simultaneous same-slot exchanges, including pieces held by the other team."""
    holders = [(room, i) for room in rooms for i in range(len(room.rows))]
    changed = 0
    best = _joint_rank(rooms, {})
    for (a, i), (b, j) in combinations(holders, 2):
        for slot in range(len(inv.SLOTS)):
            left, right = list(a.rows[i]), list(b.rows[j])
            left[slot], right[slot] = right[slot], left[slot]
            updates = {a: {i: tuple(left)}}
            updates.setdefault(b, {})[j] = tuple(right)
            trials = {room: room.trial(rows) for room, rows in updates.items()}
            if any(t is None or t[0][0] <= 0 for t in trials.values()):
                continue
            rank = _joint_rank(rooms, trials)
            if rank > best:
                for room, trial in trials.items():
                    room.accept(trial, updates[room])
                best = rank
                changed += 1
    return changed


@dataclass
class Translation:
    teams: tuple[Loadout, ...]
    sweeps: int
    exchanges: int
    evaluations: int
    converged: bool


@owned.search_cache()
def translate_artifacts(targets, inventory, *, width=16, proposals=6, max_sweeps=6, exchanges=True):
    """Fit real pieces only. Pass a sequence of Target objects and one shared ArtifactInventory.

    Each sweep re-estimates stat weights from the latest gear and replays up to
    'proposals' leading candidates plus high-ER and Favonius options. At a local
    optimum, also try exchanging occupied pieces. A failed search never adjusts
    the rotation, Burst policy, weapons, chosen sets or ER floors.
    """
    if max_sweeps < 1 or proposals < 1:
        raise ValueError('At least one sweep and one proposal are required.')
    targets = tuple(targets)
    _validate(targets, inventory)
    rows = _seed_rows(targets, inventory.pool)
    rooms = [_Room(t, rows) for t in targets]
    swaps = 0
    for sweep in range(1, max_sweeps + 1):
        changed = False
        for room in rooms:
            for i in room.order:
                busy = {p.id for other in rooms for j, row in enumerate(other.rows)
                        if other is not room or i != j for p in row}
                free = [p for p in inventory.pool if p.id not in busy]
                for row in _options(room, i, free, width, proposals):
                    trial = room.trial({i: row})
                    if trial is not None and trial[0] > room.score:
                        room.accept(trial, {i: row})
                        changed = True
        if exchanges and (not changed or sweep == max_sweeps):
            moved = _exchange(rooms)
            swaps += moved
            changed |= bool(moved)
        if not changed:
            break
    ids = {name: [p.id for p in row] for room in rooms for name, row in zip(room.ctx.names, room.rows)}
    teams = _replay(targets, inventory, ids)
    return Translation(teams, sweep, swaps, sum(room.evaluations for room in rooms), not changed)


def stocked_sets(names, scenario, inventory):
    """Allowed artifact sets each character could wear from this inventory (four or more slots owned)."""
    out = {}
    for name in names:
        owned_sets = []
        for key in opt.allowed_sets(name, scenario):
            if key == 'ATK2':
                usable = inventory.max_er(key) is not None
            else:
                usable = sum(inventory.counts[key, s] > 0 for s in inv.SLOTS) >= 4
            if usable:
                owned_sets.append(key)
        if not owned_sets:
            raise ValueError(f'{name} has no usable four-piece artifact set in this export.')
        out[name] = owned_sets
    return out


def _worn(name, inventory):
    """The pieces this character wears in the export, by slot."""
    homes = {inv.location_key(name)} | ({'traveler'} if name == 'CMC' else set())
    slots = {}
    for piece in inventory.pool:
        if inv.norm(piece.location) in homes:
            slots.setdefault(piece.slot, piece)
    return slots


def _worn_target(ctx, inventory, weapons):
    """Freeze the weapons and sets already worn, or None when they can't support this rotation."""
    gear = []
    for name, weapon, g in zip(ctx.names, weapons, opt.initial_gear(ctx)):
        pieces = tuple(_worn(name, inventory).values())
        if weapon is None or len(pieces) != len(inv.SLOTS):
            return None
        key = inv.gear_for(weapon, pieces).artifact_set
        if key not in opt.allowed_sets(name, ctx.scenario):
            return None  # Mixed pieces, or a set the theory search leaves out.
        gear.append(replace(g, weapon=weapon, artifact_set=key))
    try:
        return freeze_theory(ctx, opt._rebalance(ctx, gear), flexible_timing=True)
    except ValueError:
        return None


@owned.search_cache()
def optimise_from_theory(teams, scenario, export, *, worn_weapons=None, fixed_weapons=None):
    """Search theory gear on fixed rotations, then fit real pieces to all teams together.

    teams holds (members, plan) pairs whose Bursts are cast when ready. The theory step picks weapons and sets, limited
    to sets with real pieces. A team's worn weapons and sets compete with its theory picks. Every combination is fitted
    with each piece used once, and the one with the best weakest team wins, then the best total.

    worn_weapons maps characters to the weapon they hold now. fixed_weapons optionally pins selected characters to a
    specific weapon across both theory search and the worn comparison. Returns one dict per team like
    inventory.optimise_joint. Raises ValueError if no real loadout supports any combination.
    """
    worn_weapons = worn_weapons or {}
    fixed_weapons = dict(fixed_weapons or {})
    scenario = replace(scenario, require_bursts=True)
    stock = ArtifactInventory(export)
    contexts = [opt.FightContext(members, plan, scenario) for members, plan in teams]
    all_names = {name for ctx in contexts for name in ctx.names}
    unknown = set(fixed_weapons) - all_names
    if unknown:
        raise ValueError(f'fixed_weapons mentions characters not on any team: {", ".join(sorted(unknown))}')
    locked_counts = Counter(fixed_weapons.values())
    for weapon, count in locked_counts.items():
        if count > weapon_copies_available(weapon):
            raise ValueError(f'Not enough copies of {weapon} for all locked holders ({count} requested).')
    options = []
    picked = Counter()
    for idx, ctx in enumerate(contexts):
        team_locks = {name: fixed_weapons[name] for name in ctx.names if name in fixed_weapons}
        # Reserve weapons locked onto later teams so earlier teams do not consume their copies.
        later_names = {name for other in contexts[idx + 1:] for name in other.names}
        future_locks = Counter(w for n, w in fixed_weapons.items() if n in later_names)
        reserved = picked + future_locks
        taken = tuple(w for w, n in reserved.items() if n >= weapon_copies_available(w) and w not in team_locks.values())
        limited = opt.FightContext(ctx.members, ctx.plan, replace(scenario, banned_weapons=(*scenario.banned_weapons, *taken)))
        gear = opt.initial_gear(limited)
        opt.search_gear(limited, gear, fixed_weapons=team_locks or None, set_options=stocked_sets(ctx.names, scenario, stock))
        picked.update(g.weapon for g in gear)
        worn_list = [team_locks.get(n, worn_weapons.get(n)) for n in ctx.names]
        found = [_worn_target(ctx, stock, worn_list)]
        try:
            found.append(freeze_theory(ctx, gear, flexible_timing=True))
        except ValueError:
            pass
        options.append([target for target in found if target is not None])
    best = None
    error = 'No theory build pays for its Bursts on this rotation.'
    def rank(fitted):
        scores = [team.score for team in fitted.teams]
        return min(scores), sum(scores)

    # Trading pieces between characters needs many replays, so only the best combination does it.
    for targets in product(*options):
        try:
            fitted = translate_artifacts(targets, stock, exchanges=False)
        except ValueError as problem:
            error = str(problem)
            continue
        if best is None or rank(fitted) > rank(best[0]):
            best = fitted, targets
    if best is None:
        raise ValueError(error)
    traded = translate_artifacts(best[1], stock)
    fitted = max(best[0], traded, key=rank)
    out = []
    for ctx, team in zip(contexts, fitted.teams):
        moves = []
        now = []
        for name, g in zip(ctx.names, team.gear):
            worn = _worn(name, stock)
            now.append(inv.gear_for(worn_weapons.get(name) or g.weapon, tuple(worn.values())))
            for p in sorted(team.pieces[name], key=lambda p: inv.SLOTS.index(p.slot)):
                moves.append(dict(character=name, slot=p.slot, set=p.set_good, main=p.main, level=p.level, id=p.id,
                                  from_=p.location or '(unequipped)', move=worn.get(p.slot) != p))
        start = opt.FightContext(ctx.members, ctx.plan, replace(scenario, require_bursts=False)).dps(now)
        out.append(dict(start_dps=start, dps=team.score, gear=team.gear, plan=team.plan, pieces=moves,
                        evaluations=fitted.evaluations))
    return out
