"""Event simulation of one fight under Stygian Onslaught style rules.

Every character starts at 0 energy and enemies drop nothing. Energy is tracked live and capped
at the Burst cost, and a Burst only happens when the energy is there. DPS is total damage in
the fight window divided by its length, so the cold start counts.

Output is a Timeline: one row per damage instance with the buffs active when it hit. Energy
Recharge and energy-giving weapons shape the Timeline. All other gear is applied afterwards,
so one Timeline can be scored against many builds.
"""
from __future__ import annotations

import heapq
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from .data import character, frame, frames, mechanics, talent, weapons as _weapons, HOLDERS
from .reactions import Aura, ICD, Polestar

# Weapons whose passive gives energy, so they change which Bursts happen.
ENERGY_WEAPONS = {"Silverdawn", "Whitelake Frostfeather", "Song of the Vigil", "Frostbreath",
                  "Favonius Greatsword", "Favonius Sword", "Favonius Codex", "Favonius Warbow", "Favonius Lance"}

CRYO, ELECTRO = 0, 1
TALENT, STELLAR = 0, 1
GROUP = {"na": 0, "skill": 1, "burst": 2}
ELEMENT = {"Sandrone": CRYO, "Tsaritsa": CRYO, "Odette": CRYO, "Danica": ELECTRO, "Yae": ELECTRO, "Mitya": ELECTRO, "Alyosha": ELECTRO}


@dataclass(frozen=True)
class Scenario:
    """Uncertain mechanics and timing. Every field is exercised in sensitivity runs."""
    name: str = "baseline"
    base_bonus: str = "stack"
    lament: str = "plus_one"
    toast: str = "on_trigger"
    accolade: str = "triple_only"
    field_duration: float = 6.0
    timing_scale: float = 1.0
    odette_double_every: int = 1
    sweep_icd: Tuple[int, float] = (3, 2.5)
    crown_icd_free: bool = False
    tsaritsa_particles: int = 4
    danica_particles: int = 3
    danica_entry_particles: int = 2
    alyosha_particles: int = 3
    seal_reduction: float = 0.0
    danica_a4_stacks: int = 3
    coda_dot_ticks: int = 2
    fight_seconds: float = 120.0
    enemy_res: float = 0.10
    allow_battle_pass: bool = True
    tsaritsa_cons_scale: float = 1.0
    tsaritsa_love_scale: float = 1.0
    danica_cryo_res_scale: float = 1.0
    danica_flat_scale: float = 1.0


BASELINE = Scenario()


@dataclass
class Plan:
    """What the team does during one rotation."""
    order: Sequence[str]
    ca_beams: Sequence[int]
    q_every: Dict[str, int] = field(default_factory=dict)
    sandrone_q_after: int = 0


@dataclass
class Member:
    name: str
    cons: int = 0
    signature: bool = False


class Timeline:
    def __init__(self):
        self.rows: List[dict] = []
        self.casts: List[Tuple[str, str, float]] = []
        self.on_field: List[Tuple[float, float, str]] = []
        self.triggers: Dict[str, List[float]] = {}
        self.particles: List[Tuple[float, str, float]] = []
        self.flat_energy: List[Tuple[float, str, float, str]] = []
        self.energy_requests: List[Tuple[float, str]] = []
        self.burst_missed: List[Tuple[float, str]] = []
        self.energy_by_source: Dict[Tuple[str, str], float] = {}
        self.energy_wasted: Dict[str, float] = {}
        self.fight: float = 120.0
        self.field_duration: float = 6.0
        self.cycle_starts: List[float] = []
        self.t_end: float = 0.0
        self.names: List[str] = []
        self.members: Dict[str, Member] = {}
        self.plan: Optional[Plan] = None
        self.polestar_samples: List[Tuple[float, float, bool]] = []
        self.arrays: Dict[str, np.ndarray] = {}
        self.window: Tuple[float, float] = (0.0, 0.0)
        self.labels: Optional[np.ndarray] = None
        self.notes: List[str] = []

    def finalize(self):
        keys = {"t", "owner", "kind", "element", "group", "mv_atk", "mv_em", "mult", "toast", "onfield",
                "in_field", "react", "polestar", "stellar", "atk", "dan_ratio", "dan_cap", "em", "cr", "cd", "stellar_cd",
                "elevation", "res", "common", "sakura", "yae_enhanced", "beam",
                "s_odette", "a_odette", "s_tsaritsa", "a_tsaritsa", "s_danica", "a_danica", "s_yae", "a_yae",
                "s_alyosha", "a_alyosha", "s_sandrone", "a_sandrone"}
        rows = sorted(self.rows, key=lambda r: r["t"])
        for key in keys:
            self.arrays[key] = np.array([r.get(key, 0.0) for r in rows], dtype=float)
        self.labels = np.array([r["label"] for r in rows], dtype=object)
        # Damage counts from the first hit until the fight window ends.
        self.window = (0.0, self.fight)
        self.arrays["steady"] = (self.arrays["t"] < self.fight).astype(float)
        self.rows = []

    @property
    def duration(self) -> float:
        return self.window[1] - self.window[0]

    @property
    def avg_rotation(self) -> float:
        """Average length of the rotations that started inside the fight window."""
        starts = [s for s in self.cycle_starts if s < self.fight]
        if len(starts) < 2:
            return self.fight
        return (starts[-1] - starts[0]) / (len(starts) - 1)


class Simulator:
    def __init__(self, members: Sequence[Member], plan: Plan, scenario: Scenario = BASELINE, energy_profile: Optional[Dict[str, Tuple[float, Optional[str]]]] = None):
        """energy_profile maps each character to (Energy Recharge, weapon if it gives energy).

        Without a profile, energy is unlimited. That is only for testing kit behaviour.
        """
        self.members = {m.name: m for m in members}
        self.names = [m.name for m in members]
        self.owner_id = {n: i for i, n in enumerate(self.names)}
        self.plan = plan
        self.sc = scenario
        self.tl = Timeline()
        self.tl.fight = scenario.fight_seconds
        self.tl.field_duration = scenario.field_duration
        self.tl.names = self.names
        self.energy: Optional[Dict[str, float]] = None if energy_profile is None else {n: 0.0 for n in self.names}
        self.er = {n: energy_profile[n][0] for n in self.names} if energy_profile else {}
        self.weapon = {n: energy_profile[n][1] for n in self.names} if energy_profile else {}
        self.effects = {w["name"]: w.get("effect", {}) for w in _weapons()["alternatives"]}
        self.effects.update({k: v.get("effect", {}) for k, v in _weapons()["signature_weapons"].items()})
        self.proc_last: Dict[Tuple[str, str], float] = {}
        self.fav_hits: Dict[str, int] = {n: 0 for n in self.names}
        self.tl.members = self.members
        self.tl.plan = plan
        self.heap: List = []
        self.seq = 0
        self.has_mitya = "Mitya" in self.names
        lament = scenario.lament if "Tsaritsa" in self.names else "off"
        instant = "Tsaritsa" in self.names and not self.has_mitya and lament != "off"
        self.pole = Polestar(scenario.field_duration, lament=lament, instant_on_prism=instant)
        self.aura = Aura()
        self.icd: Dict[str, ICD] = {}
        self.onfield_segments: List[Tuple[float, float, str]] = []
        self.cfg = {n: character(n) for n in self.names}
        self.ts = scenario.timing_scale
        self.cooldown_ready: Dict[Tuple[str, str], float] = {}
        # Runtime state
        self.yae_sakuras: List[dict] = []
        self.yae_ready = False
        self.yae_last_enh = -1e9
        self.yae_c1_until = -1e9
        self.yae_part_last = -1e9
        self.odette_summon = -1e9
        self.odette_double_token = 0
        self.odette_double_sc = False
        self.odette_last_coord = -1e9
        self.snow_until = -1e9
        self.odette_part_last = -1e9
        self.danica_anchor_until = -1e9
        self.danica_coord_last = -1e9
        self.danica_buff_until = -1e9
        self.danica_entry_count = 0
        self.danica_c4_last = -1e9
        self.danica_c1_last = -1e9
        self.toast: Dict[str, int] = {n: 0 for n in self.names}
        self.toast_consumed = 0
        self.ts_accolade_until = -1e9
        self.ts_q_until = -1e9
        self.ts_c2_until = -1e9
        self.ts_seal_until = -1e9
        self.ts_sealed_from = 1e9
        self.ts_crown_token = 0
        self.ts_crown_q = -1e9
        self.ts_share_until = -1e9
        self.mitya_core_until = -1e9
        self.mitya_core_token = 0
        self.beacons = 0
        self.beacon_excess = 0
        self.beacon_gen_until = -1e9
        self.beacon_next = -1e9
        self.beacon_last = -1e9
        self.beacon_consumed = 0
        self.mitya_cr_times: List[float] = []
        self.mitya_c1_last = -1e9
        self.aly_until = -1e9
        self.aly_mark = False
        self.aly_precision = 0
        self.aly_precision_until = -1e9
        self.aly_c1_last = -1e9
        self.aly_tugarin_token = 0
        self.san_c4_last = -1e9
        self.san_tactics = 0
        self.san_decoding_until = -1e9
        self.san_part_last = -1e9
        self.res_last = -1e9
        self.has_two_electro = sum(ELEMENT[n] == ELECTRO for n in self.names) >= 2
        self.has_two_cryo = sum(ELEMENT[n] == CRYO for n in self.names) >= 2
        self.now = 0.0
        self.processed_until = 0.0

    # ---- helpers -------------------------------------------------------------
    def push(self, t: float, fn, *args):
        self.seq += 1
        heapq.heappush(self.heap, (t, self.seq, fn, args))

    def owner_on_field(self, name: str, t: float) -> bool:
        for a, b, who in self.onfield_segments:
            if a <= t < b and who == name:
                return True
        return False

    def active_char(self, t: float) -> Optional[str]:
        for a, b, who in self.onfield_segments:
            if a <= t < b:
                return who
        return None

    def mv(self, name, key):
        return talent(self.cfg[name], key, self.members[name].cons)

    def cast(self, name, ability, t):
        self.tl.casts.append((name, ability, t))

    def wait_ready(self, name, ability, t):
        return max(t, self.cooldown_ready.get((name, ability), -1e9))

    def set_cd(self, name, ability, t, cd):
        self.cooldown_ready[(name, ability)] = t + cd

    # ---- splendor --------------------------------------------------------------
    def splendor_total(self):
        c = self.members["Odette"].cons
        cfg = self.cfg["Odette"]
        extra = cfg["constellations"]["c1_extra_stacks"] if c >= 1 else 0
        return cfg["passives"]["a1_stacks"] + extra

    def splendor(self, name: str, t: float) -> float:
        """Stacks held by a character at time t. Odette drains to others while off-field."""
        if "Odette" not in self.members or t > self.odette_summon + 20.0:
            return 0.0
        total = self.splendor_total()
        rate = 2.0 if self.members["Odette"].cons >= 1 else 1.0
        off = 0.0
        for a, b, who in self.onfield_segments:
            if who == "Odette":
                continue
            lo, hi = max(a, self.odette_summon), min(b, t)
            if hi > lo:
                off += hi - lo
        moved = min(total, rate * off)
        return total - moved if name == "Odette" else moved

    # ---- buffs shared at hit time ---------------------------------------------
    def snapshot(self, name, t, element):
        in_field = self.pole.active(t)
        react, pole_bonus, _ = self.pole.state(t)
        s = dict(react=react, polestar=pole_bonus, in_field=float(in_field))
        stellar, atk, em, cr, cd, sc_cd, elev, res, common = 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0
        on_field = self.owner_on_field(name, t)
        dan_ratio, dan_cap = 0.0, 0.0
        cons = {n: self.members[n].cons for n in self.names}
        sources = {}

        def mark(tag, s_before, a_before):
            sources[f"s_{tag}"] = stellar - s_before
            sources[f"a_{tag}"] = atk - a_before

        s0, a0 = stellar, atk

        # Odette
        if "Odette" in self.members:
            stacks = self.splendor(name, t)
            cfg = self.cfg["Odette"]
            stellar += stacks * cfg["passives"]["a1_per_stack"]
            if cons["Odette"] >= 2:
                atk += stacks * cfg["constellations"]["c2_atk_per_stack"]
                if in_field and t <= self.odette_summon + 20.0:
                    res += cfg["constellations"]["c2_res"]
            if t <= self.snow_until:
                if name == "Odette":
                    stellar += cfg["burst_self_bonus"]
                elif cons["Odette"] >= 4:
                    stellar += cfg["burst_self_bonus"] * cfg["constellations"]["c4_other_ratio"]
            if cons["Odette"] >= 6 and stacks > 0:
                elev += cfg["constellations"]["c6_elevation"]
                if name == "Odette":
                    elev += cfg["constellations"]["c6_self_elevation"]

        mark("odette", s0, a0)
        s0, a0 = stellar, atk

        # Tsaritsa
        if "Tsaritsa" in self.members:
            cfg = self.cfg["Tsaritsa"]
            c = cons["Tsaritsa"]
            sealed = self.ts_sealed_from <= t <= self.ts_seal_until
            if t <= self.ts_accolade_until:
                mult = cfg["constellations"]["c4_accolade_mult"] if c >= 4 else 1.0
                base_cd = cfg["passives"]["a1_accolade_cd"]
                base_atk = cfg["constellations"]["c1_cryo_atk"] * self.sc.tsaritsa_cons_scale if c >= 1 else 0.0
                base_em = cfg["constellations"]["c1_other_em"] * self.sc.tsaritsa_cons_scale if c >= 1 else 0.0
                sharing = sealed or t <= self.ts_share_until
                factor = 1.0
                if name == "Tsaritsa":
                    factor = 0.0 if sealed else 1.0
                elif sealed:
                    mode = self.sc.accolade
                    triple = c >= 1 and mode in ("triple_only", "share_plus_triple")
                    if triple:
                        factor = cfg["constellations"]["c1_sealed_mult"]
                    if mode in ("share_only", "share_plus_triple") or c == 0:
                        factor += 1.0 / 3.0
                cd += base_cd * mult * factor
                if ELEMENT[name] == CRYO:
                    atk += base_atk * mult * factor
                else:
                    em += base_em * mult * factor
            if t <= self.ts_q_until:
                stellar += cfg["burst_love_stellar_bonus"] * self.sc.tsaritsa_love_scale
            if c >= 2:
                elev += cfg["constellations"]["c2_elevation"] * self.sc.tsaritsa_cons_scale
                if t <= self.ts_c2_until:
                    sc_cd += cfg["constellations"]["c2_love_stellar_cd"] * self.sc.tsaritsa_cons_scale
            if c >= 6 and t <= self.ts_c2_until:
                elev += cfg["constellations"]["c6_elevation"]

        mark("tsaritsa", s0, a0)
        s0, a0 = stellar, atk

        # Danica
        if "Danica" in self.members and t <= self.danica_anchor_until:
            cfg = self.cfg["Danica"]
            c = cons["Danica"]
            res_e = cfg["passives"]["a1_electro_res"]
            res_c = 0.0
            if in_field:
                res_e += cfg["passives"]["a1_rad_electro_res"]
                res_c += cfg["passives"]["a1_rad_cryo_res"] * self.sc.danica_cryo_res_scale
            res += res_e if element == ELECTRO else res_c
            if t <= self.danica_buff_until:
                m = (cfg["constellations"]["c1_defense_mult"] if c >= 1 else 1.0) * self.sc.danica_flat_scale
                dan_ratio = cfg["burst_atk_ratio"] * m
                dan_cap = cfg["burst_atk_cap"] * m
            if c >= 6:
                stellar += cfg["constellations"]["c6_stellar_bonus"]

        # Mitya
        if "Mitya" in self.members and t <= self.mitya_core_until:
            cfg = self.cfg["Mitya"]
            c = cons["Mitya"]
            em += self.beacons * cfg["passives"]["a1_em_per_beacon"]
            if c >= 1 and on_field:
                cd += cfg["constellations"]["c1_active_cd"]
            if c >= 2:
                em += cfg["constellations"]["c2_team_em"]
                if in_field:
                    res += cfg["constellations"]["c2_res"]
            if name == "Mitya":
                recent = [x for x in self.mitya_cr_times if t - x <= cfg["passives"]["a4_duration_s"]]
                cr += min(len(recent), cfg["passives"]["a4_max_stacks"]) * cfg["passives"]["a4_cr_per_beacon"]
        if "Mitya" in self.members and cons["Mitya"] >= 6:
            elev += self.cfg["Mitya"]["constellations"]["c6_elevation"]

        mark("danica", s0, a0)
        s0, a0 = stellar, atk

        # Yae
        if "Yae" in self.members and cons["Yae"] >= 1 and t <= self.yae_c1_until:
            cfg = self.cfg["Yae"]
            stellar += cfg["constellations"]["c1_bonus"]
            if element == ELECTRO:
                common += cfg["constellations"]["c1_bonus"]

        mark("yae", s0, a0)
        s0, a0 = stellar, atk

        # Alyosha, on-field character only
        if "Alyosha" in self.members and on_field and t <= self.aly_precision_until and self.aly_precision > 0:
            cfg = self.cfg["Alyosha"]
            stack = self.aly_precision
            atk += stack * self.mv("Alyosha", "precision_atk")
            if in_field:
                stellar += stack * cfg["passives"]["fray_stellar_bonus"]
            if stack >= cfg["constellations"]["c6_stacks"]:
                em += cfg["constellations"]["c6_active_em"]

        mark("alyosha", s0, a0)
        s0, a0 = stellar, atk

        # Sandrone
        if "Sandrone" in self.members:
            cfg = self.cfg["Sandrone"]
            c = cons["Sandrone"]
            if c >= 1 and t <= self.san_decoding_until:
                stellar += cfg["constellations"]["c1_stellar_bonus"]
            if c >= 6 and name == "Sandrone":
                elev += cfg["constellations"]["c6_elevation"]
        mark("sandrone", s0, a0)
        sources["dan_flat_ratio"] = dan_ratio

        # Cryo resonance against a Cryo-affected target
        if self.has_two_cryo and self.aura.element == "cryo":
            cr += mechanics()["general"]["cryo_resonance_cr"]

        s.update(stellar=stellar, atk=atk, em=em, cr=cr, cd=cd, stellar_cd=sc_cd, elevation=elev, res=res, common=common,
                 dan_ratio=dan_ratio, dan_cap=dan_cap, onfield=float(on_field), **sources)
        return s

    # ---- hits --------------------------------------------------------------------
    def add_hit(self, t, name, label, kind, element, group, mv_atk=0.0, mv_em=0.0, mult=1.0, extra=None, apply_tag=None):
        """Record one damage instance and process its element application.

        Aura, Polestar and Beacon state all assume time only moves forward, so a hit dated
        in the future is queued rather than processed early.
        """
        if t > self.now + 1e-9:
            self.push(t, self.add_hit, t, name, label, kind, element, group, mv_atk, mv_em, mult, extra, apply_tag)
            return None
        assert t >= self.processed_until - 1e-9, f"hit at {t} processed after {self.processed_until}"
        self.processed_until = max(self.processed_until, t)
        snap = self.snapshot(name, t, element)
        row = dict(t=t, owner=self.owner_id[name], kind=kind, element=element, group=GROUP[group], label=f"{name}: {label}",
                   mv_atk=mv_atk, mv_em=mv_em, mult=mult, toast=0.0, **snap)
        if extra:
            row.update(extra)
        triggered = False
        if kind == TALENT and apply_tag is not None:
            triggered = self.apply_element(t, name, element, apply_tag, row)
        if kind == STELLAR:
            self.on_stellar_damage(t, name, row)
        self.tl.rows.append(row)
        self.after_hit(t, name, element, kind, group, triggered)
        self.energy_hooks(t, name, kind, triggered)
        return row

    # ---- energy ------------------------------------------------------------------
    def gain_energy(self, name: str, base: float, source: str, is_particle: bool):
        """Add energy, capped at the Burst cost. Flat energy ignores Energy Recharge."""
        if self.now < self.tl.fight:
            key = (name, source)
            self.tl.energy_by_source[key] = self.tl.energy_by_source.get(key, 0.0) + base
        if self.energy is None:
            return
        value = base * self.er[name] if is_particle else base
        room = self.cfg[name]["energy_cost"] - self.energy[name]
        used = min(room, value)
        self.energy[name] += used
        self.tl.energy_wasted[name] = self.tl.energy_wasted.get(name, 0.0) + value - used

    def add_flat(self, t, name, amount, source):
        self.tl.flat_energy.append((t, name, amount, source))
        self.gain_energy(name, amount, source, False)

    def receive_particle(self, source, count, element):
        general = mechanics()["general"]
        holder = self.active_char(self.now)
        for n in self.names:
            value = general["particle_energy"]["same"] if ELEMENT[n] == element else general["particle_energy"]["other"]
            factor = 1.0 if n == holder else general["off_field_particle_multiplier_4p"]
            self.gain_energy(n, count * value * factor, source, True)

    def proc_ready(self, name, tag, icd, t):
        if t - self.proc_last.get((name, tag), -1e9) >= icd:
            self.proc_last[(name, tag)] = t
            return True
        return False

    def energy_hooks(self, t, name, kind, triggered):
        """Energy from weapon passives. Favonius needs a crit, which is treated as landing by the second hit."""
        if self.energy is None:
            return
        weapon = self.weapon.get(name)
        if not weapon:
            return
        e = self.effects.get(weapon, {})
        if e.get("favonius"):
            self.fav_hits[name] += 1
            if self.fav_hits[name] >= 2 and self.proc_ready(name, "favonius", 12.0, t):
                self.fav_hits[name] = 0
                self.emit_particle(t, f"Favonius ({name})", ELEMENT[name], 3.0)
        if weapon in ("Silverdawn", "Whitelake Frostfeather") and (kind == STELLAR or triggered):
            if self.proc_ready(name, weapon, e["energy_icd"], t):
                self.add_flat(t, name, e["energy"], weapon)
        if weapon == "Song of the Vigil" and triggered and self.proc_ready(name, weapon, e["energy_icd"], t):
            self.add_flat(t, name, e["self_reaction_energy"], weapon)
        if weapon == "Frostbreath" and triggered and self.proc_ready(name, weapon, e["energy_icd"], t):
            for other in self.names:
                if other != name:
                    self.add_flat(t, other, e["others_energy"], weapon)

    def try_burst(self, name: str, t: float, max_wait: float = 2.5) -> Optional[float]:
        """Cast time if the Burst can happen now, else None.

        A character holds the field up to max_wait for a Burst coming off cooldown. If energy
        falls short, the rotation carries on without the Burst.
        """
        ready = self.cooldown_ready.get((name, "burst"), -1e9)
        if ready > t + max_wait:
            return None
        # Energy is checked before any waiting. A character without the energy moves on at once,
        # and the rotation never has to step back to a time already simulated.
        self.drive(t - 1e-9)
        if self.energy is not None:
            if self.energy[name] < self.cfg[name]["energy_cost"] - 1e-9:
                self.tl.burst_missed.append((t, name))
                return None
            self.energy[name] = 0.0
        when = max(t, ready)
        self.cast(name, "burst", when)
        self.set_cd(name, "burst", when, self.cfg[name]["burst_cd"])
        self.tl.energy_requests.append((when, name))
        return when

    def apply_element(self, t, name, element, tag, row):
        if tag == "free":
            ok = True
        else:
            icd = self.icd.setdefault(tag, ICD(*self.sc.sweep_icd))
            ok = icd.check(t)
        if not ok:
            return False
        was_active = self.pole.active(t)
        ename = "cryo" if element == CRYO else "electro"
        triggered = self.aura.apply(ename, 1.0, t)
        if triggered:
            self.on_stellar_trigger(t, name, row)
        # The hit that creates a field is not recorded, so only a field that already existed counts.
        if was_active:
            self.pole.record(t)
        return triggered

    def on_stellar_trigger(self, t, name, row):
        self.tl.triggers.setdefault(name, []).append(t)
        self.pole.trigger(t)
        if "Yae" in self.members and t - self.yae_last_enh >= self.cfg["Yae"]["passives"]["enhance_icd"]:
            self.yae_ready = True
        if name == "Yae":
            self.yae_c1_until = t + self.cfg["Yae"]["constellations"]["c1_duration_s"]
        if self.has_mitya:
            self.beacon_gen_until = t + 3.0
            if self.beacon_next < t:
                self.beacon_next = t
                self.push(t, self.make_beacon)
        if "Alyosha" in self.members and self.members["Alyosha"].cons >= 1 and t - self.aly_c1_last >= self.cfg["Alyosha"]["constellations"]["c1_icd"]:
            self.aly_c1_last = t
            self.add_flat(t, "Alyosha", self.cfg["Alyosha"]["constellations"]["c1_energy"], "Alyosha C1")
        if self.has_two_electro and t - self.res_last >= mechanics()["general"]["electro_resonance_period_s"]:
            self.res_last = t
            self.emit_particle(t, "electro_resonance", ELECTRO)
        if self.members.get("Danica") and self.members["Danica"].cons >= 2 and self.sc.toast == "on_trigger" and self.toast.get(name, 0) > 0 and t <= self.danica_anchor_until:
            self.consume_toast(name, row)

    def consume_toast(self, name, row):
        self.toast[name] -= 1
        self.toast_consumed += 1
        row["toast"] = self.cfg["Danica"]["constellations"]["c2_toast_ratio"]
        if self.toast_consumed >= self.cfg["Danica"]["constellations"]["c2_consumed_per_bonus"]:
            self.toast_consumed = 0
            active = self.active_char(row["t"])
            if active:
                self.toast[active] += 1

    def on_stellar_damage(self, t, name, row):
        if name == "Yae":
            self.yae_c1_until = t + self.cfg["Yae"]["constellations"]["c1_duration_s"]
        if self.members.get("Danica") and self.members["Danica"].cons >= 2 and self.sc.toast == "on_stellar_hit" and self.toast.get(name, 0) > 0 and t <= self.danica_anchor_until:
            self.consume_toast(name, row)
        if self.members.get("Danica") and self.members["Danica"].cons >= 4 and self.owner_on_field(name, t) and t <= self.danica_anchor_until:
            if t - self.danica_c4_last >= self.cfg["Danica"]["constellations"]["c4_icd"]:
                self.danica_c4_last = t
                for n in self.names:
                    if n != name:
                        self.add_flat(t, n, self.cfg["Danica"]["constellations"]["c4_energy"], "Danica C4")
        if "Odette" in self.members and self.members["Odette"].cons >= 4:
            if t - self.odette_last_coord >= self.cfg["Odette"]["constellations"]["c4_icd"]:
                self.odette_last_coord = t
                self.push(t + 0.05, self.hit_simple, "Odette", "C4 coordinated attack", STELLAR, CRYO, "skill", self.cfg["Odette"]["constellations"]["c4_coord_mv"])
        if name == "Sandrone" and self.members["Sandrone"].cons >= 4:
            if t - self.san_c4_last >= self.cfg["Sandrone"]["constellations"]["c4_icd"]:
                self.san_c4_last = t
                self.push(t + 0.05, self.hit_simple, "Sandrone", "C4 coordinated attack", STELLAR, CRYO, "na", self.cfg["Sandrone"]["constellations"]["c4_coord_mv"])

    def after_hit(self, t, name, element, kind, group, triggered):
        if "Danica" in self.members and t <= self.danica_anchor_until and self.owner_on_field(name, t) and name != "Danica":
            if t - self.danica_coord_last >= frame("danica", "coord_icd_s"):
                self.danica_coord_last = t
                self.push(t + 0.1, self.hit_simple, "Danica", "Anchor coordinated attack", TALENT, ELECTRO, "skill", self.mv("Danica", "coord"), "danica_coord")

    def hit_simple(self, name, label, kind, element, group, mv_atk, tag=None, mv_em=0.0, mult=1.0):
        t = self.now
        self.add_hit(t, name, label, kind, element, group, mv_atk=mv_atk, mv_em=mv_em, mult=mult, apply_tag=tag)

    def emit_particle(self, t, source, element, count=1.0):
        arrival = t + frame("particle_delay_s")
        self.tl.particles.append((arrival, source, count, element))
        self.push(arrival, self.receive_particle, source, count, element)

    # ---- rotation --------------------------------------------------------------
    def run(self) -> Timeline:
        order = list(self.plan.order)
        t = 0.0
        swap = frame("swap_cooldown_s")
        last_swap = -1e9
        cycle = 0
        while t < self.sc.fight_seconds:
            self.tl.cycle_starts.append(t)
            for name in order:
                start = max(t, last_swap + swap)
                if name == "Tsaritsa":
                    start = max(start, self.ts_seal_plan if hasattr(self, "ts_seal_plan") else start)
                if start > t and self.onfield_segments:
                    # Whoever is on field keeps the field while waiting for a swap or Seal.
                    a, _, who = self.onfield_segments[-1]
                    self.onfield_segments[-1] = (a, start, who)
                    self.tl.on_field[-1] = (a, start, who)
                self.drive(start - 1e-9)
                # The turn stays open while it is planned, because a Burst decision mid-turn
                # runs the simulation forward and needs to see who is on field.
                self.onfield_segments.append((start, float("inf"), name))
                self.tl.on_field.append((start, float("inf"), name))
                end = self.plan_turn(name, start, cycle)
                self.onfield_segments[-1] = (start, end, name)
                self.tl.on_field[-1] = (start, end, name)
                last_swap, t = start, end
            cycle += 1
        self.tl.cycle_starts.append(t)
        self.tl.t_end = t
        self.drive(t + 1.0)
        self.tl.finalize()
        return self.tl

    def drive(self, until):
        while self.heap and self.heap[0][0] <= until:
            t, _, fn, args = heapq.heappop(self.heap)
            self.now = t
            fn(*args)

    def q_this_cycle(self, name, cycle) -> bool:
        every = self.plan.q_every.get(name, 1)
        if every == 0:
            return False
        if every == 1:
            return True
        return cycle % 2 == 0

    def plan_turn(self, name, t, cycle):
        return getattr(self, f"turn_{name.lower()}")(t, cycle)

    # Yae ------------------------------------------------------------------------
    def turn_yae(self, t, cycle):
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
                self.add_hit(t, "Yae", "A1 strike", TALENT, ELECTRO, "skill", mv_atk=strike_mv["a1_strike_mv"], apply_tag="yae_sakura")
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
        lvl = min(len(self.yae_sakuras), 3)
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
        if t - self.yae_part_last >= 3.0:
            self.yae_part_last = t
            self.emit_particle(t, "Yae", ELECTRO)
        self.push(t + frame("yae", "sakura_strike_interval_s"), self.yae_strike, token)

    # Odette ------------------------------------------------------------------------
    def turn_odette(self, t, cycle):
        cfg = self.cfg["Odette"]
        t = self.wait_ready("Odette", "summon", t)
        when = self.try_burst("Odette", t) if self.q_this_cycle("Odette", cycle) else None
        if when is not None:
            t = when
            self.push(t, self.odette_burst, t)
            t += frame("odette", "burst_s") * self.ts
        else:
            self.cast("Odette", "skill", t)
            self.set_cd("Odette", "summon", t, cfg["skill_cd"])
            self.push(t, self.odette_skill, t)
            t += frame("odette", "skill_s") * self.ts
        t = self.wait_ready("Odette", "coda", t)
        self.cast("Odette", "coda", t)
        self.set_cd("Odette", "coda", t, cfg["coda_cd"])
        dur = frame("odette", "coda_s") * self.ts
        ticks = self.sc.coda_dot_ticks
        for i in range(ticks):
            self.push(t + (i + 0.5) * dur / max(ticks, 1), self.hit_simple, "Odette", "Coda DoT", TALENT, CRYO, "skill", self.mv("Odette", "coda_dot"), "odette_e")
        self.push(t + dur - 0.01, self.odette_coda_end)
        self.push(t, self.odette_particles)
        return t + dur

    def odette_particles(self):
        t = self.now
        if t - self.odette_part_last >= frames()["odette"]["particles"]["icd_s"]:
            self.odette_part_last = t
            self.emit_particle(t, "Odette", CRYO, count=5.0)

    def odette_summon_double(self, t):
        self.odette_summon = t
        self.odette_double_token += 1
        self.push(t + 2.0, self.odette_double_hit, self.odette_double_token, 0)

    def odette_skill(self, t):
        self.odette_summon_double(t)
        self.add_hit(t, "Odette", "Skill", TALENT, CRYO, "skill", mv_atk=self.mv("Odette", "skill"), apply_tag="odette_e")
        self.odette_particles()

    def odette_burst(self, t):
        cfg = self.cfg["Odette"]
        self.odette_summon_double(t)
        self.snow_until = t + cfg["burst_buff_duration_s"]
        for i in range(3):
            self.add_hit(t + 0.2 * i, "Odette", "Burst slash", TALENT, CRYO, "burst", mv_atk=self.mv("Odette", "slash"), apply_tag="odette_q")
        self.add_hit(t + 0.9, "Odette", "Burst final", TALENT, CRYO, "burst", mv_atk=self.mv("Odette", "final"), apply_tag="odette_q")

    def odette_coda_end(self):
        t = self.now
        cfg = self.cfg["Odette"]
        if self.pole.active(t):
            self.odette_double_sc = True
        self.add_hit(t, "Odette", "Coda finale", STELLAR, CRYO, "skill", mv_atk=self.mv("Odette", "coda_sc"))
        if self.members["Odette"].cons >= 1:
            self.add_hit(t + 0.02, "Odette", "C1 extra hit", STELLAR, CRYO, "skill", mv_atk=cfg["constellations"]["c1_mv"])

    def odette_double_hit(self, token, count):
        t = self.now
        if token != self.odette_double_token or count >= frame("odette", "double_max_hits"):
            return
        wing = count % 2 == 1
        key = "wing" if wing else "plume"
        every = self.sc.odette_double_every
        tag = "free" if count % every == 0 else None
        self.add_hit(t, "Odette", "Double", TALENT, CRYO, "skill", mv_atk=self.mv("Odette", key), apply_tag=tag)
        if self.odette_double_sc and self.pole.active(t):
            self.add_hit(t + 0.02, "Odette", "Double Stellar", STELLAR, CRYO, "skill", mv_atk=self.mv("Odette", key + "_sc"))
        self.push(t + frame("odette", "double_interval_s"), self.odette_double_hit, token, count + 1)

    # Tsaritsa ----------------------------------------------------------------------
    def turn_tsaritsa(self, t, cycle):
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
        cfg = self.cfg["Tsaritsa"]
        mv = self.mv("Tsaritsa", "triumph_sc")
        self.add_hit(t, "Tsaritsa", "Palestar Edict: Triumph", STELLAR, CRYO, "burst", mv_atk=mv)

    def ts_skill(self, t):
        cfg = self.cfg["Tsaritsa"]
        self.ts_accolade_until = t + cfg["passives"]["a1_duration_s"]
        if self.members["Tsaritsa"].cons >= 2:
            self.ts_c2_until = t + cfg["constellations"]["c2_love_duration_s"]
        self.add_hit(t, "Tsaritsa", "Tap Skill", TALENT, CRYO, "skill", mv_atk=self.mv("Tsaritsa", "tap"), apply_tag="ts_e")
        self.emit_particle(t, "Tsaritsa", CRYO, count=float(self.sc.tsaritsa_particles))
        self.ts_crown_token += 1
        self.ts_crown_end = t + cfg["crown_duration_s"]
        self.push(t + 2.0, self.ts_crown, self.ts_crown_token, 0)

    def ts_burst(self, t):
        cfg = self.cfg["Tsaritsa"]
        self.ts_q_until = t + cfg["burst_duration_s"]
        self.ts_crown_end = max(getattr(self, "ts_crown_end", t), t + cfg["burst_duration_s"])
        self.add_hit(t + 0.4, "Tsaritsa", "To the New World", TALENT, CRYO, "burst", mv_atk=self.mv("Tsaritsa", "burst"), apply_tag="ts_q")

    def ts_crown(self, token, count):
        t = self.now
        if token != self.ts_crown_token or t > self.ts_crown_end:
            return
        tag = "free" if self.sc.crown_icd_free else "ts_crown"
        self.add_hit(t, "Tsaritsa", "Crown", TALENT, CRYO, "skill", mv_atk=self.mv("Tsaritsa", "crown"), apply_tag=tag)
        if self.pole.active(t):
            self.add_hit(t + 0.02, "Tsaritsa", "Crown Stellar", STELLAR, CRYO, "skill", mv_atk=self.mv("Tsaritsa", "crown_sc"))
            if t <= self.ts_q_until:
                self.add_hit(t + 0.04, "Tsaritsa", "Crown Burst Stellar", STELLAR, CRYO, "burst", mv_atk=self.mv("Tsaritsa", "crown_q_sc"))
        else:
            self.add_hit(t + 0.02, "Tsaritsa", "Crown second hit", TALENT, CRYO, "skill", mv_atk=self.mv("Tsaritsa", "crown"), apply_tag=tag)
        if count % 4 == 3:
            self.emit_particle(t, "Tsaritsa", CRYO)
        self.push(t + frame("tsaritsa", "crown_interval_s"), self.ts_crown, token, count + 1)

    # Danica ------------------------------------------------------------------------
    def turn_danica(self, t, cycle):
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
        if getattr(self, "danica_in_maid", False) and self.pole.active(t):
            self.danica_buff_until = t + cfg["burst_buff_duration_s"]
        self.add_hit(t + 0.2, "Danica", "Burst hit 1", TALENT, ELECTRO, "burst", mv_atk=self.mv("Danica", "q1"), apply_tag="dan_q")
        for i in range(3):
            self.add_hit(t + 0.3 + 0.1 * i, "Danica", "Burst mid hit", TALENT, ELECTRO, "burst", mv_atk=self.mv("Danica", "q_mid"), apply_tag="dan_q")
        self.add_hit(t + 0.7, "Danica", "Burst hit 5", TALENT, ELECTRO, "burst", mv_atk=self.mv("Danica", "q5"), apply_tag="dan_q")
        if self.pole.active(t):
            self.add_hit(t + 0.22, "Danica", "Burst Stellar 1", STELLAR, ELECTRO, "burst", mv_atk=self.mv("Danica", "q1_sc"))
            self.add_hit(t + 0.72, "Danica", "Burst Stellar 5", STELLAR, ELECTRO, "burst", mv_atk=self.mv("Danica", "q5_sc"))

    # Mitya -------------------------------------------------------------------------
    def turn_mitya(self, t, cycle):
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
            self.pole.expiry = max(self.pole.expiry, t + self.sc.field_duration) if self.pole.window_start is not None else self.pole.expiry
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
        if t <= self.mitya_core_until and self.beacons > 0:
            n = self.beacons
            self.add_hit(t, "Mitya", "Core detonation", STELLAR, ELECTRO, "skill", mv_em=self.mv("Mitya", "detonate_em") * n * core_mult)
            self.mitya_consume(t, n)
            self.beacons = 0
        self.add_hit(t, "Mitya", "Tap Skill", TALENT, ELECTRO, "skill", mv_atk=self.mv("Mitya", "tap"), apply_tag="free")
        self.emit_particle(t, "Mitya", ELECTRO, count=5.0)
        self.mitya_core_until = t + cfg["core_duration_s"]
        self.mitya_core_token += 1
        self.push(t + frame("mitya", "core_interval_s"), self.mitya_core_hit, self.mitya_core_token, 0)
        if self.members["Mitya"].cons >= 1:
            self.beacon_add(t, cfg["constellations"]["c1_e_beacons"])

    def mitya_burst(self, t):
        self.add_hit(t + 0.4, "Mitya", "Burst", TALENT, ELECTRO, "burst", mv_atk=self.mv("Mitya", "burst_atk"), mv_em=self.mv("Mitya", "burst_em"), apply_tag="free")
        self.push(t + 0.4, self.beacon_add, t + 0.4, self.cfg["Mitya"]["talents_lv10"]["beacons_on_q"])

    def mitya_core_hit(self, token, count):
        t = self.now
        if token != self.mitya_core_token or t > self.mitya_core_until:
            return
        cfg = self.cfg["Mitya"]
        every = frame("mitya", "core_application_every_n_hits")
        tag = "free" if count % every == 0 else None
        self.add_hit(t, "Mitya", "Steady Core", TALENT, ELECTRO, "skill", mv_atk=self.mv("Mitya", "core") * getattr(self, "core_mult", 1.0), apply_tag=tag)
        if self.beacon_excess > 0:
            n = self.beacon_excess
            self.beacon_excess = 0
            if self.pole.active(t):
                for i in range(n):
                    self.add_hit(t + 0.01 * (i + 1), "Mitya", "Beacon consumption", STELLAR, ELECTRO, "skill", mv_em=self.mv("Mitya", "consume_em") * getattr(self, "core_mult", 1.0))
                self.mitya_consume(t, n)
        if self.beacons > 0 and t - self.beacon_last > frame("mitya", "beacon_lifetime_s"):
            self.beacons = 0
        self.push(t + frame("mitya", "core_interval_s"), self.mitya_core_hit, token, count + 1)

    # Alyosha -----------------------------------------------------------------------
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
        self.push(t + 0.1, self.aly_apply_mark, t + 0.1, True)
        if self.members["Alyosha"].cons >= 2:
            self.push(t + 0.1, self.aly_apply_mark, t + 0.1, False)
        self.push(t + 2.0, self.aly_tick, token)

    # Sandrone -----------------------------------------------------------------------
    def turn_sandrone(self, t, cycle):
        cfg = self.cfg["Sandrone"]
        beams_list = list(self.plan.ca_beams)
        use_q = self.q_this_cycle("Sandrone", cycle)
        ca_time_per_beam = frame("sandrone", "ca_duration_s") / frame("sandrone", "ca_beams_c0") * self.ts
        q_done = False
        for i, beams in enumerate(beams_list):
            dur = beams * ca_time_per_beam
            self.cast("Sandrone", "charged", t)
            self.push(t, self.san_ca, t, beams, ca_time_per_beam)
            t += dur
            # Her Charged Attacks feed her own energy, so each break between them is a chance to cast.
            if use_q and not q_done and i >= self.plan.sandrone_q_after:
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
        for b in range(beams):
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
        if self.pole.active(t):
            extra = {}
            if cons >= 2:
                stack = min(b + 1, cfg["constellations"]["c2_stacks"])
                extra["stellar_cd"] = cfg["constellations"]["c2_beam_cd"] + stack * cfg["constellations"]["c2_stack_cd"]
            row = self.add_hit(t, "Sandrone", "Condensed beam", STELLAR, CRYO, "na", mv_atk=self.mv("Sandrone", "beam_sc"))
            row["beam"] = 1.0
            if extra:
                row["stellar_cd"] += extra["stellar_cd"]
            if cons >= 6 and b == 2:
                for i in range(cfg["constellations"]["c6_cluster_hits"]):
                    self.add_hit(t + 0.1 + 0.1 * i, "Sandrone", "C6 cluster", STELLAR, CRYO, "na", mv_atk=cfg["constellations"]["c6_cluster_mv"])
        else:
            self.add_hit(t, "Sandrone", "Condensed beam (no Radiance)", TALENT, CRYO, "na", mv_atk=self.mv("Sandrone", "beam"), apply_tag="san_ca")

    def san_skill(self, t, beams):
        cfg = self.cfg["Sandrone"]
        decoding = 100.0 * beams / self.san_beams_max()
        self.add_hit(t, "Sandrone", "Prism shot 1", TALENT, CRYO, "skill", mv_atk=self.mv("Sandrone", "prism"), apply_tag="san_e")
        if self.pole.active(t):
            mult = cfg["passives"]["a1_prism_mult"] if decoding > 50.0 else 1.0
            self.add_hit(t + 0.05, "Sandrone", "Prism shot 2", STELLAR, CRYO, "skill", mv_atk=self.mv("Sandrone", "prism_sc"), mult=mult)
        else:
            self.add_hit(t + 0.05, "Sandrone", "Prism shot 2", TALENT, CRYO, "skill", mv_atk=self.mv("Sandrone", "prism"), apply_tag="san_e")
        self.san_tactics = min(self.san_tactics + int(decoding // 10), cfg["passives"]["a1_tactics_max"])
        if t - self.san_part_last >= frame("sandrone", "particle_icd_s"):
            self.san_part_last = t
            self.emit_particle(t, "Sandrone", CRYO)
        self.san_decoding_until = min(self.san_decoding_until, t)

    def san_burst(self, t, ca_dur):
        cfg = self.cfg["Sandrone"]
        # Decoding mode stays active through a Burst cast between Charged Attack and Skill.
        self.san_decoding_until = max(self.san_decoding_until, t + frame("sandrone", "burst_s") * self.ts + 0.05)
        for i in range(3):
            self.add_hit(t + 0.15 * i, "Sandrone", "Bombardment", TALENT, CRYO, "burst", mv_atk=self.mv("Sandrone", "bombard"), apply_tag="san_q")
        self.push(t + 0.6, self.san_ray)

    def san_ray(self):
        t = self.now
        cfg = self.cfg["Sandrone"]
        if self.pole.active(t):
            stacks = self.san_tactics
            mult = 1 + stacks * cfg["passives"]["a1_tactic_per_stack"]
            self.san_tactics = 0
            self.add_hit(t, "Sandrone", "Convective Inhibition Ray", STELLAR, CRYO, "burst", mv_atk=self.mv("Sandrone", "ray_sc"), mult=mult)
        else:
            self.add_hit(t, "Sandrone", "Ray (no Radiance)", TALENT, CRYO, "burst", mv_atk=self.mv("Sandrone", "ray"), apply_tag="san_q")


def default_order(names: Sequence[str]) -> List[str]:
    """Rotation order. Odette precedes the flex slots so Splendor drains early. Mitya feeds Sandrone last."""
    rank = {"Yae": 0, "Odette": 1, "Alyosha": 2, "Danica": 3, "Tsaritsa": 4, "Mitya": 5, "Sandrone": 6}
    return sorted(names, key=lambda n: rank[n])


def default_plan(members: Sequence[Member]) -> Plan:
    names = [m.name for m in members]
    san = next(m for m in members if m.name == "Sandrone")
    beams = [4, 4] if san.cons >= 1 else [3, 3, 3]
    q_every = {"Sandrone": 1, "Tsaritsa": 1, "Danica": 1, "Mitya": 1, "Alyosha": 1, "Yae": 0}
    odette = next((m for m in members if m.name == "Odette"), None)
    q_every["Odette"] = 1 if odette and odette.cons >= 4 else 0
    return Plan(order=default_order(names), ca_beams=beams, q_every={k: v for k, v in q_every.items() if k in names})


def simulate(members: Sequence[Member], plan: Optional[Plan] = None, scenario: Scenario = BASELINE, energy_profile: Optional[Dict] = None) -> Timeline:
    plan = plan or default_plan(members)
    return Simulator(members, plan, scenario, energy_profile).run()
