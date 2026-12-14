"""Furina's Salon Solitaire, Let the People Rejoice Fanfare, party HP drain/healing, and C1-C6."""
from __future__ import annotations

from ..constants import HYDRO, TALENT


NAME = 'Furina'


class FurinaActions:
    def furina_init(self):
        self.furina_skill_ready = -float('inf')
        self.furina_salon_token = 0
        self.furina_salon_until = -float('inf')
        self.furina_burst_until = -float('inf')
        self.furina_fanfare = 0.0

    def turn_furina(self, t, cycle):
        cfg = self.cfg[NAME]
        tm = cfg['timings']
        cons = self.members[NAME].cons
        if t >= self.furina_skill_ready - 1e-9:
            cd = cfg['skill_cd']
            if 'Chongyun' in self.members:
                cd = self.chongyun_recovery(NAME, 'skill', t, cd)
            self.furina_skill_ready = t + cd
            self.cast(NAME, 'skill', t)
            self.push(t + tm['skill_hit_s'] * self.ts, self.furina_skill)
            t += tm['skill_s'] * self.ts
        when = self.try_burst(NAME, t) if self.q_this_cycle(NAME, cycle) else None
        if when is not None:
            self.push(when + tm['burst_hit_s'] * self.ts, self.furina_burst)
            t = when + tm['burst_s'] * self.ts
        if cons >= 6:
            c6 = cfg['constellations']
            for k in range(c6['c6_hits']):
                hit_t = t + (k + 0.5) * tm['c6_na_s'] * self.ts
                self.push(hit_t, self.furina_c6_na, k + 1)
            t += c6['c6_hits'] * tm['c6_na_s'] * self.ts
        return t

    def furina_skill(self):
        t = self.now
        cfg = self.cfg[NAME]
        sk = cfg['skill']
        self.add_hit(t, NAME, 'Ousia Bubble', TALENT, HYDRO, 'skill',
                     mv_atk=0.0, extra={'mv_hp': self.mv(NAME, 'ousia_bubble')},
                     apply_tag='free')
        self.furina_salon_token += 1
        token = self.furina_salon_token
        self.furina_salon_until = t + sk['duration_s']
        for member_name, spec in sk['members'].items():
            self.push(t + spec['interval_s'], self.furina_salon_tick,
                      token, member_name, spec['mv_key'], spec['interval_s'], spec['hp_cost'])

    def furina_salon_tick(self, token, member_name, mv_key, interval_s, hp_cost):
        t = self.now
        if token != self.furina_salon_token or t > self.furina_salon_until + 1e-9:
            return
        cfg = self.cfg[NAME]
        sk = cfg['skill']
        floor = sk['hp_floor']
        above = [n for n in self.names if self.party_hp.get(n, 1.0) > floor + 1e-9]
        for n in above:
            cur = self.party_hp.get(n, 1.0)
            drain = min(hp_cost, max(0.0, cur - floor))
            if drain > 1e-9:
                self.change_party_hp(n, -drain, t)
        mult = 1.0 + sk['boost_per_member_above_half'] * len(above)
        self.add_hit(t, NAME, member_name, TALENT, HYDRO, 'skill',
                     mv_atk=0.0, mult=mult, extra={'mv_hp': self.mv(NAME, mv_key)},
                     apply_tag='furina_salon')
        if self.proc_ready(NAME, 'salon_particle', sk['particle_icd_s'] - 1e-9, t):
            self.emit_particle(t, NAME, HYDRO, 1.0)
        if self.members[NAME].cons >= 4:
            c4 = cfg['constellations']
            if self.proc_ready(NAME, 'c4_energy', c4['c4_icd_s'] - 1e-9, t):
                self.add_flat(t, NAME, c4['c4_energy'], 'Furina C4')
        self.push(t + interval_s, self.furina_salon_tick, token, member_name, mv_key, interval_s, hp_cost)

    def furina_burst(self):
        t = self.now
        cfg = self.cfg[NAME]
        cons = self.members[NAME].cons
        self.furina_fanfare = cfg['constellations']['c1_initial_fanfare'] if cons >= 1 else 0.0
        self.furina_burst_until = t + cfg['burst']['duration_s']
        self.add_hit(t, NAME, 'Let the People Rejoice', TALENT, HYDRO, 'burst',
                     mv_atk=0.0, extra={'mv_hp': self.mv(NAME, 'burst')},
                     apply_tag='free')

    def furina_c6_na(self, idx):
        t = self.now
        c = self.cfg[NAME]['constellations']
        self.add_hit(t, NAME, f'Center of Attention N{idx}', TALENT, HYDRO, 'na',
                     mv_atk=self.mv(NAME, f'na_{idx}'),
                     extra={'mv_hp': c['c6_na_hp_bonus'], 'attack_type': 'normal'},
                     apply_tag='furina_c6')
        # Ousia C6 hit heals the whole party over 2.9s (~4% Furina Max HP/s -> ~8% teammate HP per hit tick).
        self.cast(NAME, 'heal', t)
        for n in self.names:
            self.change_party_hp(n, c['c6_ousia_heal_pct'], t, healer=NAME)

    def furina_on_hp_change(self, delta_frac, t):
        if t >= self.furina_burst_until:
            return
        rate = self.cfg[NAME]['constellations']['c2_fanfare_rate'] if self.members[NAME].cons >= 2 else 1.0
        self.furina_fanfare += abs(delta_frac) * 100.0 * rate

    def furina_trigger_endless_waltz(self, t):
        p = self.cfg[NAME]['passives']
        if self.proc_ready(NAME, 'endless_waltz', p['a1_duration_s'] - 1e-9, t):
            for k in (1, 2):
                self.push(t + k * p['a1_interval_s'], self.furina_endless_waltz_tick)

    def furina_endless_waltz_tick(self):
        t = self.now
        pct = self.cfg[NAME]['passives']['a1_overheal_pct']
        for n in self.names:
            self.change_party_hp(n, pct, t, healer=NAME)

    def furina_buffs(self, name, t):
        if t >= self.furina_burst_until:
            return 0.0, 0.0
        cfg = self.cfg[NAME]
        b = cfg['burst']
        c = cfg['constellations']
        cons = self.members[NAME].cons
        cap = b['fanfare_cap_c1'] if cons >= 1 else b['fanfare_cap_c0']
        per_pt = b['dmg_per_fanfare_lv13'] if cons >= 3 else b['dmg_per_fanfare_lv10']
        dmg = min(cap, self.furina_fanfare) * per_pt
        c2_hp = (min(c['c2_overflow_hp_cap'], c['c2_overflow_hp_per_point'] * max(0.0, self.furina_fanfare - cap))
                 if cons >= 2 and name == NAME else 0.0)
        return dmg, c2_hp
