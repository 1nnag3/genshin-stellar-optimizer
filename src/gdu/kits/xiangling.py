"""Xiangling's Guoba Attack, snapshotting Pyronado, C1 Pyro RES shred, and C6 Pyro DMG bonus."""
from __future__ import annotations

from ..constants import PYRO, TALENT


NAME = 'Xiangling'


class XianglingActions:
    def xiangling_init(self):
        self.xiangling_skill_ready = -float('inf')
        self.xiangling_burst_start = -float('inf')
        self.xiangling_burst_until = -float('inf')
        self.xiangling_c1_res_until = -float('inf')
        self.xiangling_a4_atk_until = -float('inf')
        self._xiangling_guoba_snap_override = None

    def turn_xiangling(self, t, cycle):
        cfg = self.cfg[NAME]
        tm = cfg['timings']
        want_q = self.q_this_cycle(NAME, cycle)
        when = self.try_burst(NAME, t) if want_q else None
        if when is not None:
            self.push(when + tm['swing_1_s'] * self.ts, self.xiangling_swing, 1)
            self.push(when + tm['swing_2_s'] * self.ts, self.xiangling_swing, 2)
            self.push(when + tm['swing_3_s'] * self.ts, self.xiangling_swing, 3)
            t = when + tm['burst_s'] * self.ts
        t = self.xiangling_schedule_skill(t)
        return t

    def xiangling_schedule_skill(self, t):
        cfg = self.cfg[NAME]
        sk = cfg['skill']
        tm = cfg['timings']
        if t < self.xiangling_skill_ready:
            return t
        cd = cfg['skill_cd']
        if 'Chongyun' in self.members:
            cd = self.chongyun_recovery(NAME, 'skill', t, cd)
        self.xiangling_skill_ready = t + cd
        self.cast(NAME, 'skill', t)
        self.push(t + 0.10 * self.ts, self.xiangling_guoba_spawn)
        return t + tm['skill_s'] * self.ts

    def xiangling_guoba_spawn(self):
        t = self.now
        sk = self.cfg[NAME]['skill']
        snap = self.snapshot(NAME, t, PYRO, record_sources=True)
        first = t + sk['first_breath_s'] - 0.10 * self.ts
        for k in range(sk['breaths']):
            self.push(first + k * sk['breath_interval_s'], self.xiangling_guoba_tick, first, k, snap if k == 0 else None)

    def xiangling_guoba_tick(self, snap_t, idx, snap_override=None):
        t = self.now
        cfg = self.cfg[NAME]
        sk = cfg['skill']
        c = cfg['constellations']
        self._xiangling_guoba_snap_override = snap_override
        try:
            self.add_hit(t, NAME, 'Guoba Attack', TALENT, PYRO, 'skill',
                         mv_atk=self.mv(NAME, 'guoba'),
                         extra={'xiangling_guoba_snapshot': snap_t},
                         apply_tag='free')
        finally:
            self._xiangling_guoba_snap_override = None
        self.emit_particle(t, NAME, PYRO, sk['particles_per_breath'])
        if self.members[NAME].cons >= 1:
            self.xiangling_c1_res_until = t + c['c1_pyro_res_s']
        if idx == sk['breaths'] - 1:
            self.xiangling_a4_atk_until = t + cfg['passives']['a4_chili_duration_s']

    def xiangling_swing(self, swing_num):
        t = self.now
        cfg = self.cfg[NAME]
        b = cfg['burst']
        cons = self.members[NAME].cons
        self.add_hit(t, NAME, f'Pyronado Swing {swing_num}', TALENT, PYRO, 'burst',
                     mv_atk=self.mv(NAME, f'swing_{swing_num}'),
                     apply_tag='xiangling_swing')
        if swing_num == 3:
            # C6 activates after Swing 3 snapshots, so Pyronado does not snapshot its own C6 +15% Pyro DMG.
            duration = b['c4_duration_s'] if cons >= 4 else b['duration_s']
            self.xiangling_burst_start = t
            self.xiangling_burst_until = t + duration
            interval = b['orbit_interval_s']
            hit_t = t + b['first_orbit_delay_s']
            while hit_t < self.xiangling_burst_until - 1e-9:
                self.push(hit_t, self.xiangling_pyronado_tick, t)
                hit_t += interval

    def xiangling_pyronado_tick(self, snap_t):
        if snap_t != self.xiangling_burst_start:
            return
        self.add_hit(self.now, NAME, 'Pyronado', TALENT, PYRO, 'burst',
                     mv_atk=self.mv(NAME, 'pyronado'),
                     extra={'xiangling_burst_snapshot': snap_t},
                     apply_tag='free')

    def xiangling_buffs(self, name, t, element, on_field):
        cfg = self.cfg[NAME]
        cons = self.members[NAME].cons
        atk = cfg['passives']['a4_chili_atk_pct'] if on_field and t < self.xiangling_a4_atk_until else 0.0
        dmg = cfg['constellations']['c6_pyro_dmg'] if cons >= 6 and element == PYRO and t < self.xiangling_burst_until else 0.0
        res = cfg['constellations']['c1_pyro_res'] if cons >= 1 and element == PYRO and t < self.xiangling_c1_res_until else 0.0
        return atk, dmg, res
