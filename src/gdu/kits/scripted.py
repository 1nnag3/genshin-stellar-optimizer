"""One kit that plays any character whose data file has a "script" block (data/unified/characters/*.json).

A character is described with actions, triggers and buffs instead of code. Characters who are not in the team are never
looked at, so a longer roster does not slow a fight down.

script keys
  role      "carry" holds the field in the standard rotation, "driver" does so when the team has no carry, "support" never does.
  rank      Place in the turn order (low goes first).
  field_s   How long a carry stays on field.
  turn      Steps for each visit, in order. A step is an action name or {"do": name, "if": condition, "times": n}.
  carry_turn  Used instead of turn when the character holds the field.
  loop      Steps a carry repeats until field_s is over. Skill and Burst steps are skipped while they are not ready.
  finish    Steps after the loop, before the character leaves the field.
  stay      Condition a carry needs to keep going. The visit ends when it stops being true.
  protects  true for a healer or shielder good enough to be a team's only one.
  priority  Which carry takes the field when a team has several (default 5, highest first).
  free_cons The constellation the character has at no cost in Generic mode. Left out for limited five-stars.
  heals     "party" when the character's healing reaches everyone. Otherwise it reaches the active character.
  actions   name -> action.
  on        Triggers.
  buffs     Read by gdu.kit_buffs after the fight, never here.
  nightsoul true for a character with Nightsoul's Blessing. The state itself is a window called "nightsoul".
  lunar     Which reactions the character turns into Lunar ones: charged, bloom, crystallize.
  moonsign  true for a character with a Moonsign.
  bountiful The window during which Bloom makes Nilou's Bountiful Cores.
  withholds_cores  The window during which Bloom makes no Dendro Cores (Nefer's Seeds of Deceit).
  icds      tag -> [hits, seconds] for elemental application sequences other than 3 hits / 2.5 s.

An action has "s" (seconds until the next action) and "do" (effects). "ability" is "skill" or "burst" when it is a cast with a
cooldown. "cd" is its cooldown ("cd_if": [{"if", "cd"}] and "cd_cons" change it), "charges" the number of uses, and "wait" how long a
turn waits for it. "burst_cost" makes the action a cheaper Burst: it is cast only while the window "needs" is open and that much
Energy is there, and keeps the rest. "resets" clears a cooldown. "cd_key" keeps a separate cooldown, for a Hold version.

An effect has exactly one of
  hit        Talent multiplier key, or a list of keys that all land together. See below.
  open       Opens a window (a named state) for "s" seconds. "close" ends one.
  count      Adds "add" (default 1) to a counter, up to "max". "add_per_cost" adds a share of the triggering character's Burst cost.
             "clear" sets a counter to zero. "move" empties one counter "into" another. "scale" multiplies one "by" a number.
  cast       Counts as another cast of "skill" or "burst", for gear that reacts to casts.
  hasten     Shortens a cooldown "by" seconds. Without "by" the cooldown ends.
  harmony    One Moondrift Harmony shared by the party's Hydro and Geo characters.
  burst_cores  Every Dendro Core on the ground bursts.
  remove_cores  Every Dendro Core on the ground disappears without damage.
  particles  Elemental particles made.
  energy     Flat Energy for "to": self, party, others, active or a list of elements. "er_x" adds that share per 100% ER above 100%.
  heal       The character heals (for gear that reacts to healing).
  hp         Changes the character's own HP by this share of Max HP. A loss stops at "floor".
  bond       The character's Bond of Life grows (1) or shrinks (-1), for gear that reacts to it. A counter named "bond" is its size.
  do         Runs another action's effects.
and may have
  at, every, times   When it happens after the action starts, and how often. times "pattern" follows the trigger's pattern.
  renew              A newer use of the action cancels what is left of this one.
  cons, below        Only from, or only under, this constellation.
  if                 Condition checked when it happens: a window, "!window", "counter>=3", "energy>=20", "onfield", "offfield",
                     "any:window" (any scripted character's window), "geo>=2" (party members of an element), "phec>=2" (Pyro, Hydro,
                     Electro and Cryo members), "phec_types>=2" (their different elements), "phec_same>=2" (most of one of them),
                     "hexerei" (two Hexerei characters), "ascendant" (two Moonsign characters),
                     "enemy_burning", or a list. Windows and counters of the whole team start with "team:": team:cloud, team:moondrift,
                     team:burning, team:shield, team:dew>=1 (see gdu.mixed_reactions).

A hit may also have u (gauge, 0 for no application), icd (application tag, none means every hit applies), type (normal,
charged, plunge), group (na, skill, burst, none), el (element, "phys", "absorb" for the first element it touches, or "phec1"
to "phec3" for the element of the party's first to third Pyro, Hydro, Electro or Cryo member, "phec_top" for the first of
those elements the party has, in that order), as ("active": the character on field deals the hit with their own stats and element), infuse
({"if": condition, "el": element}), x (multiplier), dmg (DMG Bonus of this hit alone), x_per and dmg_per ([counter, share]: grow with a counter), plus (rows of [key, counter, constellation]: adds
key times the counter), lunar (charged, bloom or crystallize: the hit counts as damage of that Lunar reaction), n and gap (repeated hits), snap (true: keeps the character's stats from the first such hit of this cast), input ("normal": the hit comes from pressing Normal
Attack although it is not Normal Attack damage), label.

A trigger has "on" (normal, charged, plunge, na, skill, burst, hit, reaction, particle, heal, skill_cast, burst_cast,
nightsoul_burst, core_hit, burning_hit, lunar_hit, harmony), "by"
(self, active, others, party; default active), "if", "icd" seconds ("icd_if": [{"if", "icd"}] changes it), "reactions" (prefixes), "els" (elements of the hit),
"nightsoul": true (only Nightsoul-aligned hits), "pressed": true (also Burst hits that come from pressing Normal Attack, see "input"),
"pattern" (values used in turn), "cons", "below" and "do" (effects).
"""
from __future__ import annotations

import re

from ..constants import *
from ..data import has_nightsoul, scripted_names
from ..kit_buffs import party_count
from ..mixed_reactions import HARMONY, LUNAR_CODE
from ..reactions import ICD

ELEMENT_CODE = {label.lower(): code for code, label in ELEMENT_NAMES.items()} | {'phys': NEUTRAL}
ABSORBABLE = ('pyro', 'hydro', 'electro', 'cryo')
# Damage added by a constellation has a key such as c6_shade.
EXTRA_HIT = re.compile(r'c\d_')
COUNTER = re.compile(r'((?:team:)?\w+)(>=|<)([\d.]+)$')
LONG_AGO = -1e9
# A skill that is this close to ready is worth waiting for in the character's turn (assumed).
DEFAULT_WAIT_S = 3.
IDLE_STEP_S = .2
# Assumed Nightsoul points spent over each Nightsoul window, for Natlan scripts that do not decrement an "ns" counter.
# Each entry is (points, number of steps, seconds between steps). None of these were measured.
# Xilonen consumes 90 on her two Blade Roller hits (matching gdu.teams.supports); others spend their skill/burst Nightsoul pool.
NIGHTSOUL_WINDOW_SPEND = {
    ('Iansan', 'skill'): (10., 1, 0.),
    ('Iansan', 'burst'): (54., 12, 1.),
    ('Traveler Pyro', 'skill'): (42., 6, 1.),
    ('Traveler Pyro', 'burst'): (28., 4, 1.),
    ('Kachina', 'skill'): (60., 12, 1.),
    ('Mualani', 'skill'): (60., 8, 1.),
    ('Chasca', 'skill'): (80., 10, 1.),
    ('Kinich', 'skill'): (60., 10, 1.),
    ('Ifa', 'skill'): (80., 10, 1.),
}


def place_of(name, key):
    """Where a window or counter is kept. "team:dew" belongs to the whole team."""
    return tuple(key.split(':')) if key.startswith('team:') else (name, key)


def _uses_energy_state(kit) -> bool:
    """Whether this script reads Energy directly, has a cheaper Burst, or scales flat Energy by ER."""
    if kit.get('er_sensitive'):
        return True

    def cond_reads_energy(cond):
        parts = cond if isinstance(cond, list) else [cond]
        return any(part.lstrip('!').startswith(('energy>=', 'energy<')) for part in parts)

    for action in kit.get('actions', {}).values():
        if 'burst_cost' in action:
            return True
        if any(cond_reads_energy(ch['if']) for ch in action.get('cd_if', ())):
            return True
        for effect in action.get('do', ()):
            if 'er_x' in effect or ('if' in effect and cond_reads_energy(effect['if'])):
                return True
    for trigger in kit.get('on', ()):
        if 'if' in trigger and cond_reads_energy(trigger['if']):
            return True
        for effect in trigger.get('do', ()):
            if 'er_x' in effect or ('if' in effect and cond_reads_energy(effect['if'])):
                return True
    return False


class ScriptedActions:
    def script_init(self):
        names = [n for n in self.names if n in scripted_names()]
        self.script = {n: self.cfg[n]['script'] for n in names}
        self.script_until = {}
        self.script_counts = {}
        self.script_absorbed = {}
        self.script_started = {}
        self.script_charges = {}
        self.script_pattern = {}
        self.script_phec = [ELEMENT_NAMES[ELEMENT[n]].lower() for n in self.names if ELEMENT_NAMES[ELEMENT[n]].lower() in ABSORBABLE]
        self.script_party = {key: party_count(self.names, key) for key in (*ELEMENT_CODE, 'phec', 'phec_types', 'phec_same', 'hexerei')}
        self.script_triggers = []
        self.tl.bond_changes = {}
        self.tl.bond_gains = {}
        self.tl.bond_levels = {}
        for n, kit in self.script.items():
            cons = self.members[n].cons
            for tag, (hits, seconds) in kit.get('icds', {}).items():
                self.icd[f'{n}_{tag}'] = ICD(hits, seconds)
            for k, trigger in enumerate(kit.get('on', ())):
                if self.script_allowed(trigger, cons):
                    self.script_triggers.append((n, k, trigger))
            if _uses_energy_state(kit):
                self.tl.er_replayable = False

    @staticmethod
    def script_allowed(entry, cons):
        return entry.get('cons', 0) <= cons < entry.get('below', 7)

    # ---- turns ---------------------------------------------------------------
    def scripted_turn(self, name, t, cycle):
        kit = self.script[name]
        start = t
        carry = self.plan.carry_mode == name
        for step in kit.get('carry_turn', kit['turn']) if carry else kit['turn']:
            t = self.script_step(name, step, t, cycle, wait=True)
        if not carry:
            return t
        end = min(start + self.plan.carry_field_s, self.tl.fight)
        while t < end - 1e-9:
            before = t
            if 'stay' in kit:
                self.drive(t)
                if not self.script_true(name, kit['stay'], t):
                    break
            for step in kit.get('loop', ('normal',)):
                t = self.script_step(name, step, t, cycle, wait=False)
                if t >= end:
                    break
            if t <= before + 1e-9:
                t += IDLE_STEP_S
        for step in kit.get('finish', ()):
            t = self.script_step(name, step, t, cycle, wait=True)
        return t

    def script_step(self, name, step, t, cycle, wait):
        step = {'do': step} if isinstance(step, str) else step
        if not self.script_allowed(step, self.members[name].cons):
            return t
        if 'if' in step:
            self.drive(t)
            if not self.script_true(name, step['if'], t):
                return t
        for _ in range(step.get('times', 1)):
            t = self.script_action(name, step['do'], t, cycle, wait)
        return t

    def script_wait_aura(self, t, wanted, maximum=1.2):
        """Wait briefly for an off-field teammate to apply one of the wanted auras before acting."""
        targets = (wanted,) if isinstance(wanted, str) else tuple(wanted)
        if not any(ELEMENT[n] in (ELEMENT_CODE[e] for e in targets) for n in self.names):
            return t
        end = min(self.tl.fight - 1e-6, t + maximum)
        self.drive(t)
        self.aura._decay(t)
        has_it = (any(e in self.aura.gauges for e in targets) if self.mixed else self.aura.element in targets)
        while not has_it and self.heap and self.heap[0][0] <= end:
            nxt = self.heap[0][0]
            self.drive(nxt + 1e-9)
            t = max(t, nxt, self.now)
            self.aura._decay(t)
            has_it = (any(e in self.aura.gauges for e in targets) if self.mixed else self.aura.element in targets)
        return max(t, self.now)

    def script_action(self, name, key, t, cycle, wait):
        """Perform one action at t if it is available. Returns when the character is free again."""
        action = self.script[name]['actions'][key]
        if 'wait_aura' in action and t < self.tl.fight:
            t = self.script_wait_aura(t, action['wait_aura'], action.get('wait_aura_max', 1.2))
        ability = action.get('ability')
        if 'burst_cost' in action:
            self.drive(t)
            if not self.q_this_cycle(name, cycle) or not self.script_true(name, action['needs'], t):
                return t
            if not self.short_burst(name, t, action['burst_cost']):
                return t
        elif ability == 'burst':
            if not self.q_this_cycle(name, cycle):
                return t
            if not wait:
                self.drive(t)
                if self.wait_ready(name, 'burst', t) > t or not self.can_afford(name):
                    return t
            when = self.try_burst(name, t)
            if when is None:
                return t
            t = when
        elif ability:
            cd_key = action.get('cd_key', ability)
            self.drive(t)
            ready = self.wait_ready(name, cd_key, t)
            if ready > t + (action.get('wait', DEFAULT_WAIT_S) if wait else 1e-9):
                return t
            t = ready
            if t >= self.tl.fight:
                return t
            self.cast(name, ability, t)
            self.script_cooldown(name, cd_key, t, action)
        if 'resets' in action and self.members[name].cons >= action.get('resets_cons', 0):
            self.cooldown_ready[(name, action['resets'])] = t
            self.script_charges.pop((name, action['resets']), None)
        self.script_run(name, action['do'], t, key)
        t_end = t + action['s'] * self.ts
        if (ability == 'skill' and action.get('charges', 1) == 1
                and not getattr(self, '_in_sac_recast', False)
                and self.effects.get(self.weapon.get(name), {}).get('sacrificial')):
            self.drive(t_end)
            if t_end < self.tl.fight and self.cooldown_ready.get((name, cd_key), 1e9) <= t_end + 1e-9:
                self._in_sac_recast = True
                try:
                    t_end = self.script_action(name, key, t_end, cycle, wait=False)
                finally:
                    self._in_sac_recast = False
        return t_end

    def script_cooldown(self, name, ability, t, action):
        cons = self.members[name].cons
        cd = action['cd']
        charges = action.get('charges', 1)
        for change in action.get('cd_cons', ()):
            if cons >= change['cons']:
                cd = change.get('cd', cd)
                charges = change.get('charges', charges)
        for change in action.get('cd_if', ()):
            if self.script_true(name, change['if'], t):
                cd = change['cd']
        if charges == 1:
            self.set_cd(name, ability, t, cd)
            return
        # Uses recharge one after another.
        ready = self.script_charges.setdefault((name, ability), [LONG_AGO] * charges)
        ready.sort()
        ready[0] = max(t, ready[-1]) + cd
        self.set_cd(name, ability, t, max(0., min(ready) - t))

    # ---- effects -------------------------------------------------------------
    def script_run(self, name, effects, start, key, pattern=1, source=None):
        """Schedule a list of effects counted from start."""
        cons = self.members[name].cons
        self.script_started[(name, key)] = start
        for effect in effects:
            if not self.script_allowed(effect, cons):
                continue
            times = effect.get('times', 1)
            if times == 'pattern':
                times = pattern
            for k in range(times):
                at = start + (effect.get('at', 0.) + k * effect.get('every', 0.)) * self.ts
                if at < self.tl.fight:
                    self.push(at, self.script_effect, name, effect, start, key, source)

    def script_effect(self, name, effect, start, key, source=None):
        t = self.now
        if effect.get('renew') and self.script_started[(name, key)] > start:
            return
        if 'if' in effect and not self.script_true(name, effect['if'], t):
            return
        if 'hit' in effect:
            self.script_hit(name, effect, start, key)
        elif 'open' in effect:
            self.script_open(name, effect['open'], t, effect['s'], key)
        elif 'close' in effect:
            self.script_close(name, effect['close'], t, key)
        elif 'count' in effect:
            place = place_of(name, effect['count'])
            before = self.script_counts.get(place, 0.)
            add = effect.get('add', 1)
            if 'add_per_cost' in effect:
                add = effect['add_per_cost'] * self.cfg[source]['energy_cost']
            value = before + add
            after = max(0., min(effect.get('max', 1e9), value))
            self.script_counts[place] = after
            if effect['count'] == 'ns':
                if after < before - 1e-9:
                    spent = before - after
                    self.tl.nightsoul_consume.setdefault(name, []).append(t)
                    if 'Mavuika' in self.members:
                        self.mavuika_add_spirit(spent, t)
                elif name == 'Citlali' and self.members[name].cons >= 6 and add > 0:
                    # C6 Citlali immediately consumes gained Nightsoul points (matches gdu.teams.supports).
                    self.tl.nightsoul_consume.setdefault(name, []).append(t)
                    if 'Mavuika' in self.members:
                        self.mavuika_add_spirit(add, t)
        elif 'clear' in effect:
            place = place_of(name, effect['clear'])
            before = self.script_counts.get(place, 0.)
            self.script_counts[place] = 0.
            if effect['clear'] == 'ns' and before > 1e-9:
                self.tl.nightsoul_consume.setdefault(name, []).append(t)
                if 'Mavuika' in self.members:
                    self.mavuika_add_spirit(before, t)
        elif 'move' in effect:
            self.script_counts[name, effect['into']] = self.script_counts.pop(place_of(name, effect['move']), 0.)
        elif 'scale' in effect:
            place = name, effect['scale']
            self.script_counts[place] = self.script_counts.get(place, 0.) * effect['by']
        elif 'harmony' in effect:
            if self.mixed:
                self.lunar_hit('Moondrift Harmony', GEO, HARMONY, 'crystallize', {n for n in self.names if ELEMENT[n] in (GEO, HYDRO)})
                self.script_event('harmony', name)
        elif 'burst_cores' in effect:
            if self.mixed:
                self.burst_cores()
        elif 'remove_cores' in effect:
            if self.mixed:
                self.remove_cores()
        elif 'cast' in effect:
            self.cast(name, effect['cast'], t)
        elif 'hasten' in effect:
            place = name, effect['hasten']
            by = effect.get('by')
            if place in self.script_charges:
                if by is None:
                    self.script_charges.pop(place, None)
                    if place in self.cooldown_ready:
                        self.cooldown_ready[place] = t
                else:
                    self.script_charges[place] = [x - by for x in self.script_charges[place]]
                    self.cooldown_ready[place] = min(self.script_charges[place])
            elif place in self.cooldown_ready:
                self.cooldown_ready[place] -= 1e3 if by is None else by
        elif 'particles' in effect:
            element = ELEMENT_CODE[effect['el']] if 'el' in effect else ELEMENT[name]
            self.emit_particle(t, name, element, effect['particles'])
        elif 'energy' in effect:
            self.script_energy(name, effect, t)
        elif 'heal' in effect:
            self.cast(name, 'heal', t)
            self.script_event('heal', name)
        elif 'hp' in effect:
            left = self.party_hp.get(name, 1.)
            self.change_party_hp(name, max(effect['hp'], min(0., effect.get('floor', 0.) - left)), t, healer=name if effect['hp'] > 0 else None)
        elif 'bond' in effect:
            self.tl.bond_changes.setdefault(name, []).append(t)
            if effect['bond'] > 0:
                self.tl.bond_gains.setdefault(name, []).append(t)
        elif 'do' in effect:
            self.script_run(name, self.script[name]['actions'][effect['do']]['do'], t, effect['do'])
        else:
            raise ValueError(f'{name}: unknown effect {effect}')
        if effect.get('count', effect.get('scale', effect.get('clear'))) == 'bond':
            self.tl.bond_levels.setdefault(name, []).append((t, self.script_counts.get((name, 'bond'), 0.)))

    def script_energy(self, name, effect, t):
        amount = effect['energy']
        if 'er_x' in effect and self.er:
            amount *= 1. + effect['er_x'] * max(0., self.er[name] - 1.)
        if 'per' in effect:
            amount *= self.script_counts.get((name, effect['per']), 0.)
        to = effect.get('to', 'self')
        if isinstance(to, list):
            targets = [n for n in self.names if ELEMENT[n] in [ELEMENT_CODE[e] for e in to]]
        else:
            targets = {'self': [name], 'party': self.names, 'others': [n for n in self.names if n != name],
                       'active': [self.active_char(t)]}[to]
        for target in targets:
            if target is not None:
                self.add_flat(t, target, amount, f'{name} kit')

    def script_open(self, name, window, t, seconds, key=''):
        self.script_until[name, window] = t + seconds
        self.tl.windows.setdefault((name, window), []).append((t, t + seconds))
        if window == 'shield':
            self.passive_event(name, 'shield')
        if window == 'nightsoul':
            self.tl.nightsoul_windows[name] = self.tl.windows[name, window]
            spec = NIGHTSOUL_WINDOW_SPEND.get((name, key))
            if spec and 'Mavuika' in self.members:
                total, ticks, gap = spec
                per = total / ticks
                for k in range(ticks):
                    at = t + (k + 1) * gap if gap else t
                    if at < self.tl.fight:
                        self.push(at, self.mavuika_add_spirit, per, at)

    def script_close(self, name, window, t, key=''):
        if self.script_until.get((name, window), LONG_AGO) > t:
            self.script_until[name, window] = t
            start, _ = self.tl.windows[name, window][-1]
            self.tl.windows[name, window][-1] = (start, t)
            if window == 'nightsoul' and name == 'Xilonen' and key == 'rollers' and 'Mavuika' in self.members:
                self.tl.nightsoul_consume.setdefault(name, []).append(t)
                self.mavuika_add_spirit(90.0, t)

    def script_true(self, name, condition, t):
        if isinstance(condition, list):
            return all(self.script_true(name, part, t) for part in condition)
        counter = COUNTER.match(condition)
        if counter:
            if counter[1] == 'energy':
                held = self.energy[name] if self.energy else self.cfg[name]['energy_cost']
            else:
                held = self.script_party.get(counter[1])
                if held is None:
                    held = self.script_counts.get(place_of(name, counter[1]), 0.)
            limit = float(counter[3])
            return held >= limit if counter[2] == '>=' else held < limit
        if condition.startswith('!'):
            return not self.script_true(name, condition[1:], t)
        if condition == 'any:construct' and ('Zhongli', 'skill') in self.cooldown_ready:
            return True
        if condition.startswith('any:'):
            return any(self.script_true(n, condition[4:], t) for n in self.script)
        if condition == 'hexerei':
            return self.script_party['hexerei'] >= 2
        if condition in ('ascendant', 'enemy_burning'):
            return self.ascendant if condition == 'ascendant' else self.mixed and self.aura.burning
        if condition in ('onfield', 'offfield'):
            return self.owner_on_field(name, t) == (condition == 'onfield')
        if condition == 'xianyun':
            return 'Xianyun' in self.members and self.xianyun_assistance > 0 and t < self.xianyun_burst_until
        return t < self.script_until.get(place_of(name, condition), LONG_AGO) - 1e-9

    # ---- hits ----------------------------------------------------------------
    def script_element(self, name, effect, start, key, t):
        """The hit's element now, or None when there is nothing to absorb."""
        element = effect.get('el')
        for infusion in effect.get('infuse', ()):
            if self.script_true(name, infusion['if'], t):
                element = infusion['el']
        if element == 'phec_top':
            return next((ELEMENT_CODE[e] for e in ABSORBABLE if e in self.script_phec), ELEMENT[name])
        if element and element.startswith('phec'):
            place = int(element[4:]) - 1
            return ELEMENT_CODE[self.script_phec[place]] if place < len(self.script_phec) else ELEMENT[name]
        if element != 'absorb':
            return ELEMENT[name] if element is None else ELEMENT_CODE[element]
        place = name, effect.get('absorb', key), start
        if place not in self.script_absorbed:
            left = self.aura.gauge - self.aura.rate * (t - self.aura.t)
            if self.aura.element not in ABSORBABLE or left <= 0.:
                return None
            self.script_absorbed[place] = ELEMENT_CODE[self.aura.element]
        return self.script_absorbed[place]

    def script_hit(self, name, effect, start, key):
        t = self.now
        element = self.script_element(name, effect, start, key, t)
        if element is None:
            return
        owner = name
        if effect.get('as') == 'active':
            owner = self.active_char(t) or name
            element = ELEMENT[owner]
        cfg = self.cfg[name]
        keys = effect['hit'] if isinstance(effect['hit'], list) else [effect['hit']]
        first = keys[0]
        lunar = effect.get('lunar')
        group = effect.get('group') or ('none' if lunar else cfg['talent_group'].get(first, 'none'))
        bennett_infused = False
        if element == NEUTRAL and group == 'na' and 'Bennett' in self.members and self.bennett_infuses(owner, t):
            element = PYRO
            bennett_infused = True
        units = effect.get('u', 0. if lunar else 1.) if element != NEUTRAL else 0.
        if 'icd' in effect:
            tag = f"{name}_{effect['icd']}"
        elif bennett_infused and effect.get('type', 'normal') != 'plunge':
            tag = f'{owner}_bennett_infusion'
        else:
            tag = 'free'
        x = effect.get('x', 1.)
        scale = dict.fromkeys(('atk', 'em', 'hp', 'def'), 0.)
        for talent_key in keys:
            scale[cfg.get('talent_stat', {}).get(talent_key, 'atk')] += self.mv(name, talent_key)
        for extra, counter, *cons in effect.get('plus', ()):
            if cons and self.members[name].cons < cons[0]:
                continue
            scale[cfg.get('talent_stat', {}).get(extra, 'atk')] += self.mv(name, extra) * self.script_counts.get(place_of(name, counter), 0.)
        extra = {'mv_hp': scale['hp'], 'mv_def': scale['def'], 'attack_type': effect.get('type', 'normal'), 'aura_units': units}
        if 'x_per' in effect:
            counter, share = effect['x_per']
            x *= 1. + share * self.script_counts.get(place_of(name, counter), 0.)
        bonus = effect.get('dmg', 0.)
        if 'dmg_per' in effect:
            counter, share = effect['dmg_per']
            bonus += share * self.script_counts.get(place_of(name, counter), 0.)
        if bonus:
            extra['common'] = bonus
        if lunar:
            extra['lunar'] = LUNAR_CODE[lunar]
        if effect.get('snap'):
            extra['snap'] = start + 1.
        label = effect.get('label') or cfg['labels'].get(first, first)
        if self.script_normal_input(effect, first, group, key):
            extra['triggers_normal'] = True
        for k in range(effect.get('n', 1)):
            self.add_hit(t + k * effect.get('gap', .02), owner, label, LUNAR if lunar else TALENT, element, group, mv_atk=scale['atk'], mv_em=scale['em'],
                         mult=x, extra=extra, apply_tag=tag if units else None)

    @staticmethod
    def script_normal_input(effect, first, group, key):
        """Whether a hit comes from pressing Normal Attack, which is what Yelan's Burst answers to.

        Extra hits that only count as Normal Attack damage do not: Lunar hits, answers to a trigger and constellation hits.
        """
        if 'input' in effect:
            return effect['input'] == 'normal'
        extra_hit = 'lunar' in effect or key.startswith('trigger') or EXTRA_HIT.match(first)
        return group == 'na' and effect.get('type', 'normal') == 'normal' and not extra_hit

    def script_nightsoul_hit(self, source, group, t):
        """Whether a hit is Nightsoul-aligned: Skill and Burst hits of Natlan characters, and everything they do in their own state."""
        if not has_nightsoul(source):
            return False
        if group in ('skill', 'burst'):
            return True
        return self.mavuika_in_nightsoul(t) if source == 'Mavuika' else self.script_true(source, 'nightsoul', t)

    # ---- triggers ------------------------------------------------------------
    def script_event(self, on, source, group=None, attack_type=None, element=None, reaction=None, label=None, normal_input=False):
        """Something happened that a scripted kit may answer to."""
        t = self.now
        for name, k, trigger in self.script_triggers:
            wanted = trigger['on']
            if on == 'hit':
                if wanted not in ('hit', group, 'normal', 'charged', 'plunge'):
                    continue
                pressed = 'pressed' in trigger and normal_input
                if wanted in ATTACK_TYPE and not pressed and (group != 'na' or attack_type != ATTACK_TYPE[wanted]):
                    continue
                if 'els' in trigger and element not in [ELEMENT_CODE[e] for e in trigger['els']]:
                    continue
                if 'labels' in trigger and label not in trigger['labels']:
                    continue
                if 'nightsoul' in trigger and not self.script_nightsoul_hit(source, group, t):
                    continue
            elif wanted != on:
                continue
            if 'reactions' in trigger and not reaction.startswith(tuple(trigger['reactions'])):
                continue
            by = trigger.get('by', 'active')
            if by == 'self' and source != name or by == 'others' and source == name:
                continue
            if by == 'active' and not self.owner_on_field(source, t):
                continue
            if 'if' in trigger and not self.script_true(name, trigger['if'], t):
                continue
            icd = trigger.get('icd', 0.)
            for change in trigger.get('icd_if', ()):
                if self.script_allowed(change, self.members[name].cons) and self.script_true(name, change['if'], t):
                    icd = change['icd']
            if not self.proc_ready(name, f'script {k}', icd - 1e-9, t):
                continue
            pattern = 1
            if 'pattern' in trigger:
                turn = self.script_pattern.get((name, k), 0)
                self.script_pattern[name, k] = turn + 1
                pattern = trigger['pattern'][turn % len(trigger['pattern'])]
            self.script_run(name, trigger['do'], t, f'trigger {k}', pattern, source)
