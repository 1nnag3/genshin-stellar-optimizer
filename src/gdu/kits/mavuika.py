"""Mavuika's Ring of Searing Radiance, Fighting Spirit, Sunfell Slice, Flamestrider C8F, and C1-C6."""
from __future__ import annotations

from ..constants import CRYO, ELEMENT, GROUP, PYRO, TALENT


NAME = 'Mavuika'


class MavuikaActions:
    def mavuika_init(self):
        b = self.cfg[NAME]['burst']
        self.mavuika_spirit = b['max_spirit'] if self.sc.start_full_energy else 0.0
        self.mavuika_skill_ready = -float('inf')
        self.mavuika_burst_ready = -float('inf')
        self.mavuika_ring_token = 0
        self.mavuika_ring_until = -float('inf')
        self.mavuika_scorching_until = -float('inf')
        self.mavuika_nightsoul_until = -float('inf')
        self.mavuika_crucible_until = -float('inf')
        self.mavuika_a1_until = -float('inf')
        self.mavuika_c1_until = -float('inf')
        self.mavuika_kiongozi_start = -float('inf')
        self.mavuika_kiongozi_until = -float('inf')
        self.mavuika_spirit_spent = 0.0

    def mavuika_in_nightsoul(self, t):
        return t < self.mavuika_nightsoul_until

    def mavuika_add_nightsoul_window(self, start, end):
        self.mavuika_nightsoul_until = max(self.mavuika_nightsoul_until, end)
        self.tl.nightsoul_windows.setdefault(NAME, []).append((start, end))

    def mavuika_add_spirit(self, amount, t):
        cfg = self.cfg[NAME]
        c = cfg['constellations']
        cons = self.members[NAME].cons
        gain = amount * (c['c1_spirit_mult'] if cons >= 1 else 1.0)
        self.mavuika_spirit = min(cfg['burst']['max_spirit'], self.mavuika_spirit + gain)
        if cons >= 1:
            self.mavuika_c1_until = max(self.mavuika_c1_until, t + c['c1_atk_duration_s'])

    def mavuika_on_nightsoul_burst(self, t):
        p = self.cfg[NAME]['passives']
        self.mavuika_a1_until = max(self.mavuika_a1_until, t + p['a1_duration_s'])

    def mavuika_on_hit(self, t, name, group, kind):
        if kind != TALENT or group != 'na':
            return
        sk = self.cfg[NAME]['skill']
        if self.proc_ready(NAME, 'spirit_na', sk['spirit_na_icd_s'] - 1e-9, t):
            self.mavuika_add_spirit(sk['spirit_per_na'], t)

    def mavuika_can_burst(self, t):
        """Fighting Spirit replaces Energy, so the regular try_burst check does not apply."""
        if t >= self.tl.fight:
            return False
        self.drive(t)
        minimum = self.cfg[NAME]['burst']['min_spirit']
        if self.mavuika_spirit >= minimum - 1e-9 and t >= self.mavuika_burst_ready - 1e-9:
            return True
        self.miss_burst_timing(NAME, t)
        return False

    def mavuika_try_burst(self, t, max_wait=3.0):
        """Wait briefly when Fighting Spirit or Burst CD is almost ready; returns (ready, new_t)."""
        if t >= self.tl.fight:
            return False, t
        minimum = self.cfg[NAME]['burst']['min_spirit']
        self.drive(t)
        if self.mavuika_spirit >= minimum - 1e-9 and t >= self.mavuika_burst_ready - 1e-9:
            return True, t
        end = min(self.tl.fight - 1e-6, t + max_wait)
        if self.mavuika_burst_ready > end + 1e-9 or self.mavuika_spirit < minimum - 24.0:
            self.miss_burst_timing(NAME, t)
            return False, t
        cur = t
        while cur < end - 1e-9:
            nxt = end
            if self.heap and self.heap[0][0] < nxt:
                nxt = self.heap[0][0]
            if cur < self.mavuika_burst_ready <= nxt:
                nxt = self.mavuika_burst_ready
            if nxt <= cur + 1e-9:
                nxt = min(end, cur + 1e-6)
            self.drive(nxt + 1e-9)
            cur = max(cur, nxt, self.now)
            if self.mavuika_spirit >= minimum - 1e-9 and cur >= self.mavuika_burst_ready - 1e-9:
                return True, cur
        self.miss_burst_timing(NAME, t)
        return False, max(t, cur, self.now)

    def mavuika_wait_cryo(self, t, maximum=1.0):
        """Wait briefly for an off-field Cryo tick so Sunfell Slice or a Melt reset hits a Cryo aura."""
        if not any(ELEMENT[n] == CRYO for n in self.names):
            return t
        end = min(self.tl.fight - 1e-6, t + maximum)
        self.drive(t)
        self.aura._decay(t)
        while self.aura.element != 'cryo' and self.heap and self.heap[0][0] <= end:
            nxt = self.heap[0][0]
            self.drive(nxt + 1e-9)
            t = max(t, nxt, self.now)
            self.aura._decay(t)
        return t

    def turn_mavuika(self, t, cycle):
        carrier = self.plan.carry_mode == NAME
        want_q = self.q_this_cycle(NAME, cycle)
        if not carrier:
            # Support / off-field Pyro enabler: cast Q first if Fighting Spirit >= 100 (for Sunfell Slice + Kiongozi),
            # then Tap E to activate Ring of Searing Radiance (12s-15s of off-field 1U Pyro every 2s + Scroll + C2 DEF shred).
            if want_q and self.mavuika_can_burst(t):
                t = self.mavuika_cast_burst(t)
            if t >= self.mavuika_skill_ready - 1e-9:
                t = self.mavuika_cast_ring(t)
            return t

        # On-field carry mode: Burst first if Fighting Spirit >= 100 (preserving Citlali/Cryo aura for Sunfell Slice),
        # then Flamestrider combo, then Tap E before swapping out so Ring ticks during support setups.
        has_cryo = any(ELEMENT[n] == CRYO for n in self.names)
        ready, t = self.mavuika_try_burst(t, 2.5 if has_cryo else 0.5) if want_q else (False, t)
        if ready:
            t = self.mavuika_wait_cryo(t, 1.0)
            self.mavuika_cancel_ring(t)
            spirit_spent = self.mavuika_spirit
            t = self.mavuika_cast_burst(t)
            t = self.mavuika_bike_combo(t, spirit_spent)
            if t < self.tl.fight and t >= self.mavuika_skill_ready - 1e-9:
                t = self.mavuika_cast_ring(t)
            return t

        # Hold-E Flamestrider spins while Fighting Spirit builds.
        if t >= self.mavuika_skill_ready - 1e-9:
            t = self.mavuika_cast_ring(t, start_ring=False)
        self.mavuika_cancel_ring(t)
        self.mavuika_add_nightsoul_window(t, t + 5.0)
        t = self.mavuika_bike_combo(t, 0.0)
        return t

    def mavuika_cast_ring(self, t, start_ring=True):
        cfg = self.cfg[NAME]
        sk = cfg['skill']
        tm = cfg['timings']
        cons = self.members[NAME].cons
        cd = cfg['skill_cd']
        if 'Chongyun' in self.members:
            cd = self.chongyun_recovery(NAME, 'skill', t, cd)
        self.mavuika_skill_ready = t + cd
        duration = sk['c1_ring_duration_s'] if cons >= 1 else sk['ring_duration_s']
        self.cast(NAME, 'skill', t)
        self.mavuika_add_nightsoul_window(t, t + duration)
        self.tl.nightsoul_consume.setdefault(NAME, []).append(t + tm['skill_hit_s'] * self.ts)
        self.mavuika_ring_token += 1
        token = self.mavuika_ring_token
        self.push(t + tm['skill_hit_s'] * self.ts, self.mavuika_ring_start, duration, token, start_ring)
        return t + tm['skill_s'] * self.ts

    def mavuika_ring_start(self, duration, token, start_ring=True):
        t = self.now
        sk = self.cfg[NAME]['skill']
        self.add_hit(t, NAME, 'The Named Moment', TALENT, PYRO, 'skill',
                     mv_atk=self.mv(NAME, 'skill_init'), apply_tag='free')
        self.emit_particle(t, NAME, PYRO, sk['particles'])
        if not start_ring or token != self.mavuika_ring_token:
            return
        self.mavuika_ring_until = t + duration
        self.push(t + sk['ring_first_tick_s'], self.mavuika_ring_tick, token)

    def mavuika_cancel_ring(self, t):
        self.mavuika_ring_token += 1
        self.mavuika_ring_until = min(self.mavuika_ring_until, t)

    def mavuika_ring_tick(self, token):
        t = self.now
        if token != self.mavuika_ring_token or t > self.mavuika_ring_until + 1e-9:
            return
        cfg = self.cfg[NAME]
        sk = cfg['skill']
        self.mavuika_add_spirit(sk['spirit_per_tick'], t)
        self.add_hit(t, NAME, 'Searing Radiance', TALENT, PYRO, 'skill',
                     mv_atk=self.mv(NAME, 'ring'), apply_tag='free')
        if self.members[NAME].cons >= 6:
            self.add_hit(t, NAME, 'Searing Radiance (C6)', TALENT, PYRO, 'skill',
                         mv_atk=cfg['constellations']['c6_ring_extra_atk'], apply_tag=None)
        self.push(t + sk['ring_interval_s'], self.mavuika_ring_tick, token)

    def mavuika_cast_burst(self, t):
        cfg = self.cfg[NAME]
        tm = cfg['timings']
        b = cfg['burst']
        cd = cfg['burst_cd']
        if 'Chongyun' in self.members:
            cd = self.chongyun_recovery(NAME, 'burst', t, cd)
        self.mavuika_burst_ready = t + cd
        spirit = self.mavuika_spirit
        self.mavuika_spirit = 0.0
        self.cast(NAME, 'burst', t)
        self.tl.energy_requests.append((t, NAME))
        self.mavuika_add_nightsoul_window(t, t + b['crucible_s'] + 1.0)
        self.tl.nightsoul_consume.setdefault(NAME, []).append(t + tm['burst_hit_s'] * self.ts)
        self.push(t + tm['burst_hit_s'] * self.ts, self.mavuika_burst_hit, spirit)
        return t + tm['burst_s'] * self.ts

    def mavuika_burst_hit(self, spirit):
        t = self.now
        cfg = self.cfg[NAME]
        b = cfg['burst']
        p = cfg['passives']
        c = cfg['constellations']
        cons = self.members[NAME].cons
        self.mavuika_spirit_spent = spirit
        self.mavuika_kiongozi_start = t
        self.mavuika_kiongozi_until = t + p['a4_duration_s']
        self.mavuika_crucible_until = t + b['crucible_s']
        mv = self.mv(NAME, 'burst') + self.mv(NAME, 'burst_per_fs') * spirit
        if cons >= 2:
            mv += c['c2_burst_atk']
        self.add_hit(t, NAME, 'Sunfell Slice', TALENT, PYRO, 'burst',
                     mv_atk=mv, extra={'aura_units': b['aura_units']}, apply_tag='free')
        if cons >= 6 and self.plan.carry_mode == NAME:
            self.mavuika_scorching_until = t + b['crucible_s']
            self.push(t + 0.65, self.mavuika_scorching_tick, self.mavuika_scorching_until)

    def mavuika_scorching_tick(self, until):
        t = self.now
        if t > until + 1e-9:
            return
        c = self.cfg[NAME]['constellations']
        self.add_hit(t, NAME, 'Scorching Ring of Searing Radiance', TALENT, PYRO, 'skill',
                     mv_atk=c['c6_scorching_atk'], apply_tag=None)
        self.push(t + c['c6_scorching_interval_s'], self.mavuika_scorching_tick, until)

    def mavuika_bike_combo(self, t, spirit):
        cfg = self.cfg[NAME]
        tm = cfg['timings']
        c = cfg['constellations']
        cons = self.members[NAME].cons
        has_cryo = any(ELEMENT[n] == CRYO for n in self.names)
        spins = 8 if spirit >= cfg['burst']['min_spirit'] - 1e-9 else 5
        melt_jc = has_cryo and spirit >= cfg['burst']['min_spirit'] - 1e-9
        extra_fs = self.mv(NAME, 'ca_per_fs') * spirit
        extra_c2 = c['c2_ca_atk'] if cons >= 2 else 0.0
        for idx in range(spins):
            if melt_jc and idx == 0:
                t = self.mavuika_wait_cryo(t, 1.2)
            elif melt_jc and idx == 4:
                # Jump-cancel reset (C4 J C4, matching gdu.teams.standard) to re-sync with Cryo ticks for extra Melts.
                t = min(self.tl.fight, t + 0.43 * self.ts)
                t = self.mavuika_wait_cryo(t, 1.2)
            dt = tm['ca_interval_s'] * self.ts
            if t + dt > self.tl.fight:
                break
            hit_t = t + dt * 0.80
            self.tl.nightsoul_consume.setdefault(NAME, []).append(hit_t)
            self.push(hit_t, self.mavuika_bike_hit, 'Flamestrider Charged Spin',
                      self.mv(NAME, 'bike_ca') + extra_fs + extra_c2, spirit < 1e-9)
            t += dt
        if not melt_jc and t + tm['ca_final_s'] * self.ts <= self.tl.fight:
            hit_t = t + 0.28 * self.ts
            self.tl.nightsoul_consume.setdefault(NAME, []).append(hit_t)
            self.push(hit_t, self.mavuika_bike_hit, 'Flamestrider Finisher',
                      self.mv(NAME, 'bike_ca_final') + extra_fs + extra_c2, spirit < 1e-9)
            t += tm['ca_final_s'] * self.ts
        return t

    def mavuika_bike_hit(self, label, mv, outside_crucible):
        t = self.now
        if outside_crucible:
            self.mavuika_add_spirit(6.0, t)
        self.add_hit(t, NAME, label, TALENT, PYRO, 'na',
                     mv_atk=mv, extra={'attack_type': 'charged'}, apply_tag='mavuika_bike_ca')

    def mavuika_buffs(self, name, t, on_field):
        cfg = self.cfg[NAME]
        p = cfg['passives']
        c = cfg['constellations']
        cons = self.members[NAME].cons
        atk = 0.0
        if name == NAME:
            if t < self.mavuika_a1_until:
                atk += p['a1_atk_pct']
            if cons >= 1 and t < self.mavuika_c1_until:
                atk += c['c1_atk_pct']
        dmg = 0.0
        if on_field and self.mavuika_kiongozi_start <= t < self.mavuika_kiongozi_until:
            base_dmg = min(p['a4_dmg_cap'], p['a4_dmg_per_fs'] * self.mavuika_spirit_spent)
            if cons >= 4:
                dmg = base_dmg + c['c4_extra_dmg']
            else:
                decay = max(0.0, 1.0 - (t - self.mavuika_kiongozi_start) / p['a4_duration_s'])
                dmg = base_dmg * decay
        def_shred = (c['c2_ring_def_shred']
                     if cons >= 2 and (t < self.mavuika_ring_until or t < self.mavuika_scorching_until) else 0.0)
        c2_base_atk = c['c2_base_atk'] if (cons >= 2 and name == NAME and self.mavuika_in_nightsoul(t)) else 0.0
        return atk, dmg, def_shred, c2_base_atk
