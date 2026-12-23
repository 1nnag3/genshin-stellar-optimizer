"""Escoffier actions: Low-Temperature Cooking (tap Skill, Frosty Parfaits for 20 s), Scoring Cuts (Burst + A1 heal ticks),
and her A4 Hydro/Cryo RES shred. Multipliers from meropide.cn (data/unified/characters/escoffier.json); the Parfait
interval and cast timings are labelled assumptions there. C2 (Cold Dish stacks) is used up in Simulator.add_hit.
Heal cast events are emitted for weapon triggers; healing amounts and C1, C4 and C6 are not modelled."""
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

    def esc_c1_trigger(self, t):
        if self.members['Escoffier'].cons >= 1 and all(ELEMENT[n] in (CRYO, HYDRO) for n in self.names):
            self.esc_c1_until = max(self.esc_c1_until, t + self.cfg['Escoffier']['constellations']['c1_duration_s'])

    def esc_skill(self):
        t = self.now
        cfg = self.cfg['Escoffier']
        self.esc_c1_trigger(t)
        if self.members['Escoffier'].cons >= 2:
            # C2: tapping the Skill gives 5 Cold Dish stacks for 15 s (a new tap resets them).
            self.esc_c2_stacks = cfg['constellations']['c2_stacks']
            self.esc_c2_until = t + cfg['constellations']['c2_duration_s']
        hit = t + cfg['timings']['skill_hit_s']
        self.add_hit(hit, 'Escoffier', 'Skill', TALENT, CRYO, 'skill', mv_atk=self.mv('Escoffier', 'skill'), apply_tag='esc_e')
        self.push(hit, self.esc_shred, hit)
        self.emit_particle(hit, 'Escoffier', CRYO, cfg['skill_particles'])
        self.esc_parfait_token += 1
        self.esc_parfait_end = hit + cfg['cold_storage_s']
        self.esc_c6_procs = 0
        self.push(hit + cfg['parfait_interval_s'], self.esc_parfait, self.esc_parfait_token)

    def esc_parfait(self, token):
        t = self.now
        if token != self.esc_parfait_token or t >= self.esc_parfait_end - 1e-9:
            return
        cfg = self.cfg['Escoffier']
        self.add_hit(t, 'Escoffier', 'Frosty Parfait', TALENT, CRYO, 'skill', mv_atk=self.mv('Escoffier', 'parfait'), apply_tag='esc_parfait')
        self.esc_shred(t)
        self.push(t + cfg['parfait_interval_s'], self.esc_parfait, token)

    def esc_burst(self):
        t = self.now
        cfg = self.cfg['Escoffier']
        self.esc_c1_trigger(t)
        hit = t + cfg['timings']['burst_hit_s']
        self.add_hit(hit, 'Escoffier', 'Burst', TALENT, CRYO, 'burst', mv_atk=self.mv('Escoffier', 'burst'), apply_tag='esc_q')
        self.push(hit, self.esc_shred, hit)
        self.cast('Escoffier', 'heal', hit)
        for k in range(1, int(cfg['passives']['a1_heal_s']) + 1):
            self.cast('Escoffier', 'heal', hit + k)

    def esc_c2_ratio(self, t, name, kind, element, group):
        """C2 Cold Dish: the share of Escoffier's ATK added to this hit (0 when no stack is used). Only the on-field character
        other than Escoffier, on a Cryo Normal/Charged/Plunging Attack, Skill or Burst hit that isn't Stellar reaction DMG."""
        if self.esc_c2_stacks <= 0 or t >= self.esc_c2_until or name == 'Escoffier':
            return 0.
        if kind != TALENT or element != CRYO or group not in ('na', 'skill', 'burst') or self.active_char(t) != name:
            return 0.
        self.esc_c2_stacks -= 1
        return self.cfg['Escoffier']['constellations']['c2_atk_ratio']

    def esc_on_hit(self, t, name, kind, group, row):
        """C6: active NA/CA/Plunge hits while Cold Storage Mode is active fire Special-Grade Frosty Parfaits (500% ATK, 0.5 s ICD, max 6)."""
        if self.members['Escoffier'].cons < 6 or t >= self.esc_parfait_end - 1e-9:
            return
        if kind != TALENT or group != 'na' or not row['onfield']:
            return
        c = self.cfg['Escoffier']['constellations']
        if self.esc_c6_procs >= c['c6_max_procs']:
            return
        if not self.proc_ready('Escoffier', 'esc_c6_parfait', c['c6_icd_s'] - 1e-9, t):
            return
        self.esc_c6_procs += 1
        self.push(t + 0.05, self.esc_c6_hit)

    def esc_c6_hit(self):
        t = self.now
        c = self.cfg['Escoffier']['constellations']
        self.add_hit(t, 'Escoffier', 'Special-Grade Frosty Parfait', TALENT, CRYO, 'skill',
                     mv_atk=c['c6_parfait_atk'], apply_tag='esc_parfait')
        self.esc_shred(t)
