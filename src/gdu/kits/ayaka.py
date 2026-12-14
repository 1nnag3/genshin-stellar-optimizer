"""Kamisato Ayaka's Senho Dash, Hyouka, snapshotting Soumetsu Burst, N2C combos, and C1-C6."""
from __future__ import annotations

from ..constants import CRYO, NEUTRAL, TALENT


NAME = 'Ayaka'


class AyakaActions:
    def ayaka_init(self):
        self.ayaka_skill_ready = -float('inf')
        self.ayaka_infusion_until = -float('inf')
        self.ayaka_a1_until = -float('inf')
        self.ayaka_a4_until = -float('inf')
        self.ayaka_burst_start = -float('inf')
        self.ayaka_c4_until = -float('inf')
        self.ayaka_c6_ready_at = -float('inf')
        self.ayaka_c6_active_until = -float('inf')
        self._ayaka_burst_snap_override = None

    def turn_ayaka(self, t, cycle):
        cfg = self.cfg[NAME]
        tm = cfg['timings']
        carrier = self.plan.carry_mode == NAME
        # 1) Senho Dash exit: 1U Cryo aura, 5s Cryo infusion, A4 +18% Cryo DMG (10s).
        t = self.ayaka_dash(t)
        # 2) Quick N1 before Burst so Mistsplitter Stack 1 (Elemental NA) snapshots onto Soumetsu.
        want_q = self.q_this_cycle(NAME, cycle)
        if want_q:
            t = self.ayaka_n1(t)
            when = self.try_burst(NAME, t, max_wait=4.0)
            if when is not None:
                snap_t = when + tm['burst_snapshot_s'] * self.ts
                first_hit = when + tm['burst_first_hit_s'] * self.ts
                self.push(snap_t, self.ayaka_burst, first_hit)
                t = when + tm['burst_s'] * self.ts
        # 3) Cast Hyouka (after Burst when Burst ran, so Ayaka catches all 4.5 Cryo particles into empty bar and activates A1 +30% NA/CA).
        if t >= self.ayaka_skill_ready - 1e-9:
            t = self.ayaka_schedule_skill(t)
        if not carrier:
            return t
        # 4) On-field N2C loop (re-dashing whenever 5s Cryo infusion is about to lapse, casting E off CD).
        end = t + self.plan.carry_field_s
        while t < end and t < self.tl.fight:
            self.drive(t)
            if t >= self.ayaka_skill_ready - 1e-9 and t + tm['skill_s'] * self.ts <= end + 1e-9:
                t = self.ayaka_schedule_skill(t)
                continue
            if t + tm['n2c_s'] * self.ts > self.ayaka_infusion_until - 0.15:
                if t + tm['dash_s'] * self.ts > end + 1e-9:
                    break
                t = self.ayaka_dash(t)
                continue
            if t + tm['n2c_s'] * self.ts > end + 1e-9:
                break
            t = self.ayaka_n2c(t)
        return t

    def ayaka_dash(self, t):
        tm = self.cfg[NAME]['timings']
        self.push(t + tm['dash_hit_s'] * self.ts, self.ayaka_dash_exit)
        return t + tm['dash_s'] * self.ts

    def ayaka_dash_exit(self):
        t = self.now
        p = self.cfg[NAME]['passives']
        self.ayaka_infusion_until = t + p['dash_infusion_s']
        self.ayaka_a4_until = t + p['a4_duration_s']
        # Senho exit applies 1U Cryo with no damage (re-applies aura / triggers Freeze & A4).
        self.apply_aura('cryo', 1.0, t, NAME)

    def ayaka_n1(self, t):
        tm = self.cfg[NAME]['timings']
        self.push(t + tm['n1_hit_s'] * self.ts, self.ayaka_na_hit, 'Normal 1', 'na_1', False)
        return t + tm['n1_s'] * self.ts

    def ayaka_n2c(self, t):
        tm = self.cfg[NAME]['timings']
        self.push(t + tm['n1_hit_s'] * self.ts, self.ayaka_na_hit, 'Normal 1', 'na_1', False)
        self.push(t + tm['n2_hit_s'] * self.ts, self.ayaka_na_hit, 'Normal 2', 'na_2', False)
        for idx, off in enumerate(tm['ca_hit_offsets_s']):
            self.push(t + off * self.ts, self.ayaka_na_hit, f'Charged Attack {idx + 1}', 'ca', True)
        return t + tm['n2c_s'] * self.ts

    def ayaka_na_hit(self, label, mv_key, charged):
        t = self.now
        cfg = self.cfg[NAME]
        c = cfg['constellations']
        cons = self.members[NAME].cons
        infused = t < self.ayaka_infusion_until
        elem = CRYO if infused else NEUTRAL
        extra = {'attack_type': 'charged' if charged else 'normal'}
        if charged and cons >= 6:
            if t >= self.ayaka_c6_ready_at - 1e-9 and t > self.ayaka_c6_active_until + 1e-9:
                self.ayaka_c6_active_until = t + c['c6_linger_s']
                self.ayaka_c6_ready_at = self.ayaka_c6_active_until + c['c6_cd_s']
            if t <= self.ayaka_c6_active_until + 1e-9:
                extra['common'] = c['c6_ca_dmg']
        tag = ('ayaka_ca' if charged else 'ayaka_na') if infused else None
        self.add_hit(t, NAME, label, TALENT, elem, 'na',
                     mv_atk=self.mv(NAME, mv_key), extra=extra, apply_tag=tag)
        if infused and cons >= 1 and self.proc_ready(NAME, 'ayaka_c1', c['c1_icd_s'] - 1e-9, t):
            self.ayaka_skill_ready = max(t, self.ayaka_skill_ready - c['c1_expected_cd_reduction_s'])

    def ayaka_schedule_skill(self, t):
        cfg = self.cfg[NAME]
        tm = cfg['timings']
        cd = cfg['skill_cd']
        if 'Chongyun' in self.members:
            cd = self.chongyun_recovery(NAME, 'skill', t, cd)
        self.ayaka_skill_ready = t + cd
        self.cast(NAME, 'skill', t)
        self.push(t + tm['skill_hit_s'] * self.ts, self.ayaka_skill)
        return t + tm['skill_s'] * self.ts

    def ayaka_skill(self):
        t = self.now
        cfg = self.cfg[NAME]
        sk = cfg['skill']
        self.ayaka_a1_until = t + cfg['passives']['a1_duration_s']
        self.add_hit(t, NAME, 'Kamisato Art: Hyouka', TALENT, CRYO, 'skill',
                     mv_atk=self.mv(NAME, 'skill'), extra={'aura_units': sk['aura_units']},
                     apply_tag='free')
        self.emit_particle(t, NAME, CRYO, sk['particles'])

    def ayaka_burst(self, first_hit):
        t = self.now
        cfg = self.cfg[NAME]
        b = cfg['burst']
        c = cfg['constellations']
        cons = self.members[NAME].cons
        self.ayaka_burst_start = t
        snap = self.snapshot(NAME, t, CRYO, record_sources=True)
        # 19 Cutting hits + 1 final Bloom hit; C2 spawns 2 smaller storms (20% each, sharing ICD with main storm).
        for i in range(b['cuts']):
            hit_t = first_hit + i * b['cut_interval_s']
            self.push(hit_t, self.ayaka_burst_hit, t, 'Soumetsu Cut', 'burst_cut', 1.0, snap if i == 0 else None)
            if cons >= 2:
                for m in range(c['c2_mini_count']):
                    self.push(hit_t + 0.002 * (m + 1), self.ayaka_burst_hit, t, 'Soumetsu Mini Cut', 'burst_cut', c['c2_mini_scale'], None)
        bloom_t = first_hit + b['bloom_delay_s']
        self.push(bloom_t, self.ayaka_burst_hit, t, 'Soumetsu Bloom', 'burst_bloom', 1.0, None)
        if cons >= 2:
            for m in range(c['c2_mini_count']):
                self.push(bloom_t + 0.002 * (m + 1), self.ayaka_burst_hit, t, 'Soumetsu Mini Bloom', 'burst_bloom', c['c2_mini_scale'], None)

    def ayaka_burst_hit(self, burst_start, label, mv_key, mult, snap_override=None):
        if burst_start != self.ayaka_burst_start:
            return
        t = self.now
        c = self.cfg[NAME]['constellations']
        self._ayaka_burst_snap_override = snap_override
        try:
            self.add_hit(t, NAME, label, TALENT, CRYO, 'burst',
                         mv_atk=self.mv(NAME, mv_key), mult=mult,
                         extra={'ayaka_burst_snapshot': burst_start},
                         apply_tag='ayaka_burst')
        finally:
            self._ayaka_burst_snap_override = None
        if self.members[NAME].cons >= 4:
            self.ayaka_c4_until = max(self.ayaka_c4_until, t + c['c4_duration_s'])

    def ayaka_buffs(self, name, t, element):
        cfg = self.cfg[NAME]
        p = cfg['passives']
        c = cfg['constellations']
        dmg = 0.0
        if name == NAME:
            if element == CRYO and t < self.ayaka_a4_until:
                dmg += p['a4_cryo_dmg']
            current = getattr(self, '_cur', None)
            if current and current[0] == NAME and t < self.ayaka_a1_until:
                if current[1].startswith(('Normal', 'Charged Attack')):
                    dmg += p['a1_naca_dmg']
        def_shred = c['c4_def_shred'] if (self.members[NAME].cons >= 4 and t < self.ayaka_c4_until) else 0.0
        return dmg, def_shred
