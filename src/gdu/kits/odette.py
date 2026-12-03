"""Odette actions on the shared chronological engine."""
from __future__ import annotations
from typing import *
import numpy as np
from ..constants import *
from ..data import character, frame, frames, mechanics, talent


class OdetteActions:
    def turn_odette(self, t, cycle):
        cfg = self.cfg["Odette"]
        t = self.wait_ready("Odette", "summon", t)
        when = self.try_burst("Odette", t) if self.q_this_cycle("Odette", cycle) else None
        if when is not None:
            t = when
            self.push(t, self.odette_burst, t)
            t += frame("odette", "burst_s") * self.ts
        else:
            self.cast("Odette", "skill", t)
            self.set_cd("Odette", "summon", t, cfg["skill_cd"])
            self.push(t, self.odette_skill, t)
            t += frame("odette", "skill_s") * self.ts
        t = self.wait_ready("Odette", "coda", t)
        self.cast("Odette", "coda", t)
        self.push(t, self.odette_unlock_double)
        self.set_cd("Odette", "coda", t, cfg["coda_cd"])
        dur = frame("odette", "coda_s") * self.ts
        ticks = self.sc.coda_dot_ticks
        for i in range(ticks):
            self.push(t + (i + 0.5) * dur / max(ticks, 1), self.hit_simple, "Odette", "Coda DoT", TALENT, CRYO, "skill", self.mv("Odette", "coda_dot"), "odette_coda")
        self.push(t + dur - 0.01, self.odette_coda_end)
        self.push(t, self.odette_particles)
        return t + dur

    def odette_unlock_double(self):
        # Coda unlocks the extra move; Radiance is checked when each Double hits,
        # including a Radiance state first gained after the Coda was cast.
        self.odette_double_sc = True

    def odette_particles(self):
        t = self.now
        if t - self.odette_part_last >= frames()["odette"]["particles"]["icd_s"]:
            self.odette_part_last = t
            self.emit_particle(t, "Odette", CRYO, count=5.0)

    def odette_summon_double(self, t):
        self.odette_summon = t
        self.odette_double_sc = False
        self.odette_double_token += 1
        self.push(t + 2.2, self.odette_double_hit, self.odette_double_token, 0)  # meropide.cn: ~2.2 s after the button

    def odette_skill(self, t):
        self.odette_summon_double(t)
        self.add_hit(t, "Odette", "Skill", TALENT, CRYO, "skill", mv_atk=self.mv("Odette", "skill"), apply_tag="odette_skill")
        self.odette_particles()

    def odette_burst(self, t):
        cfg = self.cfg["Odette"]
        self.odette_summon_double(t)
        self.snow_until = t + cfg["burst_buff_duration_s"]
        for i in range(3):
            self.add_hit(t + 0.2 * i, "Odette", "Burst slash", TALENT, CRYO, "burst", mv_atk=self.mv("Odette", "slash"), apply_tag="odette_q")
        self.add_hit(t + 0.9, "Odette", "Burst final", TALENT, CRYO, "burst", mv_atk=self.mv("Odette", "final"), apply_tag="odette_q")

    def odette_coda_end(self):
        t = self.now
        cfg = self.cfg["Odette"]
        if self.radiance(t):
            self.odette_double_sc = True
        self.add_hit(t, "Odette", "Coda finale", STELLAR, CRYO, "skill", mv_atk=self.mv("Odette", "coda_sc"))
        if self.members["Odette"].cons >= 1:
            self.add_hit(t + 0.02, "Odette", "C1 extra hit", STELLAR, CRYO, "skill", mv_atk=cfg["constellations"]["c1_mv"] * (1.5 if not self.pole.active(t) and t < self.swirl_until else 1.))

    def odette_double_hit(self, token, count):
        t = self.now
        if token != self.odette_double_token or count >= frame("odette", "double_max_hits"):
            return
        wing = count % 2 == 1
        key = "wing" if wing else "plume"
        every = self.sc.odette_double_every
        tag = "free" if count % every == 0 else None
        self.add_hit(t, "Odette", "Double", TALENT, CRYO, "skill", mv_atk=self.mv("Odette", key), apply_tag=tag)
        if self.odette_double_sc and self.radiance(t):
            self.add_hit(t + 0.02, "Odette", "Double Stellar", STELLAR, CRYO, "skill", mv_atk=self.mv("Odette", key + "_sc"))
        self.push(t + frame("odette", "double_interval_s") * self.sc.cryo_interval_factor, self.odette_double_hit, token, count + 1)
