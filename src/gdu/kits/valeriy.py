"""Valeriy as an off-field support. One turn holds his Burst, his Skill and the Direct-Fire Mortar they enable."""
from __future__ import annotations
from typing import *
from ..constants import *
from ..data import frame


class ValeriyActions:
    def val_cap(self):
        cfg = self.cfg["Valeriy"]
        return cfg["momentum_cap"] + (cfg["constellations"]["c4_momentum_cap"] if self.members["Valeriy"].cons >= 4 else 0)

    def val_efficiency(self):
        return 1.0 + (self.cfg["Valeriy"]["constellations"]["c4_efficiency"] if self.members["Valeriy"].cons >= 4 else 0.0)

    def turn_valeriy(self, t, cycle):
        n = "Valeriy"
        cfg = self.cfg[n]
        burst_last = bool(self.plan.valeriy_burst_last)
        if not burst_last:
            when = self.try_burst(n, t, max_wait=0.0) if self.q_this_cycle(n, cycle) else None
            if when is not None:
                t = when
                self.push(t, self.val_burst, t)
                t += frame("valeriy", "burst_s") * self.ts
        t = self.wait_ready(n, "skill", t)
        self.cast(n, "skill", t)
        self.set_cd(n, "skill", t, cfg["skill_cd"])
        self.push(t, self.val_skill, t)
        t += frame("valeriy", "skill_s") * self.ts
        self.drive(t)
        if self.val_momentum >= cfg["momentum_threshold"]:
            self.push(t, self.val_mortar, t)
            self.cast(n, "mortar", t)
            t += frame("valeriy", "mortar_s") * self.ts
            if burst_last:
                self.drive(t)
        if burst_last:
            when = self.try_burst(n, t, max_wait=0.0) if self.q_this_cycle(n, cycle) else None
            if when is not None:
                t = when
                self.push(t, self.val_burst, t)
                t += frame("valeriy", "burst_s") * self.ts
        return t

    def val_skill(self, t):
        cfg = self.cfg["Valeriy"]
        c = self.members["Valeriy"].cons
        gain = float(cfg["momentum_on_skill"])
        if c >= 1 and not self.val_first_skill_done:
            gain *= 1.0 + cfg["constellations"]["c1_first_skill_mult"]
        self.val_first_skill_done = True
        self.val_momentum = min(self.val_cap(), self.val_momentum + gain * self.val_efficiency())
        if c >= 2:
            self.val_em_until = t + cfg["constellations"]["c2_duration_s"]
        self.add_hit(t, "Valeriy", "Bastion Charge", TALENT, ELECTRO, "skill", mv_atk=self.mv("Valeriy", "skill"), apply_tag="free")
        self.emit_particle(t, "Valeriy", ELECTRO, count=float(frame("valeriy", "particles")))

    def val_burst(self, t):
        cfg = self.cfg["Valeriy"]
        self.add_hit(t + 0.3, "Valeriy", "Lightning Salvo", TALENT, ELECTRO, "burst", mv_atk=self.mv("Valeriy", "burst"), apply_tag="free")
        self.val_shell_until = t + cfg["shell_duration_s"]
        self.val_a1_gained = 0.0
        self.val_shell_token += 1
        self.push(t + self.sc.val_shell_s, self.val_shell, self.val_shell_token)

    def val_c6_mult(self):
        return self.cfg["Valeriy"]["constellations"]["c6_damage_mult"] if self.members["Valeriy"].cons >= 6 else 1.0

    def val_debuff(self, t):
        if self.members["Valeriy"].cons >= 6:
            self.val_debuff_until = t + self.cfg["Valeriy"]["constellations"]["c6_duration_s"]

    def val_shell(self, token):
        t = self.now
        if token != self.val_shell_token or t > self.val_shell_until:
            return
        self.add_hit(t, "Valeriy", "Thunderburst Shell", TALENT, ELECTRO, "burst", mv_atk=self.mv("Valeriy", "shell") * self.val_c6_mult(), apply_tag="val_shell")
        self.val_debuff(t)
        self.push(t + self.sc.val_shell_s, self.val_shell, token)

    def val_mortar(self, t):
        cfg = self.cfg["Valeriy"]
        consumed = self.val_momentum
        self.val_momentum = 0.0
        radiant = self.pole.active(t)
        p = cfg["passives"]
        # The Directive comes after the attack, so the Mortar can't spend a stack of the one it grants.
        self.val_stacks = 0
        self.add_hit(t, "Valeriy", "Direct-Fire Mortar", TALENT, ELECTRO, "na", mv_atk=self.mv("Valeriy", "mortar") * self.val_c6_mult(), apply_tag="free")
        self.val_directive_extra = consumed * (p["a4_per_momentum_sc"] if radiant else p["a4_per_momentum_other"]) * self.sc.val_flat_scale
        self.val_stacks = cfg["directive_stacks"]
        self.val_directive_until = t + cfg["directive_duration_s"]
        self.val_debuff(t)
        c = cfg["constellations"]
        if self.members["Valeriy"].cons >= 1 and t - self.val_c1_last >= c["c1_icd"]:
            self.val_c1_last = t
            extra = max(0.0, consumed - cfg["momentum_threshold"]) // 10 * c["c1_energy_per_10"]
            self.add_flat(t, "Valeriy", min(c["c1_energy_cap"], c["c1_energy"] + extra), "Valeriy C1")

    def val_directive(self, t, name, label, kind, element):
        """The flat bonus one hit takes from Offensive Directive, as a multiple of Valeriy's ATK. Spends a stack if it applies."""
        if "Valeriy" not in self.members or element != ELECTRO or self.val_stacks <= 0 or t > self.val_directive_until:
            return 0.0
        if not self.owner_on_field(name, t) or label in ("C4 detonation", "Core detonation", "Beacon consumption", "Steady Core"):
            return 0.0
        radiant = self.pole.active(t)
        if radiant != (kind == STELLAR) or kind not in (TALENT, STELLAR):
            return 0.0
        self.val_stacks -= 1
        base = self.mv("Valeriy", "directive_sc" if radiant else "directive_el") * self.sc.val_flat_scale
        return base + self.val_directive_extra

    def val_momentum_hit(self, t, name, element):
        """A1: another active character's Electro hits build Momentum while shells are falling."""
        if "Valeriy" not in self.members or name == "Valeriy" or element != ELECTRO or t > self.val_shell_until:
            return
        if not self.owner_on_field(name, t):
            return
        cfg = self.cfg["Valeriy"]
        cap = cfg["constellations"]["c4_a1_cap"] if self.members["Valeriy"].cons >= 4 else cfg["passives"]["a1_cap"]
        gain = min(cfg["passives"]["a1_per_hit"] * self.val_efficiency(), cap - self.val_a1_gained, self.val_cap() - self.val_momentum)
        if gain > 0:
            self.val_a1_gained += gain
            self.val_momentum += gain
