"""Sandrone actions on the shared chronological engine."""
from __future__ import annotations
from typing import *
import numpy as np
from ..constants import *
from ..data import character, frame, frames, mechanics, talent


VALID_SANDRONE_TOKENS = frozenset(('ca', 'e', 'q', 'eq'))


def validate_sandrone_combo(combo, ca_beams, *, locked_beams: bool = False, require_burst: bool = False) -> None:
    """Validate an explicit Sandrone CA/Skill/Burst sequence preserving locked beams and legal cancels.

    Tokens:
      'ca' - next Charged Attack from ca_beams (sets active Decoding Power)
      'e'  - Elemental Skill (clears active Decoding Power, waits for 4 s CD, uses skill_cancelled_s)
      'q'  - Burst (keeps Decoding Mode for C1 Ray if preceded immediately by 'ca'; clears otherwise)
      'eq' - Skill cancelled into Burst at sandrone_e_before_q (clears Decoding Mode before Ray)
    """
    if not combo:
        return
    unknown = [tok for tok in combo if tok not in VALID_SANDRONE_TOKENS]
    if unknown:
        raise ValueError(f'Unknown or illegal Sandrone combo token(s): {unknown}')
    ca_count = sum(1 for tok in combo if tok == 'ca')
    if ca_count == 0:
        raise ValueError('Sandrone combo must include at least one Charged Attack')
    if locked_beams and ca_count != len(ca_beams):
        raise ValueError(f'Sandrone combo must preserve locked beam count ({len(ca_beams)}), got {ca_count}')
    if ca_count > len(ca_beams):
        raise ValueError(f'Sandrone combo has {ca_count} CAs but plan.ca_beams only has {len(ca_beams)}')
    burst_count = sum(1 for tok in combo if tok in ('q', 'eq'))
    if burst_count > 1:
        raise ValueError('Sandrone combo may contain at most one Burst slot')
    if require_burst and burst_count == 0:
        raise ValueError('Sandrone combo has no Burst slot while Burst is scheduled')


def sandrone_default_combo(ca_beams, q_mode: str = 'ca', q_after: int = 0, *, use_q: bool = True) -> Tuple[str, ...]:
    """Translate legacy Sandrone plan parameters into an equivalent explicit token sequence."""
    seq = []
    q_placed = False
    if use_q and q_mode == 'start':
        seq.append('q')
        q_placed = True
    for i in range(len(ca_beams)):
        seq.append('ca')
        if use_q and not q_placed and q_mode == 'ca' and i >= q_after:
            seq.append('q')
            q_placed = True
        if use_q and not q_placed and q_mode == 'skill' and i >= q_after:
            seq.append('eq')
            q_placed = True
        else:
            seq.append('e')
    return tuple(seq)


def sandrone_combo_variants(ca_beams, *, use_q: bool = True) -> Tuple[Tuple[str, ...], ...]:
    """Generate legal Sandrone CA/E/Q variants preserving exact ca_beams counts beyond legacy Burst slots."""
    n = len(ca_beams)
    if n == 0:
        return ()
    candidates = []
    # 1. Full Skill finish before Burst (CA -> E -> Q -> ..., no 0.3 s Skill cancel).
    if use_q:
        for slot in range(n):
            seq = []
            for i in range(n):
                seq.extend(('ca', 'e'))
                if i == slot:
                    seq.append('q')
            candidates.append(tuple(seq))
    # 2. Omit final Skill after last CA (saves 0.5 s when earlier Skill already capped Tactics).
    if n >= 2:
        base_no_last = []
        for i in range(n):
            base_no_last.append('ca')
            if i < n - 1:
                base_no_last.append('e')
        if not use_q:
            candidates.append(tuple(base_no_last))
        else:
            # Q after last CA (keeps Decoding for C1 Ray!) or at start or after first CA/E.
            candidates.append(tuple(base_no_last + ['q']))
            candidates.append(tuple(['q'] + base_no_last))
            for idx in range(len(base_no_last)):
                if base_no_last[idx] == 'ca':
                    candidates.append(tuple(base_no_last[:idx + 1] + ['q'] + base_no_last[idx + 1:]))
                elif base_no_last[idx] == 'e':
                    candidates.append(tuple(base_no_last[:idx] + ['eq'] + base_no_last[idx + 1:]))
                    candidates.append(tuple(base_no_last[:idx + 1] + ['q'] + base_no_last[idx + 1:]))
    # 3. Leading uncharged Skill before first CA (early Cryo particle on 4 s CD).
    lead = ['e']
    for _ in range(n):
        lead.extend(('ca', 'e'))
    if not use_q:
        candidates.append(tuple(lead))
    else:
        for i in range(n):
            # Insert Q after CA i or cancelling E i.
            pos_ca = 1 + 2 * i + 1
            candidates.append(tuple(lead[:pos_ca] + ['q'] + lead[pos_ca:]))
            candidates.append(tuple(lead[:pos_ca] + ['eq'] + lead[pos_ca + 1:]))
    # 4. Two consecutive CAs before a single Skill (when n >= 2).
    if n >= 2:
        double_ca = ['ca', 'ca', 'e'] + ['ca', 'e'] * (n - 2)
        if not use_q:
            candidates.append(tuple(double_ca))
        else:
            candidates.append(tuple(['ca', 'q', 'ca', 'e'] + ['ca', 'e'] * (n - 2)))
            candidates.append(tuple(['ca', 'ca', 'q', 'e'] + ['ca', 'e'] * (n - 2)))
            candidates.append(tuple(['ca', 'ca', 'eq'] + ['ca', 'e'] * (n - 2)))

    valid = []
    seen = set()
    for cand in candidates:
        if cand in seen:
            continue
        try:
            validate_sandrone_combo(cand, ca_beams, locked_beams=True, require_burst=use_q)
        except ValueError:
            continue
        seen.add(cand)
        valid.append(cand)
    return tuple(valid)


class SandroneActions:
    def turn_sandrone(self, t, cycle):
        if self.plan.sandrone_combo:
            return self._turn_sandrone_combo(t, cycle)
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

    def _turn_sandrone_combo(self, t, cycle):
        """Execute a validated explicit Sandrone combo preserving beams, Decoding Power, and Ray rules."""
        cfg = self.cfg["Sandrone"]
        beams_max = self.san_beams_max()
        beams_list = [min(float(b), float(beams_max)) for b in self.plan.ca_beams]
        combo = self.plan.sandrone_combo
        locked = bool(self.members["Sandrone"].cons >= 1 and not self.sc.free_beams)
        validate_sandrone_combo(combo, beams_list, locked_beams=locked, require_burst=False)
        use_q = self.q_this_cycle("Sandrone", cycle)
        ca_time_per_beam = frame("sandrone", "ca_duration_s") / frame("sandrone", "ca_beams_c0") * self.ts
        q_done = False
        ca_idx = 0
        active_beams = 0.0
        last_dur = 0.0
        if use_q and not self.plan.has_sandrone_burst_slot():
            self.miss_burst_timing("Sandrone", t)
            use_q = False
        for tok in combo:
            if t >= self.tl.fight:
                break
            if tok == "ca":
                beams = beams_list[ca_idx]
                ca_idx += 1
                dur = beams * ca_time_per_beam
                self.cast("Sandrone", "charged", t)
                self.push(t, self.san_ca, t, beams, ca_time_per_beam)
                t += dur
                active_beams = beams
                last_dur = dur
            elif tok == "q":
                if use_q and not q_done:
                    when = self.try_burst("Sandrone", t, max_wait=0.0)
                    if when is not None:
                        q_done = True
                        t = when
                        keeps_decoding = active_beams > 0.0
                        self.push(t, self.san_burst, t, last_dur if keeps_decoding else 0.0, keeps_decoding)
                        t += frame("sandrone", "burst_s") * self.ts
            elif tok == "e":
                t = self.wait_ready("Sandrone", "skill", t)
                self.cast("Sandrone", "skill", t)
                self.set_cd("Sandrone", "skill", t, cfg["skill_cd"])
                self.push(t, self.san_skill, t, active_beams)
                active_beams = 0.0
                t += frame("sandrone", "skill_cancelled_s") * self.ts
            elif tok == "eq":
                t = self.wait_ready("Sandrone", "skill", t)
                self.cast("Sandrone", "skill", t)
                self.set_cd("Sandrone", "skill", t, cfg["skill_cd"])
                self.push(t, self.san_skill, t, active_beams)
                active_beams = 0.0
                if use_q and not q_done:
                    when = self.try_burst("Sandrone", t + self.sc.sandrone_e_before_q * self.ts, max_wait=0.0)
                    if when is not None:
                        q_done = True
                        t = when
                        self.push(t, self.san_burst, t, last_dur, False)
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
