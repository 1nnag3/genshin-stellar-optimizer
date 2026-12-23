"""On-field carries from outside the Stellar roster: Wriothesley, Cyno and the Cryo Traveler.

Wriothesley and Cyno use their 7.2 Radiance: Stellar-Conduct passives, and the Traveler uses Ever-Keen Frost on field. Kit values
are in data/unified/characters/{wriothesley,cyno,cmc}.json and timings in frames.json. Assumptions are listed in each JSON's notes.
"""
from __future__ import annotations
from ..constants import *
from ..data import frame


class CarryActions:
    def init_carries(self):
        self.tl.hp_changes = {}
        self.tl.hp_losses = {}
        self._cur = None
        self._hx = None
        # Wriothesley
        self.wr_hp = 1.0
        self.wr_cp_until = -1e9
        self.wr_stacks = 0
        self.wr_cost_last = -1e9
        self.wr_heal_last = -1e9
        self.wr_rebuke_last = -1e9
        self.wr_c1_rebuke = False
        self.wr_c1_last = -1e9
        self.wr_ext_used = False
        self.wr_after_luster = -1e9
        self.wr_after_n5 = -1e9
        self.wr_spd_until = -1e9
        self.wr_part_last = -1e9
        self.wr_surging_last = -1e9
        self.wr_cash = []
        # Cyno
        self.cy_path_until = -1e9
        self.cy_path_src = ''
        self.cy_path_start = -1e9
        self.cy_burst_start = -1e9
        self.cy_tick_used = -1e9
        self.cy_spd_until = -1e9
        self.cy_twr_until = -1e9
        self.cy_twr_stacks = {}
        self.cy_twr_last = {}
        self.cy_c2_times = []
        self.cy_jackal = []
        self.cy_jackal_given = 0
        self.cy_bolt_last = -1e9
        self.cy_c4_count = 0
        # Traveler on field
        self.cmc_crystal_last = -1e9
        # Foreign Permafrost (Extra Talent)
        self.cmc_blades = 0
        self.cmc_blade_last = -1e9
        self.cmc_fi_last = -1e9

    # ---- shared --------------------------------------------------------------------------------------------------------
    def carry_hit(self, t, name, label, kind, element, group, mv_atk=0.0, mv_em=0.0, tag=None, **hx):
        """add_hit with per-hit buffs (stellar, cr, cd, common) that apply only to this hit."""
        if t >= self.tl.fight:
            return None
        if t > self.now + 1e-9:
            self.push(t, self._carry_hit_now, t, name, label, kind, element, group, mv_atk, mv_em, tag, hx or None)
            return None
        return self._carry_hit_now(t, name, label, kind, element, group, mv_atk, mv_em, tag, hx or None)

    def _carry_hit_now(self, t, name, label, kind, element, group, mv_atk, mv_em, tag, hx):
        self._hx = hx
        try:
            return self.add_hit(t, name, label, kind, element, group, mv_atk=mv_atk, mv_em=mv_em, apply_tag=tag)
        finally:
            self._hx = None

    def hp_change(self, name, t, loss=True):
        self.tl.hp_changes.setdefault(name, []).append(t)
        if loss:
            self.tl.hp_losses.setdefault(name, []).append(t)

    def carry_buffs(self, name, t, element, on_field, ssc):
        """Additive snapshot terms from these carries' states, for whoever is hit-owner or buff holder at t."""
        d = dict(stellar=0., atk=0., em=0., cr=0., cd=0., common=0.)
        cur = self._cur
        if cur and cur[0] == name and self._hx:
            for k, v in self._hx.items():
                d[k] += v
        if name == 'Wriothesley':
            cfg = self.cfg[name]
            if t <= self.wr_cp_until:
                d['atk'] += cfg['passives']['a4_atk_per_stack'] * self.wr_stacks
            if cur and cur[0] == name and cur[2] == STELLAR:
                d['stellar'] += cfg['passives']['stellar_self_bonus']
        if 'Cyno' in self.members:
            cfg = self.cfg['Cyno']
            c = self.members['Cyno'].cons
            if name == 'Cyno' and t < self.cy_path_until:
                d['em'] += cfg['pathclearer']['em']
            if c >= 1 and on_field and t < self.cy_twr_until:
                d['em'] += cfg['constellations']['c1_twr_em']
                if c >= 2 and cur and cur[0] == name and cur[2] == STELLAR:
                    d['stellar'] += cfg['constellations']['c2_stellar_per_stack'] * self.cy_twr_stacks.get(name, 0)
            if name == 'Cyno' and c >= 2 and element == ELECTRO:
                recent = [x for x in self.cy_c2_times if t - x <= cfg['constellations']['c2_duration_s']]
                d['common'] += cfg['constellations']['c2_electro_per_stack'] * min(cfg['constellations']['c2_max_stacks'], len(recent))
        return d

    def carry_field_end(self, t):
        return min(t + self.plan.carry_field_s, self.tl.fight)

    # ---- Wriothesley -----------------------------------------------------------------------------------------------------
    def wr_spd(self, t):
        spd = 1.0
        if self.members['Wriothesley'].cons >= 4 and t < self.wr_spd_until:
            spd += self.cfg['Wriothesley']['constellations']['c4_atk_spd']
        if self.weapon.get('Wriothesley') == 'Cashflow Supervision':
            if sum(1 for x in self.wr_cash if t - x <= 4.0) >= 3:
                spd += .08
        return spd

    def wr_change_hp(self, t, delta):
        before = self.wr_hp
        self.wr_hp = min(1.0, self.wr_hp + delta)
        self.hp_change('Wriothesley', t, loss=delta < 0.)
        if not self.wr_cash or t - self.wr_cash[-1] >= .3 - 1e-9:
            self.wr_cash.append(t)
        if t <= self.wr_cp_until:
            self.wr_stacks = min(self.cfg['Wriothesley']['passives']['a4_max_stacks'], self.wr_stacks + 1)
        return before + delta - 1.0

    def wr_rebuke_ready(self, t):
        p = self.cfg['Wriothesley']['passives']
        if self.wr_c1_rebuke:
            return True
        if self.wr_hp >= p['a1_hp_threshold']:
            return False
        return self.pole.active(t) or t - self.wr_rebuke_last >= p['a1_rebuke_icd_s']

    def turn_wriothesley(self, t, cycle):
        n = 'Wriothesley'
        cfg = self.cfg[n]
        cons = self.members[n].cons
        end = self.carry_field_end(t)
        if self.cooldown_ready.get((n, 'skill'), -1e9) <= t:
            self.cast(n, 'skill', t)
            self.set_cd(n, 'skill', t, cfg['skill_cd'])
            self.wr_cp_until = t + cfg['skill']['duration_s']
            self.wr_stacks = 0
            self.wr_ext_used = False
            t += frame('wriothesley', 'skill_s') * self.ts
        q_late = cons >= 2
        if not q_late and self.q_this_cycle(n, cycle):
            when = self.try_burst(n, t)
            if when is not None:
                t = when
                self.push(t, self.wr_burst, t)
                t += frame('wriothesley', 'burst_s') * self.ts
        q_pending = q_late and self.q_this_cycle(n, cycle)
        nxt, hits, to_ca = frame('wriothesley', 'na_next_s'), frame('wriothesley', 'na_hit_s'), frame('wriothesley', 'na_to_ca_s')
        step = 0
        while t < end:
            self.drive(t)
            if q_pending and (self.wr_stacks >= 5 or t > self.wr_cp_until):
                q_pending = False
                when = self.try_burst(n, t, max_wait=0.)
                if when is not None:
                    t = when
                    self.push(t, self.wr_burst, t)
                    t += frame('wriothesley', 'burst_s') * self.ts
                    step = 0
                    continue
            spd = self.wr_spd(t) / self.ts
            for k, h in enumerate(hits[step]):
                self.push(t + h / spd, self.wr_na_hit, step, k)
            last = t + hits[step][-1] / spd
            if last >= self.tl.fight:
                break
            self.drive(last)
            if self.wr_rebuke_ready(last):
                t += to_ca[step] / spd
                self.push(t + frame('wriothesley', 'ca_hit_s') / spd, self.wr_ca)
                t += frame('wriothesley', 'ca_s') / spd
                step = 0
                self.drive(min(t, self.tl.fight - 1e-6))
            else:
                t += nxt[step] / spd
                step = (step + 1) % 5
        if q_pending and t < self.tl.fight:
            when = self.try_burst(n, t, max_wait=0.)
            if when is not None:
                t = when
                self.push(t, self.wr_burst, t)
                t += frame('wriothesley', 'burst_s') * self.ts
        return t

    def wr_na_hit(self, step, k):
        n = 'Wriothesley'
        t = self.now
        cfg = self.cfg[n]
        cons = self.members[n].cons
        p = cfg['passives']
        c = cfg['constellations']
        # Chilling Penalty enhances the fists only while HP is above 50%, and each enhanced hit costs HP.
        enhanced = t <= self.wr_cp_until and self.wr_hp > cfg['skill']['min_hp_for_cost']
        stellar = self.pole.active(t)
        base = self.mv(n, f'na_{step + 1}') * (self.mv(n, 'enhance') if enhanced else 1.)
        c6 = dict(cr=c['c6_cr'], cd=c['c6_cd']) if cons >= 6 and enhanced and stellar else {}
        if enhanced and stellar and step in (2, 4):
            full = cons >= 2 and self.wr_stacks >= 5
            ratio = (c['c2_ratio_n3'] if full else p['stellar_ratio_n3']) if step == 2 else (c['c2_ratio_n5'] if full else p['stellar_ratio_n5'])
            bonus = 0.
            if step == 4 and cons >= 1 and t <= self.wr_after_luster:
                bonus = c['c1_bonus']
                self.wr_after_luster = -1e9
            self.carry_hit(t, n, f'Enhanced N{step + 1} (Stellar)', STELLAR, CRYO, 'na', mv_atk=base * ratio, stellar=bonus, **c6)
            if step == 4 and cons >= 6:
                self.carry_hit(t + .05, n, 'C6 icicle', STELLAR, CRYO, 'na', mv_atk=base * c['c6_icicle_ratio'], **c6)
        else:
            self.carry_hit(t, n, f"{'Enhanced ' if enhanced else ''}N{step + 1}", TALENT, CRYO, 'na', mv_atk=base, tag='wr_na', **c6)
        if enhanced:
            sk = cfg['skill']
            if t - self.wr_cost_last >= sk['hp_cost_icd_s'] - 1e-9:
                self.wr_cost_last = t
                self.wr_change_hp(t, -sk['hp_cost'])
            if t - self.wr_part_last >= sk['particle_icd_s']:
                self.wr_part_last = t
                self.emit_particle(t, n, CRYO, 1.)
        if step == 4:
            if cons >= 1 and (enhanced or self.wr_hp < p['a1_hp_threshold']) and t - self.wr_c1_last >= c['c1_rebuke_icd_s']:
                self.wr_c1_last = t
                self.wr_c1_rebuke = True
            if cons >= 1 and enhanced and stellar:
                self.wr_after_n5 = t + c['c1_window_s']

    def wr_ca(self):
        n = 'Wriothesley'
        t = self.now
        cfg = self.cfg[n]
        cons = self.members[n].cons
        p = cfg['passives']
        c = cfg['constellations']
        stellar = self.pole.active(t)
        base = self.mv(n, 'ca')
        if stellar:
            full = cons >= 2 and self.wr_stacks >= 5
            ratio = c['c2_ratio_luster'] if full else p['stellar_ratio_luster']
            bonus = 0.
            if cons >= 1 and t <= self.wr_after_n5:
                bonus = c['c1_bonus']
                self.wr_after_n5 = -1e9
            c6 = dict(cr=c['c6_cr'], cd=c['c6_cd']) if cons >= 6 else {}
            self.carry_hit(t, n, 'Luster: Vaulting Fist', STELLAR, CRYO, 'na', mv_atk=base * ratio, stellar=bonus, **c6)
            if cons >= 6:
                self.carry_hit(t + .05, n, 'C6 icicle', STELLAR, CRYO, 'na', mv_atk=base * c['c6_icicle_ratio'], **c6)
            if cons >= 1:
                self.wr_after_luster = t + c['c1_window_s']
            heal_ok = t - self.wr_heal_last >= p['stellar_heal_icd_s'] - 1e-9
        else:
            bonus = 2.0 if cons >= 1 else p['a1_dmg_bonus']
            c6 = dict(cr=c['c6_cr'], cd=c['c6_cd']) if cons >= 6 else {}
            self.carry_hit(t, n, 'Rebuke: Vaulting Fist', TALENT, CRYO, 'na', mv_atk=base, tag='wr_ca', common=bonus, **c6)
            if cons >= 6:
                self.carry_hit(t + .05, n, 'C6 icicle', TALENT, CRYO, 'na', mv_atk=base, common=bonus, **c6)
            heal_ok = True
        if heal_ok:
            self.wr_heal_last = t
            over = self.wr_change_hp(t, c['c4_heal'] if cons >= 4 else p['a1_heal'])
            if cons >= 4 and over > 0:
                self.wr_spd_until = t + c['c4_duration_s']
        if cons >= 1 and t <= self.wr_cp_until and not self.wr_ext_used:
            self.wr_ext_used = True
            self.wr_cp_until += c['c1_extend_s']
        self.wr_rebuke_last = t
        self.wr_c1_rebuke = False

    def wr_burst(self, t):
        n = 'Wriothesley'
        cfg = self.cfg[n]
        cons = self.members[n].cons
        bonus = cfg['constellations']['c2_burst_per_stack'] * self.wr_stacks if cons >= 2 else 0.
        first, gap = frame('wriothesley', 'burst_first_hit_s'), frame('wriothesley', 'burst_gap_s')
        for k in range(cfg['burst_hits']):
            self.push(t + (first + gap * k) * self.ts, self.wr_burst_hit, 'Darkgold Wolfbite', self.mv(n, 'burst'), bonus)
        if t - self.wr_surging_last >= cfg['surging_cd_s']:
            self.wr_surging_last = t
            self.push(t + (first + gap * 5 + .4) * self.ts, self.wr_burst_hit, 'Surging Blade', self.mv(n, 'surging'), bonus)

    def wr_burst_hit(self, label, mv, bonus):
        self.carry_hit(self.now, 'Wriothesley', label, TALENT, CRYO, 'burst', mv_atk=mv, tag='wr_q', common=bonus)

    # ---- Cyno ------------------------------------------------------------------------------------------------------------
    def cy_in_path(self, t):
        return t < self.cy_path_until

    def cy_endseer(self, t):
        if not self.cy_in_path(t):
            return False
        k = int((t - self.cy_path_start) // self.cfg['Cyno']['pathclearer']['endseer_interval_s'])
        tick = self.cy_path_start + k * self.cfg['Cyno']['pathclearer']['endseer_interval_s']
        return k >= 1 and tick > self.cy_tick_used

    def cy_next_tick(self, t):
        i = self.cfg['Cyno']['pathclearer']['endseer_interval_s']
        return self.cy_path_start + (int((t - self.cy_path_start) // i) + 1) * i

    def cy_enter(self, t, src):
        cfg = self.cfg['Cyno']
        c = self.members['Cyno'].cons
        dur = cfg['pathclearer']['burst_s' if src == 'burst' else 'skill_s']
        self.cy_path_src = src
        self.cy_path_start = t
        self.cy_path_until = t + dur
        self.cy_tick_used = t
        if src == 'burst':
            self.cy_burst_start = t
            self.cy_c4_count = 0
            self.cy_jackal_given = 0
            self.cy_jackal = []
            if c >= 1:
                self.cy_spd_until = t + cfg['constellations']['c1_duration_s']
            if c >= 6:
                self.cy_add_jackal(t)
        if c >= 1 and self.pole.active(t):
            self.cy_twr_until = self.cy_path_until
            self.cy_twr_stacks = {}
            self.cy_twr_last = {}

    def cy_add_jackal(self, t):
        c = self.cfg['Cyno']['constellations']
        add = min(c['c6_stacks'], c['c6_max'] - self.cy_jackal_given)
        self.cy_jackal_given += add
        self.cy_jackal += [t + c['c6_duration_s']] * add

    def turn_cyno(self, t, cycle):
        n = 'Cyno'
        cfg = self.cfg[n]
        end = self.carry_field_end(t)
        if self.q_this_cycle(n, cycle):
            when = self.try_burst(n, t)
            if when is not None:
                t = when
                self.cy_enter(t, 'burst')
                t += frame('cyno', 'burst_s') * self.ts
        nxt, hits = frame('cyno', 'na_next_s'), frame('cyno', 'na_hit_s')
        step = 0
        while t < end:
            self.drive(t)
            ready = self.cooldown_ready.get((n, 'skill'), -1e9) <= t
            if not self.cy_in_path(t):
                if not ready:
                    break
                self.cast(n, 'skill', t)
                self.set_cd(n, 'skill', t, cfg['skill_cd'])
                self.push(t + frame('cyno', 'skill_hit_s') * self.ts, self.cy_secret_rite)
                self.cy_enter(t, 'skill')
                t += frame('cyno', 'skill_s') * self.ts
                step = 0
                continue
            if ready:
                wait = self.plan.cyno_wait_endseer and not self.cy_endseer(t) and self.cy_next_tick(t) < min(self.cy_path_until, t + 1.5)
                if not wait:
                    self.cast(n, 'skill', t)
                    self.set_cd(n, 'skill', t, cfg['pathclearer']['rite_cd_s'])
                    judication = self.cy_endseer(t)
                    if judication:
                        self.cy_tick_used = t
                    self.push(t + frame('cyno', 'rite_hit_s') * self.ts, self.cy_rite, judication)
                    if self.cy_path_src == 'burst':
                        cap = self.cy_burst_start + cfg['pathclearer']['max_s']
                        self.cy_path_until = min(cap, self.cy_path_until + cfg['pathclearer']['extend_s'])
                        if self.cy_twr_until > t:
                            self.cy_twr_until = self.cy_path_until
                    t += frame('cyno', 'rite_s') * self.ts
                    step = 0
                    continue
            spd = (1. + (cfg['constellations']['c1_atk_spd'] if t < self.cy_spd_until else 0.)) / self.ts
            for k, h in enumerate(hits[step]):
                self.push(t + h / spd, self.cy_na_hit, step)
            t += nxt[step] / spd
            step = (step + 1) % 5
        # Pathclearer ends when Cyno leaves; Together We Rise passes to the next character for what was left.
        self.cy_path_until = min(self.cy_path_until, t)
        return t

    def cy_secret_rite(self):
        t = self.now
        self.carry_hit(t, 'Cyno', 'Secret Rite', TALENT, ELECTRO, 'skill', mv_atk=self.mv('Cyno', 'skill'), tag='free')
        self.emit_particle(t, 'Cyno', ELECTRO, self.cfg['Cyno']['particles']['skill'])

    def cy_rite(self, judication):
        n = 'Cyno'
        t = self.now
        cfg = self.cfg[n]
        p = cfg['passives']
        self.carry_hit(t, n, 'Mortuary Rite', TALENT, ELECTRO, 'skill', mv_atk=self.mv(n, 'rite'), tag='free', common=p['a1_rite_bonus'] if judication else 0.)
        self.emit_particle(t, n, ELECTRO, cfg['particles']['rite'])
        if judication:
            if self.members[n].cons >= 1:
                self.cy_spd_until = t + cfg['constellations']['c1_duration_s']
            if self.members[n].cons >= 6:
                self.cy_add_jackal(t)
            for k in range(p['bolts']):
                self.push(t + frame('cyno', 'bolt_delay_s') * self.ts + .1 * k, self.cy_bolt, 'Duststalker Bolt')

    def cy_bolt(self, label):
        n = 'Cyno'
        t = self.now
        p = self.cfg[n]['passives']
        if self.pole.active(t):
            self.carry_hit(t, n, label + ' - Starsame', STELLAR, ELECTRO, 'skill', mv_atk=p['starsame_atk'], mv_em=p['starsame_em'])
        else:
            self.carry_hit(t, n, label, TALENT, ELECTRO, 'skill', mv_atk=p['bolt_atk'], mv_em=p['bolt_em'], tag='cy_bolt')

    def cy_na_hit(self, step):
        n = 'Cyno'
        t = self.now
        cfg = self.cfg[n]
        c = self.members[n].cons
        cc = cfg['constellations']
        if not self.cy_in_path(t):
            return
        self.carry_hit(t, n, f'Pathclearer N{step + 1}', TALENT, ELECTRO, 'na', mv_atk=self.mv(n, f'pna_{step + 1}'), mv_em=cfg['passives']['a4_na_em'], tag='cy_na')
        if c >= 2:
            if not self.cy_c2_times or t - self.cy_c2_times[-1] >= .1 - 1e-9:
                self.cy_c2_times.append(t)
            if t < self.cy_twr_until and t - self.cy_twr_last.get(n, -1e9) >= .1 - 1e-9:
                self.cy_twr_last[n] = t
                self.cy_twr_stacks[n] = min(cc['c2_max_stacks'], self.cy_twr_stacks.get(n, 0) + 1)
        if c >= 6 and self.cy_path_src == 'burst':
            self.cy_jackal = [x for x in self.cy_jackal if x > t]
            if self.cy_jackal and t - self.cy_bolt_last >= cc['c6_icd_s'] - 1e-9:
                self.cy_jackal.pop(0)
                self.cy_bolt_last = t
                if t < self.cy_twr_until and self.pole.active(t):
                    p = cfg['passives']
                    self.carry_hit(t + .05, n, 'C6 Bolt - Starsame', STELLAR, ELECTRO, 'skill', mv_atk=p['starsame_atk'], mv_em=p['starsame_em'])
                else:
                    self.push(t + .05, self.cy_bolt, 'C6 Bolt')

    def cy_on_trigger(self, t, name):
        """C4: Stellar-Conduct triggered by Cyno in Burst Pathclearer restores 3 Energy to the others, five times per Burst."""
        if name != 'Cyno' or self.members['Cyno'].cons < 4 or self.cy_path_src != 'burst' or not self.cy_in_path(t):
            return
        cc = self.cfg['Cyno']['constellations']
        if self.cy_c4_count >= cc['c4_times']:
            return
        self.cy_c4_count += 1
        for o in self.names:
            if o != 'Cyno':
                self.add_flat(t, o, cc['c4_energy'], 'Cyno C4')

    # ---- Cryo Traveler on field --------------------------------------------------------------------------------------------
    def turn_cmc_field(self, t, cycle):
        n = 'CMC'
        end = self.carry_field_end(t)
        if self.cooldown_ready.get((n, 'skill'), -1e9) <= t:
            self.cast(n, 'skill', t)
            self.set_cd(n, 'skill', t, 15.)
            self.push(t, self.cmc_skill)
            t += .65 * self.ts
        if not self.plan.cmc_q_end and self.q_this_cycle(n, cycle):
            when = self.try_burst(n, t)
            if when is not None:
                t = when
                self.push(t, self.cmc_burst)
                t += .95 * self.ts
        nxt, hits = frame('cmc_field', 'na_next_s'), frame('cmc_field', 'na_hit_s')
        step = 0
        has_xianyun = 'Xianyun' in self.members
        if has_xianyun:
            self.drive(t - 1e-9)
        if has_xianyun and self.xianyun_assistance > 0 and t < self.xianyun_burst_until:
            plunge_s = frame('cmc_field', 'plunge_s') * self.ts
            plunge_hit_s = frame('cmc_field', 'plunge_hit_s') * self.ts
            while t < end and t < self.tl.fight:
                self.drive(t - 1e-9)
                if not (self.xianyun_assistance > 0 and t < self.xianyun_burst_until):
                    break
                if t + plunge_hit_s >= end:
                    break
                self.push(t + plunge_hit_s, self.cmc_plunge_hit)
                t += plunge_s
        if self.plan.cmc_combo == 'n1ca':
            # N1 > Charged Attack, repeated. Each Charged Attack hit also gets Ever-Keen Frost's flat damage and can fire a crystal.
            while t < end:
                self.drive(t)
                self.push(t + hits[0] * self.ts, self.cmc_na_hit, 0)
                ca = t + frame('cmc_field', 'n1_to_ca_s') * self.ts
                self.drive(ca)
                if self.cmc_freezing_ice_ready(ca):
                    # Foreign Permafrost: at 3 Ice-Condensed Blades this Charged Attack becomes Freezing Ice (once per 15 s).
                    # Before 2026-11-13 the on-field turn never used it; only the support turn did.
                    self.cmc_freezing_ice(ca)
                else:
                    for k, h in enumerate(frame('cmc_field', 'ca_hit_s')):
                        self.push(ca + h * self.ts, self.cmc_ca_hit, k)
                t = ca + frame('cmc_field', 'ca_to_n1_s') * self.ts
            nxt = ()
        while nxt and t < end:
            self.drive(t)
            if step > 0 and self.cmc_freezing_ice_ready(t):
                # Freezing Ice is a Charged Attack, cast out of the Normal Attack chain when ready; the chain restarts after it.
                self.cmc_freezing_ice(t)
                t += frame('cmc_field', 'ca_to_n1_s') * self.ts
                step = 0
                continue
            self.push(t + hits[step] * self.ts, self.cmc_na_hit, step)
            t += nxt[step] * self.ts
            step = (step + 1) % 5
        if self.plan.cmc_q_end and self.q_this_cycle(n, cycle) and t < self.tl.fight:
            when = self.try_burst(n, t, max_wait=0.)
            if when is not None:
                t = when
                self.push(t, self.cmc_burst)
                t += .95 * self.ts
        return t

    def cmc_na_hit(self, step):
        n = 'CMC'
        t = self.now
        mv = frame('cmc_field', 'na')[step]
        conduct = self.pole.active(t) and t <= self.cmc_star_until
        if conduct:
            # Ever-Keen Frost: Cryo, plus 80% of ATK as flat damage. The star fires a crystal on hit, once per 0.2s.
            self.carry_hit(t, n, f'N{step + 1}', TALENT, CRYO, 'na', mv_atk=mv + frame('cmc_field', 'a1_flat_atk'), tag='cmc_na')
            if t - self.cmc_crystal_last >= frame('cmc_field', 'crystal_icd_s') - 1e-9:
                self.cmc_crystal_last = t
                self.push(t + .05, self.cmc_coord_crystal)
        else:
            # Physical outside Radiance. The engine has no Physical element, so it is scored as Cryo that applies nothing.
            self.carry_hit(t, n, f'N{step + 1} (physical)', TALENT, NEUTRAL, 'na', mv_atk=mv)

    def cmc_ca_hit(self, k):
        n = 'CMC'
        t = self.now
        mv = frame('cmc_field', 'ca')[k]
        if self.pole.active(t) and t <= self.cmc_star_until:
            self.carry_hit(t, n, f'Charged Attack {k + 1}', TALENT, CRYO, 'na', mv_atk=mv + frame('cmc_field', 'a1_flat_atk'), tag='cmc_na')
            if t - self.cmc_crystal_last >= frame('cmc_field', 'crystal_icd_s') - 1e-9:
                self.cmc_crystal_last = t
                self.push(t + .05, self.cmc_coord_crystal)
        else:
            self.carry_hit(t, n, f'Charged Attack {k + 1} (physical)', TALENT, NEUTRAL, 'na', mv_atk=mv)

    def cmc_plunge_hit(self):
        n = 'CMC'
        t = self.now
        mv = frame('cmc_field', 'plunge_high')
        if self.pole.active(t) and t <= self.cmc_star_until:
            self.add_hit(t, n, 'High Plunge', TALENT, CRYO, 'na', mv_atk=mv + frame('cmc_field', 'a1_flat_atk'),
                         extra={'attack_type': 'plunge'}, apply_tag='free')
            if t - self.cmc_crystal_last >= frame('cmc_field', 'crystal_icd_s') - 1e-9:
                self.cmc_crystal_last = t
                self.push(t + .05, self.cmc_coord_crystal)
        else:
            self.add_hit(t, n, 'High Plunge', TALENT, NEUTRAL, 'na', mv_atk=mv, extra={'attack_type': 'plunge'})

    def cmc_coord_crystal(self):
        t = self.now
        self.cmc_frost = min(8, self.cmc_frost + 1)
        self.cmc_em_until = t + 5.
        self.add_hit(t, 'CMC', 'Ice crystal (coordinated)', TALENT, CRYO, 'skill', mv_atk=self.mv('CMC', 'crystal'), apply_tag='cmc_crystal')

    # ---- Foreign Permafrost (Extra Talent, unlocked by elemental resonances) ------------------------------------------------
    # In-game text (user screenshot, 2026-11-09): when nearby party members deal Stellar-Conduct or Stellar Swirl reaction DMG,
    # the Traveler gains 1 Ice-Condensed Blade (max 1 per 2 s, max 3). A Charged Attack at 3 stacks consumes them for
    # Charged Attack: Freezing Ice, once per 15 s: Cryo DMG raised by 140% of ATK, +2 Frostglow, and Ever-Keen Frost's bonus
    # doesn't apply. In Radiance: Stellar Glimmer it deals Stellar Glimmer reaction DMG. Assumed: it keeps the two Charged
    # Attack multipliers (110.5% and 142.8%) and each hit gets the +140% ATK, which matches the user's calculator screenshot.
    def cmc_blade_gain(self, t):
        if t - self.cmc_blade_last >= 2.0 - 1e-9:
            self.cmc_blade_last = t
            self.cmc_blades = min(3, self.cmc_blades + 1)

    def cmc_freezing_ice_ready(self, t):
        return self.plan.cmc_freezing_ice and self.cmc_blades >= 3 and t - self.cmc_fi_last >= 15.0 - 1e-9

    def cmc_freezing_ice(self, t):
        """Casts Freezing Ice at t and returns when the next action can start (Charged Attack into Burst)."""
        self.cmc_blades = 0
        self.cmc_fi_last = t
        for k, h in enumerate(frame('cmc_field', 'ca_hit_s')):
            self.push(t + h * self.ts, self.cmc_fi_hit, k)
        return t + frame('cmc_field', 'ca_to_burst_s') * self.ts

    def cmc_fi_hit(self, k):
        t = self.now
        mv = frame('cmc_field', 'ca')[k] + 1.4
        if self.radiance(t):
            self.add_hit(t, 'CMC', f'Freezing Ice {k + 1}', STELLAR, CRYO, 'na', mv_atk=mv)
        else:
            self.add_hit(t, 'CMC', f'Freezing Ice {k + 1}', TALENT, CRYO, 'na', mv_atk=mv, apply_tag='cmc_na')
        if k == 0:
            self.cmc_frost = min(8, self.cmc_frost + 2)
