"""Xiao's Skill prefunnel, high plunge rotation and 7.4 beta Enlightenment mechanics."""
from ..constants import ANEMO, NEUTRAL, TALENT


class XiaoActions:
    def xiao_init(self):
        self.xiao_skill_returns = []
        self.xiao_feathers = []
        self.xiao_burst_start = -float('inf')
        self.xiao_burst_end = -float('inf')
        self.xiao_a1_hits = 0
        self.xiao_a4_stacks = 0
        self.xiao_a4_until = -float('inf')
        self.xiao_grand_paid = False
        self.xiao_c6_until = -float('inf')
        self.xiao_c1_until = -float('inf')

    def xiao_grand_accord(self, t):
        if not self.xiao_grand_paid:
            self.xiao_grand_paid = True
            self.add_flat(t, 'Xiao', self.cfg['Xiao']['passives']['grand_accord_energy'], 'Xiao Grand Accord')

    def xiao_offfield_er(self, name, t):
        if name == 'Xiao' and self.members[name].cons >= 2 and not self.owner_on_field(name, t):
            return self.cfg[name]['constellations']['c2_offfield_er']
        return 0.

    def xiao_buffs(self, t, name):
        """C1 ATK after a Feathered Fight stack and C2 CRIT DMG from on-field HP loss."""
        if name != 'Xiao':
            return 0., 0.
        c = self.cfg[name]['constellations']
        cons = self.members[name].cons
        atk = c['c1_atk'] if t < self.xiao_c1_until else 0.
        if cons < 2 or not self.owner_on_field(name, t):
            return atk, 0.
        losses = [lost for lost in self.tl.hp_losses.get(name, ())
                  if t - c['c2_crit_dmg_s'] < lost <= t and self.owner_on_field(name, lost)]
        return atk, min(c['c2_max_stacks'], len(losses)) * c['c2_crit_dmg']

    def turn_xiao(self, t, cycle):
        n = 'Xiao'
        cfg = self.cfg[n]
        timing = cfg['timings']
        cons = self.members[n].cons
        self.xiao_skill_returns[:] = [ready for ready in self.xiao_skill_returns if ready > t]
        carry = not self.plan.carry_mode or self.plan.carry_mode == n
        if not carry and self.plan.q_every.get(n, 0) > 0 and self.q_this_cycle(n, cycle):
            self.miss_burst_timing(n, t)
        wants_q = carry and self.q_this_cycle(n, cycle)
        available = 2 + (cons >= 1) - len(self.xiao_skill_returns)
        # Prefunnel up to 2 Skills before Burst (avoiding 3-Skill particle waste and Feather overcap at C1+).
        casts_now = min(available, 2) if wants_q else min(available, 1)
        first_e_t = t if casts_now > 0 else None
        for _ in range(casts_now):
            t = self.xiao_schedule_skill(t)
        if not wants_q:
            return t
        self.drive(t)
        if not self.can_afford(n, slack=0.):
            # Wait for the prefunnel particles to arrive (up to ~1.1s for a single Skill) before Bursting.
            wait_to = t + timing['energy_wait_s'] * self.ts
            if first_e_t is not None:
                particle_t = first_e_t + timing['skill_hit_s'] * self.ts + 1.0 + 1e-3
                wait_to = max(wait_to, min(t + 1.1, particle_t))
            t = wait_to
        when = self.try_burst(n, t)
        if when is None:
            return t
        t = when + timing['burst_s'] * self.ts
        self.xiao_burst_start = t
        self.xiao_burst_end = t + cfg['burst_duration_s']
        self.xiao_a1_hits = 0
        self.push(when, self.xiao_grant_feather)
        end = min(self.xiao_burst_end, t + self.plan.carry_field_s, self.tl.fight)
        for second in range(1, int(end - t) + 1):
            self.push(t + second, self.hp_change, n, t + second)
        while t + timing['plunge_hit_s'] * self.ts < end - 1e-9:
            for offset in timing['normal_hits_s']:
                self.push(t + offset * self.ts, self.xiao_normal)
            plunge = t + timing['plunge_hit_s'] * self.ts
            self.push(plunge, self.xiao_plunge)
            t += timing['plunge_s'] * self.ts
            if cons >= 6:
                self.drive(plunge)
                skill_t = plunge + timing['c6_skill_delay_s'] * self.ts
                c = cfg['constellations']
                for _ in range(c['c6_skills_per_window']):
                    if skill_t >= self.xiao_c6_until or skill_t + timing['skill_s'] * self.ts > end + 1e-9:
                        break
                    skill_t = self.xiao_schedule_skill(skill_t, bypass=True)
                    t = max(t, skill_t)
        finish = min(end, t)
        self.xiao_burst_end = min(self.xiao_burst_end, finish)
        return finish

    def xiao_schedule_skill(self, t, bypass=False):
        n = 'Xiao'
        cfg = self.cfg[n]
        if not bypass:
            last = self.xiao_skill_returns[-1] if self.xiao_skill_returns else t
            cd = cfg['skill_cd']
            if 'Chongyun' in self.members:
                cd = self.chongyun_recovery(n, 'skill', t, cd)
            self.xiao_skill_returns.append(max(t, last) + cd)
        self.cast(n, 'skill', t)
        self.push(t, self.xiao_grant_feather)
        self.push(t + cfg['timings']['skill_hit_s'] * self.ts, self.xiao_skill)
        return t + cfg['timings']['skill_s'] * self.ts

    def xiao_grant_feather(self):
        if not self.enlightenment_accord:
            return
        p = self.cfg['Xiao']['passives']
        self.xiao_feathers = [end for end in self.xiao_feathers if self.now < end]
        self.xiao_feathers.append(self.now + p['feather_duration_s'])
        self.xiao_feathers = self.xiao_feathers[-p['feather_max']:]
        if self.members['Xiao'].cons >= 1:
            self.xiao_c1_until = self.now + self.cfg['Xiao']['constellations']['c1_atk_s']

    def xiao_in_burst(self, t):
        return self.xiao_burst_start <= t < self.xiao_burst_end

    def xiao_skill(self):
        t = self.now
        n = 'Xiao'
        cfg = self.cfg[n]
        p = cfg['passives']
        stacks = self.xiao_a4_stacks if t < self.xiao_a4_until else 0
        self.add_hit(t, n, 'Lemniscatic Wind Cycling', TALENT, ANEMO, 'skill', mv_atk=self.mv(n, 'skill'),
                     mult=p['skill_multiplier'], extra={'common': self.xiao_a1(t) + stacks * p['a4_skill_dmg'], 'aura_units': 2.},
                     apply_tag='xiao_skill')
        self.xiao_a4_until = t + p['a4_duration_s']
        self.xiao_a4_stacks = min(p['a4_max_stacks'], stacks + 1)
        if self.xiao_in_burst(t):
            self.xiao_a1_hit(t)
        else:
            self.emit_particle(t, n, ANEMO, cfg['skill_particles'])

    def xiao_a1(self, t):
        if not self.xiao_in_burst(t):
            return 0.
        p = self.cfg['Xiao']['passives']
        steps = 1 + int((t - self.xiao_burst_start) / p['a1_interval_s']) + self.xiao_a1_hits
        return min(p['a1_max_steps'], steps) * p['a1_step']

    def xiao_a1_hit(self, t):
        p = self.cfg['Xiao']['passives']
        if self.xiao_in_burst(t) and self.proc_ready('Xiao', 'Tamer of Demons', p['a1_hit_icd_s'], t):
            self.xiao_a1_hits += 1

    def xiao_normal(self):
        self.xiao_attack('Normal 1', 'normal', 'xiao_normal')

    def xiao_attack(self, label, attack_type, tag, *, multiplier=1., mv=None, shockwave=True):
        t = self.now
        n = 'Xiao'
        cfg = self.cfg[n]
        cons = self.members[n].cons
        levels = self.talent_levels(n) or {}
        dmg = self.xiao_a1(t)
        element = NEUTRAL
        if self.xiao_in_burst(t):
            table = cfg['burst_dmg_by_level']
            level = min(len(table), max(1, int(levels.get('burst', 10)) + (3 if cons >= 5 else 0)))
            dmg += table[level - 1]
            element = ANEMO
        if mv is None:
            table = cfg[f'{attack_type}_by_level']
            level = min(len(table), max(1, int(levels.get('na', 10))))
            mv = table[level - 1]
        self.add_hit(t, n, label, TALENT, element, 'na', mv_atk=mv, mult=multiplier,
                     extra={'attack_type': attack_type, 'common': dmg, 'plunge_shockwave': shockwave},
                     apply_tag=tag if element == ANEMO else None)

    def xiao_plunge(self):
        t = self.now
        n = 'Xiao'
        cfg = self.cfg[n]
        p = cfg['passives']
        c = cfg['constellations']
        cons = self.members[n].cons
        multiplier = p['accord_plunge_multiplier'] if self.enlightenment_accord else 1.
        self.xiao_attack('High Plunge', 'plunge', 'free', multiplier=multiplier)
        self.xiao_a1_hit(t)
        self.xiao_feathers = [end for end in self.xiao_feathers if t < end]
        if not self.xiao_feathers or not self.xiao_in_burst(t):
            return
        count = len(self.xiao_feathers) if cons >= 6 else 1
        del self.xiao_feathers[:count]
        extra = p['feather_atk']
        if cons >= 1 and self.proc_ready(n, 'Feathered Fight', c['c1_energy_cd_s'], t):
            self.add_flat(t, n, c['c1_energy'], 'Xiao C1')
        if cons >= 6:
            extra += count * c['c6_extra_atk_per_feather']
            self.xiao_c6_until = t + c['c6_skill_window_s']
            self.xiao_skill_returns[:] = [ready for ready in self.xiao_skill_returns if ready > t]
            if self.xiao_skill_returns:
                popped = self.xiao_skill_returns.pop(0)
                shift = max(0., popped - t)
                self.xiao_skill_returns[:] = [max(t, ready - shift) for ready in self.xiao_skill_returns]
        feather_t = min(t + cfg['timings']['feather_hit_delay_s'], self.xiao_burst_end - 1e-6)
        self.push(max(t, feather_t), self.xiao_feather_hit, extra)

    def xiao_feather_hit(self, mv):
        self.xiao_attack('Feathered Fight', 'plunge', None, mv=mv, shockwave=False)
