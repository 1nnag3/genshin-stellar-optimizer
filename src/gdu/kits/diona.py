"""Diona C6 actions, with Witch's Revelation. Timings and Burst field position are labelled assumptions."""
from __future__ import annotations
from ..constants import *


class DionaActions:
    def turn_diona(self, t, cycle):
        n = 'Diona'
        t = self.wait_ready(n, 'skill', t)
        self.cast(n, 'skill', t)
        self.set_cd(n, 'skill', t, self.cfg[n]['hold_cd'])
        self.push(t, self.diona_skill)
        t += self.cfg[n]['timings']['hold_s'] * self.ts
        when = self.try_burst(n, t) if self.q_this_cycle(n, cycle) else None
        if when is not None:
            t = when
            self.push(t, self.diona_burst)
            t += self.cfg[n]['timings']['burst_s'] * self.ts
        return t

    def diona_paws(self, count, t, label):
        mult = self.cfg['Diona']['constellations']['c2_paw_mult'] if self.members['Diona'].cons >= 2 else 1.
        for k in range(count):
            self.add_hit(t + .08 * k, 'Diona', label, TALENT, CRYO, 'skill', mv_atk=self.mv('Diona', 'paw') * mult, apply_tag='diona_paw')

    def diona_skill(self):
        t = self.now
        self.diona_treasure_until = t + 20.
        self.diona_paws(5, t + .25, 'Hold Icy Paw')
        self.emit_particle(t, 'Diona', CRYO, self.cfg['Diona']['hold_particles'])

    def diona_treasure(self, t):
        """Choice Treasures: three more paws on a party Stellar reaction, once every 3.5s, without particles."""
        if 'Diona' in self.members and t < self.diona_treasure_until and self.proc_ready('Diona', 'treasure', 3.5, t):
            self.push(t + .1, self.diona_treasure_paws)

    def diona_treasure_paws(self):
        self.diona_paws(3, self.now, 'Choice Treasures paw')

    def diona_burst(self):
        t = self.now
        self.diona_field_until = t + self.cfg['Diona']['field_s']
        self.add_hit(t + .3, 'Diona', 'Burst', TALENT, CRYO, 'burst', mv_atk=self.mv('Diona', 'burst'), apply_tag='diona_q')
        self.push(t + 2., self.diona_tick, self.diona_field_until)
        if self.members['Diona'].cons >= 1:
            self.push(self.diona_field_until, self.add_flat, self.diona_field_until, 'Diona', 15., 'Diona C1')

    def diona_tick(self, until):
        t = self.now
        if t > until + 1e-9:
            return
        self.add_hit(t, 'Diona', 'Drunken Mist', TALENT, CRYO, 'burst', mv_atk=self.mv('Diona', 'field'), apply_tag='diona_q')
        self.push(t + 2., self.diona_tick, until)
