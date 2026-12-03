"""Cmc actions on the shared chronological engine."""
from __future__ import annotations
from typing import *
import numpy as np
from ..constants import *
from ..data import character, frame, frames, mechanics, talent


class CmcActions:
    def turn_cmc(self, t, cycle):
        n = 'CMC'
        t = self.wait_ready(n, 'skill', t)
        self.cast(n, 'skill', t)
        self.set_cd(n, 'skill', t, 15.)
        self.push(t, self.cmc_skill)
        t += .65 * self.ts
        self.drive(t)
        if self.cmc_freezing_ice_ready(t):
            t = self.cmc_freezing_ice(t)
        when = self.try_burst(n, t) if self.q_this_cycle(n, cycle) else None
        if when is not None:
            t = when
            self.push(t, self.cmc_burst)
            t += .95 * self.ts
        if cycle >= 1 and self.plan.cmc_support_ca_s > 0:
            # Optional N1 > Charged Attack on field. Outside Stellar-Conduct these are physical and get no Ever-Keen Frost bonus.
            end = t + self.plan.cmc_support_ca_s
            while t < end and t < self.tl.fight:
                self.drive(t)
                self.push(t + frame('cmc_field', 'na_hit_s')[0] * self.ts, self.cmc_na_hit, 0)
                ca = t + frame('cmc_field', 'n1_to_ca_s') * self.ts
                for k, h in enumerate(frame('cmc_field', 'ca_hit_s')):
                    self.push(ca + h * self.ts, self.cmc_ca_hit, k)
                t = ca + frame('cmc_field', 'ca_to_n1_s') * self.ts
        return t

    def cmc_skill(self):
        # C4 lengthens the 12s Skill effect by 25%, which gives the 15s used for C4 and above.
        c = self.cfg['CMC']
        cons = self.members['CMC'].cons
        t = self.now
        self.cmc_token += 1
        self.cmc_star_until = t + c['kit']['timers']['base_star_duration'] * (c['constellations']['c4_duration_factor'] if cons >= 4 else 1.)
        self.add_hit(t + .15, 'CMC', 'Skill', TALENT, CRYO, 'skill', mv_atk=self.mv('CMC', 'skill'), apply_tag='free')
        self.emit_particle(t, 'CMC', CRYO, 3.)
        self.push(t + 1.5 * self.sc.cryo_interval_factor, self.cmc_crystal, self.cmc_token)

    def cmc_crystal(self, token):
        t = self.now
        if token != self.cmc_token or t > self.cmc_star_until:
            return
        # In Radiance: Stellar-Conduct the star only fires on the Traveler's own attacks, and she is off field, so it stays quiet.
        # meropide.cn: outside Radiance: Stellar-Conduct each volley fires two crystals quickly, one Frostglow each.
        # The 1.5 s between volleys is still assumed.
        if not self.pole.active(t):
            self.cmc_frost = min(8, self.cmc_frost + 2)
            self.cmc_em_until = t + 5.
            for k in range(2):
                self.add_hit(t + .1 * k, 'CMC', 'Ice crystal', TALENT, CRYO, 'skill', mv_atk=self.mv('CMC', 'crystal'), apply_tag='cmc_crystal')
        self.push(t + 1.5 * self.sc.cryo_interval_factor, self.cmc_crystal, token)

    def cmc_burst(self):
        t = self.now
        stacks = self.cmc_frost
        self.cmc_frost = 0
        # C6 turns each consumed Frostglow into a reaction bonus for the party. Below C6 there is none.
        c6 = self.members['CMC'].cons >= 6
        cfg = self.cfg['CMC']['constellations']
        self.cmc_bonus_until = t + cfg['c6_duration']
        self.cmc_bonus = min(cfg['c6_stellar_bonus_cap'], cfg['c6_stellar_bonus_per_frostglow'] * stacks) if c6 else 0.
        self.tl.resource_events.append(dict(t=t, character='CMC', resource='Frostglow consumed', value=stacks))
        for k in range(5 if stacks == 8 else 3):
            self.push(t + .25 + .14 * k, self.cmc_javelin, stacks)

    def cmc_javelin(self, stacks):
        conduct = self.pole.active(self.now)
        direct = conduct or self.now < self.swirl_until
        # Stellar-Conduct javelins are weaker than Swirl/talent javelins; self.mv applies C3 and owned talent levels.
        if conduct:
            mv = self.mv('CMC', 'javelin_sc') + self.mv('CMC', 'javelin_bonus_per_frostglow_sc') * stacks
        else:
            mv = self.mv('CMC', 'javelin_swirl') + self.mv('CMC', 'javelin_bonus_per_frostglow') * stacks
        self.add_hit(self.now, 'CMC', 'Javelin', STELLAR if direct else TALENT, CRYO, 'burst', mv_atk=mv, apply_tag=None if direct else 'cmc_q')
