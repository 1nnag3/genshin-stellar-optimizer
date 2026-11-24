"""Danica actions on the shared chronological engine."""
from __future__ import annotations
from typing import *
import numpy as np
from ..constants import *
from ..data import character, frame, frames, mechanics, talent


class DanicaActions:
    def battle(self):
        return self.plan.danica_mode == "battle"

    def turn_danica_battle(self, t, cycle):
        """Battle Maid. Summon the anchor, then anchor Normal Attacks build Excitement, and each full gauge fires On-Field E2.

        Each E2 skips one more opening stage of the next combo, up to three. The fifth E2 ends Battle Maid and removes the anchor.
        """
        n = "Danica"
        cfg = self.cfg[n]
        b = cfg["battle"]
        end = t + self.plan.danica_field_s
        if self.danica_anchor_until <= t:
            if self.cooldown_ready.get((n, "skill"), -1e9) > t:
                return t
            self.cast(n, "skill", t)
            self.set_cd(n, "skill", t, cfg["skill_cd"])
            self.push(t, self.dan_battle_skill, t)
            # The summon has to land before the loop checks for the anchor.
            self.drive(t)
            t += frame("danica", "skill_s") * self.ts
        q_done = False
        if not self.plan.danica_q_after_e2 and self.q_this_cycle(n, cycle):
            when = self.try_burst(n, t, max_wait=0.0)
            q_done = True
            if when is not None:
                t = when
                self.push(t, self.dan_burst, t)
                t += frame("danica", "burst_s") * self.ts
        steps = frame("danica", "anchor_na_s")
        stage = min(self.dan_e2_count, 3)
        while t < end and t < self.tl.fight and self.danica_anchor_until > t and self.dan_e2_count < b["e2_uses"]:
            self.drive(t)
            speed = 1.0 + b["a4_atk_spd_per_stack"] * self.dan_a4_stacks
            if self.dan_excitement >= b["excitement_max"]:
                self.push(t, self.dan_onfield_e2, t)
                self.cast(n, "onfield_e2", t)
                self.dan_e2_count += 1
                self.dan_a4_stacks = min(b["a4_max_stacks"], self.dan_a4_stacks + 1)
                self.dan_excitement = 0
                self.dan_battle_on = True
                t += frame("danica", "onfield_e2_s") * self.ts
                stage = min(self.dan_e2_count, 3)
                if self.dan_e2_count >= b["e2_uses"]:
                    # The fifth E2 ends Battle Maid and removes the anchor.
                    self.push(t, self.dan_battle_end, t)
                    break
                if self.plan.danica_q_after_e2 and not q_done and self.q_this_cycle(n, cycle):
                    q_done = True
                    when = self.try_burst(n, t, max_wait=0.0)
                    if when is not None:
                        t = when
                        self.push(t, self.dan_burst, t)
                        t += frame("danica", "burst_s") * self.ts
                continue
            self.push(t, self.dan_anchor_na, t, stage)
            t += steps[stage] / speed * self.ts
            stage = stage + 1 if stage < 3 else min(self.dan_e2_count, 3)
        return t

    def dan_battle_skill(self, t):
        self.dan_excitement = 0
        self.dan_e2_count = 0
        self.dan_a4_stacks = 0
        self.dan_battle_on = False
        self.dan_skill(t)

    def dan_battle_end(self, t):
        self.danica_anchor_until = min(self.danica_anchor_until, t)
        self.dan_battle_on = False
        self.dan_a4_stacks = 0

    def dan_anchor_na(self, t, stage):
        b = self.cfg["Danica"]["battle"]
        count = b["na_instances"][stage]
        for i in range(count):
            self.add_hit(t + 0.05 * i, "Danica", f"Anchor N{stage + 1}", TALENT, ELECTRO, "na", mv_atk=self.mv("Danica", f"anchor_na_{stage + 1}"), apply_tag="dan_na")
        if self.danica_anchor_until > t:
            self.dan_excitement = min(b["excitement_max"], self.dan_excitement + b["excitement_per_na"] + b["a4_excitement_per_stack"] * self.dan_a4_stacks)

    def dan_e2_mult(self, t):
        """On-Field E2's multiplier, raised by an enhanced Battle Maid Burst. C1 makes that raise 120% larger."""
        cfg = self.cfg["Danica"]
        mv = self.mv("Danica", "onfield_sc")
        if t <= self.dan_e2_buff_until:
            raise_ = cfg["battle"]["e2_burst_increase"] * (cfg["constellations"]["c1_battle_mult"] if self.members["Danica"].cons >= 1 else 1.0)
            if self.sc.danica_e2_boost == "additive":
                return mv + raise_, 1.0
            return mv, 1.0 + raise_
        return mv, 1.0

    def dan_onfield_e2(self, t):
        cfg = self.cfg["Danica"]
        mv, mult = self.dan_e2_mult(t)
        c6 = 1.0 if self.members["Danica"].cons >= 6 else 0.0
        self.add_hit(t + 0.3, "Danica", "On-Field E2", STELLAR, ELECTRO, "skill", mv_atk=mv, mult=mult, extra={"dan_e2_c6": c6})
        self.emit_particle(t, "Danica", ELECTRO, count=float(frame("danica", "particles_on_e2")))
        if self.members["Danica"].cons >= 1 and t - self.danica_c1_last >= cfg["constellations"]["c1_icd"]:
            self.danica_c1_last = t
            self.add_flat(t, "Danica", cfg["constellations"]["c1_energy"], "Danica C1")

    def turn_danica(self, t, cycle):
        if self.battle():
            return self.turn_danica_battle(t, cycle)
        cfg = self.cfg["Danica"]
        anchor_live = getattr(self, "dan_plan_anchor", -1e9) > t
        if not anchor_live:
            t = self.wait_ready("Danica", "skill", t)
            self.cast("Danica", "skill", t)
            self.set_cd("Danica", "skill", t, cfg["skill_cd"])
            self.push(t, self.dan_skill, t)
            self.dan_plan_anchor = t + cfg["anchor_duration_s"]
            t += frame("danica", "skill_s") * self.ts
            return t
        t = self.wait_ready("Danica", "entry", t)
        self.cast("Danica", "entry", t)
        self.set_cd("Danica", "entry", t, cfg["entry_cd"])
        self.push(t, self.dan_entry, t)
        self.dan_plan_anchor = t + cfg["anchor_duration_s"]
        t += frame("danica", "entry_e2_s") * self.ts
        when = self.try_burst("Danica", t) if self.q_this_cycle("Danica", cycle) else None
        if when is not None:
            t = when
            self.push(t, self.dan_burst, t)
            t += frame("danica", "burst_s") * self.ts
        return t

    def dan_reset_toast(self):
        if self.members["Danica"].cons >= 2:
            stacks = self.cfg["Danica"]["constellations"]["c2_toast_stacks"]
            self.toast = {n: stacks for n in self.names}
            self.toast_consumed = 0

    def dan_skill(self, t):
        self.danica_anchor_until = t + self.cfg["Danica"]["anchor_duration_s"]
        self.add_hit(t, "Danica", "Skill", TALENT, ELECTRO, "skill", mv_atk=self.mv("Danica", "skill"), apply_tag="dan_e")
        self.emit_particle(t, "Danica", ELECTRO, count=float(self.sc.danica_particles))
        self.dan_reset_toast()

    def dan_entry(self, t):
        cfg = self.cfg["Danica"]
        self.danica_anchor_until = t + cfg["anchor_duration_s"]
        self.danica_entry_count += 1
        self.danica_in_maid = True
        self.add_hit(t + 0.3, "Danica", "Entry Skill E2", STELLAR, ELECTRO, "skill", mv_atk=self.mv("Danica", "entry_sc"))
        self.emit_particle(t, "Danica", ELECTRO, count=float(self.sc.danica_entry_particles))
        if self.members["Danica"].cons >= 1 and t - self.danica_c1_last >= cfg["constellations"]["c1_icd"]:
            self.danica_c1_last = t
            self.add_flat(t, "Danica", cfg["constellations"]["c1_energy"], "Danica C1")
        self.dan_reset_toast()

    def dan_burst(self, t):
        cfg = self.cfg["Danica"]
        if self.battle():
            # Enhanced Battle Maid: a full Excitement gauge and a stronger E2, until the Maid Form ends.
            if self.dan_battle_on and self.pole.active(t):
                self.dan_excitement = cfg["battle"]["excitement_max"]
                self.dan_e2_buff_until = min(t + cfg["burst_buff_duration_s"], self.danica_anchor_until)
        elif getattr(self, "danica_in_maid", False) and self.pole.active(t):
            self.danica_buff_until = t + cfg["burst_buff_duration_s"]
        self.add_hit(t + 0.2, "Danica", "Burst hit 1", TALENT, ELECTRO, "burst", mv_atk=self.mv("Danica", "q1"), apply_tag="dan_q")
        for i in range(3):
            self.add_hit(t + 0.3 + 0.1 * i, "Danica", "Burst mid hit", TALENT, ELECTRO, "burst", mv_atk=self.mv("Danica", "q_mid"), apply_tag="dan_q")
        self.add_hit(t + 0.7, "Danica", "Burst hit 5", TALENT, ELECTRO, "burst", mv_atk=self.mv("Danica", "q5"), apply_tag="dan_q")
        if self.pole.active(t):
            self.add_hit(t + 0.22, "Danica", "Burst Stellar 1", STELLAR, ELECTRO, "burst", mv_atk=self.mv("Danica", "q1_sc"))
            self.add_hit(t + 0.72, "Danica", "Burst Stellar 5", STELLAR, ELECTRO, "burst", mv_atk=self.mv("Danica", "q5_sc"))
