"""Chongyun's Claymore attacks, Cryo infusion, spirit blades and beta Enlightenment effects."""
from ..constants import ATTACK_TYPE, CRYO, GROUP, NEUTRAL, TALENT


class ChongyunActions:
    def chongyun_init(self):
        self.chongyun_field_start = -float('inf')
        self.chongyun_field_until = -float('inf')
        self.chongyun_res_until = -float('inf')
        self.chongyun_c6_until = -float('inf')

    def turn_chongyun(self, t, cycle):
        n = 'Chongyun'
        cfg = self.cfg[n]
        timing = cfg['timings']
        t = self.wait_ready(n, 'skill', t)
        self.cast(n, 'skill', t)
        self.set_cd(n, 'skill', t, cfg['skill_cd'])
        self.push(t, self.chongyun_c6_activate)
        self.push(t + timing['skill_hit_s'] * self.ts, self.chongyun_skill)
        t += timing['skill_s'] * self.ts
        self.drive(t)
        if self.weapon.get(n) == 'Sacrificial Greatsword' and self.cooldown_ready.get((n, 'skill'), 1e9) <= t:
            self.cast(n, 'skill', t)
            self.set_cd(n, 'skill', t, cfg['skill_cd'])
            self.push(t, self.chongyun_c6_activate)
            self.push(t + timing['skill_hit_s'] * self.ts, self.chongyun_skill)
            t += timing['skill_s'] * self.ts
        when = self.try_burst(n, t) if self.q_this_cycle(n, cycle) else None
        if when is not None:
            self.push(when, self.chongyun_burst)
            t = when + timing['burst_s'] * self.ts
        if self.plan.carry_mode != n:
            return t
        end = t + self.plan.carry_field_s
        step = 0
        has_xianyun = 'Xianyun' in self.members
        while t < end and t < self.tl.fight:
            self.drive(t - 1e-9)
            if has_xianyun and self.xianyun_assistance > 0 and t < self.xianyun_burst_until:
                duration = timing['plunge_s'] * self.ts
                hit = t + timing['plunge_hit_s'] * self.ts
                if hit >= end:
                    break
                self.push(hit, self.chongyun_plunge)
                t += duration
                continue
            speed = cfg['passives']['a1_normal_speed'] if t < self.chongyun_field_until else 0.
            duration = timing['normal_s'][step] * self.ts / (1. + speed)
            hit = t + timing['normal_hits_s'][step] * self.ts / (1. + speed)
            if hit >= end:
                break
            self.cast(n, 'normal', t)
            self.push(hit, self.chongyun_normal, step)
            t += duration
            step = (step + 1) % len(timing['normal_s'])
        return min(t, end)

    def chongyun_c6_activate(self):
        if self.members['Chongyun'].cons >= 6 and self.enlightenment_accord:
            self.chongyun_c6_until = self.now + self.cfg['Chongyun']['constellations']['c6_cd_s']

    def chongyun_skill(self):
        t = self.now
        n = 'Chongyun'
        cfg = self.cfg[n]
        if t < self.chongyun_field_until:
            self.chongyun_a4(self.chongyun_field_start)
        self.chongyun_field_start = t
        self.chongyun_field_until = t + cfg['skill']['field_s']
        self.add_hit(t, n, "Chonghua's Layered Frost", TALENT, CRYO, 'skill',
                     mv_atk=self.mv(n, 'skill'), apply_tag='free', extra={'aura_units': 2.})
        self.emit_particle(t, n, CRYO, cfg['skill']['particles'])
        hit_delay = (cfg['timings']['a4_hit_s'] - cfg['timings']['skill_hit_s']) * self.ts
        self.push(t + hit_delay, self.chongyun_a4, t)

    def chongyun_a4(self, skill_time):
        if skill_time != self.chongyun_field_start:
            return
        n = 'Chongyun'
        cfg = self.cfg[n]
        self.add_hit(self.now, n, 'Rimechaser Blade', TALENT, CRYO, 'skill', mv_atk=self.mv(n, 'skill'),
                     apply_tag='free', extra={'chongyun_skill_snapshot': skill_time})
        self.chongyun_res_until = self.now + cfg['passives']['a4_res_s']

    def chongyun_burst(self):
        n = 'Chongyun'
        cfg = self.cfg[n]
        cons = self.members[n].cons
        self.chongyun_c6_activate()
        count = cfg['burst']['blades'] + (cfg['constellations']['c6_extra_blades'] if cons >= 6 else 0)
        for delay in cfg['timings']['burst_hits_s'][:count]:
            self.push(self.now + delay * self.ts, self.chongyun_burst_hit)

    def chongyun_burst_hit(self):
        n = 'Chongyun'
        c = self.cfg[n]['constellations']
        bonus = c['c6_burst_dmg'] if self.members[n].cons >= 6 and self.tl.rows else 0.
        self.add_hit(self.now, n, 'Cloud-Parting Star', TALENT, CRYO, 'burst', mv_atk=self.mv(n, 'burst'),
                     apply_tag='free', extra={'common': bonus})

    def chongyun_normal(self, step):
        t = self.now
        n = 'Chongyun'
        cfg = self.cfg[n]
        element = CRYO if self.chongyun_infuses(n, t) else NEUTRAL
        self.add_hit(t, n, f'Normal Attack {step + 1}', TALENT, element, 'na',
                     mv_atk=self.mv(n, f'na_{step + 1}'), apply_tag='chongyun_infusion' if element == CRYO else None)
        if step + 1 == len(cfg['timings']['normal_s']) and self.members[n].cons >= 1:
            for i in range(cfg['constellations']['c1_blades']):
                self.add_hit(t + (i + 1) * cfg['timings']['c1_blade_gap_s'] * self.ts, n,
                             'Ice Unleashed', TALENT, CRYO, 'none', mv_atk=cfg['constellations']['c1_blade_mv'],
                             apply_tag='free')

    def chongyun_plunge(self):
        t = self.now
        n = 'Chongyun'
        element = CRYO if self.chongyun_infuses(n, t) else NEUTRAL
        self.add_hit(t, n, 'High Plunge', TALENT, element, 'na', mv_atk=self.mv(n, 'plunge_high'),
                     extra={'attack_type': 'plunge'}, apply_tag='free' if element == CRYO else None)

    def chongyun_infuses(self, name, t):
        skill = self.cfg['Chongyun']['skill']
        return (self.chongyun_field_start <= t < self.chongyun_field_until + skill['infusion_linger_s']
                and self.cfg[name]['weapon_type'] in skill['infused_weapons'] and self.owner_on_field(name, t))

    def chongyun_recovery(self, name, ability, t, cd):
        if self.members['Chongyun'].cons < 2 or not self.chongyun_field_start <= t < self.chongyun_field_until:
            return cd
        if ability in ('skill', 'burst', 'summon', 'coda', 'windborne') and self.owner_on_field(name, t):
            return cd * (1. - self.cfg['Chongyun']['constellations']['c2_cd_reduction'])
        return cd

    def chongyun_on_hit(self, t, name, kind, row):
        if name != 'Chongyun' or kind != TALENT:
            return
        cfg = self.cfg[name]
        c = cfg['constellations']
        if self.members[name].cons >= 4 and row['cryo_aura'] and self.proc_ready(name, 'chongyun_c4', c['c4_cd_s'], t):
            self.add_flat(t, name, c['c4_energy'], 'Chongyun C4')
        if (self.enlightenment_accord and self.chongyun_field_start <= t < self.chongyun_field_until
                and row['onfield'] and row['group'] == GROUP['na']
                and row['attack_type'] != ATTACK_TYPE['plunge'] and row['label'] != 'Chongyun: Ice Unleashed'
                and self.proc_ready(name, 'chongyun_accord_blade', cfg['passives']['accord_blade_cd_s'], t)):
            mv = self.mv(name, 'skill') * cfg['passives']['accord_blade_skill_ratio']
            self.push(t, self.hit_simple, name, 'Accord spirit blade', TALENT, CRYO, 'skill', mv, 'free')

    def chongyun_buffs(self, t, name, element):
        cfg = self.cfg['Chongyun']
        res = cfg['passives']['a4_res'] if element == CRYO and t < self.chongyun_res_until else 0.
        cd = cfg['constellations']['c6_cd'] if name == 'Chongyun' and t < self.chongyun_c6_until else 0.
        return cd, res

    def chongyun_grand_accord_damage(self, t, name, group):
        if name != 'Chongyun' or group != 'skill' or t >= min(self.chongyun_field_until, self.grand_accord_until):
            return 0.
        return self.cfg[name]['passives']['grand_accord_skill_dmg']
