"""Yelan's HP-scaling Skill, Exquisite Throw and Enlightenment mechanics on the shared timeline."""
from __future__ import annotations

import re

import numpy as np

from ..constants import ATTACK_TYPE, HYDRO, NEUTRAL, STELLAR, TALENT
from ..data import character, frame
from ..reactions import ICD


NAME = 'Yelan'
NORMAL_HIT = re.compile(r'\b(?:N\d|Normal\b)')


def yelan_hp_bonuses(timeline, times, element_count):
    """Turn Control's HP for Yelan and C4 Lifeline's HP for the whole party."""
    cfg = character(NAME)
    personal = cfg['passives']['a1_hp_by_elements'][element_count]
    if timeline.members[NAME].cons < 4:
        return personal, 0.
    c = cfg['constellations']
    hits = np.sort([t for n, ability, t in timeline.casts if n == NAME and ability == 'lifeline_hit'])
    if not len(hits):
        return personal, 0.
    amounts = []
    previous = -float('inf')
    bonus = 0.
    for t in hits:
        if t - previous >= c['c4_hp_s']:
            bonus = 0.
        bonus = min(c['c4_hp_cap'], bonus + c['c4_hp_per_enemy'])
        amounts.append(bonus)
        previous = t
    index = np.searchsorted(hits, times, side='left') - 1
    last = np.maximum(index, 0)
    active = (index >= 0) & (times < hits[last] + c['c4_hp_s'])
    return personal, np.asarray(amounts)[last] * active


class YelanActions:
    def yelan_init(self):
        self.yelan_skill_ready = [-float('inf')] * (1 + (self.members[NAME].cons >= 1))
        self.yelan_q_from = -float('inf')
        self.yelan_q_until = -float('inf')
        self.yelan_em_until = -float('inf')
        self.yelan_breakthrough_ready = -float('inf')
        self.yelan_barb_stacks = 0
        self.yelan_mastermind_until = -float('inf')
        self.yelan_mastermind_left = 0
        self.icd['yelan_coord'] = ICD(3, 2.0)

    def turn_yelan(self, t, cycle):
        cfg = self.cfg[NAME]
        tm = cfg['timings']
        start = t
        c = self.members[NAME].cons
        t = self.yelan_start_skill(max(t, self.yelan_skill_ready[0]))
        when = None
        if self.q_this_cycle(NAME, cycle):
            t = self.yelan_collect_energy(t)
            when = self.try_burst(NAME, t, max_wait=tm['burst_cd_wait_s'])
        if when is not None:
            self.push(when, self.yelan_start_burst)
            t = when + tm['burst_s'] * self.ts
        if c >= 1 and self.yelan_skill_ready[0] <= t:
            t = self.yelan_start_skill(t)
        if self.plan.carry_mode == NAME:
            until = min(start + self.plan.carry_field_s, self.tl.fight)
            if t < until:
                self.push(t, self.yelan_driver_attack, until, 1)
            return max(t, until)
        if when is not None:
            count = cfg['constellations']['c6_barb_count'] if c >= 6 else 1
            duration = count * tm['mastermind_attack_interval_s'] * self.ts
            return self.yelan_fire_normals(t, t + duration)
        return t

    def yelan_collect_energy(self, t):
        """When the Burst is not paid for yet, use a second Skill charge first, then stay for the particles if they can pay."""
        cfg = self.cfg[NAME]
        tm = cfg['timings']
        if self.cooldown_ready.get((NAME, 'burst'), -float('inf')) > t + tm['burst_cd_wait_s']:
            return t
        self.drive(t)
        if self.can_afford(NAME):
            return t
        skills = 1
        if self.members[NAME].cons >= 1 and self.yelan_skill_ready[0] <= t:
            t = self.yelan_start_skill(t)
            self.drive(t)
            skills = 2
        # A player judges this by eye, so the expected Energy per Skill does not follow the build's exact ER.
        if not self.can_afford(NAME, slack=skills * cfg['skill_energy_expected']):
            return t
        landing = (tm['skill_hit_s'] - tm['skill_s']) * self.ts + frame('particle_delay_s')
        return t + max(0., landing) + 1e-3

    def yelan_start_skill(self, t):
        cfg = self.cfg[NAME]
        tm = cfg['timings']
        hit = t + tm['skill_hit_s'] * self.ts
        self.cast(NAME, 'skill', t)
        # The cooldown starts as the dash ends, and the second charge recharges only after the first.
        cd = cfg['skill_cd']
        if 'Chongyun' in self.members:
            cd = self.chongyun_recovery(NAME, 'skill', t, cd)
        recharge = max(self.yelan_skill_ready[-1], t + tm['skill_cd_start_s'] * self.ts) + cd
        self.yelan_skill_ready = self.yelan_skill_ready[1:] + [recharge]
        self.push(hit, self.yelan_skill_hit)
        return t + tm['skill_s'] * self.ts

    def yelan_skill_hit(self):
        t = self.now
        cfg = self.cfg[NAME]
        c = cfg['constellations']
        self.add_hit(t, NAME, 'Lingering Lifeline', TALENT, HYDRO, 'skill',
                     extra={'mv_hp': self.mv(NAME, 'skill')}, apply_tag='free')
        self.cast(NAME, 'lifeline_hit', t)
        self.emit_particle(t, NAME, HYDRO, cfg['skill_particles'])
        if self.members[NAME].cons >= 1:
            self.yelan_em_until = t + c['c1_em_s']
        if t < self.yelan_breakthrough_ready and self.rng[NAME].random() < cfg['skill_breakthrough_chance']:
            self.yelan_breakthrough_ready = t
        if self.yelan_q_from <= t < self.yelan_q_until:
            # Lifeline's wave is independent of the Normal Attack trigger cooldown.
            self.yelan_wave(t)

    def yelan_start_burst(self):
        t = self.now
        cfg = self.cfg[NAME]
        tm = cfg['timings']
        hit = t + tm['burst_hit_s'] * self.ts
        self.add_hit(hit, NAME, 'Depth-Clarion Dice', TALENT, HYDRO, 'burst',
                     extra={'mv_hp': self.mv(NAME, 'burst'), 'aura_units': 2.}, apply_tag='free')
        if self.members[NAME].cons >= 6:
            c = cfg['constellations']
            self.yelan_mastermind_until = t + c['c6_mastermind_s']
            self.yelan_mastermind_left = c['c6_barb_count']
        self.push(t + tm['burst_effect_s'] * self.ts, self.yelan_exquisite_start)

    def yelan_exquisite_start(self):
        self.yelan_q_from = self.now
        self.yelan_q_until = self.now + self.cfg[NAME]['burst_duration_s']
        self.yelan_barb_stacks = 0
        self.proc_last.pop((NAME, 'Exquisite Throw'), None)

    def yelan_after_hit(self, t, name, kind, group, label, row):
        """Weave a coordinated wave when the active character lands a Normal Attack."""
        normal = row.get('triggers_normal') or (row['attack_type'] == ATTACK_TYPE['normal'] and NORMAL_HIT.search(label))
        if (normal and (group == 'na' or row.get('triggers_normal')) and kind in (TALENT, STELLAR)
                and self.yelan_q_from <= t < self.yelan_q_until and self.owner_on_field(name, t)
                and self.proc_ready(NAME, 'Exquisite Throw', self.cfg[NAME]['coord_icd_s'] - 1e-9, t)):
            self.yelan_wave(t)

    def yelan_wave(self, t):
        cfg = self.cfg[NAME]
        delays = cfg['timings']['coord_hit_delays_s']
        for index, delay in enumerate(delays, 1):
            self.push(t + delay, self.yelan_exquisite_hit, index)
        if self.enlightenment_accord and t >= self.yelan_breakthrough_ready:
            self.yelan_breakthrough_ready = t + cfg['breakthrough_recovery_s']
            self.push(t + delays[-1] + .03, self.yelan_barb, 'Exquisite Breakthrough Barb',
                      cfg['passives']['accord_exquisite_barb_hp'], 'burst')
        c = cfg['constellations']
        if self.members[NAME].cons >= 2 and self.proc_ready(NAME, 'Exquisite Throw C2', c['c2_arrow_icd_s'] - 1e-9, t):
            if self.enlightenment_accord:
                self.push(t + delays[-1] + .05, self.yelan_barb, 'C2 Exquisite Breakthrough Barb', c['c2_arrow_hp'], 'burst')
            else:
                self.push(t + delays[-1] + .05, self.yelan_c2_arrow)

    def yelan_exquisite_hit(self, index):
        if self.now < self.yelan_q_until:
            self.add_hit(self.now, NAME, f'Exquisite Throw {index}', TALENT, HYDRO, 'burst',
                         extra={'mv_hp': self.mv(NAME, 'coord')}, apply_tag='yelan_coord')

    def yelan_c2_arrow(self):
        if self.now < self.yelan_q_until:
            self.add_hit(self.now, NAME, 'C2 water arrow', TALENT, HYDRO, 'burst',
                         extra={'mv_hp': self.cfg[NAME]['constellations']['c2_arrow_hp']}, apply_tag='free')

    def yelan_barb(self, label, hp_ratio, group, normal_input=False):
        t = self.now
        if group == 'burst' and t >= self.yelan_q_until:
            return
        cfg = self.cfg[NAME]
        c = cfg['constellations']
        grand = cfg['passives']['grand_accord_barb_dmg'] if t < self.grand_accord_until else 0.
        cd = c['c6_barb_crit_dmg'] if self.enlightenment_accord and self.members[NAME].cons >= 6 else 0.
        extra = {'mv_hp': hp_ratio, 'common': grand, 'crit_dmg_bonus': cd}
        if group == 'na':
            extra['attack_type'] = 'charged'
            extra['triggers_normal'] = normal_input
        self.add_hit(t, NAME, label, TALENT, HYDRO, group, extra=extra, apply_tag='free')
        if self.enlightenment_accord and self.members[NAME].cons >= 2 and self.yelan_q_from <= t < self.yelan_q_until:
            self.yelan_barb_stacks += 1

    def yelan_fire_normals(self, start, end):
        interval = self.cfg[NAME]['timings']['mastermind_attack_interval_s'] * self.ts
        index = 1
        t = start
        while t + interval * .5 < end - 1e-9:
            self.push(t + interval * .5, self.yelan_normal, index)
            t += interval
            index = index % 3 + 1
        return max(start, end)

    def yelan_driver_attack(self, end, index):
        t = self.now
        cfg = self.cfg[NAME]
        tm = cfg['timings']
        mastermind = t < self.yelan_mastermind_until and self.yelan_mastermind_left
        saving_for_exquisite = self.enlightenment_accord and self.yelan_q_from <= t < self.yelan_q_until
        if not mastermind and not saving_for_exquisite and t >= self.yelan_breakthrough_ready:
            finish = t + tm['barb_s'] * self.ts
            if finish <= end:
                hit = t + tm['barb_hit_s'] * self.ts
                self.yelan_breakthrough_ready = hit + cfg['breakthrough_recovery_s']
                self.push(hit, self.yelan_barb, 'Breakthrough Barb', self.mv(NAME, 'breakthrough'), 'na')
                self.push(finish, self.yelan_driver_attack, end, 1)
                return
        interval = tm['mastermind_attack_interval_s'] * self.ts
        if t + interval <= end + 1e-9:
            self.push(t + interval * .5, self.yelan_normal, index)
            self.push(t + interval, self.yelan_driver_attack, end, index % 3 + 1)

    def yelan_normal(self, index):
        if self.now < self.yelan_mastermind_until and self.yelan_mastermind_left:
            self.yelan_mastermind_left -= 1
            ratio = self.cfg[NAME]['constellations']['c6_barb_multiplier'] * self.mv(NAME, 'breakthrough')
            self.yelan_barb(f'Mastermind N{index}', ratio, 'na', normal_input=True)
        else:
            self.add_hit(self.now, NAME, f'N{index}', TALENT, NEUTRAL, 'na', mv_atk=self.mv(NAME, f'na_{index}'))

    def yelan_buffs(self, t, on_field):
        cfg = self.cfg[NAME]
        em = cfg['constellations']['c1_skill_em'] if t < self.yelan_em_until else 0.
        if not self.yelan_q_from <= t < self.yelan_q_until:
            return em, 0.
        p = cfg['passives']
        c = cfg['constellations']
        ramp = p['a4_initial_dmg'] + p['a4_dmg_per_s'] * int(t - self.yelan_q_from + 1e-9)
        extra = min(c['c2_barb_dmg_cap'], self.yelan_barb_stacks * c['c2_barb_dmg'])
        share = 1. if on_field else p['accord_offfield_share'] if self.enlightenment_accord else 0.
        return em, (min(p['a4_dmg_cap'], ramp) + extra) * share
