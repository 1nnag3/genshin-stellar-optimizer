"""Chronological single-target combat shared by the six specialized team simulators."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import heapq
from itertools import count
import math

from ..damage import def_multiplier, res_multiplier
from ..energy import EnergyLedger
from ..reactions import ICD
from .gear import stat_inputs


LEVEL_MULT = 1446.85
DEF_MULT = def_multiplier(90, 100)
ELEMENTAL = frozenset(('cryo', 'hydro', 'electro', 'pyro', 'dendro', 'geo', 'anemo'))
SWIRLABLE = ('pyro', 'hydro', 'electro', 'cryo')
AMPLIFY = {('pyro', 'cryo'): ('Melt', 2.), ('cryo', 'pyro'): ('Melt', 1.5),
           ('hydro', 'pyro'): ('Vaporize', 2.), ('pyro', 'hydro'): ('Vaporize', 1.5)}
GROUP_STAT = {'normal': 'na_dmg', 'charged': 'ca_dmg', 'plunge': 'plunge_dmg',
              'skill': 'skill_dmg', 'burst': 'burst_dmg'}


@dataclass(frozen=True)
class Hit:
    t: float
    owner: str
    label: str
    element: str
    group: str
    applied: float
    resistance: float
    before_resistance: float
    amount: float
    reaction: str = ''


@dataclass(frozen=True)
class Action:
    t: float
    owner: str
    label: str


@dataclass(frozen=True)
class Result:
    duration: float
    names: tuple[str, ...]
    hits: tuple[Hit, ...]
    actions: tuple[Action, ...]
    energy: tuple[dict, ...]
    reactions: dict[str, int]
    rotations: tuple[float, ...]

    @property
    def damage_by_character(self):
        damage = dict.fromkeys(self.names, 0.)
        for hit in self.hits:
            damage[hit.owner] += hit.amount
        return damage

    @property
    def dps(self):
        return sum(self.damage_by_character.values()) / self.duration


class Combat:
    """Replay a rotation with one clock for auras, buffs, hits, particle catches and cooldowns."""

    lunar_kind = None

    def __init__(self, builds, seconds, full_energy=False, freezeable=False, resistance=.10):
        if not math.isfinite(seconds) or seconds <= 0:
            raise ValueError('Fight duration must be positive and finite.')
        self.builds = {b.name: b for b in builds}
        self.t = 0.
        self.seconds = seconds
        self.full_energy = full_energy
        self.freezeable = freezeable
        self.resistance = resistance
        self.heap = []
        self.serial = count()
        self.active = None
        self.last_swap = -math.inf
        self.hits = []
        self.actions = []
        self.rotations = []
        self.reactions = Counter()
        self.state = {}
        self.cooldown = {}
        self.summons = {}
        self.buffs = {}
        self.aura = {}
        self.aura_owner = {}
        self.icds = {}
        self.tokens = {}
        self.hp = dict.fromkeys(self.builds, 1.)
        self.hp_stacks = {name: [] for name in self.builds}
        self.fav_credit = Counter()
        self.static = {name: stat_inputs(b) for name, b in self.builds.items()}
        self.energy = EnergyLedger({name: b.kit['energy'] for name, b in self.builds.items()},
                                   {name: x['er'] for name, x in self.static.items()}, seconds)
        if full_energy:
            self.energy.state.update(self.energy.capacity)

    def later(self, delay, func, *args):
        at = self.t + delay
        if at < self.seconds:
            heapq.heappush(self.heap, (at, next(self.serial), func, args))

    def step(self, seconds):
        end = min(self.seconds, self.t + seconds)
        while self.heap and self.heap[0][0] <= end:
            self.t, _, func, args = heapq.heappop(self.heap)
            func(*args)
        self.t = end

    def swap(self, name):
        if self.active == name:
            return
        if self.active is not None:
            old = self.active
            self.step(max(.10, self.last_swap + 1. - self.t))  # assume 0.10s input and the 1s swap cooldown
            self.state['off field', old] = self.t
            if self.weapon(old, 'Thrilling Tales of Dragon Slayers') and self.proc(old, 'Thrilling Tales', 20.):
                self.buff('Thrilling Tales', {'atk_pct': .24 * self.refinement(old)}, 10., name)
        self.active = name
        self.last_swap = self.t
        if self.t - self.state.get(('off field', name), 0.) >= 5.:
            self.buff('Sacrificial Jade', {}, 10., name)
        if self.weapon(name, 'The Widsith') and self.proc(name, 'The Widsith', 30.):
            theme = self.state.get('widsith theme', 0)
            stat, value = (('atk_pct', .60), ('common', .48), ('em', 240.))[theme]
            self.state['widsith theme'] = (theme + 1) % 3
            self.buff('The Widsith', {stat: value * self.refinement(name)}, 10., name)
        self.note(name, 'Swap in')

    def note(self, owner, label):
        if self.t < self.seconds:
            self.actions.append(Action(self.t, owner, label))

    def proc(self, owner, key, cooldown):
        if self.t + 1e-9 < self.tokens.get((owner, key), -math.inf):
            return False
        self.tokens[owner, key] = self.t + cooldown
        return True

    def ready(self, name, group):
        return self.t < self.seconds and self.t + 1e-9 >= self.cooldown.get((name, group), 0.)

    def cast(self, name, group, cd, label=None, cost=None):
        if not self.ready(name, group):
            return False
        if group == 'burst':
            cost = self.energy.capacity[name] if cost is None else cost
            if cost and not self.energy.spend(self.t, name, cost):
                return False
        self.cooldown[name, group] = self.t + cd
        self.note(name, label or group.title())
        self.cast_effects(name, group)
        return True

    def cons(self, name):
        return self.builds[name].cons

    def element(self, name):
        return self.builds[name].kit['element']

    def weapon(self, name, weapon):
        return self.builds[name].weapon == weapon

    def refinement(self, name):
        return 1. + .25 * (self.builds[name].refinement - 1)

    def buff(self, source, stats, duration, target=None):
        """Refresh one named effect. Omit the target for party-wide buffs."""
        self.buffs[source, target] = (self.t + duration, stats)

    def live(self, source, target=None):
        return self.t < self.buffs.get((source, target), (0., {}))[0]

    def timed(self, name):
        stats = Counter()
        for (_, target), (end, values) in self.buffs.items():
            if self.t < end and target in (None, name):
                stats.update(values)
        return stats

    def stats(self, name):
        b = self.builds[name]
        static = self.static[name]
        x = Counter(static)
        x.update(self.timed(name))
        r = self.refinement(name)
        w = b.weapon
        if w == 'Sacrificial Jade':
            off = self.t - self.state.get(('off field', name), 0.)
            if self.live('Sacrificial Jade', name) or (self.active != name and off >= 5.):
                x.update({'hp_pct': .32 * r, 'em': 40. * r})
        elif w == 'Harbinger of Dawn' and self.hp[name] > .90:
            x['cr'] += .14 * r
        elif w == 'Deathmatch':
            x['atk_pct'] += .24 * r  # one target
        elif w == 'Wolf\'s Gravestone':
            x['atk_pct'] += .20 * r
        elif w == 'Aquila Favonia':
            x['atk_pct'] += .20 * r
        elif w == "Tome of the Eternal Flow":
            x['hp_pct'] += .16 * r
        elif w == 'Key of Khaj-Nisut':
            x['hp_pct'] += .20 * r
        elif w == "Nocturne's Curtain Call":
            x['hp_pct'] += .10 + .02 * (b.refinement - 1)
        elif w == 'Lightbearing Moonshard':
            x['def_pct'] += .20 * r
        elif w == 'Azurelight':
            if self.live('Azurelight', name):
                x['atk_pct'] += .24 * r
                if self.energy.state[name] == 0:
                    x['atk_pct'] += .24 * r
                    x['cd'] += .40 * r
        elif w == 'Symphonist of Scents':
            x['atk_pct'] += (.12 if self.active == name else .24) * r
        elif w == 'Fractured Halo' and self.live('Ineffa: Birgitta', name):
            x['atk_pct'] += .24 * r
        elif w == "Starcaller's Watch":
            x['em'] += 100. * r
        elif w == 'Elegy for the End':
            x['em'] += 60. * r
        elif w == "Mistsplitter Reforged":
            x[self.element(name)] += (.12 + (.28 if self.live('Mistsplitter', name) else .16)) * r
        elif w == 'Haran Geppaku Futsu':
            x[self.element(name)] += .12 * r
        elif w == 'Engulfing Lightning':
            x['atk_pct'] += min(.8 + .1 * (b.refinement - 1), .28 * r * max(0., x['er'] - 1))
        elif w == 'Calamity Queller':
            time = self.state.get(('calamity', name), -math.inf)
            stacks = min(6, int(self.t - time) + 1) if self.t - time < 20. else 0
            x['atk_pct'] += .032 * r * stacks * (1 if self.active == name else 2)
            x[self.element(name)] += .12 * r
        elif w == 'Freedom-Sworn':
            x['common'] += .10 * r
        elif w == 'Serpent Spine':
            x['common'] += .06 * r * min(5, int(self.t / 4.))
        elif w == 'Staff of the Scarlet Sands':
            hits = self.state.get(('scarlet stacks', name), [])
            x['flat'] += r * (.52 + .28 * sum(self.t - t < 10. for t in hits)) * x['em']
        elif w == 'Xiphos\' Moonlight':
            x['er'] += x['em'] * .00036 * r
        if b.has('HuskOfOpulentDreams'):
            off = self.t - self.state.get(('off field', name), 0.) if self.active != name else 0.
            stacks = self.state.get(('husk', name), 0) + int(off / 3.)
            x.update({'def_pct': .06 * min(4, stacks), 'geo': .06 * min(4, stacks)})
        if b.has('MarechausseeHunter'):
            x['cr'] += .12 * min(3, sum(self.t - time < 5. for time in self.hp_stacks[name]))
        if b.has('ObsidianCodex') and self.active == name and self.live('Nightsoul', name):
            x[self.element(name)] += .15
            if self.live('Obsidian Codex', name):
                x['cr'] += .40
        x['atk'] = x['base_atk'] * (1 + x['atk_pct']) + x['flat']
        x['hp'] = x['base_hp'] * (1 + x['hp_pct']) + x['hp_flat']
        x['def'] = x['base_def'] * (1 + x['def_pct']) + x['def_flat']
        return x

    def cast_effects(self, name, group):
        b = self.builds[name]
        w = b.weapon
        r = self.refinement(name)
        if group == 'burst':
            if b.has('NoblesseOblige'):
                self.buff('Noblesse Oblige', {'atk_pct': .20}, 12.)
            if w == 'Prototype Amber':
                for delay in (2., 4., 6.):
                    self.later(delay, self.amber_tick, name, b.refinement)
            if w == "Mistsplitter Reforged":
                self.buff('Mistsplitter', {}, 10., name)
            if w == 'Engulfing Lightning':
                self.buff('Engulfing Lightning', {'er': .30 * r}, 12., name)
        if group != 'skill':
            return
        if b.has('HeartOfDepth'):
            self.buff('Heart of Depth', {}, 15., name)
        if b.has('CrimsonWitchOfFlames'):
            stacks = self.state.setdefault(('crimson witch', name), [])
            stacks[:] = [at for at in stacks if self.t - at < 10.] + [self.t]
            self.buff('Crimson Witch of Flames', {'pyro': .075 * min(3, len(stacks))}, 10., name)
        if w == 'Flute of Ezpitzal':
            self.buff(w, {'def_pct': .16 * r}, 15., name)
        if w == "Lightbearing Moonshard":
            self.buff(w, {'crystallize_dmg': .64 * r}, 5., name)
        if w == 'Reliquary of Truth':
            self.buff('Secret of Lies', {'em': 80. * r}, 12., name)
        if w == 'Azurelight':
            self.buff(w, {}, 12., name)
        if w == 'Haran Geppaku Futsu':
            self.buff(w, {'na_dmg': .40 * r}, 8., name)
        if w == 'Finale of the Deep':
            self.buff(w, {'atk_pct': .12 * r}, 15., name)
            self.state['bond', name] = .25 * self.stats(name)['hp']
        if w == 'Fleuve Cendre Ferryman':
            self.buff(w, {'er': .16 * r}, 5., name)
        if w == 'Calamity Queller':
            self.state['calamity', name] = self.t
        if w == 'Mailed Flower':
            self.buff(w, {'atk_pct': .12 * r, 'em': 48. * r}, 8., name)

    def amber_tick(self, name, rank):
        self.refund(name, 4. + .5 * (rank - 1), 'Prototype Amber')
        for target in self.builds:
            self.heal(target, (.04 + .005 * (rank - 1)) * self.stats(target)['hp'])

    def hp_change(self, name, delta):
        old = self.hp[name]
        new = min(1., max(0., old + delta))
        self.hp[name] = new
        if old == new:
            return
        if self.active == name:
            self.hp_stacks[name] = [t for t in self.hp_stacks[name] if self.t - t < 5.] + [self.t]
        if 'Furina' in self.builds and self.live('Furina: Fanfare'):
            self.state['fanfare'] += abs(new - old) * (350. if self.cons('Furina') >= 2 else 100.)
        if self.weapon(name, 'Tome of the Eternal Flow'):
            stack = self.state.setdefault('tome', [])
            stack[:] = [t for t in stack if self.t - t < 4.]
            if self.proc(name, 'Tome stack', .3):
                stack.append(self.t)
                if len(stack) >= 3 and self.proc(name, 'Tome refund', 12.):
                    self.refund(name, 8. + 2. * (self.builds[name].refinement - 1), 'Tome of the Eternal Flow')
        for holder in self.builds:
            if self.weapon(holder, 'Splendor of Tranquil Waters'):
                bucket = 'splendor skill' if holder == name else 'splendor hp'
                if self.proc(holder, bucket, .2):
                    stack = self.state.setdefault((bucket, holder), [])
                    stack[:] = [at for at in stack if self.t - at < 6.] + [self.t]

    def heal(self, target, amount, source=None):
        if target is None:
            return
        if source:
            amount *= 1 + self.stats(source)['healing']
            if 'Furina' in self.builds and self.live('Furina: Fanfare'):
                amount *= 1 + .001 * self.fanfare() * self.builds['Furina'].level_multiplier('burst')
            if self.weapon(target, 'Tidal Shadow'):
                self.buff('Tidal Shadow', {'atk_pct': .24 * self.refinement(target)}, 8., target)
            if self.weapon(source, 'Symphonist of Scents'):
                for name in {source, target}:
                    self.buff('Symphonist of Scents', {'atk_pct': .32 * self.refinement(source)}, 3., name)
        bond = self.state.get(('bond', target), 0.)
        if bond:
            remain = max(0., bond - amount)
            self.state['bond', target] = remain
            if not remain:
                r = self.refinement(target)
                self.buff('Finale of the Deep cleared', {'flat': min(150. * r, .024 * r * self.stats(target)['hp'] * .25)}, 15., target)
            amount = max(0., amount - bond)
        self.hp_change(target, amount / self.stats(target)['hp'])

    def refund(self, name, amount, source):
        if self.energy.capacity[name] > 0:
            self.energy.gain(self.t, name, amount, source)

    def particles(self, name, amount, delay=.85, element=None):
        # Traveling particles are caught by the active character at their actual arrival time.
        self.later(delay, self.receive_particles, name, self.element(name) if element is None else element, amount)

    def receive_particles(self, name, element, amount):
        for target in self.builds:
            if not self.energy.capacity[target]:
                continue
            scale = 2. if element == 'clear' else 3. if self.element(target) == element else 1.
            if target != self.active:
                scale *= .6
            self.energy.er[target] = self.stats(target)['er']
            self.energy.gain(self.t, target, amount * scale, name, particle=True)

    def summon(self, label, duration, interval, func, *args, initial=None):
        """Replace the previous instance and schedule ticks inside this summon window."""
        token = next(self.serial)
        self.summons[label] = (token, self.t + duration)
        offset = interval if initial is None else initial
        while offset < duration - 1e-8:
            self.later(offset, self.summon_tick, label, token, func, args)
            offset += interval

    def summon_tick(self, label, token, func, args):
        if self.summons[label][0] == token:
            func(*args)

    def gauge(self, element):
        units, at, rate = self.aura.get(element, (0., 0., 0.))
        return max(0., units - rate * (self.t - at))

    def adjust_aura(self, element, units, owner=None):
        rate = self.aura.get(element, (0., 0., 0.))[2]
        if owner:
            self.aura_owner[element] = owner
            if self.gauge(element) <= 0. or units > self.gauge(element):
                rate = units / (2.5 * units / .8 + 7.)
        self.aura[element] = (max(0., units), self.t, rate)

    def apply(self, owner, e, units):
        """Apply one attack's gauge, returning the amplified-reaction name and multiplier."""
        if not units or e not in ELEMENTAL:
            return '', 1.
        if e == 'anemo':
            for other in SWIRLABLE:
                gauge = self.gauge(other)
                if gauge > 0.:
                    self.adjust_aura(other, gauge - .5 * units)
                    self.reaction('Swirl', owner, other)
                elif other == 'cryo' and self.live('Frozen'):
                    self.reaction('Swirl', owner, other)
            return '', 1.
        for (trigger, aura), (label, mult) in AMPLIFY.items():
            if e == trigger and (self.gauge(aura) > 0. or (aura == 'cryo' and self.live('Frozen'))):
                self.adjust_aura(aura, self.gauge(aura) - (2. if mult == 2. else .5) * units)
                if aura == 'cryo' and self.live('Frozen'):
                    self.buff('Frozen', {}, 0.)
                self.reaction(label, owner, aura)
                return label, mult
        other = {'cryo': 'hydro', 'hydro': 'cryo'}.get(e)
        if other and self.gauge(other) > 0.:
            self.adjust_aura(other, self.gauge(other) - units)
            if self.freezeable:
                self.buff('Frozen', {}, 1.8)
            self.reaction('Frozen', owner, other)
            return '', 1.
        if e == 'geo':
            other = next((elm for elm in ('hydro', 'pyro', 'cryo', 'electro') if self.gauge(elm) > 0.), None)
            if other:
                if not self.lunar_application(owner, e, units):
                    self.adjust_aura(other, self.gauge(other) - .5 * units)
                    self.reaction('Crystallize', owner, other)
            return '', 1.
        if not self.lunar_application(owner, e, units):
            self.adjust_aura(e, max(self.gauge(e), .8 * units), owner)
        return '', 1.

    def lunar_application(self, owner, element, units):
        return False

    def reaction(self, label, owner, element):
        self.reactions[label] += 1
        b = self.builds[owner]
        if label == 'Swirl':
            s = self.stats(owner)
            bonus = .60 if b.has('ViridescentVenerer') else 0.
            raw = .60 * LEVEL_MULT * (1 + bonus + 16 * s['em'] / (s['em'] + 2000.))
            self.record(owner, f'{element.title()} Swirl', element, 'reaction', 0., raw)
            if self.active == owner and b.has('ViridescentVenerer'):
                self.buff('Viridescent Venerer:' + element, {element + '_shred': .40}, 10.)
        if b.has('ScrollOfTheHeroOfCinderCity'):
            own = self.element(owner)
            bonus = {own: .12, element: .12}
            for e, amount in bonus.items():
                self.buff('Scroll:' + e, {e: amount}, 15.)
                if self.live('Nightsoul', owner):
                    self.buff('Scroll Nightsoul:' + e, {e: .28}, 20.)
        if label == 'Crystallize':
            self.buff('Crystallize shield', {}, 12.)
            if b.has('ArchaicPetra') and self.active == owner:
                self.buff('Archaic Petra', {element: .35}, 10.)
        if self.weapon(owner, 'Iron Sting'):
            stacks = self.state.get(('iron sting', owner), 0) if self.live('Iron Sting', owner) else 0
            if self.proc(owner, 'Iron Sting stack', 1.):
                stacks = min(2, stacks + 1)
                self.state['iron sting', owner] = stacks
                self.buff('Iron Sting', {'common': .06 * self.refinement(owner) * stacks}, 6., owner)
        if self.active == owner and b.has('Instructor'):
            self.buff('Instructor', {'em': 120.}, 8.)
        if b.has('GildedDreams') and self.proc(owner, 'Gilded Dreams', 8.):
            same = sum(n != owner and self.element(n) == self.element(owner) for n in self.builds)
            self.buff('Gilded Dreams', {'atk_pct': .14 * same, 'em': 50. * (3 - same)}, 8., owner)
        if self.weapon(owner, 'Freedom-Sworn') and self.proc(owner, 'Freedom-Sworn sigil', .5):
            counter = self.state.get(('freedom', owner), 0) + 1
            if counter >= 2 and self.proc(owner, 'Freedom-Sworn', 20.):
                r = self.refinement(owner)
                self.buff('Freedom-Sworn', {'atk_pct': .20 * r, 'na_dmg': .16 * r, 'ca_dmg': .16 * r,
                                             'plunge_dmg': .16 * r}, 12.)
                counter = 0
            self.state['freedom', owner] = counter

    def enemy_res(self, element):
        base = self.resistance.get(element, .10) if isinstance(self.resistance, dict) else self.resistance
        return base - sum(stats.get(f'{element}_shred', 0.) for (_, target), (end, stats) in self.buffs.items()
                          if target is None and self.t < end)

    def record(self, owner, label, element, group, applied, raw, resistance=None, reaction=''):
        if resistance is None:
            resistance = self.enemy_res(element)
        self.hits.append(Hit(self.t, owner, label, element, group, applied, resistance, raw,
                             raw * res_multiplier(resistance), reaction))

    def hit(self, name, label, delay, scale, group, *, element=None, units=0., icd=None,
            talent=None, lunar=False, factor=1., additive=0.):
        self.later(delay, self.land, name, label, scale, group, element or self.element(name),
                   units, icd, talent, lunar, factor, additive)

    def talent_ratio(self, name, group):
        return self.builds[name].level_multiplier(group)

    def land(self, name, label, scale, group, element, units, icd, talent, lunar, factor, additive):
        s = self.stats(name)
        b = self.builds[name]
        if icd is not None and units:
            if isinstance(icd, tuple):
                key, hits, seconds = icd
                timer = self.icds.setdefault((name, key), ICD(hits, seconds))
            else:
                timer = self.icds.setdefault((name, icd), ICD())
            units = units if timer.check(self.t) else 0.
        resistance = self.enemy_res(element)
        raw = sum(s[stat] * mv for stat, mv in scale.items()) if isinstance(scale, dict) else s['atk'] * scale
        talent = talent or {'normal': 'na', 'charged': 'na', 'plunge': 'na'}.get(group, group)
        raw *= self.talent_ratio(name, talent) * factor
        if lunar:
            self.lunar_hit(name, label, element, units, raw, additive, s, resistance)
        else:
            cr, cd, bonus, extra, multiplier = self.talent_effects(name, group, element, s)
            reaction, amp = self.apply(name, element, units)
            if reaction:
                amp *= 1 + 2.78 * s['em'] / (s['em'] + 1400.) + (.15 if b.has('CrimsonWitchOfFlames') else 0.)
            raw = (raw + extra + additive) * (1 + bonus) * (1 + min(1., max(0., cr)) * cd) * multiplier * amp
            raw *= self.enemy_def()
            self.record(name, label, element, group, units, raw, resistance, reaction)
        self.after_hit(name, group, element, lunar, s)

    def talent_effects(self, name, group, element, s):
        b = self.builds[name]
        cr, cd = s['cr'], s['cd']
        dmg = s[element] + s['common'] + s[GROUP_STAT[group]]
        if 'Furina' in self.builds and self.live('Furina: Fanfare'):
            dmg += .0025 * self.fanfare() * self.builds['Furina'].level_multiplier('burst')
        if b.weapon == 'Splendor of Tranquil Waters' and group == 'skill':
            stacks = self.state.get(('splendor skill', name), ())
            dmg += .08 * self.refinement(name) * min(3, sum(self.t - t < 6. for t in stacks))
        if b.weapon == 'The Catch' and group == 'burst':
            dmg += .16 * self.refinement(name)
            cr += .06 * self.refinement(name)
        if b.weapon == 'Fleuve Cendre Ferryman' and group == 'skill':
            cr += .08 * self.refinement(name)
        if b.weapon == 'The Stringless' and group in ('skill', 'burst'):
            dmg += .24 * self.refinement(name)
        if b.weapon == 'Calamity of Eshu' and group in ('normal', 'charged') and self.live('Crystallize shield'):
            dmg += .20 * self.refinement(name)
            cr += .08 * self.refinement(name)
        if b.weapon == 'Dragon\'s Bane' and (self.gauge('pyro') or self.gauge('hydro')):
            dmg += .20 * self.refinement(name)
        if b.has('GoldenTroupe') and group == 'skill':
            dmg += .25 + (.25 if self.active != name or self.t < self.last_swap + 2. else 0.)
        if b.has('BlizzardStrayer') and (self.gauge('cryo') or self.live('Frozen')):
            cr += .20 + (.20 if self.live('Frozen') else 0.)
        if b.has('HeartOfDepth') and group in ('normal', 'charged') and self.live('Heart of Depth', name):
            dmg += .30
        if b.has('FinaleOfTheDeepGalleries') and group in ('normal', 'burst'):
            alt = 'burst' if group == 'normal' else 'normal'
            if not self.live('Galleries:' + alt, name):
                dmg += .60
            self.buff('Galleries:' + group, {}, 6., name)
        return cr, cd, dmg, 0., 1.

    def fanfare(self):
        return min(400. if self.cons('Furina') else 300., self.state.get('fanfare', 0.))

    def enemy_def(self):
        return DEF_MULT

    def lunar_hit(self, name, label, element, units, raw, additive, stats, resistance):
        raise NotImplementedError('This rotation has no Lunar damage.')

    def after_hit(self, name, group, element, lunar, s):
        b = self.builds[name]
        w = b.weapon
        if b.has('HuskOfOpulentDreams') and self.active == name and element == 'geo' and self.proc(name, 'Husk', .3):
            self.state['husk', name] = min(4, self.state.get(('husk', name), 0) + 1)
        if group == 'skill' and w == 'Staff of the Scarlet Sands':
            hits = self.state.setdefault(('scarlet stacks', name), [])
            hits[:] = ([at for at in hits if self.t - at < 10.] + [self.t])[-3:]
        if group in ('skill', 'burst') and w == 'Elegy for the End' and self.proc(name, 'Elegy sigil', .2):
            sigils = self.state.get(('elegy', name), 0) + 1
            if sigils >= 4 and self.proc(name, 'Elegy for the End', 20.):
                r = self.refinement(name)
                self.buff('Elegy for the End', {'em': 100. * r, 'atk_pct': .20 * r}, 12.)
                sigils = 0
            self.state['elegy', name] = sigils
        if self.active == name and w.startswith('Favonius') and self.t >= self.tokens.get((name, 'Favonius'), 0.):
            self.fav_credit[name] += min(1., max(0., s['cr'])) * (.50 + .10 * b.refinement)
            if self.fav_credit[name] >= 1. - 1e-9:
                self.fav_credit[name] = 0.
                self.proc(name, 'Favonius', 13.5 - 1.5 * b.refinement)
                self.particles(name, 3., element='clear')
        if group in ('skill', 'burst') and b.has('DeepwoodMemories'):
            self.buff('Deepwood Memories', {'dendro_shred': .30}, 8.)
        if group == 'skill' and b.has('TenacityOfTheMillelith'):
            self.buff('Tenacity of the Millelith', {'atk_pct': .20}, 3.)

    def result(self):
        return Result(self.seconds, tuple(self.builds), tuple(self.hits), tuple(self.actions),
                      tuple(self.energy.events), dict(self.reactions), tuple(self.rotations))
