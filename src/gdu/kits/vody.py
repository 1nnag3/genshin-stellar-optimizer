"""Vody actions on the shared chronological engine."""
from __future__ import annotations
from typing import *
import numpy as np
from ..constants import *
from ..data import character, frame, frames, mechanics, talent


class VodyActions:
    def turn_vody(self, t, cycle):
        n = 'Vody'
        t = self.wait_ready(n, 'skill', t)
        self.cast(n, 'skill', t)
        self.set_cd(n, 'skill', t, 16.)
        self.push(t, self.vody_skill)
        t += .7 * self.ts
        when = self.try_burst(n, t) if self.q_this_cycle(n, cycle) else None
        if when is not None:
            t = when
            # meropide.cn: the Song bonus is a separate, talent-scaled multiplier.
            song_mult = 1. + self.mv(n, 'burst_bonus_in_song') if t < self.vody_until else 1.
            self.add_hit(t + .35, n, 'Burst', TALENT, HYDRO, 'burst', mult=song_mult,
                         extra={'mv_hp': self.mv(n, 'burst_hp')}, apply_tag='free')
            t += 1.2 * self.ts
        return t

    def vody_skill(self):
        t = self.now
        c = self.members['Vody'].cons
        self.vody_token += 1
        self.vody_until = t + (25. if c >= 2 else 16.)
        self.vody_quill_until = t + 30.
        self.lead = 25
        self.chorus = 10
        if self.vortex.active is not None:
            self.vortex.active['wandering'] = True
            self.vody_anemo_until = t + 6.
        self.vody_shred_until = t + 6.
        self.add_hit(t + .15, 'Vody', 'Skill', TALENT, HYDRO, 'skill', extra={'mv_hp': self.mv('Vody', 'skill_hp')}, apply_tag='free')
        # meropide.cn: the cast gives no particles; each Horn hit gives one. First Horn ~3.2 s after the cast, 5 hits (8 at C2).
        self.push(t + 1.5, self.vody_heal, self.vody_token)
        self.push(t + 3.2, self.vody_horn, self.vody_token)

    def vody_heal(self, token):
        if token != self.vody_token or self.now > self.vody_until:
            return
        self.vody_heal_until = self.now + 5.
        self.cast('Vody', 'heal', self.now)
        self.push(self.now + 1.5, self.vody_heal, token)

    def vody_horn(self, token):
        if token != self.vody_token or self.now > self.vody_until:
            return
        self.vody_horn_until = self.now + 5.
        self.vody_shred_until = self.now + 6.
        self.add_hit(self.now, 'Vody', 'Horn', TALENT, HYDRO, 'skill', extra={'mv_hp': self.mv('Vody', 'horn_hp')}, apply_tag='free')
        self.emit_particle(self.now, 'Vody', HYDRO, 1.)
        self.push(self.now + 3., self.vody_horn, token)
