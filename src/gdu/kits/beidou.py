"""Beidou as an off-field Electro support: a held Skill each turn and Stormbreaker's lightning on the active character's attacks."""
from __future__ import annotations
from typing import *
from ..constants import *
from ..data import frame


class BeidouActions:
    def turn_beidou(self, t, cycle):
        n = "Beidou"
        cfg = self.cfg[n]
        when = self.try_burst(n, t) if self.q_this_cycle(n, cycle) else None
        if when is not None:
            t = when
            self.push(t, self.bd_burst, t)
            t += frame("beidou", "burst_s") * self.ts
        t = self.wait_ready(n, "skill", t)
        self.cast(n, "skill", t)
        # Polaris: each 0.8s of holding adds a stack. Two stacks give the full counter bonus, 8s less cooldown and 16 Energy.
        stacks = cfg["polaris"]["stacks_held"]
        self.set_cd(n, "skill", t, max(0.0, cfg["skill_cd"] - cfg["polaris"]["cd_per_stack"] * stacks))
        t += frame("beidou", "hold_s") * self.ts
        self.push(t, self.bd_skill, t, stacks)
        return t

    def bd_skill(self, t, stacks):
        cfg = self.cfg["Beidou"]
        mv = self.mv("Beidou", "skill_base") + self.mv("Beidou", "skill_bonus") * min(2, stacks)
        self.add_hit(t, "Beidou", "Tidecaller", TALENT, ELECTRO, "skill", mv_atk=mv, apply_tag="free")
        self.emit_particle(t, "Beidou", ELECTRO, count=float(frame("beidou", "particles")))
        if t - self.bd_polaris_last >= cfg["polaris"]["energy_icd_s"]:
            self.bd_polaris_last = t
            self.add_flat(t, "Beidou", cfg["polaris"]["energy_per_stack"] * stacks, "Beidou Polaris")

    def bd_burst(self, t):
        cfg = self.cfg["Beidou"]
        self.bd_until = t + cfg["burst_duration_s"]
        self.add_hit(t + 0.3, "Beidou", "Stormbreaker", TALENT, ELECTRO, "burst", mv_atk=self.mv("Beidou", "burst"), apply_tag="free")

    def bd_arc(self, t, name, group, attack_type=ATTACK_TYPE['normal']):
        """Thunderbeast's Targe: the active character's Normal and Charged Attacks call lightning, at most once a second."""
        if ("Beidou" not in self.members or t > self.bd_until or name == "Beidou"
                or group != "na" or attack_type == ATTACK_TYPE['plunge']):
            return
        if not self.owner_on_field(name, t) or t - self.bd_arc_last < self.cfg["Beidou"]["arc_icd_s"]:
            return
        self.bd_arc_last = t
        self.push(t + 0.05, self.hit_simple, "Beidou", "Lightning", TALENT, ELECTRO, "burst", self.mv("Beidou", "arc"), "beidou_arc")
