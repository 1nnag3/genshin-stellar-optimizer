"""Yumemizuki Mizuki actions on the shared chronological engine (added 2026-11-24; kit from meropide.cn, timings assumed).

Mizuki is an on-field Stellar Swirl driver (plan carry_mode 'Mizuki'). Her turn: Skill into Dreamdrifter, Burst inside it
when the plan and Energy allow, then she holds the field until Dreamdrifter ends (5 s, +2.5 s twice from A1). Dreamdrifter
ends when she leaves the field, so the turn is exactly as long as the state.

- Periodic hits every 0.75 s; every other one applies Anemo, so with Cryo on the enemy they trigger Stellar Swirl.
- 廓然梦生: after her own (Stellar) Swirl, her next periodic hit gains 1000% EM (once per 2.5 s); in Radiance: Stellar Swirl
  (8 s after any party Stellar Swirl) that hit also deals 1000% EM direct Stellar Swirl damage.
- Burst: one hit, then a Snack every 1.5 s (8 in all) that explodes for Anemo damage (full HP assumed).
- C1: Twenty-Three Nights' Awaiting, consumed by an Anemo Swirl / Stellar Swirl for extra damage.
Buffs that depend on her final EM (party Stellar Swirl bonus, 10% EM share, C2, C6) are resolved in gdu.evaluate from the
miz_dd row flag; buffs known at simulation time (A4 EM, C2 RES) are in the snapshot.
"""
from __future__ import annotations
from typing import *
from ..constants import *

NAME = 'Mizuki'


class MizukiActions:
    def miz_init(self):
        self.miz_token = 0
        self.miz_dd_start = -1e9
        self.miz_dd_until = -1e9
        self.miz_ext = 0
        self.miz_ext_last = -1e9
        self.miz_boost_pending = False
        self.miz_boost_last = -1e9
        self.miz_particles = 0
        self.miz_particle_last = -1e9
        self.miz_radiance_until = -1e9
        self.miz_a4_until = -1e9
        self.miz_c1_until = -1e9
        self.miz_burst_token = 0
        self.miz_c4_left = 0

    def miz_dd(self, t) -> bool:
        """Dreamdrifter is active (she is on field: the state ends when she leaves)."""
        return self.miz_dd_start <= t <= self.miz_dd_until + 1e-9

    def turn_mizuki(self, t, cycle):
        n = NAME
        cfg = self.cfg[n]
        tm = cfg['timings_assumed']
        sk = cfg['skill']
        t = self.wait_ready(n, 'skill', t)
        self.cast(n, 'skill', t)
        self.set_cd(n, 'skill', t, cfg['skill_cd'])
        self.miz_token += 1
        token = self.miz_token
        self.miz_dd_start = t
        self.miz_dd_until = t + sk['dreamdrifter_s']
        self.miz_ext = 0
        self.miz_ext_last = -1e9
        self.miz_boost_pending = False
        self.miz_particles = 0
        self.push(t + tm['skill_hit_s'] * self.ts, self.miz_open, token)
        self.push(t + sk['first_dot_s'], self.miz_tick, token, 1)
        if self.members[n].cons >= 1:
            # meropide: the first mark goes on at once when Dreamdrifter starts.
            self.push(t, self.miz_c1_mark, token)
        t += tm['skill_cast_s'] * self.ts
        self.drive(t)
        when = self.try_burst(n, t, max_wait=0.) if self.q_this_cycle(n, cycle) else None
        if when is not None:
            t = when
            self.push(t, self.miz_burst, t)
            t += tm['burst_cast_s'] * self.ts
            self.drive(t)
        # Hold the field until Dreamdrifter ends; an A1 extension during the wait moves the end, so drive again.
        while True:
            end = self.miz_dd_until
            self.drive(end - 1e-9)
            if self.miz_dd_until <= end + 1e-12 or end >= self.tl.fight:
                break
        return max(t, self.miz_dd_until)

    def miz_open(self, token):
        t = self.now
        if token != self.miz_token:
            return
        self.add_hit(t, NAME, 'Skill', TALENT, ANEMO, 'skill', mv_atk=self.mv(NAME, 'skill'), apply_tag='free')
        self.miz_particle(t)

    def miz_tick(self, token, k):
        t = self.now
        n = NAME
        if token != self.miz_token or not self.miz_dd(t):
            return
        p = self.cfg[n]['passives']
        mv_em = 0.
        boosted = self.miz_boost_pending
        if boosted:
            self.miz_boost_pending = False
            mv_em = p['radiance_dot_boost_em']
        # meropide: every other periodic hit applies 1U Anemo (hits 1, 3, 5, ...).
        tag = 'free' if k % 2 == 1 else None
        self.add_hit(t, n, 'Dreamdrifter boosted' if boosted else 'Dreamdrifter', TALENT, ANEMO, 'skill',
                     mv_atk=self.mv(n, 'skill_dot'), mv_em=mv_em, apply_tag=tag)
        self.miz_particle(t)
        if boosted and t < self.miz_radiance_until:
            delay = self.cfg[n]['timings_assumed']['radiance_extra_delay_s']
            self.push(t + delay, self.miz_stellar_hit, 'Radiance extra', p['radiance_extra_em'])
        self.push(t + self.cfg[n]['skill']['dot_interval_s'], self.miz_tick, token, k + 1)

    def miz_stellar_hit(self, label, mv_em):
        """Damage counted as Stellar Swirl reaction damage: a direct Stellar Swirl hit that applies no element."""
        t = self.now
        self.add_hit(t, NAME, label, STELLAR, ANEMO, 'skill', mv_em=mv_em, extra={'reaction': 1.})

    def miz_particle(self, t):
        part = self.cfg[NAME]['skill']['particles']
        if self.miz_particles < part['max_per_dreamdrifter'] and t - self.miz_particle_last >= part['icd_s'] - 1e-9:
            self.miz_particles += 1
            self.miz_particle_last = t
            self.emit_particle(t, NAME, ANEMO, float(part['per_hit']))

    def miz_burst(self, t):
        n = NAME
        cfg = self.cfg[n]
        b = cfg['burst']
        self.add_hit(t + cfg['timings_assumed']['burst_hit_s'] * self.ts, n, 'Burst', TALENT, ANEMO, 'burst', mv_atk=self.mv(n, 'burst'), apply_tag='free')
        self.miz_burst_token += 1
        self.miz_c4_left = cfg['constellations']['c4_max']
        for k in range(1, b['snacks'] + 1):
            self.push(t + k * b['snack_interval_s'], self.miz_snack_spawn, self.miz_burst_token)

    def miz_snack_spawn(self, token):
        t = self.now
        cfg = self.cfg[NAME]
        # Assumed: a Snack made while she floats in Dreamdrifter (larger pickup range) is picked up 0.5 s later;
        # any other Snack explodes when it times out (4 s, Fandom).
        if self.miz_dd(t):
            self.push(t + cfg['timings_assumed']['snack_pickup_s'], self.miz_snack_burst, token, True)
        else:
            self.push(t + cfg['burst']['snack_timeout_s'], self.miz_snack_burst, token, False)

    def miz_snack_burst(self, token, picked):
        t = self.now
        n = NAME
        self.add_hit(t, n, 'Munen Shockwave', TALENT, ANEMO, 'burst', mv_atk=self.mv(n, 'snack'), apply_tag='miz_snack')
        c = self.cfg[n]['constellations']
        if picked and self.members[n].cons >= 4 and token == self.miz_burst_token and self.miz_c4_left > 0:
            self.miz_c4_left -= 1
            self.add_flat(t, n, c['c4_energy'], 'Mizuki C4')

    def miz_c1_mark(self, token):
        t = self.now
        if token != self.miz_token or not self.miz_dd(t):
            return
        c = self.cfg[NAME]['constellations']
        self.miz_c1_until = t + c['c1_duration_s']
        self.push(t + c['c1_interval_s'], self.miz_c1_mark, token)

    def miz_on_swirl(self, t, name, reaction):
        """Called from apply_element for every Anemo Swirl or Stellar Swirl while Mizuki is in the team."""
        n = NAME
        p = self.cfg[n]['passives']
        if reaction == 'stellar_swirl':
            self.miz_radiance_until = t + p['radiance_state_s']
        if name == n and self.miz_dd(t):
            if self.miz_ext < p['a1_max'] and t - self.miz_ext_last >= p['a1_icd_s'] - 1e-9:
                self.miz_ext += 1
                self.miz_ext_last = t
                self.miz_dd_until += p['a1_extend_s']
            if t - self.miz_boost_last >= p['radiance_dot_boost_icd_s'] - 1e-9:
                self.miz_boost_last = t
                self.miz_boost_pending = True
        if self.members[n].cons >= 1 and t < self.miz_c1_until:
            # C1: the mark is consumed. The reaction row just recorded gets the additive bonus (resolved with her EM in evaluate).
            self.miz_c1_until = -1e9
            c = self.cfg[n]['constellations']
            row = self.tl.rows[-1] if self.tl.rows else None
            if row is not None and row['t'] == t and row['kind'] in (SWIRL_REACTION, ORDINARY_SWIRL):
                row['miz_c1'] = c['c1_stellar_additive_em'] if row['kind'] == SWIRL_REACTION else c['c1_swirl_additive_em']
            if t < self.miz_radiance_until:
                self.push(t + .05, self.miz_stellar_hit, 'C1 extra', c['c1_radiance_extra_em'])
            else:
                self.push(t + .05, self.hit_simple, n, 'C1 extra', TALENT, ANEMO, 'skill', 0., None, c['c1_extra_em'])

    def miz_other_hit(self, t, name, element):
        """A4: another party member's Hydro, Cryo or Electro hit (no Pyro in these teams) during Dreamdrifter."""
        if name != NAME and element in (CRYO, ELECTRO, HYDRO) and self.miz_dd(t):
            self.miz_a4_until = t + self.cfg[NAME]['passives']['a4_s']
