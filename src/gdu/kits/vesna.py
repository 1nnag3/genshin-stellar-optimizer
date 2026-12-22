"""Vesna actions on the shared chronological engine."""
from __future__ import annotations
from typing import *
import numpy as np
from ..constants import *
from ..data import character, frame, frames, mechanics, talent


class VesnaActions:
    def turn_vesna(self, t, cycle):
        n = 'Vesna'
        c = self.members[n].cons
        cfg = self.cfg[n]
        t = self.wait_ready(n, 'skill', t)
        start = t
        self.cast(n, 'skill', t)
        self.set_cd(n, 'skill', t, cfg['skill_cd'])
        self.push(t, self.vesna_start, t)
        t += .5 * self.ts
        essence = 2.
        free = c >= 1
        highest = 0
        def sword(level):
            nonlocal t, essence, free, highest
            isfree = level == 3 and free
            if isfree:
                free = False
            else:
                essence -= 1.
            if essence < -.0001:
                raise ValueError('Illegal planned Sword Essence')
            self.cast(n, 'windborne', t)
            self.push(t, self.vesna_sword, level, isfree)
            t += (.45 if level == 1 else .65 if level == 2 else .85) * self.ts
            if level == 3:
                highest += 1
        def normals():
            nonlocal t, essence
            self.cast(n, 'normal_chain', t)
            self.push(t, self.vesna_normals, t)
            t += 1.9 * self.ts
            # meropide.cn: each wind pinion restores 1/6 Sword Essence; N1, N2, N3 (2) and the Charged Attack (2) make 6.
            essence = min(3., essence + 1.)
        q_attempted = False
        def burst():
            nonlocal t, essence, q_attempted
            if not self.q_this_cycle(n, cycle) or q_attempted:
                return
            if t + .9 * self.ts - start > 15. + 1e-8:
                return
            q_attempted = True
            when = self.try_burst(n, t, max_wait=0.)
            if when is not None:
                t = when
                self.push(t, self.vesna_burst)
                t += .9 * self.ts
                essence = min(3., essence + 1.)
        sword(1)
        sword(2)
        if self.plan.vesna_q_early:
            burst()
        limit = 'c1_max_lv3_swords' if c >= 1 else 'c0_max_lv3_swords'
        maximum = cfg['constellations'][limit]
        while highest < maximum and t < self.tl.fight:
            final_sword = highest == maximum - 1
            if not self.plan.vesna_q_early and final_sword:
                burst()
            need_normals = essence < 1 and not free
            step_s = (1.9 if need_normals else 0.) * self.ts + .85 * self.ts
            if t + step_s - start > 15. + 1e-8:
                break
            if need_normals:
                normals()
            if final_sword:
                # The last Lv. 3 Sword ends the stance. Fit any optional attacks before that Sword.
                for _ in range(self.plan.vesna_extra_normals):
                    if t + (1.9 + .85) * self.ts - start > 15. + 1e-8:
                        break
                    normals()
            sword(3)
            if final_sword:
                self.push(t, self.vesna_end_stance, t)
            if c >= 6 and t + .65 * self.ts - start <= 15. + 1e-8:
                self.cast(n, 'transpose', t)
                self.push(t + .1, self.hit_simple, n, 'C6 Transpose', TALENT, ANEMO, 'na', 1.5, 'free')
                self.push(t + .25, self.vesna_spirit, 2., 'C6 Transpose spirit', 'skill')
                t += .65 * self.ts
        if not q_attempted and self.q_this_cycle(n, cycle):
            # At slower timings the stance can end before the late Burst slot.
            self.miss_burst_timing(n, t)
        if t - start > 15. + 1e-8:
            raise ValueError('Vesna exceeds 15s stance')
        return t

    def vesna_start(self, t):
        self.vesna_essence = 2.
        self.vesna_free = self.members['Vesna'].cons >= 1
        self.vesna_a1 = 6 if self.members['Vesna'].cons >= 2 else 0
        self.vesna_stance_until = t + 15.
        self.push(self.vesna_stance_until, self.vesna_end_stance, self.vesna_stance_until)
        self.add_hit(t + .15, 'Vesna', 'Stance E', TALENT, ANEMO, 'skill', mv_atk=self.mv('Vesna', 'skill_initial'), apply_tag='free')
        self.vesna_particle(t + .15)

    def vesna_end_stance(self, t):
        if t <= self.vesna_stance_until:
            self.vesna_stance_until = t
            self.vesna_essence = 0.

    def vesna_sword(self, level, isfree):
        t = self.now
        n = 'Vesna'
        c = self.members[n].cons
        if not isfree:
            self.vesna_essence -= 1.
        if self.vesna_essence < -.00001:
            raise ValueError('Sword Essence not earned')
        self.vesna_a1 = min(6, self.vesna_a1 + 1)
        self.tl.resource_events.append(dict(t=t, character=n, resource='Sword Essence', value=self.vesna_essence))
        self.add_hit(t + .12, n, f'Windborne {level}', TALENT, ANEMO, 'skill', mv_atk=self.mv(n, 'windborne_1' if level == 1 else 'windborne_2'), apply_tag='vesna_wind')
        self.vesna_particle(t + .12)
        if level == 2:
            self.push(t + .30 * self.ts, self.vesna_spirit, self.mv(n, 'spirit_2'), 'Spirit blade L2', 'skill')
        if level == 3:
            for i in range(4):
                self.push(t + (.20 + .10 * i) * self.ts, self.vesna_spirit, self.mv(n, 'spirit_3_each'), 'Spirit blade L3', 'skill')
            self.push(t + .68 * self.ts, self.vesna_spirit, self.mv(n, 'spirit_3_final'), 'Spirit blade L3 final', 'skill')

    def vesna_normals(self, t):
        n = 'Vesna'
        for dt, key, label in ((.15, 'n1', 'N1'), (.45, 'n2', 'N2'), (.80, 'n3_each', 'N3a'), (1.02, 'n3_each', 'N3b'), (1.60, 'charged', 'Charged')):
            self.add_hit(t + dt * self.ts, n, label, TALENT, ANEMO, 'na', mv_atk=self.mv(n, key), apply_tag='vesna_ca' if label == 'Charged' else 'vesna_na')
        # meropide.cn: pinions spawn on use (no hit needed): N1 1, N2 1, N3 2, Charged Attack 2.
        for dt in (.2, .5, .85, 1.07, 1.65, 1.70):
            self.push(t + dt * self.ts, self.vesna_pinion)

    def vesna_pinion(self):
        t = self.now
        if t < getattr(self, 'vesna_stance_until', -1e9):
            # meropide.cn: every pinion restores exactly 1/6 of a Sword Essence.
            self.vesna_essence = min(3., self.vesna_essence + 1. / 6.)
            self.tl.resource_events.append(dict(t=t, character='Vesna', resource='Sword Essence', value=self.vesna_essence))
        self.add_hit(t, 'Vesna', 'Wind pinion', TALENT, ANEMO, 'skill', mv_atk=self.mv('Vesna', 'pinion'), apply_tag='vesna_wind')
        self.vesna_particle(t)

    def vesna_particle(self, t):
        if self.proc_ready('Vesna', 'particle', 2.5, t):
            self.emit_particle(t, 'Vesna', ANEMO, 1.)

    def vesna_burst(self):
        self.vesna_essence = min(3., self.vesna_essence + 1.)
        self.vesna_a1 = min(6, self.vesna_a1 + 1)
        self.push(self.now + .35, self.vesna_spirit, self.mv('Vesna', 'burst_spirit'), 'Burst spirit', 'burst')

    def vesna_spirit(self, mv, label, group):
        t = self.now
        factor = 1 + .1 * self.vesna_a1
        direct = t < self.swirl_until
        self.add_hit(t, 'Vesna', label, STELLAR if direct else TALENT, ANEMO, group, mv_atk=mv * factor, extra={'a1_factor': factor}, apply_tag=None if direct else 'vesna_wind')
        self.vesna_particle(t)
