"""Zhongli's Jade Shield, Stone Steles, Planet Befall, and v7.3.50 Enlightenment: Empyrean mechanics."""
from __future__ import annotations

from ..constants import GEO, STELLAR, TALENT


NAME = 'Zhongli'


class ZhongliActions:
    def zhongli_init(self):
        self.zhongli_charge_returns = []
        self.zhongli_steles = []  # list of (token, expiry)
        self.zhongli_stele_token = 0
        self.zhongli_shield_until = -float('inf')
        self.zhongli_empyrean_res_until = -float('inf')
        self.zhongli_c6_ready = False

    def zhongli_stele_count(self, t):
        self.zhongli_steles[:] = [(tok, exp) for tok, exp in self.zhongli_steles if t < exp]
        return len(self.zhongli_steles)

    def turn_zhongli(self, t, cycle):
        cfg = self.cfg[NAME]
        cons = self.members[NAME].cons
        capacity = 2 if cons >= 1 else 1
        self.zhongli_charge_returns[:] = [ready for ready in self.zhongli_charge_returns if ready > t]
        if len(self.zhongli_charge_returns) == capacity:
            t = self.zhongli_charge_returns.pop(0)
        # At C1+, drop a first Stele via Tap E before Hold E when 2 charges are ready and no Stele is active (Hold E places the 2nd).
        if cons >= 1 and not self.zhongli_charge_returns and self.zhongli_stele_count(t) < cfg['constellations']['c1_max_steles'] - 1:
            t = self.zhongli_schedule_skill(t, 'tap')
        t = self.zhongli_schedule_skill(t, 'hold')
        when = self.try_burst(NAME, t) if self.q_this_cycle(NAME, cycle) else None
        if when is not None:
            self.push(when + cfg['timings']['burst_hit_s'] * self.ts, self.zhongli_burst)
            t = when + cfg['timings']['burst_s'] * self.ts
        return t

    def zhongli_schedule_skill(self, t, mode):
        cfg = self.cfg[NAME]
        sk = cfg['skill']
        tm = cfg['timings']
        cd = sk[f'{mode}_cd']
        if 'Chongyun' in self.members:
            cd = self.chongyun_recovery(NAME, 'skill', t, cd)
        recharge_from = max(t, self.zhongli_charge_returns[-1]) if self.zhongli_charge_returns else t
        self.zhongli_charge_returns.append(recharge_from + cd)
        self.cast(NAME, 'skill', t)
        self.push(t + tm[f'{mode}_hit_s'] * self.ts, self.zhongli_skill, mode)
        return t + tm[f'{mode}_s'] * self.ts

    def zhongli_skill(self, mode):
        t = self.now
        cfg = self.cfg[NAME]
        sk = cfg['skill']
        p = cfg['passives']
        cons = self.members[NAME].cons
        max_steles = cfg['constellations']['c1_max_steles'] if cons >= 1 else 1
        if mode == 'hold':
            self.zhongli_shield_until = t + sk['shield_duration_s']
            self.cast(NAME, 'shield', t)
            if self.zhongli_stele_count(t) < max_steles:
                self.zhongli_place_stele(t, max_steles)
            self.add_hit(t, NAME, 'Dominus Lapidis (Hold)', TALENT, GEO, 'skill',
                         mv_atk=self.mv(NAME, 'hold'), extra={'mv_hp': p['a4_skill_hp'], 'aura_units': 1.0},
                         apply_tag='free')
        else:
            self.zhongli_place_stele(t, max_steles)
            self.add_hit(t, NAME, 'Dominus Lapidis (Stele)', TALENT, GEO, 'skill',
                         mv_atk=self.mv(NAME, 'stele'), extra={'mv_hp': p['a4_skill_hp'], 'aura_units': 1.0},
                         apply_tag='free')

    def zhongli_place_stele(self, t, max_steles):
        sk = self.cfg[NAME]['skill']
        self.zhongli_stele_count(t)
        while len(self.zhongli_steles) >= max_steles:
            self.zhongli_steles.pop(0)
        self.zhongli_stele_token += 1
        token = self.zhongli_stele_token
        self.zhongli_steles.append((token, t + sk['stele_duration_s']))
        self.push(t + sk['resonance_interval_s'], self.zhongli_stele_pulse, token)

    def zhongli_stele_pulse(self, token):
        t = self.now
        self.zhongli_stele_count(t)
        if not any(tok == token for tok, _ in self.zhongli_steles):
            return
        cfg = self.cfg[NAME]
        sk = cfg['skill']
        p = cfg['passives']
        c = cfg['constellations']
        cons = self.members[NAME].cons
        self.add_hit(t, NAME, 'Stone Stele Resonance', TALENT, GEO, 'skill',
                     mv_atk=self.mv(NAME, 'resonance'), extra={'mv_hp': p['a4_skill_hp']},
                     apply_tag='zhongli_stele')
        if self.proc_ready(NAME, 'stele_particle', 1.5 - 1e-9, t):
            self.emit_particle(t, NAME, GEO, sk['stele_particles_per_pulse'])
        if self.enlightenment_accord:
            if self.proc_ready(NAME, 'Empyrean Resonance', p['accord_empyrean_icd_s'] - 1e-9, t):
                mult = c['c1_accord_resonance_mult'] if cons >= 1 and len(self.zhongli_steles) >= 2 else 1.0
                self.add_hit(t, NAME, 'Empyrean Resonance', TALENT, GEO, 'none',
                             mv_atk=0.0, mult=mult, extra={'mv_hp': p['accord_empyrean_hp']},
                             apply_tag='zhongli_empyrean')
                self.zhongli_empyrean_res_until = t + p['accord_res_duration_s']
            if cons >= 6:
                self.zhongli_c6_ready = True
        self.push(t + sk['resonance_interval_s'], self.zhongli_stele_pulse, token)

    def zhongli_burst(self):
        t = self.now
        cfg = self.cfg[NAME]
        p = cfg['passives']
        c = cfg['constellations']
        cons = self.members[NAME].cons
        if cons >= 2:
            self.zhongli_shield_until = t + cfg['skill']['shield_duration_s']
            self.cast(NAME, 'shield', t)
        extra = {'mv_hp': p['a4_burst_hp'], 'aura_units': cfg['burst']['aura_units']}
        if cons >= 4:
            extra['common'] = c['c4_burst_dmg']
        self.add_hit(t, NAME, 'Planet Befall', TALENT, GEO, 'burst',
                     mv_atk=self.mv(NAME, 'burst'), extra=extra, apply_tag='free')

    def zhongli_buffs(self, t):
        cfg = self.cfg[NAME]
        shield = t < self.zhongli_shield_until
        res = cfg['skill']['shield_res_shred'] if shield else 0.0
        dmg = (cfg['constellations']['c2_accord_shield_dmg']
               if shield and self.members[NAME].cons >= 2 and self.enlightenment_accord else 0.0)
        empyrean_res = float(t < self.zhongli_empyrean_res_until)
        return dmg, res, empyrean_res

    def zhongli_on_hit(self, t, name, label, kind):
        if not self.zhongli_c6_ready or kind not in (TALENT, STELLAR):
            return
        if name == NAME and label == 'Splendorous Heavens':
            return
        if not self.zhongli_stele_count(t):
            return
        c = self.cfg[NAME]['constellations']
        if self.proc_ready(NAME, 'Splendorous Heavens', c['c6_accord_spear_icd_s'] - 1e-9, t):
            self.zhongli_c6_ready = False
            self.push(t, self.zhongli_c6_spear)

    def zhongli_c6_spear(self):
        c = self.cfg[NAME]['constellations']
        self.add_hit(self.now, NAME, 'Splendorous Heavens', TALENT, GEO, 'none',
                     mv_atk=0.0, extra={'mv_hp': c['c6_accord_spear_hp']}, apply_tag='free')
