"""Alyosha actions on the shared chronological engine."""
from __future__ import annotations
from typing import *
import numpy as np
from ..constants import *
from ..data import character, frame, frames, mechanics, talent


class AlyoshaActions:
    def turn_alyosha(self, t, cycle):
        cfg = self.cfg["Alyosha"]
        t = self.wait_ready("Alyosha", "skill", t)
        self.cast("Alyosha", "skill", t)
        self.set_cd("Alyosha", "skill", t, cfg["skill_cd"])
        self.push(t, self.aly_skill, t)
        t += frame("alyosha", "skill_s") * self.ts
        when = self.try_burst("Alyosha", t) if self.q_this_cycle("Alyosha", cycle) else None
        if when is not None:
            t = when
            self.push(t, self.aly_burst, t)
            t += frame("alyosha", "burst_s") * self.ts
        return t

    def aly_skill(self, t):
        self.add_hit(t, "Alyosha", "Press Skill", TALENT, ELECTRO, "skill", mv_atk=self.mv("Alyosha", "press"), apply_tag="free")
        self.emit_particle(t, "Alyosha", ELECTRO, count=float(self.sc.alyosha_particles))
        self.aly_apply_mark(t, activate=True)

    def aly_apply_mark(self, t, activate):
        """Apply a mark, or consume an existing one for Hunter's Precision when activate is True."""
        cfg = self.cfg["Alyosha"]
        if self.aly_mark and activate:
            self.aly_mark = False
            cap = cfg["constellations"]["c6_stacks"] if self.members["Alyosha"].cons >= 6 else 1
            if t > self.aly_precision_until:
                self.aly_precision = 0
            self.aly_precision = min(self.aly_precision + 1, cap)
            self.aly_precision_until = t + cfg["precision_duration_s"]
        else:
            self.aly_mark = True

    def aly_burst(self, t):
        cfg = self.cfg["Alyosha"]
        dur = cfg["burst_duration_s"] + (cfg["constellations"]["c2_duration_extend_s"] if self.members["Alyosha"].cons >= 2 else 0.0)
        self.aly_until = t + dur
        self.aly_tugarin_token += 1
        self.push(t + 2.0, self.aly_tick, self.aly_tugarin_token)

    def aly_tick(self, token):
        t = self.now
        if token != self.aly_tugarin_token or t > self.aly_until:
            return
        self.add_hit(t, "Alyosha", "Hunting Field", TALENT, ELECTRO, "burst", mv_atk=self.mv("Alyosha", "field"), apply_tag="aly_q")
        self.add_hit(t + 0.1, "Alyosha", "Tugarin", TALENT, ELECTRO, "burst", mv_atk=self.mv("Alyosha", "tugarin"), apply_tag="aly_tug")
        self.tl.casts.append(("Alyosha", "heal", t + 0.1))
        self.push(t + 0.1, self.passive_heal, "Alyosha")
        self.push(t + 0.1, self.aly_apply_mark, t + 0.1, True)
        if self.members["Alyosha"].cons >= 2:
            self.push(t + 0.1, self.aly_apply_mark, t + 0.1, False)
        self.push(t + 2.0, self.aly_tick, token)
