"""Zhongli's Jade Shield, Stone Steles, Planet Befall, and 7.4 beta (v7.3.52) Enlightenment: Empyrean mechanics."""
from __future__ import annotations

from ..constants import GEO, STELLAR, TALENT
from ..data import is_liyue


NAME = 'Zhongli'


class ZhongliActions:
    def zhongli_init(self):
        self.zhongli_steles = []  # list of (token, expiry)
        self.zhongli_stele_token = 0
        self.zhongli_shield_until = -float('inf')
        self.zhongli_empyrean_res_until = -float('inf')
        self.zhongli_c6_holder = None
        self.zhongli_liyue_others = sum(is_liyue(n) for n in self.names if n != NAME)

    def zhongli_max_steles(self):
        return self.cfg[NAME]['constellations']['c1_max_steles'] if self.members[NAME].cons >= 1 else 1

    def zhongli_stele_count(self, t):
        self.zhongli_steles[:] = [(tok, exp) for tok, exp in self.zhongli_steles if t < exp]
        return len(self.zhongli_steles)

    def turn_zhongli(self, t, cycle):
        cfg = self.cfg[NAME]
        t = self.zhongli_schedule_hold(self.wait_ready(NAME, 'skill', t))
        when = self.try_burst(NAME, t) if self.q_this_cycle(NAME, cycle) else None
        if when is not None:
            self.push(when + cfg['timings']['burst_hit_s'] * self.ts, self.zhongli_burst)
            t = when + cfg['timings']['burst_s'] * self.ts
        return t

    def zhongli_schedule_hold(self, t):
        cfg = self.cfg[NAME]
        tm = cfg['timings']
        self.cast(NAME, 'skill', t)
        self.set_cd(NAME, 'skill', t, cfg['skill']['hold_cd'])
        self.push(t + tm['hold_hit_s'] * self.ts, self.zhongli_hold)
        return t + tm['hold_s'] * self.ts

    def zhongli_hold(self):
        t = self.now
        cfg = self.cfg[NAME]
        self.zhongli_shield_until = t + cfg['skill']['shield_duration_s']
        self.cast(NAME, 'shield', t)
        if self.zhongli_stele_count(t) < self.zhongli_max_steles():
            self.zhongli_place_stele(t)
        self.add_hit(t, NAME, 'Dominus Lapidis (Hold)', TALENT, GEO, 'skill', mv_atk=self.mv(NAME, 'hold'),
                     extra={'mv_hp': cfg['passives']['a4_skill_hp'], 'aura_units': 1.0}, apply_tag='free')

    def zhongli_burst_stele(self):
        """A Stele left by Planet Befall, with the DMG it deals when created."""
        t = self.now
        self.zhongli_place_stele(t)
        self.add_hit(t, NAME, 'Stone Stele', TALENT, GEO, 'skill', mv_atk=self.mv(NAME, 'stele'),
                     extra={'mv_hp': self.cfg[NAME]['passives']['a4_skill_hp'], 'aura_units': 1.0}, apply_tag='free')

    def zhongli_place_stele(self, t):
        sk = self.cfg[NAME]['skill']
        max_steles = self.zhongli_max_steles()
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
            if cons >= 6 and self.proc_ready(NAME, 'Splendorous Heavens', c['c6_accord_spear_icd_s'] - 1e-9, t):
                self.zhongli_c6_holder = self.active_char(t)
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
        burst_hp = p['a4_burst_hp']
        if self.enlightenment_accord:
            by_liyue = p['accord_burst_hp_by_liyue']
            burst_hp += by_liyue[min(self.zhongli_liyue_others, len(by_liyue) - 1)]
        extra = {'mv_hp': burst_hp, 'aura_units': cfg['burst']['aura_units']}
        if cons >= 4:
            extra['common'] = c['c4_burst_dmg']
        self.add_hit(t, NAME, 'Planet Befall', TALENT, GEO, 'burst',
                     mv_atk=self.mv(NAME, 'burst'), extra=extra, apply_tag='free')
        if self.enlightenment_accord:
            for _ in range(2 if cons >= 2 else 1):
                self.zhongli_burst_stele()

    def zhongli_buffs(self, t, name, on_field):
        """(DMG, CRIT DMG, RES shred, Empyrean Resonance active, Max HP) for one member at t."""
        cfg = self.cfg[NAME]
        c = cfg['constellations']
        cons = self.members[NAME].cons
        res = cfg['skill']['shield_res_shred'] if t < self.zhongli_shield_until else 0.
        # Lithic Unity: the active character while a Stele stands (assumed near it). C2 and C6 also reach Zhongli himself.
        unity = self.enlightenment_accord and (on_field or name == NAME) and self.zhongli_stele_count(t) > 0
        dmg = c['c2_accord_unity_dmg'] if unity and cons >= 2 else 0.
        cd = c['c6_accord_unity_cd'] if unity and cons >= 6 else 0.
        grand = t < self.grand_accord_until and self.enlightenment_alignments[name]
        hp = cfg['passives']['grand_accord_hp_pct'] if grand else 0.
        return dmg, cd, res, float(t < self.zhongli_empyrean_res_until), hp

    def zhongli_on_hit(self, t, name, label, kind):
        """C6: the next hit of whoever holds Splendorous Heavens calls down the spear, on or off the field."""
        if self.zhongli_c6_holder is None or name != self.zhongli_c6_holder or kind not in (TALENT, STELLAR):
            return
        if name == NAME and label == 'Splendorous Heavens':
            return
        self.zhongli_c6_holder = None
        self.push(t, self.zhongli_c6_spear)

    def zhongli_c6_spear(self):
        c = self.cfg[NAME]['constellations']
        self.add_hit(self.now, NAME, 'Splendorous Heavens', TALENT, GEO, 'none',
                     mv_atk=0.0, extra={'mv_hp': c['c6_accord_spear_hp']}, apply_tag='free')
