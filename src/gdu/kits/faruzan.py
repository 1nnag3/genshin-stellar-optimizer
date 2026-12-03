"""Faruzan actions on the shared chronological engine."""
from __future__ import annotations
from typing import *
import numpy as np
from ..constants import *
from ..data import character, frame, frames, mechanics, talent


class FaruzanActions:
    def turn_faruzan(self, t, cycle):
        n = 'Faruzan'
        t = self.wait_ready(n, 'skill', t)
        self.cast(n, 'skill', t)
        self.set_cd(n, 'skill', t, 6.)
        self.add_hit(t + .15, n, 'Skill', TALENT, ANEMO, 'skill', mv_atk=self.mv(n, 'skill'), apply_tag='free')
        self.add_hit(t + .9 * self.ts, n, 'Charged arrow', TALENT, ANEMO, 'na', mv_atk=2.23, apply_tag='free')
        self.push(t + 1.1 * self.ts, self.far_collapse, 'Collapse')
        t += 1.5 * self.ts
        when = self.try_burst(n, t) if self.q_this_cycle(n, cycle) else None
        if when is not None:
            t = when
            self.push(t, self.far_burst)
            t += .8 * self.ts
        return t

    def far_collapse(self, label):
        t = self.now
        self.far_shred_until = t + 4.
        self.add_hit(t, 'Faruzan', label, TALENT, ANEMO, 'skill', mv_atk=self.mv('Faruzan', 'collapse'), apply_tag='free')
        # C4: each vortex (Pressurized Collapse) restores 2 Energy for one enemy hit, +0.5 per extra enemy, up to 4. Single target here.
        if self.members['Faruzan'].cons >= 4:
            self.add_flat(t, 'Faruzan', self.cfg['Faruzan']['constellations']['c4_energy_single'], 'Faruzan C4')
        if t - self.far_particle_last >= 5.5 - 1e-8:
            self.far_particle_last = t
            self.emit_particle(t, 'Faruzan', ANEMO, 2.)

    def far_burst(self):
        t = self.now
        c2 = self.members['Faruzan'].cons >= 2
        self.far_until = t + (22. if c2 else 16.)
        self.far_shred_until = t + 4.
        self.add_hit(t + .2, 'Faruzan', 'Burst', TALENT, ANEMO, 'burst', mv_atk=self.mv('Faruzan', 'burst'), apply_tag='free')
        for k in range(1, 7 if c2 else 5):
            self.push(t + 3 * k, self.far_pulse)

    def far_pulse(self):
        self.far_shred_until = self.now + 4.
