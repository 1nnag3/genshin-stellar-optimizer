"""Sandrone actions on the shared chronological engine."""
from __future__ import annotations
from typing import *
import numpy as np
from ..constants import *
from ..data import character, frame, frames, mechanics, talent


class SandroneActions:
    def turn_sandrone(self, t, cycle):
        cfg = self.cfg["Sandrone"]
        beams_max = self.san_beams_max()
        beams_list = [min(float(b), float(beams_max)) for b in self.plan.ca_beams]
        use_q = self.q_this_cycle("Sandrone", cycle)
        ca_time_per_beam = frame("sandrone", "ca_duration_s") / frame("sandrone", "ca_beams_c0") * self.ts
        q_done = False
        mode, after = self.plan.sandrone_q_mode, self.plan.sandrone_q_after
        if use_q and not self.plan.has_sandrone_burst_slot():
            # A saved plan can reference a third attack after switching to two attacks.
            self.miss_burst_timing("Sandrone", t)
            use_q = False
        if use_q and mode == "start":
            when = self.try_burst("Sandrone", t, max_wait=0.0)
            if when is not None:
                q_done = True
                t = when
                self.push(t, self.san_burst, t, 0.0, False)
                t += frame("sandrone", "burst_s") * self.ts
        for i, beams in enumerate(beams_list):
            dur = beams * ca_time_per_beam
            self.cast("Sandrone", "charged", t)
            self.push(t, self.san_ca, t, beams, ca_time_per_beam)
            t += dur
            # Her Charged Attacks feed her own energy, so each break between them is a chance to cast.
            if use_q and not q_done and mode == "ca" and i >= after:
                when = self.try_burst("Sandrone", t, max_wait=0.0)
                if when is not None:
                    q_done = True
                    t = when
                    self.push(t, self.san_burst, t, dur)
                    t += frame("sandrone", "burst_s") * self.ts
            t = self.wait_ready("Sandrone", "skill", t)
            self.cast("Sandrone", "skill", t)
            self.set_cd("Sandrone", "skill", t, cfg["skill_cd"])
            self.push(t, self.san_skill, t, beams)
            if use_q and not q_done and mode == "skill" and i >= after:
                # The Burst cancels the Skill once Decoding Power has cleared. Decoding mode has ended, so C1 misses the Ray.
                when = self.try_burst("Sandrone", t + self.sc.sandrone_e_before_q * self.ts, max_wait=0.0)
                if when is not None:
                    q_done = True
                    t = when
                    self.push(t, self.san_burst, t, dur, False)
                    t += frame("sandrone", "burst_s") * self.ts
                    continue
            t += frame("sandrone", "skill_cancelled_s") * self.ts
        return t

    def san_beams_max(self):
        return frame("sandrone", "ca_beams_c1") if self.members["Sandrone"].cons >= 1 else frame("sandrone", "ca_beams_c0")

    def san_ca(self, t, beams, per_beam):
        cons = self.members["Sandrone"].cons
        cfg = self.cfg["Sandrone"]
        self.san_decoding_until = t + beams * per_beam
        self.san_beam_count = 0
        sweep_gap = per_beam / 4.0
        for b in range(int(beams)):
            base = t + b * per_beam
            for i in range(3):
                self.push(base + i * sweep_gap, self.hit_simple, "Sandrone", "Sweeping fire", TALENT, CRYO, "na", self.mv("Sandrone", "sweep"), "san_ca")
            self.push(base + 3 * sweep_gap, self.san_beam, b)
        self.san_last_beams = beams

    def san_beam(self, b):
        t = self.now
        cons = self.members["Sandrone"].cons
        cfg = self.cfg["Sandrone"]
        if t - self.san_part_last >= frame("sandrone", "particle_icd_s"):
            self.san_part_last = t
            self.emit_particle(t, "Sandrone", CRYO)
        if self.radiance(t):
            # Radiance: Stellar-Conduct inside a Polestar Field, otherwise Radiance: Stellar Swirl (8 s after a Stellar Swirl).
            sc = self.pole.active(t)
            extra = {}
            if cons >= 2:
                stack = min(b + (1 if self.sc.sandrone_c2_stack == "inclusive" else 0), cfg["constellations"]["c2_stacks"])
                extra["stellar_cd"] = cfg["constellations"]["c2_beam_cd"] + stack * cfg["constellations"]["c2_stack_cd"]
            row = self.add_hit(t, "Sandrone", "Condensed beam", STELLAR, CRYO, "na", mv_atk=self.mv("Sandrone", "beam_sc" if sc else "beam_sw"))
            row["beam"] = 1.0
            if extra:
                row["stellar_cd"] += extra["stellar_cd"]
                row['states'][self.owner_id['Sandrone']]['stellar_cd'] += extra['stellar_cd']
            if cons >= 6 and b == 2:
                for i in range(cfg["constellations"]["c6_cluster_hits"]):
                    self.add_hit(t + 0.1 + 0.1 * i, "Sandrone", "C6 cluster", STELLAR, CRYO, "na", mv_atk=cfg["constellations"]["c6_cluster_mv" if sc else "c6_cluster_mv_sw"])
        else:
            self.add_hit(t, "Sandrone", "Condensed beam (no Radiance)", TALENT, CRYO, "na", mv_atk=self.mv("Sandrone", "beam"), apply_tag="san_ca")

    def san_skill(self, t, beams):
        cfg = self.cfg["Sandrone"]
        decoding = 100.0 * beams / self.san_beams_max()
        self.add_hit(t, "Sandrone", "Prism shot 1", TALENT, CRYO, "skill", mv_atk=self.mv("Sandrone", "prism"), apply_tag="san_e")
        if self.radiance(t):
            sc = self.pole.active(t)
            enhanced = decoding > 50.0 or (self.sc.sandrone_prism_threshold == 'inclusive' and decoding >= 50.)
            mult = cfg["passives"]["a1_prism_mult"] if enhanced else 1.0
            self.add_hit(t + 0.05, "Sandrone", "Prism shot 2", STELLAR, CRYO, "skill", mv_atk=self.mv("Sandrone", "prism_sc" if sc else "prism_sw"), mult=mult)
        else:
            self.add_hit(t + 0.05, "Sandrone", "Prism shot 2", TALENT, CRYO, "skill", mv_atk=self.mv("Sandrone", "prism"), apply_tag="san_e")
        self.san_tactics = min(self.san_tactics + int(decoding // 10), cfg["passives"]["a1_tactics_max"])
        if t - self.san_part_last >= frame("sandrone", "particle_icd_s"):
            self.san_part_last = t
            self.emit_particle(t, "Sandrone", CRYO)
        self.san_decoding_until = min(self.san_decoding_until, t)

    def san_burst(self, t, ca_dur, keeps_decoding=True):
        cfg = self.cfg["Sandrone"]
        # Decoding mode stays active through a Burst cast between Charged Attack and Skill.
        if keeps_decoding:
            self.san_decoding_until = max(self.san_decoding_until, t + frame("sandrone", "burst_s") * self.ts + 0.05)
        for i in range(3):
            self.add_hit(t + 0.15 * i, "Sandrone", "Bombardment", TALENT, CRYO, "burst", mv_atk=self.mv("Sandrone", "bombard"), apply_tag="san_q")
        self.push(t + 0.6, self.san_ray)

    def san_ray(self):
        t = self.now
        cfg = self.cfg["Sandrone"]
        if self.radiance(t):
            sc = self.pole.active(t)
            stacks = self.san_tactics
            mult = 1 + stacks * cfg["passives"]["a1_tactic_per_stack"]
            self.san_tactics = 0
            self.add_hit(t, "Sandrone", "Convective Inhibition Ray", STELLAR, CRYO, "burst", mv_atk=self.mv("Sandrone", "ray_sc" if sc else "ray_sw"), mult=mult)
        else:
            self.add_hit(t, "Sandrone", "Ray (no Radiance)", TALENT, CRYO, "burst", mv_atk=self.mv("Sandrone", "ray"), apply_tag="san_q")
