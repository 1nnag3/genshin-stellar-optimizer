"""Yae actions on the shared chronological engine."""
from __future__ import annotations
from typing import *
import numpy as np
from ..constants import *
from ..data import character, frame, frames, mechanics, talent


class YaeActions:
    def turn_yae(self, t, cycle):
        # Yae's modeled kit uses Skill only. An explicit Burst cannot be scheduled.
        if self.plan.q_every.get("Yae", 0) > 0 and self.q_this_cycle("Yae", cycle):
            self.miss_burst_timing("Yae", t)
        dur = frame("yae", "skill_s") * self.ts
        for i in range(3):
            self.push(t, self.yae_cast, t)
            self.cast("Yae", "skill", t)
            t += dur
        return t

    def yae_cast(self, t):
        strike_mv = self.cfg["Yae"]["passives"]
        alive = [s for s in self.yae_sakuras if s["until"] > t]
        if len(alive) >= 3:
            if self.pole.active(t):
                self.add_hit(t, "Yae", "A1 strike", STELLAR, ELECTRO, "skill", mv_atk=strike_mv["a1_strike_sc_mv"])
            else:
                # meropide.cn: outside Radiance this 40% ATK hit has no damage tag, isn't Sakura damage and applies no Electro.
                self.add_hit(t, "Yae", "A1 strike", TALENT, ELECTRO, "none", mv_atk=strike_mv["a1_strike_mv"])
            alive.sort(key=lambda s: s["until"])
            alive.pop(0)
        token = {"until": t + frame("yae", "sakura_duration_s")}
        alive.append(token)
        self.yae_sakuras = alive
        self.push(t + 0.6, self.yae_strike, token)

    def yae_strike(self, token):
        t = self.now
        if t > token["until"] or token not in self.yae_sakuras:
            return
        self.yae_sakuras = [s for s in self.yae_sakuras if s["until"] > t]
        # C2: Sakura start at Level 2 and can reach Level 4.
        lvl = min(len(self.yae_sakuras), 3) + (1 if self.members["Yae"].cons >= 2 else 0)
        mv = self.mv("Yae", f"sakura_l{max(lvl, 1)}")
        enhanced = self.yae_ready and t - self.yae_last_enh >= self.cfg["Yae"]["passives"]["enhance_icd"]
        add = 0.0
        if enhanced:
            add = self.cfg["Yae"]["passives"]["enhance_atk_mv"]
            self.yae_ready = False
            self.yae_last_enh = t
        self.add_hit(t, "Yae", "Sesshou Sakura", TALENT, ELECTRO, "skill", mv_atk=mv + add, apply_tag="yae_sakura", extra={"sakura": 1.0, "yae_enhanced": float(enhanced)})
        if enhanced and self.pole.active(t):
            self.add_hit(t + 0.02, "Yae", "Edict of Cleansing", STELLAR, ELECTRO, "skill", mv_atk=self.cfg["Yae"]["passives"]["enhance_sc_mv"])
        # KQM: only the first (oldest) live Sakura makes particles, 1 on each of its hits; the cast makes none.
        oldest = min(self.yae_sakuras, key=lambda s: s["until"])
        if token is oldest:
            self.emit_particle(t, "Yae", ELECTRO, count=float(self.cfg["Yae"]["particles"]["per_first_sakura_hit"]))
        # C4: Sakura lightning hits restore 8 Energy to Yae, once every 5 s.
        c = self.cfg["Yae"]["constellations"]
        if self.members["Yae"].cons >= 4 and self.proc_ready("Yae", "c4_energy", c["c4_icd_s"], t):
            self.add_flat(t, "Yae", c["c4_energy"], "Yae C4")
        self.push(t + frame("yae", "sakura_strike_interval_s"), self.yae_strike, token)
