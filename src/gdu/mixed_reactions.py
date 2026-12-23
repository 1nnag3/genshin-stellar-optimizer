"""Dendro, Electro-Charged and Lunar reactions on an enemy that can hold several elements at once.

Most teams here need one aura at a time, which gdu.reactions.Aura covers. This module takes over when that is not enough: teams
with a Dendro character, a character who turns reactions into Lunar ones, or Hydro and Electro without a Stellar character
(needs_mixed_aura). Every other team keeps the simpler aura and its exact old results.

Rules follow KQM's elemental gauge theory, https://library.keqingmains.com/combat-mechanics/elemental-effects. Lunar rules match
gdu.teams.lunar. Simplifications, all assumed:
  - Every Electro or Pyro hit that applies its element also touches the Dendro Cores on the ground.
  - Quicken left beside a Hydro aura Blooms at once until one of them is gone.
  - Burning keeps one unit of Pyro on the enemy and is recorded twice per second as two ticks.
  - The ground hit of an extra Dendro Core (more than five) is an ordinary Bloom at that moment.

This module reads and writes no files.
"""
from __future__ import annotations

import numpy as np

from .constants import *
from .data import character

LEVEL_90 = 1446.85
PRIORITY = ('pyro', 'cryo', 'hydro', 'electro', 'dendro')
SWIRLABLE = ('pyro', 'electro', 'hydro', 'cryo')
AMPLIFY = {('pyro', 'cryo'): ('melt_2', 2.), ('cryo', 'pyro'): ('melt_1.5', .5),
           ('hydro', 'pyro'): ('vaporize_2', 2.), ('pyro', 'hydro'): ('vaporize_1.5', .5)}
CATALYZE = {'aggravate': 1.15, 'spread': 1.25}
CORE_LIFE_S = 6.
MAX_CORES = 5
BURNING_TICK_S = .5
BURNING_FUEL_PER_S = .4
# Damage multipliers of the reactions with their own hit: (kind, element, multiplier).
TRANSFORM = {'bloom': (BLOOM, DENDRO, 2.), 'hyperbloom': (HYPERBLOOM, DENDRO, 3.), 'burgeon': (BURGEON, DENDRO, 3.),
             'burning': (BURNING, PYRO, .5), 'electro_charged': (ELECTRO_CHARGED, ELECTRO, 2.)}
DENDRO_FIRST = ('burning', 'quicken', 'bloom', 'lunar_bloom')
DENDRO_REACTIONS = ('burning', 'quicken', 'aggravate', 'spread', 'bloom', 'lunar_bloom', 'hyperbloom', 'burgeon')
DENDRO_SECOND = ('aggravate', 'spread', 'hyperbloom', 'burgeon')
# Lunar reactions: code in the hit table, and the multiplier of direct Lunar hits.
LUNAR_CODE = {'charged': 1., 'bloom': 2., 'crystallize': 3.}
LUNAR_DIRECT = np.array([0., 3., 1., 1.6])
KIND_OF = {'superconduct': SUPERCONDUCT, 'overloaded': OVERLOADED, 'bloom': BLOOM, 'hyperbloom': HYPERBLOOM, 'burgeon': BURGEON,
           'burning': BURNING, 'electro_charged': ELECTRO_CHARGED}
RANK_WEIGHTS = np.array([1., .5, 1. / 12, 1. / 12])
THUNDERCLOUD = 1.8
THUNDERCLOUD_S = 2.1
HARMONY = .96 * 3
# An enemy can only crystallize once per second (gcsim, pkg/reactable/crystallize.go). A Geo hit in between leaves the aura alone.
CRYSTALLIZE_S = 1.
MOONDRIFT_S = 15.
DEW_S = 2.5
# Assumed: every Crystallize shard is picked up at once and its shield holds.
CRYSTAL_SHIELD_S = 15.
# Moonsign: Ascendant Gleam. Characters without a Moonsign raise the party's Lunar damage after a Skill or Burst.
BLESSING_S = 20.
BLESSING_CAP = .36
BLESSING = {PYRO: ('atk', .00009), ELECTRO: ('atk', .00009), CRYO: ('atk', .00009), HYDRO: ('hp', .000006),
            GEO: ('def', .0001), ANEMO: ('em', .000225), DENDRO: ('em', .000225)}


def lunar_kinds(names):
    """The reactions this party turns into Lunar ones."""
    return {kind for n in names for kind in character(n).get('script', {}).get('lunar', ())}


def needs_mixed_aura(names):
    elements = {ELEMENT[n] for n in names}
    stellar = any(n in STELLAR_CONDUCT_LINCHPINS or n in STELLAR_SWIRL_LINCHPINS for n in names)
    return DENDRO in elements or bool(lunar_kinds(names)) or ({HYDRO, ELECTRO} <= elements and not stellar)


class MixedAura:
    """Several elements on one enemy. Offers the same attributes as gdu.reactions.Aura for the element at the front."""

    def __init__(self, lunar=()):
        self.lunar = set(lunar)
        self.gauges = {}
        self.rates = {}
        self.owners = {}
        self.t = 0.
        self.burning = False
        self.extra = ()
        self.partner = None
        self.partners = {}
        self.cryo_owners = set()
        self.next_crystallize = -1e9

    # ---- the element at the front, for code written for one aura --------------
    @property
    def element(self):
        return next((e for e in PRIORITY if self.held(e) > 0.), None)

    @property
    def gauge(self):
        front = self.element
        return 0. if front is None else self.held(front)

    @property
    def rate(self):
        front = self.element
        if front is None:
            return 0.
        if front == 'dendro' and 'dendro' not in self.gauges:
            return self.rates.get('quicken', 0.)
        return self.rates.get(front, 0.)

    def held(self, element):
        """Gauge of one element. Quicken counts as Dendro for whatever reacts with it."""
        if element == 'dendro':
            return self.gauges.get('dendro', 0.) + self.gauges.get('quicken', 0.)
        return self.gauges.get(element, 0.)

    def _decay(self, t):
        seconds = t - self.t
        self.t = t
        if seconds <= 0.:
            return
        for element in list(self.gauges):
            rate = self.rates[element]
            if self.burning and element in ('dendro', 'quicken'):
                rate = max(BURNING_FUEL_PER_S, 2. * rate)
            self.gauges[element] -= rate * seconds
        self._clean()

    def _clean(self):
        for element in [e for e, gauge in self.gauges.items() if gauge <= 1e-9]:
            del self.gauges[element]
            self.owners.pop(element, None)
        if 'cryo' not in self.gauges:
            self.cryo_owners.clear()
        if self.held('dendro') <= 0. or 'pyro' not in self.gauges:
            self.burning = False

    def take(self, element, units):
        """Use up gauge. Dendro is taken from Quicken first."""
        if element == 'dendro' and 'quicken' in self.gauges:
            part = min(units, self.gauges['quicken'])
            self.gauges['quicken'] -= part
            units -= part
        if units > 0. and element in self.gauges:
            self.gauges[element] -= units
        self._clean()

    def attach(self, element, units, owner):
        new = .8 * units
        if element in self.gauges:
            self.gauges[element] = max(self.gauges[element], new)
        else:
            self.gauges[element] = new
            self.rates[element] = new / (2.5 * units + 7.)
        self.owners[element] = owner
        if element == 'cryo' and owner:
            self.cryo_owners.add(owner)

    def _quicken(self, units, owner):
        """Dendro and Electro become Quicken, worth the smaller of the two."""
        new = max(units, self.gauges.get('quicken', 0.))
        self.gauges['quicken'] = new
        self.rates['quicken'] = new / (5. * new + 6.)
        self.owners['quicken'] = owner

    def _bloom(self):
        return 'lunar_bloom' if 'bloom' in self.lunar else 'bloom'

    def application(self, element, units, t, owner=None, freezeable=False):
        """Apply an element. Returns the main reaction and its contributors; self.extra holds any others."""
        self._decay(t)
        self.partner = None
        found = getattr(self, f'_on_{element}')(units, owner, freezeable)
        names = [name for name, _ in found]
        self.partners = dict(found)
        main = next((name for name in names if name not in CATALYZE), names[0] if names else None)
        self.partner = self.partners.get(main)
        names.remove(main) if main else None
        self.extra = tuple(names)
        contributors = ()
        if main == 'swirl_cryo':
            contributors = tuple(sorted(self.cryo_owners | ({owner} if owner else set())))
        return main, contributors

    def _amplify(self, element, units):
        for (trigger, aura), (name, gauge) in AMPLIFY.items():
            if trigger == element and self.held(aura) > 0.:
                spent = min(units, self.held(aura) / gauge)
                self.take(aura, gauge * units)
                return [(name, aura)], max(0., units - spent)
        return [], units

    def _on_anemo(self, units, owner, freezeable):
        found = [(f'swirl_{e}', e) for e in SWIRLABLE if self.held(e) > 0.]
        for _, element in found:
            self.take(element, .5 * units)
        return found

    def _on_geo(self, units, owner, freezeable):
        element = next((e for e in SWIRLABLE if self.held(e) > 0.), None)
        if element is None:
            return []
        lunar = element == 'hydro' and 'crystallize' in self.lunar
        if not lunar:
            if self.t < self.next_crystallize - 1e-9:
                return []
            self.next_crystallize = self.t + CRYSTALLIZE_S
        self.take(element, .5 * units)
        return [('lunar_crystallize' if lunar else f'crystallize_{element}', element)]

    def _on_pyro(self, units, owner, freezeable):
        found, rem = self._amplify('pyro', units)
        if rem > 1e-9 and self.held('electro') > 0.:
            spent = min(rem, self.held('electro'))
            self.take('electro', rem)
            rem = max(0., rem - spent)
            found.append(('overloaded', 'electro'))
        if rem > 1e-9 and self.held('dendro') > 0.:
            if not self.burning:
                found.append(('burning', 'dendro'))
            self.attach('pyro', rem, owner)
            self.burning = True
        elif not found:
            self.attach('pyro', units, owner)
        return found

    def _on_cryo(self, units, owner, freezeable):
        found, rem = self._amplify('cryo', units)
        if found:
            return found
        if rem > 1e-9 and self.held('electro') > 0.:
            spent = min(rem, self.held('electro'))
            self.take('electro', rem)
            rem = max(0., rem - spent)
            found.append(('superconduct', 'electro'))
        if rem > 1e-9 and self.held('hydro') > 0.:
            self.take('hydro', rem)
            if freezeable:
                self.attach('cryo', rem, owner)
            found.append(('freeze', 'hydro'))
        if not found:
            self.attach('cryo', units, owner)
        return found

    def _on_hydro(self, units, owner, freezeable):
        found, rem = self._amplify('hydro', units)
        if found:
            return found
        if rem > 1e-9 and self.held('cryo') > 0.:
            spent = min(rem, self.held('cryo'))
            if not freezeable:
                self.take('cryo', rem)
            rem = max(0., rem - spent)
            found.append(('freeze', 'cryo'))
        if rem > 1e-9 and self.held('dendro') > 0.:
            spent = min(rem, self.held('dendro') / .5)
            self.take('dendro', .5 * rem)
            rem = max(0., rem - spent)
            found.append((self._bloom(), 'dendro'))
        if rem > 1e-9 and self.held('electro') > 0.:
            self.attach('hydro', rem, owner)
            found.append(('lunar_charged' if 'charged' in self.lunar else 'electro_charged', 'electro'))
        elif not found:
            self.attach('hydro', units, owner)
        return found

    def _on_electro(self, units, owner, freezeable):
        found = [('aggravate', 'dendro')] if 'quicken' in self.gauges else []
        if self.held('pyro') > 0.:
            self.take('pyro', units)
            return found + [('overloaded', 'pyro')]
        if self.held('cryo') > 0.:
            self.take('cryo', units)
            return found + [('superconduct', 'cryo')]
        if 'dendro' in self.gauges:
            used = min(units, self.gauges['dendro'])
            self.gauges['dendro'] -= used
            self._clean()
            self._quicken(used, owner)
            found.append(('quicken', 'dendro'))
            return found + self._quicken_beside_hydro()
        self.attach('electro', units, owner)
        if self.held('hydro') > 0.:
            found.append(('lunar_charged' if 'charged' in self.lunar else 'electro_charged', 'hydro'))
        return found

    def _on_dendro(self, units, owner, freezeable):
        found = [('spread', 'dendro')] if 'quicken' in self.gauges else []
        if self.held('pyro') > 0.:
            if not self.burning:
                found.append(('burning', 'pyro'))
            self.attach('dendro', units, owner)
            self.burning = True
            return found
        if self.held('electro') > 0.:
            used = min(units, self.gauges['electro'])
            self.take('electro', used)
            self._quicken(used, owner)
            found.append(('quicken', 'electro'))
            return found + self._quicken_beside_hydro()
        if self.held('hydro') > 0.:
            self.take('hydro', 2. * units)
            return found + [(self._bloom(), 'hydro')]
        self.attach('dendro', units, owner)
        return found

    def _quicken_beside_hydro(self):
        if self.held('hydro') <= 0.:
            return []
        used = min(self.gauges['quicken'], self.held('hydro') / 2.)
        self.take('dendro', used)
        self.take('hydro', 2. * used)
        return [(self._bloom(), 'hydro')]


class MixedReactionEvents:
    """What the simulator does after one of these reactions. Everything here is skipped for teams with the simple aura."""

    def mixed_init(self):
        self.mixed = needs_mixed_aura(self.names)
        self.tl.mixed = self.mixed
        self.ascendant = False
        if not self.mixed:
            return
        self.lunar_kinds = lunar_kinds(self.names)
        self.aura = MixedAura(self.lunar_kinds)
        self.cores = []
        self.core_serial = 0
        self.core_damage = {}
        self.charged_last = -1e9
        self.charged_serial = 0
        self.charged_owner = None
        self.burning_owner = None
        self.burning_live = False
        self.lunar_sources = {}
        self.cloud_until = -1e9
        self.cloud_live = False
        self.moondrifts = []
        self.harmony_names = set()
        self.dew_until = -1e9
        self.dew_live = False
        self.moonsigns = sum(bool(character(n).get('script', {}).get('moonsign')) for n in self.names)
        self.ascendant = self.moonsigns >= 2
        self.tl.moonsigns = self.moonsigns
        self.tl.ascendant = self.ascendant
        if self.ascendant:
            self.team_window('ascendant', 0., self.tl.fight)

    def team_window(self, window, t, seconds):
        """Open a window that belongs to the whole team. Scripts and buffs call it "team:window"."""
        self.script_open('team', window, t, seconds)

    def react(self, t, name, reaction, element=None):
        """Count a reaction for gear and kits that answer to one, and record its own hit if it has one."""
        self.tl.other_triggers.setdefault(name, []).append(t)
        self.tl.mixed_reactions.append((t, name, reaction))
        if reaction in DENDRO_FIRST:
            self.team_window('dendro1', t, 6.)
        elif reaction in DENDRO_SECOND:
            self.team_window('dendro2', t, 6.)
        if reaction in ('electro_charged', 'lunar_charged', 'quicken', 'aggravate', 'hyperbloom'):
            self.electro_resonance(t)
        if self.script_triggers:
            self.script_event('reaction', name, element=ELEMENT[name] if element is None else element, reaction=reaction)

    def mixed_reaction(self, t, name, reaction, row, element):
        """Effects of one reaction caused by an elemental application."""
        if reaction in CATALYZE:
            row['catalyze'] = CATALYZE[reaction]
        elif reaction in ('bloom', 'lunar_bloom'):
            self.new_core(t, name)
            if reaction == 'lunar_bloom':
                self.start_dew(t)
        elif reaction == 'burning':
            self.burning_owner = name
            if not self.burning_live:
                self.burning_live = True
                self.push(t + BURNING_TICK_S, self.burning_tick)
        elif reaction == 'electro_charged':
            self.charged_owner = name
            if t - self.charged_last >= .5:
                self.charged_tick(None)
        elif reaction == 'lunar_charged':
            for source in {name, *(self.aura.owners.get(e) for e in ('hydro', 'electro'))} - {None}:
                self.lunar_sources[source] = t + 5.
            self.cloud_until = t + 5.
            self.team_window('cloud', t, 5.)
            if not self.cloud_live:
                self.cloud_live = True
                self.push(t + THUNDERCLOUD_S, self.cloud_tick)
        elif reaction == 'lunar_crystallize':
            self.moondrift(t, {name, self.aura.owners.get('hydro')} - {None})
        if reaction.startswith('crystallize_') or reaction == 'lunar_crystallize':
            self.team_window('shield', t, CRYSTAL_SHIELD_S)
        self.react(t, name, reaction, element)

    # ---- Dendro Cores ----------------------------------------------------------
    def new_core(self, t, name):
        if self.cores_withheld(t):
            return
        self.core_serial += 1
        bountiful = self.bountiful(t)
        self.cores.append((self.core_serial, t, name))
        self.push(t + (.4 if bountiful else CORE_LIFE_S), self.core_expires, self.core_serial)
        if len(self.cores) > MAX_CORES:
            self.core_expires(self.cores[0][0])

    def bountiful(self, t):
        """Nilou's Bountiful Cores: only for parties of Dendro and Hydro characters."""
        if any(ELEMENT[n] not in (HYDRO, DENDRO) for n in self.names):
            return False
        return any('bountiful' in kit and self.script_true(n, kit['bountiful'], t) for n, kit in self.script.items())

    def cores_withheld(self, t):
        """Nefer's Seeds of Deceit: Dendro Cores become Seeds, which never burst, Hyperbloom or Burgeon."""
        return any('withholds_cores' in kit and self.script_true(n, kit['withholds_cores'], t) for n, kit in self.script.items())

    def remove_cores(self):
        """Take every Core away without damage. Their pending expiries then find nothing."""
        self.cores = []

    def core_expires(self, serial):
        core = next((c for c in self.cores if c[0] == serial), None)
        if core is not None:
            self.cores.remove(core)
            self.core_hit('bloom', core[2])

    def burst_cores(self):
        for serial, *_ in list(self.cores):
            self.core_expires(serial)

    def touch_cores(self, t, name, element):
        """An Electro or Pyro hit turns every Core into Hyperbloom or Burgeon, unless they are Nilou's."""
        reaction = {ELECTRO: 'hyperbloom', PYRO: 'burgeon'}.get(element)
        if reaction is None or not self.cores or self.bountiful(t):
            return
        count = len(self.cores)
        self.cores = []
        for _ in range(count):
            self.react(t, name, reaction, element)
            self.core_hit(reaction, name)

    def core_hit(self, reaction, name):
        """At most two hits of one kind from one character reach an enemy within half a second."""
        kind, element, multiplier = TRANSFORM[reaction]
        times = self.core_damage.setdefault((name, reaction), [-1e9, -1e9])
        if self.now - times[0] < .5:
            return
        times[:] = [times[1], self.now]
        self.add_reaction_hit(self.now, name, kind, element, multiplier, (name,))
        if self.script_triggers:
            self.script_event('core_hit', name, element=element, reaction=reaction)

    # ---- Burning and Electro-Charged --------------------------------------------
    def burning_tick(self):
        self.aura._decay(self.now)
        if not self.aura.burning:
            self.burning_live = False
            return
        name = self.burning_owner
        self.aura.gauges['pyro'] = max(self.aura.gauges['pyro'], .8)
        kind, element, multiplier = TRANSFORM['burning']
        self.add_reaction_hit(self.now, name, kind, element, multiplier, (name,))
        self.team_window('burning', self.now, BURNING_TICK_S)
        if self.script_triggers:
            self.script_event('burning_hit', name, element=element, reaction='burning')
        self.push(self.now + BURNING_TICK_S, self.burning_tick)

    def charged_tick(self, serial):
        if serial is not None and serial != self.charged_serial:
            return
        self.aura._decay(self.now)
        if self.aura.held('hydro') <= 0. or self.aura.held('electro') <= 0.:
            return
        kind, element, multiplier = TRANSFORM['electro_charged']
        self.add_reaction_hit(self.now, self.charged_owner, kind, element, multiplier, (self.charged_owner,))
        self.aura.take('hydro', .4)
        self.aura.take('electro', .4)
        self.charged_last = self.now
        self.charged_serial += 1
        self.push(self.now + 1., self.charged_tick, self.charged_serial)

    # ---- Lunar reactions ---------------------------------------------------------
    def lunar_hit(self, label, element, multiplier, kind, names):
        """A Lunar reaction hit shared by everyone who supplied an element."""
        names = tuple(n for n in self.names if n in names)
        if not names or self.now >= self.tl.fight:
            return
        self.add_reaction_hit(self.now, names[0], LUNAR_REACTION, element, multiplier, names)
        self.tl.rows[-1].update(lunar=LUNAR_CODE[kind], label=label)
        for n in names:
            self.passive_event(n, 'lunar_hit')
        if self.script_triggers:
            self.script_event('lunar_hit', names[0], element=element, reaction=f'lunar_{kind}')

    def cloud_tick(self):
        t = self.now
        self.aura._decay(t)
        if t > self.cloud_until or self.aura.held('hydro') <= 0. or self.aura.held('electro') <= 0.:
            self.cloud_live = False
            return
        self.lunar_hit('Thundercloud', ELECTRO, THUNDERCLOUD, 'charged', {n for n, end in self.lunar_sources.items() if t < end})
        self.aura.take('hydro', .4)
        self.aura.take('electro', .4)
        self.push(t + THUNDERCLOUD_S, self.cloud_tick)

    def moondrift(self, t, names):
        self.moondrifts = [x for x in self.moondrifts if t - x < MOONDRIFT_S] + [t]
        self.harmony_names |= names
        self.team_window('moondrift', t, MOONDRIFT_S)
        if len(self.moondrifts) >= 3:
            self.lunar_hit('Moondrift Harmony', GEO, HARMONY, 'crystallize', self.harmony_names)
            self.moondrifts = []
            self.harmony_names = set()
            if self.script_triggers:
                self.script_event('harmony', self.names[0])

    def start_dew(self, t):
        self.dew_until = t + DEW_S
        if not self.dew_live:
            self.dew_live = True
            self.add_dew(1.)
            self.push(t + DEW_S, self.dew_tick)

    def add_dew(self, amount):
        place = 'team', 'dew'
        self.script_counts[place] = min(3., self.script_counts.get(place, 0.) + amount)

    def dew_tick(self):
        if self.now > self.dew_until + 1e-9:
            self.dew_live = False
            return
        self.add_dew(1.)
        self.push(self.now + DEW_S, self.dew_tick)

    def mixed_cast(self, t, name, ability):
        """Ascendant Gleam: a Skill or Burst by someone without a Moonsign blesses the party. Only the newest blessing counts."""
        if not self.ascendant or ability not in ('skill', 'burst') or character(name).get('script', {}).get('moonsign'):
            return
        for other in self.names:
            self.script_close(other, 'blessing', t)
        self.script_open(name, 'blessing', t, BLESSING_S)


def team_buffs(tl):
    """(character, buff) for elemental resonance and the Moonsign blessing, in the format of gdu.kit_buffs."""
    if not tl.names:
        return
    elements = [ELEMENT[n] for n in tl.names]
    first = tl.names[0]
    if elements.count(GEO) >= 2:
        yield first, {'stat': 'dmg', 'value': .15, 'to': 'active', 'while': 'shielded'}
        yield first, {'stat': 'res', 'value': .2, 'el': 'geo', 'while': 'shielded'}
    if elements.count(DENDRO) >= 2:
        yield first, {'stat': 'em', 'value': 50, 'to': 'party'}
        yield first, {'stat': 'em', 'value': 30, 'to': 'party', 'while': 'team:dendro1'}
        yield first, {'stat': 'em', 'value': 20, 'to': 'party', 'while': 'team:dendro2'}
    for name in tl.names:
        if (name, 'blessing') in tl.windows:
            stat, share = BLESSING[ELEMENT[name]]
            yield name, {'stat': 'reaction_dmg', 'reactions': ['lunar'], 'value': {'of': stat, 'x': share, 'cap': BLESSING_CAP}, 'to': 'party',
                         'while': 'blessing'}


def lunar_damage(tl, i, x, raw, res, contributors, values):
    """One character's Lunar hits. Shares of reaction hits are added to values, to be ranked once everyone's are known."""
    a = tl.arrays
    base = (1. + x.get('lunar_base', 0.)) * (1. + 6. * x['em'] / (x['em'] + 2000.) + x['reaction_dmg'])
    crit_rate = np.clip(x['cr'] + x['reaction_cr'], 0., 1.)
    crit = (1. + x.get('lunar_elev', 0.)) * (1. + crit_rate * (x['cd'] + x['reaction_cd'])) * res
    direct = (a['kind'] == LUNAR) & (a['owner'] == i)
    multiplier = LUNAR_DIRECT[a['lunar'].astype(int)]
    add = x.get('reaction_add', 0.)
    hit = (raw * a['mult'] * multiplier * base + add) * crit
    values.append(LEVEL_90 * a['mult'] * base * crit * contributors[i] * (a['kind'] == LUNAR_REACTION))
    return np.where(direct, hit, 0.)


def reaction_mask(tl, reactions):
    """Hits that belong to one of these reactions. "lunar" means all three Lunar ones."""
    a = tl.arrays
    mask = np.zeros(len(a['t']), dtype=bool)
    for name in reactions:
        if name in KIND_OF:
            mask |= a['kind'] == KIND_OF[name]
        elif not tl.mixed:
            continue
        elif name in CATALYZE:
            mask |= a['catalyze'] == CATALYZE[name]
        elif name == 'lunar':
            mask |= a['lunar'] > 0.
        else:
            mask |= a['lunar'] == LUNAR_CODE[name[len('lunar_'):]]
    return mask


def transformative_damage(tl, x, res, mine):
    """Damage of the chosen reaction hits, which use Elemental Mastery and only crit when a kit says so."""
    a = tl.arrays
    bonus = x['reaction_dmg'] + x['overload_dmg'] * (a['kind'] == OVERLOADED) + x['superconduct_dmg'] * (a['kind'] == SUPERCONDUCT)
    damage = a['mult'] * LEVEL_90 * (1. + 16. * x['em'] / (x['em'] + 2000.) + bonus) + x.get('reaction_add', 0.)
    return (damage * (1. + np.clip(x['reaction_cr'], 0., 1.) * x['reaction_cd']) * res)[:, mine]


def catalyze_damage(tl, x):
    """Flat damage Aggravate and Spread add to the hit that triggers them."""
    return tl.arrays['catalyze'] * LEVEL_90 * (1. + 5. * x['em'] / (x['em'] + 1200.) + x['reaction_dmg'])


def moon_sets(tl, gear, stats):
    """Night of the Sky's Unveiling and Silken Moon's Serenade. Their effects are shared, and copies don't stack."""
    t = tl.arrays['t']
    moonsigns = getattr(tl, 'moonsigns', 2 if tl.ascendant else 0)
    grade = 2. if moonsigns >= 2 else 1. if moonsigns == 1 else 0.
    lunar = np.array(sorted(x for x, _, reaction in tl.mixed_reactions if reaction.startswith('lunar_')))
    intent = np.zeros(len(t), dtype=bool)
    devotion = np.zeros(len(t), dtype=bool)
    for i, (name, g) in enumerate(zip(tl.names, gear)):
        if g.artifact_set == 'NotSU':
            starts = [x for x in lunar if any(a <= x < b for a, b, who in tl.on_field if who == name)]
            live = _open(t, starts, 4.)
            stats[name]['cr'] = stats[name]['cr'] + .15 * grade * live
            intent |= live
        elif g.artifact_set == 'SMS':
            mine = (tl.arrays['owner'] == i) & (tl.arrays['element'] != NEUTRAL)
            devotion |= _open(t, t[mine], 8.)
    kinds = intent.astype(float) + devotion
    for x in stats.values():
        x['em'] = x['em'] + 60. * grade * devotion
        x['reaction_dmg'] = x['reaction_dmg'] + .1 * kinds * reaction_mask(tl, ['lunar'])


def _open(t, starts, seconds):
    """Times covered by a window that starts just after each of these moments."""
    starts = np.sort(np.asarray(starts, dtype=float))
    if not len(starts):
        return np.zeros(len(t), dtype=bool)
    seen = np.searchsorted(starts, t, side='left')
    return (seen > 0) & (t - starts[np.maximum(seen - 1, 0)] <= seconds)


def deepwood_mask(tl, holders):
    """Dendro hits within 8 s of a Skill or Burst hit by someone with four pieces of Deepwood Memories."""
    a = tl.arrays
    hits = np.isin(a['owner'], holders) & np.isin(a['group'], (GROUP['skill'], GROUP['burst']))
    return _open(a['t'], a['t'][hits], 8.) & (a['element'] == DENDRO)


def rank_shares(values):
    """Each contributor's share of a Lunar reaction hit: full for the strongest, less for the others. Shape (character, ...)."""
    values = np.stack(values)
    order = np.argsort(np.argsort(-values, axis=0, kind='stable'), axis=0)
    return values * RANK_WEIGHTS[order]
