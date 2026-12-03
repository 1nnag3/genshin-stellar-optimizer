"""Qiqi actions, with Witch's Revelation and free C6 on the account search. Timings are labelled assumptions."""
from __future__ import annotations
from ..constants import *


class QiqiActions:
    def turn_qiqi(self, t, cycle):
        n = 'Qiqi'
        t = self.wait_ready(n, 'skill', t)
        self.cast(n, 'skill', t)
        self.set_cd(n, 'skill', t, self.cfg[n]['skill_cd'])
        self.push(t, self.qiqi_skill)
        t += self.cfg[n]['timings']['skill_s'] * self.ts
        when = self.try_burst(n, t) if self.q_this_cycle(n, cycle) else None
        if when is not None:
            t = when
            self.push(t, self.qiqi_burst)
            t += self.cfg[n]['timings']['burst_s'] * self.ts
        return t

    def qiqi_skill(self):
        t = self.now
        self.qiqi_until = t + self.cfg['Qiqi']['herald_duration_s']
        self.add_hit(t + .15, 'Qiqi', 'Skill', TALENT, CRYO, 'skill', mv_atk=self.mv('Qiqi', 'skill'), apply_tag='free')

    def qiqi_herald_attack(self):
        """Coordinated attack, then its particles (2 per 6s) and C1 energy (2 per hit on a Talisman-marked enemy, plus 6 per 6s in Radiance)."""
        t = self.now
        self.add_hit(t, 'Qiqi', 'Herald coordinated attack', TALENT, CRYO, 'skill', mv_atk=self.mv('Qiqi', 'coordinated'), apply_tag='qiqi_coord')
        if self.proc_ready('Qiqi', 'herald_particles', 6., t):
            self.emit_particle(t, 'Qiqi', CRYO, 2.)
        c = self.cfg['Qiqi']['constellations']
        if self.members['Qiqi'].cons >= 1 and t < self.qiqi_talisman_until:
            self.add_flat(t, 'Qiqi', c['c1_talisman_energy'], 'Qiqi C1 Talisman')
        if self.members['Qiqi'].cons >= 1 and self.radiance(t) and self.proc_ready('Qiqi', 'c1_energy', 6., t):
            self.add_flat(t, 'Qiqi', 6., 'Qiqi C1')

    def qiqi_burst(self):
        t = self.now
        self.add_hit(t + .3, 'Qiqi', 'Burst', TALENT, CRYO, 'burst', mv_atk=self.mv('Qiqi', 'burst'), apply_tag='free')
        # The Burst hit marks the enemy with a Fortune-Preserving Talisman.
        self.qiqi_talisman_until = t + .3 + self.cfg['Qiqi']['talisman_duration_s']
        # Check Radiance at t + 0.35 so Qiqi's own Burst hit at t + 0.3 has already applied Cryo.
        self.push(t + .35, self.qiqi_burst_stellar)
        if self.members['Qiqi'].cons >= 6:
            self.qiqi_glimpse = 4
            self.qiqi_glimpse_until = t + 12.

    def qiqi_burst_stellar(self):
        t = self.now
        if self.radiance(t):
            scale = 1. if self.pole.active(t) else self.cfg['Qiqi']['stellar_swirl_ratio_assumed']
            self.add_hit(t, 'Qiqi', 'Burst Stellar', STELLAR, CRYO, 'burst', mv_atk=self.mv('Qiqi', 'burst_stellar') * scale)

    def qiqi_active_hit(self, t, name, kind):
        # meropide.cn: the 2.2 s cooldown is kept separately for each character.
        if 'Qiqi' in self.members and t < self.qiqi_until and self.owner_on_field(name, t) and t - self.qiqi_coord_last.get(name, -1e9) >= 2.2 - 1e-8:
            self.qiqi_coord_last[name] = t
            self.push(t + .05, self.qiqi_herald_attack)

    def qiqi_glimpse_hit(self, t, name, row):
        """C6: the active character's next four direct Stellar hits add 600% of Qiqi's ATK."""
        if 'Qiqi' in self.members and name != 'Qiqi' and self.qiqi_glimpse > 0 and t < self.qiqi_glimpse_until and self.owner_on_field(name, t):
            self.qiqi_glimpse -= 1
            row['glimpse'] = 1.
