"""Danica actions on the shared chronological engine, as a support (Defense Maid). The on-field Battle Maid carry was
removed on 2026-11-24; its data stays in data/unified for reference."""
from __future__ import annotations
from typing import *
import numpy as np
from ..constants import *
from ..data import character, frame, frames, mechanics, talent


class DanicaActions:
    def turn_danica(self, t, cycle):
        cfg = self.cfg["Danica"]
        first_anchor = not hasattr(self, "dan_plan_anchor")
        anchor_live = getattr(self, "dan_plan_anchor", -1e9) > t
        # C2: on entering combat with no Storm Anchor out, Danica uses Will to Protect straight away (once per fight).
        # It has no anchor to reset, so she still summons one with her Skill right after.
        opener = self.members["Danica"].cons >= 2 and not anchor_live and not self.danica_c2_opener_used
        if opener:
            self.danica_c2_opener_used = True
            self.cast("Danica", "entry", t)
            self.set_cd("Danica", "entry", t, cfg["entry_cd"])
            self.push(t, self.dan_entry, t, True)
            t += frame("danica", "entry_e2_s") * self.ts
        if not anchor_live:
            t = self.wait_ready("Danica", "skill", t)
            self.cast("Danica", "skill", t)
            self.set_cd("Danica", "skill", t, cfg["skill_cd"])
            self.push(t, self.dan_skill, t, opener)
            self.dan_plan_anchor = t + cfg["anchor_duration_s"]
            t += frame("danica", "skill_s") * self.ts
            if not opener:
                # C0/C1 set up on their first turn. Replacing an expired anchor
                # later costs the planned Burst slot on that turn.
                if not first_anchor and self.q_this_cycle("Danica", cycle):
                    self.miss_burst_timing("Danica", t)
                return t
        else:
            # C2 split opener: visit 1 already spent the once-per-fight entry and kept Attendant Form,
            # so visit 2 in cycle 0 proceeds straight to the deferred Burst instead of waiting 16 s for entry CD.
            c2_revisit = (
                cycle == 0
                and self.danica_in_maid
                and self.cooldown_ready.get(("Danica", "entry"), -1e9) > t + 1e-9
            )
            # Swapping in only sets off Will to Protect once teammates have filled Will to Cleanse. Without it she goes
            # straight to her Burst, and the anchor keeps its old end time.
            charged = self.danica_cleanse >= cfg["battle"]["excitement_max"]
            if charged and not c2_revisit:
                self.danica_cleanse = 0.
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

    def dan_gain_cleanse(self, t):
        """Will to Cleanse from an Electro or Cryo hit by the active teammate while the Storm Anchor is out."""
        rule = frames()["danica"]["excitement_per_hit"]
        if t - self.danica_cleanse_last < rule["icd_s"] - 1e-9:
            return
        self.danica_cleanse_last = t
        self.danica_cleanse = min(self.cfg["Danica"]["battle"]["excitement_max"], self.danica_cleanse + rule["value"])

    def dan_reset_toast(self):
        if self.members["Danica"].cons >= 2:
            stacks = self.cfg["Danica"]["constellations"]["c2_toast_stacks"]
            self.toast = {n: stacks for n in self.names}
            self.toast_consumed = 0

    def dan_skill(self, t, keep_form=False):
        self.danica_anchor_until = t + self.cfg["Danica"]["anchor_duration_s"]
        # Will to Cleanse only builds while an anchor is out, so a new one starts empty (assumed for any leftover).
        self.danica_cleanse = 0.
        # A new anchor means the old one (and the Attendant Form tied to it) has ended. The C2 opener's form came with
        # no anchor, so it carries over to the first one (an assumption: the text doesn't say).
        if not keep_form:
            self.danica_in_maid = False
            self.danica_buff_until = -1e9
        self.add_hit(t, "Danica", "Skill", TALENT, ELECTRO, "skill", mv_atk=self.mv("Danica", "skill"), apply_tag="dan_e")
        self.emit_particle(t, "Danica", ELECTRO, count=float(self.sc.danica_particles))
        self.dan_reset_toast()

    def dan_entry(self, t, opener=False):
        cfg = self.cfg["Danica"]
        # Will to Protect resets the Storm Anchor's duration (and with it the C2 stacks). The C2 opener has none to reset.
        if not opener:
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
        if getattr(self, "danica_in_maid", False) and self.pole.active(t):
            self.danica_buff_until = t + cfg["burst_buff_duration_s"]
        self.add_hit(t + 0.2, "Danica", "Burst hit 1", TALENT, ELECTRO, "burst", mv_atk=self.mv("Danica", "q1"), apply_tag="dan_q")
        for i in range(3):
            self.add_hit(t + 0.3 + 0.1 * i, "Danica", "Burst mid hit", TALENT, ELECTRO, "burst", mv_atk=self.mv("Danica", "q_mid"), apply_tag="dan_q")
        self.add_hit(t + 0.7, "Danica", "Burst hit 5", TALENT, ELECTRO, "burst", mv_atk=self.mv("Danica", "q5"), apply_tag="dan_q")
        # Check Polestar after Burst hit 1 / hit 5 land so Danica's own Electro application can open Radiance.
        self.push(t + 0.22, self.dan_burst_stellar, "Burst Stellar 1", "q1_sc", t)
        self.push(t + 0.72, self.dan_burst_stellar, "Burst Stellar 5", "q5_sc", t)

    def dan_burst_stellar(self, label, key, cast_t):
        t = self.now
        if not self.pole.active(t):
            return
        if getattr(self, "danica_in_maid", False) and self.danica_buff_until < cast_t + self.cfg["Danica"]["burst_buff_duration_s"]:
            self.danica_buff_until = cast_t + self.cfg["Danica"]["burst_buff_duration_s"]
        self.add_hit(t, "Danica", label, STELLAR, ELECTRO, "burst", mv_atk=self.mv("Danica", key))
