"""Xianyun's plunge support, Starwicker and Enlightenment in the shared engine."""
from ..constants import ANEMO, ATTACK_TYPE, ELEMENT, NEUTRAL, TALENT


class XianyunActions:
    def xianyun_init(self):
        self.xianyun_charge_returns = []
        self.xianyun_pinions = []
        self.xianyun_res_until = {}
        self.xianyun_atk_until = -float('inf')
        self.xianyun_burst_until = -float('inf')
        self.xianyun_assistance = 0
        self.xianyun_a4_procs = 0
        self.xianyun_restored = 0
        self.xianyun_c6_until = -float('inf')
        self.xianyun_c6_left = 0
        self.xianyun_def_until = -float('inf')

    def turn_xianyun(self, t, cycle):
        n = 'Xianyun'
        cfg = self.cfg[n]
        cons = self.members[n].cons
        capacity = 2 if cons >= 1 else 1
        self.xianyun_charge_returns[:] = [ready for ready in self.xianyun_charge_returns if ready > t]
        if len(self.xianyun_charge_returns) == capacity:
            t = self.xianyun_charge_returns.pop(0)
        double = capacity == 2 and not self.xianyun_charge_returns
        t = self.xianyun_schedule_skill(t, 1, allow_c6=False)
        when = self.try_burst(n, t) if self.q_this_cycle(n, cycle) else None
        if when is not None:
            self.push(when + cfg['timings']['burst_hit_s'] * self.ts, self.xianyun_burst)
            t = when + cfg['timings']['burst_s'] * self.ts
            self.drive(t)
        if double or (cons >= 6 and when is not None):
            t = self.xianyun_schedule_skill(t, 1, allow_c6=True)
        return t

    def xianyun_schedule_skill(self, t, ladders, allow_c6=True):
        n = 'Xianyun'
        cfg = self.cfg[n]
        timings = cfg['timings']
        c6_free = allow_c6 and self.xianyun_c6_left and t < self.xianyun_c6_until
        if c6_free:
            self.xianyun_c6_left -= 1
        else:
            last = self.xianyun_charge_returns[-1] if self.xianyun_charge_returns else t
            cd = cfg['skill_cd']
            if 'Chongyun' in self.members:
                cd = self.chongyun_recovery(n, 'skill', t, cd)
            self.xianyun_charge_returns.append(max(t, last) + cd)
        self.cast(n, 'skill', t)
        self.push(t, self.xianyun_skill_start)
        self.add_hit(t + timings['skill_hit_s'] * self.ts, n, 'Skyladder', TALENT, ANEMO, 'skill',
                     mv_atk=self.mv(n, 'skill'), apply_tag='xianyun_skyladder')
        hit = t + timings['wave_hit_s'][ladders - 1] * self.ts
        self.push(hit, self.xianyun_wave, ladders, c6_free)
        return hit + timings['post_wave_s'] * self.ts

    def xianyun_skill_start(self):
        if self.members['Xianyun'].cons >= 2:
            self.xianyun_atk_until = self.now + self.cfg['Xianyun']['constellations']['c2_duration_s']

    def xianyun_wave(self, ladders, c6_free=False):
        t = self.now
        n = 'Xianyun'
        cfg = self.cfg[n]
        p = cfg['passives']
        c = cfg['constellations']
        cons = self.members[n].cons
        self.add_hit(t, n, 'Driftcloud Wave', TALENT, ANEMO, 'na', mv_atk=self.mv(n, f'wave_{ladders}'),
                     extra={'attack_type': 'plunge', 'xianyun_wave_cd': c['c6_wave_cd'][ladders - 1] if cons >= 6 else 0.},
                     apply_tag='free')
        if cons >= 4 and t < self.xianyun_burst_until and self.xianyun_restored < c['c4_assistance_limit']:
            self.xianyun_assistance = min(cfg['burst']['assistance'], self.xianyun_assistance + 1)
            self.xianyun_restored += 1
        count = 1 + (cons >= 1 and self.proc_ready(n, 'Storm Pinion', c['c1_pinion_cd_s'], t))
        self.xianyun_pinions = [end for end in self.xianyun_pinions if t < end] + [t + p['pinion_duration_s']] * count
        self.xianyun_pinions = self.xianyun_pinions[-4:]
        if cons >= 4 and self.proc_ready(n, 'Mystery Millet Gourmet', c['c4_heal_cd_s'], t):
            self.cast(n, 'heal', t)
        if cons >= 6 and self.enlightenment_accord:
            self.xianyun_def_until = t + c['c6_duration_s']
        if not c6_free:
            self.emit_particle(t, n, ANEMO, cfg['skill_particles'])

    def xianyun_burst(self):
        t = self.now
        n = 'Xianyun'
        cfg = self.cfg[n]
        duration = cfg['burst']['duration_s']
        if self.enlightenment_accord:
            duration += cfg['passives']['accord_burst_duration_s']
        self.xianyun_burst_until = t + duration
        self.xianyun_assistance = cfg['burst']['assistance']
        self.xianyun_a4_procs = 0
        self.xianyun_restored = 0
        if self.members[n].cons >= 6:
            self.xianyun_c6_until = t + cfg['constellations']['c6_duration_s']
            self.xianyun_c6_left = cfg['constellations']['c6_skill_limit']
        self.add_hit(t, n, 'Stars Gather at Dusk', TALENT, ANEMO, 'burst', mv_atk=self.mv(n, 'burst'), apply_tag='free')
        interval = cfg['timings']['heal_interval_s']
        for tick in range(1 + int(duration / interval)):
            self.cast(n, 'heal', t + tick * interval)

    def xianyun_buffs(self, t, name, element):
        cfg = self.cfg['Xianyun']
        atk = 0.
        if t < self.xianyun_atk_until:
            c = cfg['constellations']
            if name == 'Xianyun':
                atk = c['c2_atk']
            elif self.enlightenment_accord and self.enlightenment_alignments[name]:
                atk = c['c2_accord_atk']
        res = cfg['passives']['grand_accord_res_shred'] if t < self.xianyun_res_until.get(element, -float('inf')) else 0.
        return atk, res

    def xianyun_on_hit(self, t, name, kind, group, row):
        if kind != TALENT or group != 'na' or row['attack_type'] != ATTACK_TYPE['plunge']:
            return
        cfg = self.cfg['Xianyun']
        p = cfg['passives']
        pins = sum(t < expiry for expiry in self.xianyun_pinions)
        row['xianyun_plunge_cr'] = p['plunge_cr'][pins]
        row['xianyun_plunge_cd'] = p['plunge_cd'][pins]
        if (self.xianyun_assistance and t < self.xianyun_burst_until and row['onfield']
                and row.get('plunge_shockwave', True) and self.proc_ready(name, 'Adeptal Assistance', p['plunge_icd_s'], t)):
            row['xianyun_quill'] = 1.
            self.xianyun_assistance -= 1
            self.xianyun_a4_procs += 1
            hit = t + cfg['timings']['starwicker_hit_s']
            self.push(hit, self.xianyun_starwicker)
            if self.xianyun_a4_procs % p['extra_starwicker_interval'] == 0 and self.xianyun_assistance:
                self.xianyun_assistance -= 1
                self.push(hit, self.xianyun_starwicker, True)

    def xianyun_starwicker(self, extra=False):
        t = self.now
        n = 'Xianyun'
        active_element = ELEMENT.get(self.active_char(t), NEUTRAL)
        label = 'Starwicker follow-up' if extra else 'Starwicker'
        self.add_hit(t, n, label, TALENT, ANEMO, 'burst', mv_atk=self.mv(n, 'starwicker'), apply_tag='free')
        if t < self.grand_accord_until and active_element != NEUTRAL:
            self.xianyun_res_until[active_element] = t + self.cfg[n]['passives']['grand_accord_shred_duration_s']
