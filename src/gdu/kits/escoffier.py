"""Escoffier actions: Low-Temperature Cooking (tap Skill, Frosty Parfaits for 20 s), Scoring Cuts (Burst), and her A4
Hydro/Cryo RES shred. Multipliers from meropide.cn (data/unified/characters/escoffier.json); the Parfait interval and cast
timings are labelled assumptions there. Healing and C1, C2, C4 and C6 are not modelled."""
from __future__ import annotations
from ..constants import *


class EscoffierActions:
    def turn_escoffier(self, t, cycle):
        n = 'Escoffier'
        cfg = self.cfg[n]
        t = self.wait_ready(n, 'skill', t)
        self.cast(n, 'skill', t)
        self.set_cd(n, 'skill', t, cfg['skill_cd'])
        self.push(t, self.esc_skill)
        t += cfg['timings']['skill_s'] * self.ts
        when = self.try_burst(n, t) if self.q_this_cycle(n, cycle) else None
        if when is not None:
            t = when
            self.push(t, self.esc_burst)
            t += cfg['timings']['burst_s'] * self.ts
        return t

    def esc_shred(self, t):
        """A4: a Skill or Burst hit starts (or refreshes) the Hydro/Cryo RES shred."""
        self.esc_shred_until = max(self.esc_shred_until, t + self.cfg['Escoffier']['passives']['a4_shred_s'])

    def esc_skill(self):
        t = self.now
        cfg = self.cfg['Escoffier']
        hit = t + cfg['timings']['skill_hit_s']
        self.add_hit(hit, 'Escoffier', 'Skill', TALENT, CRYO, 'skill', mv_atk=self.mv('Escoffier', 'skill'), apply_tag='esc_e')
        self.push(hit, self.esc_shred, hit)
        self.emit_particle(hit, 'Escoffier', CRYO, cfg['skill_particles'])
        x = hit + cfg['parfait_interval_s']
        while x < hit + cfg['cold_storage_s']:
            self.add_hit(x, 'Escoffier', 'Frosty Parfait', TALENT, CRYO, 'skill', mv_atk=self.mv('Escoffier', 'parfait'), apply_tag='esc_parfait')
            self.push(x, self.esc_shred, x)
            x += cfg['parfait_interval_s']

    def esc_burst(self):
        t = self.now
        hit = t + self.cfg['Escoffier']['timings']['burst_hit_s']
        self.add_hit(hit, 'Escoffier', 'Burst', TALENT, CRYO, 'burst', mv_atk=self.mv('Escoffier', 'burst'), apply_tag='esc_q')
        self.push(hit, self.esc_shred, hit)
