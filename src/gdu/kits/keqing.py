"""Keqing's Electro infusion, on-field rotation, constellations and Jademorn combat effects."""
from __future__ import annotations

from ..constants import ELECTRO, NEUTRAL, STELLAR, TALENT


NAME = 'Keqing'


class KeqingActions:
    def keqing_init(self):
        self.keqing_infusion_until = -float('inf')
        self.keqing_mark_until = -float('inf')
        self.keqing_a4_until = -float('inf')
        self.keqing_c1_until = -float('inf')
        self.keqing_c4_atk_until = -float('inf')
        self.keqing_c4_na_until = -float('inf')
        self.keqing_c6_until = {}

    def turn_keqing(self, t, cycle):
        cfg = self.cfg[NAME]
        tm = cfg['timings']
        t = self.wait_ready(NAME, 'skill', t)
        start = t
        t = self.keqing_start_skill(t)
        self.drive(t)
        wants_q = self.q_this_cycle(NAME, cycle)
        can_q = self.can_afford(NAME)
        when = self.try_burst(NAME, t, max_wait=0.) if wants_q and can_q else None
        if when is not None:
            self.push(when, self.keqing_start_burst)
            t = when + tm['burst_s'] * self.ts
        t = self.keqing_recast(t)
        if wants_q and not can_q:
            when = self.try_burst(NAME, t, max_wait=0.)
            if when is not None:
                self.push(when, self.keqing_start_burst)
                t = when + tm['burst_s'] * self.ts
        if self.plan.carry_mode != NAME:
            return t
        end = min(start + self.plan.carry_field_s, self.tl.fight)
        has_xianyun = 'Xianyun' in self.members
        while t + tm['n1c_s'] * self.ts <= end + 1e-9:
            self.drive(t)
            if (t >= self.wait_ready(NAME, 'skill', t)
                    and end - start >= tm['repeat_skill_min_field_s']
                    and t + (tm['skill_s'] + tm['recast_s'] + tm['n1c_s']) * self.ts <= end):
                t = self.keqing_start_skill(t)
                t = self.keqing_recast(t)
                continue
            if (has_xianyun and self.xianyun_assistance > 0 and t < self.xianyun_burst_until
                    and t + tm['plunge_s'] * self.ts <= end + 1e-9):
                self.push(t + tm['plunge_hit_s'] * self.ts, self.keqing_plunge)
                t += tm['plunge_s'] * self.ts
                continue
            for index, delay in enumerate(tm['n1c_hit_s']):
                self.push(t + delay * self.ts, self.keqing_sword_hit, index)
            t += tm['n1c_s'] * self.ts
        return max(end, t)

    def keqing_start_skill(self, t):
        cfg = self.cfg[NAME]
        tm = cfg['timings']
        self.cast(NAME, 'skill', t)
        self.set_cd(NAME, 'skill', t, cfg['skill_cd'])
        self.push(t, self.keqing_c6, 'skill')
        self.push(t + tm['skill_hit_s'] * self.ts, self.keqing_stiletto)
        return t + tm['skill_s'] * self.ts

    def keqing_recast(self, t):
        tm = self.cfg[NAME]['timings']
        self.cast(NAME, 'skill_recast', t)
        self.push(t, self.keqing_c6, 'skill')
        self.push(t + tm['recast_hit_s'] * self.ts, self.keqing_blink)
        return t + tm['recast_s'] * self.ts

    def keqing_stiletto(self):
        self.keqing_damage('Lightning Stiletto', 'skill', self.mv(NAME, 'skill'), units=1., tag='free')
        if self.enlightenment_accord:
            self.keqing_apply_mark()

    def keqing_blink(self):
        t = self.now
        cfg = self.cfg[NAME]
        self.keqing_infusion_until = t + cfg['passives']['a1_infusion_s']
        if self.members[NAME].cons >= 1:
            c1 = cfg['constellations']['c1_blink_atk']
            self.keqing_damage('C1 Blink departure', 'skill', c1, tag='keqing_blink')
            self.keqing_damage('C1 Blink arrival', 'skill', c1, tag='keqing_blink')
        self.keqing_damage('Stellar Restoration slash', 'skill', self.mv(NAME, 'slash'), units=2., tag='free')
        self.emit_particle(t, NAME, ELECTRO, cfg['skill_particles'])

    def keqing_start_burst(self):
        t = self.now
        cfg = self.cfg[NAME]
        tm = cfg['timings']
        self.keqing_a4_until = t + cfg['passives']['a4_s']
        self.keqing_c6('burst')
        self.push(t + tm['burst_start_hit_s'] * self.ts, self.keqing_burst_hit, 'initial')
        for i in range(tm['burst_slash_count']):
            delay = tm['burst_slash_start_s'] + i * tm['burst_slash_interval_s']
            self.push(t + delay * self.ts, self.keqing_burst_hit, 'slash')
        self.push(t + tm['burst_final_hit_s'] * self.ts, self.keqing_burst_hit, 'final')

    def keqing_burst_hit(self, stage):
        if stage == 'initial':
            self.keqing_damage('Starward Sword', 'burst', self.mv(NAME, 'burst'), tag='keqing_q')
            if self.members[NAME].cons >= 2 and self.enlightenment_accord:
                self.keqing_mark_or_slash()
        elif stage == 'final':
            self.keqing_damage('Starward Sword final', 'burst', self.mv(NAME, 'burst_final'), tag='keqing_q')
            if self.enlightenment_accord:
                self.keqing_mark_or_slash()
        else:
            self.keqing_damage('Starward Sword slash', 'burst', self.mv(NAME, 'burst_slash'), tag='keqing_q')

    def keqing_sword_hit(self, index):
        t = self.now
        cfg = self.cfg[NAME]
        element = ELECTRO if t < self.keqing_infusion_until else NEUTRAL
        label, key = [('N1', 'na_1'), ('Charged Attack 1', 'ca_1'), ('Charged Attack 2', 'ca_2')][index]
        attack_type = 'normal' if index == 0 else 'charged'
        if index <= 1:
            self.keqing_c6(attack_type)
        extra = {'attack_type': attack_type}
        if t < self.keqing_c4_na_until:
            extra['common'] = cfg['constellations']['c4_na_dmg']
        self.keqing_damage(label, 'na', self.mv(NAME, key), element=element,
                           tag='keqing_sword' if element == ELECTRO else None, extra=extra)
        if index == 1 and self.enlightenment_accord and t < self.keqing_mark_until:
            self.keqing_mark_until = -float('inf')
            self.keqing_starslash()

    def keqing_plunge(self):
        t = self.now
        element = ELECTRO if t < self.keqing_infusion_until else NEUTRAL
        self.keqing_damage('High Plunge', 'na', self.mv(NAME, 'plunge_high'), element=element,
                           tag='free' if element == ELECTRO else None, extra={'attack_type': 'plunge'})

    def keqing_damage(self, label, group, ratio, element=ELECTRO, tag=None, units=1., extra=None):
        t = self.now
        p = self.cfg[NAME]['passives']
        multiplier = 1.
        if t < self.grand_accord_until:
            multiplier = p['grand_accord_na_multiplier'] if group == 'na' else p['grand_accord_skill_burst_multiplier']
        self.add_hit(t, NAME, label, TALENT, element, group, mv_atk=ratio, mult=multiplier,
                     extra={'aura_units': units, **(extra or {})}, apply_tag=tag)

    def keqing_apply_mark(self):
        t = self.now
        cfg = self.cfg[NAME]
        self.keqing_mark_until = t + cfg['passives']['accord_mark_s']
        if self.members[NAME].cons >= 1:
            self.keqing_c1_until = t + cfg['constellations']['c1_dmg_s']

    def keqing_mark_or_slash(self):
        if self.now < self.keqing_mark_until:
            self.keqing_starslash()
        else:
            self.keqing_apply_mark()

    def keqing_starslash(self):
        self.keqing_damage('Sublime Starslash', 'skill', self.cfg[NAME]['passives']['accord_starslash_atk'], tag='keqing_starslash')

    def keqing_c6(self, source):
        if self.members[NAME].cons >= 6:
            self.keqing_c6_until[source] = self.now + self.cfg[NAME]['constellations']['c6_s']

    def keqing_after_hit(self, t, name, kind, group, triggered, prior_aura, applied, reaction_name=None):
        if kind not in (TALENT, STELLAR):
            return
        cons = self.members[NAME].cons
        cfg = self.cfg[NAME]['constellations']
        if name == NAME:
            if cons >= 2 and group == 'na' and prior_aura == 'electro' and self.proc_ready(NAME, 'Keen Extraction', cfg['c2_particles_icd_s'], t):
                self.emit_particle(t, 'Keqing C2', ELECTRO, cfg['c2_particles'])
            electro_reaction = reaction_name in ('stellar_conduct', 'superconduct', 'overloaded', 'electro_charged', 'swirl_electro')
            if cons >= 4 and (triggered or electro_reaction):
                self.keqing_c4_atk_until = t + cfg['c4_atk_s']
        if cons >= 4 and t < self.keqing_mark_until and not self.owner_on_field(name, t):
            self.keqing_c4_na_until = t + cfg['c4_na_dmg_s']

    def keqing_team_talent_bonus(self, t, name, kind, group):
        """C4 with Accord: Enlightened members' Skill and Burst DMG for 10 s after an off-field hit on a marked enemy."""
        if (t < self.keqing_c4_na_until and self.members[NAME].cons >= 4 and self.enlightenment_accord and self.enlightenment_alignments.get(name)
                and kind == TALENT and group in ('skill', 'burst')):
            return self.cfg[NAME]['constellations']['c4_accord_team_skill_burst_dmg']
        return 0.

    def keqing_buffs(self, name, t, element):
        if name != NAME:
            return 0., 0., 0., 0., 0.
        cfg = self.cfg[NAME]
        p = cfg['passives']
        c = cfg['constellations']
        atk = c['c4_atk'] if t < self.keqing_c4_atk_until else 0.
        em = p['a4_em'] if t < self.keqing_a4_until else 0.
        cr = p['a4_cr'] if t < self.keqing_a4_until else 0.
        stacks = sum(t < end for end in self.keqing_c6_until.values())
        cd = stacks * c['c6_crit_dmg']
        electro_dmg = (c['c1_electro_dmg'] if t < self.keqing_c1_until else 0.) + stacks * c['c6_electro_dmg']
        return atk, em, cr, cd, electro_dmg if element == ELECTRO else 0.

    def keqing_er_bonus(self, name, t):
        return self.cfg[NAME]['passives']['a4_er'] if name == NAME and t < self.keqing_a4_until else 0.
