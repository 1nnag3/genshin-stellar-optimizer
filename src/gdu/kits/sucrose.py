"""Sucrose actions on the shared chronological engine (added 2026-11-13; kit from Gachabase, timings assumed).

Turn: Skill (two charges at C1), then Burst when the plan Bursts her this rotation. The Burst ticks Anemo every 2 s for
6 s (8 s at C2). From the first tick that meets a Cryo, Electro or Hydro aura, each tick also deals absorbed-element damage
of that element. Her buffs are timers read by the snapshot:
- A1 (suc_a1_until, per element): +50 EM to party members of the swirled element, after her Swirl or Stellar Swirl.
- A4 (suc_share_until): party members get 20% of her EM, after her Skill or Burst hits (resolved in evaluate).
- C6 (suc_c6_until / suc_c6_elem): +20% DMG of the absorbed element during the Burst.
"""
from __future__ import annotations
from typing import *
from ..constants import *


class SucroseActions:
    def suc_init(self):
        self.suc_a1_until = {}
        self.suc_share_until = -1e9
        self.suc_c6_until = -1e9
        self.suc_c6_elem = None
        self.suc_swirled_this_turn = set()
        self.suc_charges_ready = [-1e9] * (2 if self.members['Sucrose'].cons >= 1 else 1) if 'Sucrose' in self.members else []

    def _suc_target_element(self):
        """Carry element to VV-shred on this team ('cryo', 'electro', 'hydro', or None)."""
        if self.plan.mitya_mode == 'overload':
            return 'electro'
        if self.plan.carry_mode == 'Mizuki':
            return 'cryo'
        if self.plan.carry_mode:
            return {CRYO: 'cryo', ELECTRO: 'electro', HYDRO: 'hydro'}.get(ELEMENT.get(self.plan.carry_mode))
        if self.plan.tsaritsa_mode == 'honor' and 'Tsaritsa' in self.members:
            return 'cryo'
        if 'Sandrone' in self.members or 'Vesna' in self.members:
            return 'cryo'
        return None

    def turn_sucrose(self, t, cycle):
        n = 'Sucrose'
        cfg = self.cfg[n]
        tm = cfg['timings_assumed']
        turn_start = t
        self.suc_swirled_this_turn = set()
        want_str = self._suc_target_element()
        want_el = {'cryo': CRYO, 'electro': ELECTRO, 'hydro': HYDRO}.get(want_str)
        # Skill: use a charge if one is ready, otherwise wait for the earliest.
        ready = min(self.suc_charges_ready)
        t = max(t, ready)
        i = self.suc_charges_ready.index(ready)
        self.cast(n, 'skill', t)
        # Charges recharge one at a time, each taking the full cooldown after the previous one.
        self.suc_charges_ready[i] = max(t, max(self.suc_charges_ready)) + cfg['skill_cd'] if len(self.suc_charges_ready) > 1 else t + cfg['skill_cd']
        self.set_cd(n, 'skill', t, 0. if min(self.suc_charges_ready) <= t else min(self.suc_charges_ready) - t)
        self.push(t + .3 * self.ts, self.suc_skill_hit)
        t += tm['skill_cast_s'] * self.ts
        self.drive(t)
        when = self.try_burst(n, t) if self.q_this_cycle(n, cycle) else None
        if when is not None:
            t = when
            self.push(t, self.suc_burst, t)
            t += tm['burst_cast_s'] * self.ts
            self.drive(t)
        # If Skill/Burst missed swirling the carry's element (e.g. an off-field hit just cleared the aura),
        # wait briefly for the next off-field tick and weave a fast catalyst N1 so VV actually triggers.
        need = (want_el is not None and want_el not in self.suc_swirled_this_turn) or (want_el is None and not self.suc_swirled_this_turn)
        if need and t < self.tl.fight:
            deadline = min(self.tl.fight - 1e-6, max(turn_start + 1.0, t + 1.5))
            self.aura._decay(t)
            got = (self.aura.element == want_str) if want_str else (self.aura.element in ('cryo', 'electro', 'hydro'))
            while not got and self.heap and self.heap[0][0] <= deadline:
                ev_t = self.heap[0][0]
                self.drive(ev_t + 1e-9)
                t = max(t, ev_t)
                self.aura._decay(t)
                got = (self.aura.element == want_str) if want_str else (self.aura.element in ('cryo', 'electro', 'hydro'))
            if got or (self.aura.element in ('cryo', 'electro', 'hydro') and not self.suc_swirled_this_turn):
                self.push(t + tm['na1_hit_s'] * self.ts, self.suc_n1_hit)
                t += tm['na1_cast_s'] * self.ts
                self.drive(t)
        return t

    def suc_n1_hit(self):
        t = self.now
        n = 'Sucrose'
        # Normal Attack triggers Swirl (VV + A1), NOT A4 (which requires Skill or Burst).
        self.add_hit(t, n, 'Normal 1', TALENT, ANEMO, 'na', mv_atk=self.mv(n, 'na_1'), apply_tag='suc_n1')

    def suc_skill_hit(self):
        t = self.now
        n = 'Sucrose'
        self.add_hit(t, n, 'Skill', TALENT, ANEMO, 'skill', mv_atk=self.mv(n, 'skill'), apply_tag='free')
        self.suc_share_until = t + self.cfg[n]['passives']['a4_s']
        self.emit_particle(t, n, ANEMO, float(self.cfg[n]['timings_assumed']['skill_particles']))

    def suc_burst(self, t):
        cfg = self.cfg['Sucrose']
        dur = 6. + (cfg['constellations']['c2_burst_extra_s'] if self.members['Sucrose'].cons >= 2 else 0.)
        tick_s = cfg['timings_assumed']['burst_tick_s']
        self.suc_absorbed = None
        last_tick = t + .2
        k = 1
        while k * tick_s <= dur + 1e-9:
            last_tick = t + .2 + k * tick_s
            self.push(last_tick, self.suc_burst_tick)  # meropide.cn: first hit ~2.2 s
            k += 1
        self.suc_burst_end = max(t + dur, last_tick + .02)

    def suc_burst_tick(self):
        t = self.now
        n = 'Sucrose'
        # KQM TCL: Sucrose's Burst Anemo hits and absorbed hits have no ICD (every 2.0 s tick applies).
        self.add_hit(t, n, 'Burst', TALENT, ANEMO, 'burst', mv_atk=self.mv(n, 'burst_dot'), apply_tag='free')
        self.suc_share_until = t + self.cfg[n]['passives']['a4_s']
        if self.suc_absorbed is not None:
            self.add_hit(t + .01, n, 'Burst absorbed', TALENT, self.suc_absorbed, 'burst', mv_atk=self.mv(n, 'burst_absorb'), apply_tag='free')
        else:
            # meropide.cn: the Eye can take an element only after its first attack (Anemo first, then the absorbed hit).
            self.aura._decay(t)
            el = {'cryo': CRYO, 'electro': ELECTRO, 'hydro': HYDRO}.get(self.aura.element)
            if el is not None:
                self.suc_absorbed = el
                if self.members[n].cons >= 6:
                    self.suc_c6_elem = el
                    self.suc_c6_until = self.suc_burst_end

    def suc_on_swirl(self, t, reaction):
        """A1: called from apply_element when Sucrose's Anemo hit Swirls."""
        el = CRYO if reaction == 'stellar_swirl' else {'swirl_cryo': CRYO, 'swirl_electro': ELECTRO, 'swirl_hydro': HYDRO}.get(reaction)
        if el is not None:
            self.suc_a1_until[el] = t + self.cfg['Sucrose']['passives']['a1_s']
            if self.owner_on_field('Sucrose', t):
                self.suc_swirled_this_turn.add(el)
