"""Mitya actions on the shared chronological engine."""
from __future__ import annotations
from typing import *
import numpy as np
from ..constants import *
from ..data import character, frame, frames, mechanics, talent


class MityaActions:
    def overload(self):
        return self.plan.mitya_mode == "overload"

    def turn_mitya_overload(self, t, cycle, *, split_after=None):
        """Hold Skill and Burst when ready, spending Beacons beforehand so neither overcaps."""
        n = "Mitya"
        cfg = self.cfg[n]
        cap = self.mitya_cap()
        c1_b = cfg["constellations"]["c1_e_beacons"] if self.members[n].cons >= 1 else 0
        q_b = cfg["talents_lv10"]["beacons_on_q"]
        field_s = self.plan.mitya_field_s
        if cycle == 0 and self.plan.opening_actions.get(n) == "short_field":
            field_s = min(field_s, 6.0)
        end = t + field_s
        q_wanted = self.q_this_cycle(n, cycle)
        q_done = False
        detonations = 0

        def do_detonation(cur_t):
            nonlocal detonations
            detonations += 1
            return self.gradient_detonation(cur_t)

        def spend_for(space, cur_t):
            self.drive(cur_t)
            if space > 0 and cur_t <= self.mitya_core_until and self.live_beacons(cur_t) > max(0, cap - space):
                return do_detonation(cur_t)
            return cur_t

        def can_burst(cur_t):
            if self.cooldown_ready.get((n, "burst"), -1e9) > cur_t or cur_t >= self.tl.fight:
                return False
            return self.can_afford(n)

        def cast_hold(cur_t):
            cur_t = spend_for(c1_b, cur_t)
            if cur_t >= self.tl.fight:
                return cur_t
            self.cast(n, "skill", cur_t)
            self.set_cd(n, "skill", cur_t, cfg["skill_cd"])
            self.push(cur_t, self.mitya_hold, cur_t)
            cur_t += frame("mitya", "hold_s") * self.ts
            self.drive(cur_t)
            return cur_t

        def cast_burst(cur_t):
            nonlocal q_done
            cur_t = spend_for(q_b, cur_t)
            when = self.try_burst(n, cur_t, max_wait=0.0)
            if when is not None:
                cur_t = when
                self.push(cur_t, self.mitya_burst, cur_t)
                cur_t += frame("mitya", "burst_s") * self.ts
                self.drive(cur_t)
                q_done = True
            return cur_t

        sk_ready = self.cooldown_ready.get((n, "skill"), -1e9)
        if t > self.mitya_core_until:
            t = max(t, sk_ready)
            t = cast_hold(t)
        elif sk_ready <= t + 0.5:
            t = max(t, sk_ready)
            t = cast_hold(t)

        if q_wanted and not q_done and can_burst(t):
            t = cast_burst(t)

        steps = frame("mitya", "na_s")
        step = 0
        while t < end and t < self.tl.fight:
            self.drive(t)
            if self.cooldown_ready.get((n, "skill"), -1e9) <= t and t + 10.0 > self.mitya_core_until:
                t = cast_hold(t)
                step = 0
                continue
            if q_wanted and not q_done and can_burst(t):
                t = cast_burst(t)
                step = 0
                continue
            if t <= self.mitya_core_until and self.live_beacons(t) >= self.plan.mitya_min_beacons:
                t = do_detonation(t)
                step = 0
                if split_after is not None and detonations >= split_after and t < self.tl.fight:
                    return t, dict(end=end, q_done=q_done, q_wanted=q_wanted, detonations=detonations)
            else:
                self.push(t, self.mitya_normal, t, step)
                t += steps[step] * self.ts
                step = (step + 1) % len(steps)

        if q_wanted and not q_done and t < self.tl.fight:
            if can_burst(t):
                t = cast_burst(t)
            else:
                self.try_burst(n, t, max_wait=0.0)
        if split_after is not None:
            return t, None
        return t

    def turn_mitya_overload_resume(self, t, cycle, state):
        """Return to Mitya after a mid-rotation support revisit.

        Respects Mitya's Overloaded core and Beacon expiry timers, prevents duplicate
        Burst requests, and attempts a detonation if the required state is still active.
        """
        n = "Mitya"
        cfg = self.cfg[n]
        cap = self.mitya_cap()
        c1_b = cfg["constellations"]["c1_e_beacons"] if self.members[n].cons >= 1 else 0
        end = state["end"]
        q_done = state["q_done"] or (cycle, n) in self._cycle_burst_attempted
        q_wanted = state["q_wanted"] and not q_done
        steps = frame("mitya", "na_s")
        step = 0
        detonated_on_return = False

        def can_burst(cur_t):
            if self.cooldown_ready.get((n, "burst"), -1e9) > cur_t or cur_t >= self.tl.fight:
                return False
            return self.can_afford(n)

        while t < end and t < self.tl.fight:
            self.drive(t)
            if self.cooldown_ready.get((n, "skill"), -1e9) <= t and t + 10.0 > self.mitya_core_until:
                if c1_b > 0 and t <= self.mitya_core_until and self.live_beacons(t) > max(0, cap - c1_b):
                    t = self.gradient_detonation(t)
                    detonated_on_return = True
                if t >= self.tl.fight:
                    break
                self.cast(n, "skill", t)
                self.set_cd(n, "skill", t, cfg["skill_cd"])
                self.push(t, self.mitya_hold, t)
                t += frame("mitya", "hold_s") * self.ts
                self.drive(t)
                step = 0
                continue
            if q_wanted and not q_done and can_burst(t):
                q_b = cfg["talents_lv10"]["beacons_on_q"]
                if q_b > 0 and t <= self.mitya_core_until and self.live_beacons(t) > max(0, cap - q_b):
                    t = self.gradient_detonation(t)
                    detonated_on_return = True
                when = self.try_burst(n, t, max_wait=0.0)
                if when is not None:
                    t = when
                    self.push(t, self.mitya_burst, t)
                    t += frame("mitya", "burst_s") * self.ts
                    self.drive(t)
                    q_done = True
                step = 0
                continue
            if t <= self.mitya_core_until and self.live_beacons(t) >= self.plan.mitya_min_beacons:
                t = self.gradient_detonation(t)
                detonated_on_return = True
                step = 0
            else:
                self.push(t, self.mitya_normal, t, step)
                t += steps[step] * self.ts
                step = (step + 1) % len(steps)

        self.drive(t)
        if not detonated_on_return and t < self.tl.fight and t <= self.mitya_core_until and self.live_beacons(t) > 0:
            t = self.gradient_detonation(t)
        if q_wanted and not q_done and t < self.tl.fight:
            if can_burst(t):
                when = self.try_burst(n, t, max_wait=0.0)
                if when is not None:
                    t = when
                    self.push(t, self.mitya_burst, t)
                    t += frame("mitya", "burst_s") * self.ts
                    self.drive(t)
            else:
                self.try_burst(n, t, max_wait=0.0)
        return t

    def live_beacons(self, t):
        if self.beacons > 0 and t - self.beacon_last > frame("mitya", "beacon_lifetime_s"):
            self.beacons = 0
        return self.beacons

    def gradient_detonation(self, t):
        """A held Charged Attack. One base hit, then one Stellar-Conduct hit per Beacon until none are left."""
        t += frame("mitya", "gd_start_s") * self.ts
        self.push(t, self.hit_simple, "Mitya", "Gradient Detonation", TALENT, ELECTRO, "na", self.mv("Mitya", "gd_base"), "mitya_na")
        while t < self.tl.fight:
            self.gd_spent_last = False
            self.push(t, self.mitya_gd_beacon, t)
            self.drive(t)
            t += self.sc.gd_beacon_s * self.ts
            self.drive(t)
            # meropide.cn: spending the last Beacon ends the attack, even if C6 makes a new one at that moment.
            if self.gd_spent_last or self.live_beacons(t) <= 0:
                break
        return t + frame("mitya", "gd_end_s") * self.ts

    def mitya_gd_beacon(self, t):
        if self.live_beacons(t) <= 0:
            return
        self.beacons -= 1
        self.gd_spent_last = self.beacons <= 0
        self.add_hit(t, "Mitya", "Gradient Detonation Stellar", STELLAR, ELECTRO, "na", mv_em=self.mv("Mitya", "gd_sc_em"))
        self.mitya_consume(t, 1)
        if self.members["Mitya"].cons >= 6:
            self.gd_credit += self.cfg["Mitya"]["constellations"]["c6_overload_beacon_chance"]
            if self.gd_credit >= 1.0:
                self.gd_credit -= 1.0
                self.beacon_add(t)

    def mitya_normal(self, t, step):
        self.add_hit(t, "Mitya", f"Normal {step + 1}", TALENT, ELECTRO, "na", mv_atk=self.mv("Mitya", f"na_{step + 1}"), apply_tag="mitya_na")

    def mitya_hold(self, t):
        cfg = self.cfg["Mitya"]
        self.add_hit(t, "Mitya", "Hold Skill", TALENT, ELECTRO, "skill", mv_atk=self.mv("Mitya", "hold"), apply_tag="free")
        self.emit_particle(t, "Mitya", ELECTRO, count=float(frame("mitya", "hold_particles")))
        self.mitya_core_until = t + cfg["core_duration_s"]
        if self.members["Mitya"].cons >= 1:
            self.beacon_add(t, cfg["constellations"]["c1_e_beacons"])

    def turn_mitya(self, t, cycle):
        if self.overload():
            return self.turn_mitya_overload(t, cycle)
        cfg = self.cfg["Mitya"]
        t = self.wait_ready("Mitya", "skill", t)
        self.cast("Mitya", "skill", t)
        self.set_cd("Mitya", "skill", t, cfg["skill_cd"])
        self.push(t, self.mitya_skill, t)
        t += frame("mitya", "skill_s") * self.ts
        when = self.try_burst("Mitya", t) if self.q_this_cycle("Mitya", cycle) else None
        if when is not None:
            t = when
            self.push(t, self.mitya_burst, t)
            t += frame("mitya", "burst_s") * self.ts
        return t

    def mitya_cap(self):
        return self.cfg["Mitya"]["constellations"]["c1_beacon_cap"] if self.members["Mitya"].cons >= 1 else self.cfg["Mitya"]["beacon_cap"]

    def beacon_add(self, t, count=1):
        for _ in range(count):
            self.beacon_last = t
            self.mitya_cr_times.append(t)
            self.pole._roll(t)
            expiry = t + self.sc.field_duration
            if self.pole.active(t) and self.pole.window_start is not None and expiry > self.pole.expiry:
                self.pole.expiry = expiry
                self.tl.conduct_refreshes.append(t)
            if self.beacons < self.mitya_cap():
                self.beacons += 1
            else:
                self.beacon_excess += 1
            if self.members["Mitya"].cons >= 1 and t - self.mitya_c1_last >= self.cfg["Mitya"]["constellations"]["c1_icd"]:
                self.mitya_c1_last = t
                self.add_flat(t, "Mitya", self.cfg["Mitya"]["constellations"]["c1_energy"], "Mitya C1")

    def make_beacon(self):
        t = self.now
        if t > self.beacon_gen_until or t > self.mitya_core_until:
            self.beacon_next = -1e9
            return
        self.beacon_add(t)
        self.beacon_next = t + frame("mitya", "beacon_interval_s")
        self.push(self.beacon_next, self.make_beacon)

    def mitya_consume(self, t, n):
        self.beacon_consumed += n
        if self.members["Mitya"].cons >= 4 and self.beacon_consumed >= self.cfg["Mitya"]["constellations"]["c4_per_beacons"]:
            self.beacon_consumed -= self.cfg["Mitya"]["constellations"]["c4_per_beacons"]
            self.add_hit(t + 0.03, "Mitya", "C4 detonation", STELLAR, ELECTRO, "skill", mv_em=self.cfg["Mitya"]["constellations"]["c4_em_mv"])

    def mitya_skill(self, t):
        cfg = self.cfg["Mitya"]
        if self.members["Mitya"].cons >= 6:
            core_mult = cfg["constellations"]["c6_core_mult"]
        else:
            core_mult = 1.0
        self.core_mult = core_mult
        if t <= self.mitya_core_until:
            self.mitya_detonate_core(t)
        self.add_hit(t, "Mitya", "Tap Skill", TALENT, ELECTRO, "skill", mv_atk=self.mv("Mitya", "tap"), apply_tag="free")
        self.emit_particle(t, "Mitya", ELECTRO, count=5.0)
        self.mitya_core_until = t + cfg["core_duration_s"]
        self.mitya_core_token += 1
        self.push(self.mitya_core_until, self.mitya_expire_core, self.mitya_core_token)
        self.push(t + frame("mitya", "core_interval_s"), self.mitya_core_hit, self.mitya_core_token, 0)
        if self.members["Mitya"].cons >= 1:
            self.beacon_add(t, cfg["constellations"]["c1_e_beacons"])

    def mitya_expire_core(self, token):
        if token == self.mitya_core_token:
            self.mitya_detonate_core(self.now)

    def mitya_detonate_core(self, t):
        n = self.live_beacons(t)
        if n > 0:
            mult = self.mv("Mitya", "detonate_em") * n * self.core_mult
            self.add_hit(t, "Mitya", "Core detonation", STELLAR, ELECTRO, "skill", mv_em=mult)
            self.mitya_consume(t, n)
            self.beacons = 0

    def mitya_burst(self, t):
        self.add_hit(t + 0.4, "Mitya", "Burst", TALENT, ELECTRO, "burst", mv_atk=self.mv("Mitya", "burst_atk"), mv_em=self.mv("Mitya", "burst_em"), apply_tag="free")
        self.push(t + 0.4, self.mitya_burst_beacons, t + 0.4)

    def mitya_burst_beacons(self, t):
        self.beacon_add(t, self.cfg["Mitya"]["talents_lv10"]["beacons_on_q"])
        # meropide.cn: in the Steady state, Beacons the Burst pushes over the cap are spent at once, one hit each.
        if not self.overload() and t <= self.mitya_core_until and self.beacon_excess > 0:
            self.mitya_spend_excess(t)

    def mitya_spend_excess(self, t):
        n = self.beacon_excess
        self.beacon_excess = 0
        if self.pole.active(t):
            for i in range(n):
                self.add_hit(t + 0.01 * (i + 1), "Mitya", "Beacon consumption", STELLAR, ELECTRO, "skill", mv_em=self.mv("Mitya", "consume_em") * getattr(self, "core_mult", 1.0))
            self.mitya_consume(t, n)

    def mitya_core_hit(self, token, count):
        t = self.now
        if token != self.mitya_core_token or t > self.mitya_core_until:
            return
        cfg = self.cfg["Mitya"]
        every = frame("mitya", "core_application_every_n_hits")
        tag = "free" if count % every == 0 else None
        self.add_hit(t, "Mitya", "Steady Core", TALENT, ELECTRO, "skill", mv_atk=self.mv("Mitya", "core") * getattr(self, "core_mult", 1.0), apply_tag=tag)
        if self.beacon_excess > 0:
            self.mitya_spend_excess(t)
        if self.beacons > 0 and t - self.beacon_last > frame("mitya", "beacon_lifetime_s"):
            self.beacons = 0
        self.push(t + frame("mitya", "core_interval_s"), self.mitya_core_hit, token, count + 1)
