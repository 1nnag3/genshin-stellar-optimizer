"""Tsaritsa actions on the shared chronological engine."""
from __future__ import annotations
from typing import *
import numpy as np
from ..constants import *
from ..data import character, frame, frames, mechanics, talent


class TsaritsaActions:
    def turn_tsaritsa_honor(self, t, cycle):
        """Hold Skill, Normal Attacks, Burst, Normal Attacks until the Seal ends, Doom 1 to 3, then more Normal Attacks.

        The Burst freezes the Blessing's timer until Doom's third stage ends, and the Seal stops anyone else entering.
        """
        n = "Tsaritsa"
        cfg = self.cfg[n]
        honor = cfg["honor"]
        t = self.wait_ready(n, "skill", t)
        self.cast(n, "skill", t)
        self.set_cd(n, "skill", t, cfg["skill_cd"])
        self.push(t, self.ts_hold, t)
        if self.members[n].cons >= 6 and t - self.ts_c6h_last >= cfg["constellations"]["c6_honor_cd_s"] - 1e-9:
            # C6 (Honor): the next tapped Skill (the first Doom) adds Doom 3 x 250%, and her Stellar damage is Elevated 20%.
            self.ts_c6h_last = t
            self.ts_c6h_from = t
            self.ts_c6h_until = t + cfg["constellations"]["c6_honor_duration_s"]
            self.ts_c6h_pending = True
        blessing_end = t + honor["blessing_duration_s"]
        t += frame("tsaritsa", "hold_s") * self.ts
        steps = frame("tsaritsa", "honor_na_s")
        step = 0

        def normal():
            nonlocal t, step
            self.push(t, self.ts_honor_na, t, step)
            t += steps[step] * self.ts
            step = (step + 1) % len(steps)

        for _ in range(self.plan.honor_pre):
            if t + steps[step] * self.ts > blessing_end:
                break
            normal()
        when = self.try_burst(n, t, max_wait=0.0) if self.q_this_cycle(n, cycle) else None
        if when is not None:
            t = when
            remaining = max(0.0, blessing_end - t)
            self.push(t, self.ts_evernight, t)
            seal_end = t + honor["seal_duration_s"]
            self.ts_honor_from = t
            t += frame("tsaritsa", "evernight_s") * self.ts
            step = 0
            last = t
            per_na = self.sc.honor_seal_per_na
            while t < seal_end and t < self.tl.fight:
                last = t
                reduction = per_na[step] if isinstance(per_na, tuple) else per_na
                normal()
                seal_end -= reduction
            # A Normal Attack can end the Seal early, but only at the moment it lands.
            self.ts_honor_until = max(seal_end, last)
            # Each Doom stage takes the place of a swap, so no swap cooldown applies.
            for stage, duration in enumerate(frame("tsaritsa", "doom_s")):
                self.push(t, self.ts_doom, t, stage)
                self.cast(n, "doom", t)
                t += duration * self.ts
            # The C6 Honor effects end with the Seals, which the Doom sequence lifts.
            self.ts_c6h_until = min(self.ts_c6h_until, t)
            blessing_end = t + remaining
            step = 0
        tail_limit = self.plan.honor_tail
        if cycle == 0:
            op = self.plan.opening_actions.get(n, "")
            if op.startswith("short_tail_"):
                tail_limit = min(tail_limit, int(op.split("_")[-1]))
        for _ in range(tail_limit):
            if t + steps[step] * self.ts > blessing_end:
                break
            normal()
        return t

    def turn_tsaritsa_honor_split(self, t, cycle, support, action, boundary, swap, swap_delay):
        """Enforce Tsaritsa's Honor Seal: swapping to a teammate while the Seal is active is illegal."""
        n = "Tsaritsa"
        cfg = self.cfg[n]
        honor = cfg["honor"]
        t = self.wait_ready(n, "skill", t)
        self.cast(n, "skill", t)
        self.set_cd(n, "skill", t, cfg["skill_cd"])
        self.push(t, self.ts_hold, t)
        blessing_end = t + honor["blessing_duration_s"]
        t += frame("tsaritsa", "hold_s") * self.ts
        when = self.try_burst(n, t, max_wait=0.0) if self.q_this_cycle(n, cycle) else None
        if when is not None:
            t = when
            self.push(t, self.ts_evernight, t)
            self.ts_honor_from = t
            self.ts_honor_until = t + honor["seal_duration_s"]
            t += frame("tsaritsa", "evernight_s") * self.ts
            # Attempting to swap out before the Seal ends triggers the simulator's Seal guard.
            self._enter_field(support, t, t, swap, swap_delay)
        raise ValueError('Cannot split Tsaritsa Honor turn while Seal is active')

    def ts_honor_mult(self, t):
        honor = self.cfg["Tsaritsa"]["honor"]
        if self.members["Tsaritsa"].cons >= 2 and t <= self.ts_honor_c2_until:
            return 1.0 + (honor["c2_damage_mult"] - 1.0) * self.sc.tsaritsa_cons_scale
        return 1.0

    def ts_hold(self, t):
        cfg = self.cfg["Tsaritsa"]
        self.ts_accolade_until = t + cfg["passives"]["a1_duration_s"]
        self.ts_honor_c2_until = t + cfg["honor"]["c2_duration_s"]
        self.add_hit(t, "Tsaritsa", "Hold Skill", TALENT, CRYO, "skill", mv_atk=self.mv("Tsaritsa", "hold"), apply_tag="ts_e")
        self.emit_particle(t, "Tsaritsa", CRYO, count=float(self.sc.tsaritsa_particles))

    def ts_honor_na(self, t, step):
        """One step of the string. In Radiance the last instance of the step becomes Stellar damage."""
        n = "Tsaritsa"
        count = self.cfg[n]["honor"]["na_instances"][step]
        mult = self.ts_honor_mult(t)
        key = step + 1
        radiant = self.radiance(t)
        ordinary = count - 1 if radiant and self.sc.honor_na_stellar == "replace" else count
        for i in range(ordinary):
            self.add_hit(t + 0.02 * i, n, f"Honor N{key}", TALENT, CRYO, "na", mv_atk=self.mv(n, f"honor_{key}"), mult=mult, apply_tag="ts_na")
        if radiant:
            self.add_hit(t + 0.02 * count, n, f"Honor N{key} Stellar", STELLAR, CRYO, "na", mv_atk=self.mv(n, f"honor_sc_{key}"), mult=mult)

    def ts_evernight(self, t):
        self.add_hit(t + 0.3, "Tsaritsa", "The Evernight Yields to Dawn", STELLAR, CRYO, "burst", mv_atk=self.mv("Tsaritsa", "evernight_sc"), mult=self.ts_honor_mult(t + 0.3))

    def ts_doom(self, t, stage):
        n = "Tsaritsa"
        mult = self.ts_honor_mult(t)
        if stage == 0:
            # Stage 1's slashes count as Elemental Skill damage.
            for i in range(5):
                self.add_hit(t + 0.2 * i, n, "Doom slash", TALENT, CRYO, "skill", mv_atk=self.mv(n, "doom_cryo"), mult=mult, apply_tag="ts_doom")
            self.add_hit(t + 1.1, n, "Doom 1", STELLAR, CRYO, "skill", mv_atk=self.mv(n, "doom_1"), mult=mult)
            if self.ts_c6h_pending and t <= self.ts_c6h_until:
                self.ts_c6h_pending = False
                self.add_hit(t + 1.15, n, "C6 Doom", STELLAR, CRYO, "skill", mv_atk=self.mv(n, "doom_3") * self.cfg[n]["constellations"]["c6_honor_doom_mult"], mult=mult)
        else:
            self.add_hit(t + 0.3, n, f"Doom {stage + 1}", STELLAR, CRYO, "skill", mv_atk=self.mv(n, f"doom_{stage + 1}"), mult=mult)

    def turn_tsaritsa(self, t, cycle):
        if self.plan.tsaritsa_mode == "honor":
            return self.turn_tsaritsa_honor(t, cycle)
        cfg = self.cfg["Tsaritsa"]
        if getattr(self, "ts_had_q", False):
            self.push(t, self.ts_triumph, t)
            self.cast("Tsaritsa", "triumph", t)
            t += frame("tsaritsa", "triumph_s") * self.ts
            self.ts_had_q = False
        t = self.wait_ready("Tsaritsa", "skill", t)
        self.cast("Tsaritsa", "skill", t)
        self.set_cd("Tsaritsa", "skill", t, cfg["skill_cd"])
        self.push(t, self.ts_skill, t)
        t += frame("tsaritsa", "skill_s") * self.ts
        when = self.try_burst("Tsaritsa", t) if self.q_this_cycle("Tsaritsa", cycle) else None
        if when is not None:
            t = when
            self.push(t, self.ts_burst, t)
            t += frame("tsaritsa", "burst_s") * self.ts
            self.ts_had_q = True
            reduction = self.sc.seal_reduction
            self.ts_seal_plan = t + cfg["burst_duration_s"] - reduction
            self.push(t, self.ts_seal, t, self.ts_seal_plan)
        return t

    def ts_seal(self, t, until):
        self.ts_sealed_from = t
        self.ts_seal_until = until
        self.ts_share_until = until + self.cfg["Tsaritsa"]["passives"]["a1_share_after_seal_s"]

    def ts_triumph(self, t):
        self.add_hit(t, "Tsaritsa", "Palestar Edict: Triumph", STELLAR, CRYO, "burst", mv_atk=self.mv("Tsaritsa", "triumph_sc"))

    def ts_c6_triumph(self, t):
        cfg = self.cfg["Tsaritsa"]
        mv = self.mv("Tsaritsa", "triumph_sc") * cfg["constellations"]["c6_love_triumph_mult"]
        self.add_hit(t, "Tsaritsa", "C6 Palestar Edict: Triumph", STELLAR, CRYO, "burst", mv_atk=mv)

    def ts_skill(self, t):
        cfg = self.cfg["Tsaritsa"]
        self.ts_accolade_until = t + cfg["passives"]["a1_duration_s"]
        if self.members["Tsaritsa"].cons >= 2:
            self.ts_c2_until = t + cfg["constellations"]["c2_love_duration_s"]
        if self.members["Tsaritsa"].cons >= 6 and t - self.ts_c6l_last >= cfg["constellations"]["c6_cd_s"] - 1e-9:
            self.ts_c6l_last = t
            self.ts_c6l_until = t + cfg["constellations"]["c6_duration_s"]
            self.ts_c6l_pending = True
        self.add_hit(t, "Tsaritsa", "Tap Skill", TALENT, CRYO, "skill", mv_atk=self.mv("Tsaritsa", "tap"), apply_tag="ts_e")
        self.emit_particle(t, "Tsaritsa", CRYO, count=float(self.sc.tsaritsa_particles))
        self.ts_crown_token += 1
        self.ts_crown_end = max(t, self.ts_q_until) + cfg["crown_duration_s"]
        self.push(t + 2.0, self.ts_crown, self.ts_crown_token, 0)

    def ts_burst(self, t):
        cfg = self.cfg["Tsaritsa"]
        previous_burst_end = self.ts_q_until
        self.ts_q_until = t + cfg["burst_duration_s"]
        # The 7.3 beta (Gachabase, To the New World) pauses the Crown's duration during the Love Burst.
        # Preserve the time left on the active Crown and let its attacks continue at the usual cadence.
        if self.ts_crown_token and t <= self.ts_crown_end:
            self.ts_crown_end += self.ts_q_until - max(t, previous_burst_end)
        self.add_hit(t + 0.4, "Tsaritsa", "To the New World", TALENT, CRYO, "burst", mv_atk=self.mv("Tsaritsa", "burst"), apply_tag="ts_q")

    def ts_crown(self, token, count):
        t = self.now
        if token != self.ts_crown_token or t > self.ts_crown_end:
            return
        tag = "free" if self.sc.crown_icd_free else "ts_crown"
        self.add_hit(t, "Tsaritsa", "Crown", TALENT, CRYO, "skill", mv_atk=self.mv("Tsaritsa", "crown"), apply_tag=tag)
        if self.radiance(t):
            self.add_hit(t + 0.02, "Tsaritsa", "Crown Stellar", STELLAR, CRYO, "skill", mv_atk=self.mv("Tsaritsa", "crown_sc"))
        else:
            self.add_hit(t + 0.02, "Tsaritsa", "Crown second hit", TALENT, CRYO, "skill", mv_atk=self.mv("Tsaritsa", "crown"), apply_tag=tag)
        if t <= self.ts_q_until:
            self.add_hit(t + 0.04, "Tsaritsa", "Crown Burst Stellar", STELLAR, CRYO, "burst", mv_atk=self.mv("Tsaritsa", "crown_q_sc"))
        chance = frame("tsaritsa", "crown_particle_chance_per_attack")
        if chance > 0:
            every = max(1, int(round(1.0 / chance)))
            if count % every == every - 1:
                self.emit_particle(t, "Tsaritsa", CRYO)
        self.push(t + frame("tsaritsa", "crown_interval_s") * self.sc.cryo_interval_factor, self.ts_crown, token, count + 1)
