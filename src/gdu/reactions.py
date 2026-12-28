"""Aura gauge model, Polestar Field tracking and the ICD helper."""
from __future__ import annotations

from .data import mechanics
from .constants import *
from .mixed_reactions import CRYSTALLIZE_S, MixedReactionEvents

_TABLE = mechanics()["polestar_table"]
HITS = _TABLE["hits"]
MULTS = _TABLE["reaction_multiplier"]
BONUS = _TABLE["cryo_electro_dmg_bonus"]
WINDOW = _TABLE["window_s"]
REACTION_LABELS = {
    SWIRL_REACTION: 'Stellar Swirl trigger', VORTEX: 'Stellar Vortex',
    ORDINARY_SWIRL: 'Ordinary Swirl', SUPERCONDUCT: 'Superconduct',
    OVERLOADED: 'Overloaded', BLOOM: 'Bloom', HYPERBLOOM: 'Hyperbloom', BURGEON: 'Burgeon', BURNING: 'Burning',
    ELECTRO_CHARGED: 'Electro-Charged', LUNAR_REACTION: 'Lunar reaction',
}
SWIRLABLE = ('cryo', 'electro', 'hydro', 'pyro')
# KQM elemental gauge theory: triggering element, aura, reaction, damage and gauge multipliers.
AMPLIFY = {
    ('pyro', 'cryo'): ('melt', 2., 2.), ('cryo', 'pyro'): ('melt', 1.5, .5),
    ('hydro', 'pyro'): ('vaporize', 2., 2.), ('pyro', 'hydro'): ('vaporize', 1.5, .5),
}


def reaction_multiplier(hits: int) -> float:
    return MULTS[min(max(int(hits), 0), 12)]


def polestar_bonus(hits: int) -> float:
    return BONUS[min(max(int(hits), 0), 12)]


class ICD:
    """Standard Genshin ICD. A tag applies on hit 1, then every Nth hit or after T seconds."""

    def __init__(self, hits=3, seconds=2.5):
        self.hits, self.seconds = hits, seconds
        self.count = 0
        self.last = -1e9

    def check(self, t: float) -> bool:
        if t - self.last >= self.seconds or self.count == 0:
            self.count, self.last = 1, t
            return True
        self.count += 1
        if self.count > self.hits:
            # Standard Genshin ICD: the hit counter and time timer are independent (hit procs don't reset self.last).
            self.count = 1
            return True
        return False


class Aura:
    """Single target gauge model for Cryo and Electro.

    Applying onto nothing makes an aura with 80% of the applied gauge. A matching element
    refreshes to the larger gauge. An opposite element triggers Superconduct at 1:1 and
    does not itself leave an aura.
    """

    def __init__(self):
        self.element = None
        self.gauge = 0.0
        self.rate = 0.0
        self.t = 0.0
        self.cryo_owners = set()
        self.next_crystallize = -1e9

    def _decay(self, t):
        if self.element is not None:
            self.gauge -= self.rate * (t - self.t)
            if self.gauge <= 0:
                self.element, self.gauge = None, 0.0
                self.cryo_owners.clear()
        self.t = t

    def apply(self, element: str, units: float, t: float) -> bool:
        """Returns True if this application triggers Superconduct / Stellar-Conduct."""
        self._decay(t)
        if self.element is None:
            self.element = element
            self.gauge = 0.8 * units
            self.rate = 0.8 * units / (2.5 * units + 7.0)
            return False
        if self.element == element:
            self.gauge = max(self.gauge, 0.8 * units)
            return False
        self.gauge -= units
        if self.gauge <= 0:
            self.element, self.gauge = None, 0.0
        return True

    def application(self, element, units, t, owner=None, freezeable=False):
        """Apply elemental gauge to the single target, returning its reaction and contributors."""
        self._decay(t)
        if element == 'anemo':
            if self.element not in SWIRLABLE:
                return None, ()
            previous = self.element
            contributors = tuple(sorted(self.cryo_owners | ({owner} if owner else set())))
            self.gauge -= .5 * units
            if self.gauge <= 0:
                self.element = None
                self.gauge = 0.
            return 'swirl_' + previous, contributors
        if element == 'geo':
            if self.element not in SWIRLABLE or t < self.next_crystallize - 1e-9:
                return None, ()
            self.next_crystallize = t + CRYSTALLIZE_S
            previous = self.element
            self.consume(.5 * units)
            return 'crystallize_' + previous, ()
        previous = self.element
        if (element, previous) in AMPLIFY:
            reaction, factor, gauge = AMPLIFY[element, previous]
            self.consume(gauge * units)
            return f'{reaction}_{factor:g}', ()
        if {previous, element} == {'pyro', 'electro'}:
            self.consume(units)
            return 'overloaded', ()
        if previous and previous != element and {previous, element} == {'cryo', 'hydro'}:
            if freezeable:
                self.element = 'cryo'
                self.gauge = max(self.gauge, .8 * units)
                if element == 'cryo' and owner:
                    self.cryo_owners.add(owner)
            else:
                self.gauge -= units
                if self.gauge <= 0:
                    self.element = None
                    self.gauge = 0.
                    self.cryo_owners.clear()
            return 'freeze', ()
        if previous and previous != element and {previous, element} == {'cryo', 'electro'}:
            self.gauge -= units
            if self.gauge <= 0:
                self.element = None
                self.gauge = 0.
                self.cryo_owners.clear()
            return 'superconduct', ()
        if previous and previous != element and {previous, element} == {'electro', 'hydro'}:
            self.cryo_owners.clear()
            self.element = element
            self.gauge = .8 * units
            self.rate = .8 * units / (2.5 * units + 7.)
            return 'electro_charged', ()
        if previous != element:
            self.cryo_owners.clear()
        self.element = element
        self.gauge = max(self.gauge, .8 * units) if previous == element else .8 * units
        self.rate = .8 * units / (2.5 * units + 7.)
        if element == 'cryo' and owner:
            self.cryo_owners.add(owner)
        return None, ()

    def consume(self, units):
        self.gauge -= units
        if self.gauge <= 0:
            self.element = None
            self.gauge = 0.
            self.cryo_owners.clear()


class StellarVortex:
    """One Vortex, three seconds, level 2 at three triggers, early explosion at six."""

    def __init__(self):
        self.token = 0
        self.active = None

    def trigger(self, t, owner, contributors, enhanced=False):
        if self.active is None:
            self.token += 1
            self.active = dict(token=self.token, start=t, owner=owner, count=1, contributors=set(contributors), enhanced=enhanced)
            return t + 3., self.token
        self.active['count'] += 1
        self.active['owner'] = owner  # meropide.cn: the explosion's source is the last trigger's source
        self.active['contributors'].update(contributors)
        if self.active['count'] >= 6:
            return t, self.active['token']
        return None

    def explode(self, token):
        if self.active is None or self.active['token'] != token:
            return None
        result = self.active
        self.active = None
        result['multiplier'] = 3. if result['enhanced'] or result['count'] >= 3 else 2.
        return result


class ReactionEvents(MixedReactionEvents):
    """Reaction event handling used by the single Simulator for either carry."""

    def apply_aura(self, element, units, t, owner):
        reaction, contributors = self.aura.application(element, units, t, owner, self.sc.freezeable)
        if reaction == 'superconduct' and self.has_stellar_conduct_linchpin:
            reaction = 'stellar_conduct'
        elif reaction == 'swirl_cryo' and self.has_stellar_swirl_linchpin:
            reaction = 'stellar_swirl'
        return reaction, contributors

    def on_cryo_electro_reaction(self, t, name, reaction, row):
        """Apply the effects of the Cryo/Electro reaction and report whether it was Stellar."""
        if reaction == 'stellar_conduct':
            self.on_stellar_trigger(t, name, row)
            return True
        if reaction == 'superconduct':
            self.tl.other_triggers.setdefault(name, []).append(t)
            self.electro_resonance(t)
            self.superconduct_until = t + 12.
            # KQM TCL: at most two Superconduct damage instances per target in 0.5 s.
            older, latest = self.superconduct_damage_times
            if t - older >= .5:
                self.superconduct_damage_times = (latest, t)
                self.add_reaction_hit(t, name, SUPERCONDUCT, CRYO, 1.5, (name,))
        return False

    def consume_quill(self, name, t, kind, element):
        if 'Vody' not in self.members or t >= self.vody_quill_until:
            return 0.
        wandering = (self.vortex.active is not None and self.vortex.active.get('wandering', False)) or t < self.wandering_until
        eligible = kind in (STELLAR, SWIRL_REACTION, VORTEX) if wandering else kind == TALENT and element in (CRYO, HYDRO)
        if kind in (SWIRL_REACTION, VORTEX) and not self.sc.quill_reactions:
            eligible = False
        if not eligible:
            return 0.
        key = 'lead' if self.owner_on_field(name, t) else 'chorus'
        value = getattr(self, key)
        if value > 0:
            setattr(self, key, value - 1)
            return 1.
        return 0.

    def on_swirl_trigger(self, t, name, contributors):
        self.tl.triggers.setdefault(name, []).append(t)
        self.tl.swirl_triggers.setdefault(name, []).append(t)
        self.diona_treasure(t)
        self.swirl_until = t + (12. if 'Vody' in self.members and t < self.vody_until else 8.)
        self.tl.swirl_events.append(dict(t=t, event='trigger', owner=name, contributors=list(contributors),
                                         radiance_until=self.swirl_until))
        enhanced = 'Tsaritsa' in self.members and t - self.vortex_enhance_last >= 1.
        if enhanced:
            self.vortex_enhance_last = t
        schedule = self.vortex.trigger(t, name, contributors, enhanced)
        if 'Vody' in self.members and t < self.vody_until:
            self.vortex.active['wandering'] = True
            self.vody_anemo_until = t + 6.
        if schedule:
            self.push(schedule[0], self.explode_vortex, schedule[1])
        self.add_reaction_hit(t, name, SWIRL_REACTION, ANEMO, .75, contributors)

    def add_reaction_hit(self, t, owner, kind, element, mult, contributors):
        if t >= self.tl.fight:
            return
        state = self._snapshot_state(t, element)
        participants = self._hit_states(t, owner, REACTION_LABELS[kind], kind, element, (mult, tuple(contributors)), state)
        for i, n in enumerate(self.names):
            participants[i]['quill'] = self.consume_quill(n, t, kind, element) if n in contributors else 0.
        owner_idx = self.owner_id[owner]
        snap = participants[owner_idx]
        row = dict(t=t, owner=owner_idx, kind=kind, element=element, group=GROUP['none'],
                 label=REACTION_LABELS[kind], mv_atk=0., mv_em=0., mult=mult, toast=0.,
                 reaction=float(kind in (SWIRL_REACTION, VORTEX)), states=participants, contributors=tuple(contributors),
                 active_owner=self.owner_id.get(state[0], -1), **snap)
        self.tl.rows.append(row)
        if kind in (SWIRL_REACTION, VORTEX) and 'CMC' in self.members:
            self.cmc_blade_gain(t)

    def explode_vortex(self, token):
        v = self.vortex.explode(token)
        if not v:
            return
        t = self.now
        if v.get('wandering', False):
            self.wandering_until = t + 5.
            self.vody_anemo_until = t + 6.
        self.add_reaction_hit(t, v['owner'], VORTEX, CRYO, v['multiplier'], v['contributors'])
        cryo = [name for name in v['contributors'] if ELEMENT[name] == CRYO]
        if cryo:
            # One explosion applies one unit, regardless of contributor count.
            # Ownership attribution must not create extra elemental applications.
            reaction, _ = self.apply_aura('cryo', 1., t, cryo[0])
            if self.aura.element == 'cryo':
                self.aura.cryo_owners.update(cryo)
            # meropide.cn: this Cryo can react with Electro, with the explosion's source as the trigger.
            self.on_cryo_electro_reaction(t, v['owner'], reaction, self.tl.rows[-1])
        self.tl.swirl_events.append(dict(t=t, event='vortex', owner=v['owner'], level=2 if v['multiplier'] == 3. else 1, contributors=list(v['contributors'])))


class Polestar:
    """Records element applications in fixed windows.

    Each window uses the previous window's applications. Tsaritsa's Starlight
    Prism grants the first buff immediately, before any applications are recorded.
    """

    def __init__(self, duration: float, lament: str = "off", instant_on_prism: bool = False, grace: float = 0.0):
        self.duration = duration
        # meropide.cn (Stellar reactions page, 2026-11): the Radiance buff stays about 1 s after the Field ends, and a new Field
        # formed in that time keeps the stacks and the 4 s window clock. grace=0 is the old behaviour.
        self.grace = grace
        self.lament = lament
        self.instant_on_prism = instant_on_prism
        self.expiry = -1e9
        self.window_start = None
        self.recording = 0
        self.current = 0
        self.has_buff = False
        self.bonus_grants = 0

    def active(self, t: float) -> bool:
        """Radiance: Stellar-Conduct (and its buffs) holds: the Field exists, or ended less than `grace` seconds ago."""
        return t <= self.expiry + self.grace

    def field(self, t: float) -> bool:
        """The Field itself exists, so applications on enemies inside it are counted."""
        return t <= self.expiry

    def _grant_buff(self):
        hits = self.recording
        if self.lament == "plus_one":
            hits += 1
        elif self.lament == "cumulative":
            self.bonus_grants += 1
            hits += self.bonus_grants
        self.current = min(hits, 12)
        self.has_buff = True
        self.recording = 0

    def _roll(self, t):
        if self.window_start is None:
            return
        while t - self.window_start >= WINDOW:
            self.window_start += WINDOW
            self._grant_buff()
            if not self.active(self.window_start):
                self.window_start = None
                self.has_buff = False
                self.current = 0
                self.bonus_grants = 0
                return

    def trigger(self, t: float):
        self._roll(t)
        if self.active(t):
            self.expiry = t + self.duration
            return
        self.expiry = t + self.duration
        self.window_start = t
        self.recording = 0
        self.current = 0
        self.bonus_grants = 0
        self.has_buff = False
        if self.instant_on_prism:
            self._grant_buff()

    def record(self, t: float):
        self._roll(t)
        if self.field(t):
            self.recording += 1

    def state(self, t: float):
        """Returns (reaction multiplier, Cryo/Electro bonus, in field)."""
        self._roll(t)
        if not self.active(t):
            return 1.0, 0.0, False
        if not self.has_buff:
            return 1.0, 0.0, True
        return reaction_multiplier(self.current), polestar_bonus(self.current), True
