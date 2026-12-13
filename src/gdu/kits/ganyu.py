"""Ganyu's Frostflake Arrows, Ice Lotuses and single-target Celestial Shower in the 7.4 beta."""
from ..constants import CRYO, NEUTRAL, TALENT


class GanyuActions:
    def ganyu_init(self):
        self.ganyu_skill_returns = []
        self.ganyu_lotuses = {}
        self.ganyu_codex = 0
        self.ganyu_a1_until = -float('inf')
        self.ganyu_res_until = -float('inf')
        self.ganyu_c2_until = -float('inf')
        self.ganyu_instant_until = -float('inf')
        self.ganyu_burst_start = -float('inf')
        self.ganyu_burst_until = -float('inf')
        self._ganyu_arrow_c6 = False
        self._ganyu_burst_snap_override = None

    def turn_ganyu(self, t, cycle):
        name = 'Ganyu'
        cfg = self.cfg[name]
        timing = cfg['timings']
        cons = self.members[name].cons
        slot_count = 1 + int(self.enlightenment_accord) * cfg['passives']['accord_charges']
        if cons >= 2:
            slot_count += cfg['constellations']['c2_extra_charges']
        t = self.ganyu_schedule_skill(t, slot_count, wait=True)
        when = self.try_burst(name, t) if self.q_this_cycle(name, cycle) else None
        if when is not None:
            snap_t = when + timing.get('burst_snapshot_s', timing['burst_s']) * self.ts
            first_hit = when + timing['burst_first_hit_s'] * self.ts
            self.push(snap_t, self.ganyu_burst, first_hit)
            t = when + timing['burst_s'] * self.ts
        carrier = self.plan.carry_mode == name
        if not carrier and cons < 6:
            return t
        end = t + (self.plan.carry_field_s if carrier else timing['instant_shot_s'] * self.ts)
        need_skill = False
        while t < end and t < self.tl.fight:
            if need_skill:
                t = self.ganyu_schedule_skill(t, slot_count)
            self.drive(t)
            instant = t < self.ganyu_instant_until
            duration = timing['instant_shot_s' if instant else 'charged_s'] * self.ts
            if t + duration > end + 1e-9:
                break
            release = t + duration - timing['release_recovery_s'] * self.ts
            self.cast(name, 'charged', release)
            self.push(release, self.ganyu_arrow)
            t += duration
            need_skill = True
        return t

    def ganyu_schedule_skill(self, t, slot_count, wait=False):
        cfg = self.cfg['Ganyu']
        self.ganyu_skill_returns[:] = [ready for ready in self.ganyu_skill_returns if ready > t]
        if len(self.ganyu_skill_returns) == slot_count:
            if not wait:
                return t
            t = self.ganyu_skill_returns.pop(0)
        recharge_from = self.ganyu_skill_returns[-1] if self.ganyu_skill_returns else t
        cooldown = cfg['skill_cd']
        if 'Chongyun' in self.members:
            cooldown = self.chongyun_recovery('Ganyu', 'skill', t, cooldown)
        self.ganyu_skill_returns.append(recharge_from + cooldown)
        self.cast('Ganyu', 'skill', t)
        self.push(t + cfg['timings']['skill_hit_s'] * self.ts, self.ganyu_skill)
        return t + cfg['timings']['skill_s'] * self.ts

    def ganyu_skill(self):
        t = self.now
        cfg = self.cfg['Ganyu']
        cons = self.members['Ganyu'].cons
        c = cfg['constellations']
        if cons >= 6:
            self.ganyu_instant_until = t + c['c6_instant_shot_s']
        if self.enlightenment_accord:
            if cons >= 2:
                self.ganyu_c2_until = t + c['c2_accord_atk_s']
            if self.has_two_cryo:
                cap = c['c2_codex_cap'] if cons >= 2 else cfg['passives']['codex_cap']
                self.ganyu_codex = min(cap, self.ganyu_codex + 1)
        self.ganyu_skill_hit('Trail of the Qilin')
        expiry = t + cfg['skill']['lotus_s']
        self.ganyu_lotuses[expiry] = True
        self.push(expiry, self.ganyu_lotus_expire, expiry)

    def ganyu_skill_hit(self, label):
        cfg = self.cfg['Ganyu']
        self.add_hit(self.now, 'Ganyu', label, TALENT, CRYO, 'skill',
                     mv_atk=self.mv('Ganyu', 'skill'), apply_tag='free')
        self.emit_particle(self.now, 'Ganyu', CRYO, cfg['skill']['particles_per_hit'])

    def ganyu_lotus_expire(self, expiry):
        if self.ganyu_lotuses.pop(expiry, False):
            self.ganyu_skill_hit('Ice Lotus')

    def ganyu_arrow(self):
        t = self.now
        n = 'Ganyu'
        cfg = self.cfg[n]
        c = cfg['constellations']
        p = cfg['passives']
        cons = self.members[n].cons
        c6 = self.enlightenment_accord and t < self.ganyu_instant_until
        self._ganyu_arrow_c6 = c6
        self.add_hit(t, n, 'Frostflake Arrow', TALENT, CRYO, 'na', mv_atk=self.mv(n, 'arrow'),
                     extra={'attack_type': 'charged'}, apply_tag='free')
        self._ganyu_arrow_c6 = False
        if cons >= 1:
            self.ganyu_res_until = t + c['c1_res_s']
            self.add_flat(t, n, c['c1_energy'], 'Ganyu C1')
        a1 = t < self.ganyu_a1_until
        self.ganyu_a1_until = t + p['a1_duration_s']
        self.ganyu_instant_until = -float('inf')
        multiplier = 1.0
        if self.enlightenment_accord and not self.has_two_cryo and self.ganyu_lotuses:
            self.ganyu_lotuses.pop(next(iter(self.ganyu_lotuses)))
            multiplier = p['lotus_bloom_mult']
        bloom = t + cfg['timings']['bloom_delay_s'] * self.ts
        self.push(bloom, self.ganyu_bloom, 'Frostflake Bloom', multiplier, a1, c6)
        if self.ganyu_codex > 0:
            self.ganyu_codex -= 1
            delay = cfg['timings']['codex_bloom_delay_s'] * self.ts
            self.push(bloom + delay, self.ganyu_bloom, 'Sagefrost Codex', p['codex_bloom_mult'], a1, False)

    def ganyu_bloom(self, label, mult, a1, c6):
        t = self.now
        n = 'Ganyu'
        cfg = self.cfg[n]
        c = cfg['constellations']
        self._ganyu_bloom_a1 = a1
        self._ganyu_bloom_c6 = c6
        dmg = c['c1_burst_bloom_dmg'] if self.members[n].cons >= 1 and t < self.ganyu_burst_until else 0.
        self.add_hit(t, n, label, TALENT, CRYO, 'na', mv_atk=self.mv(n, 'bloom'), mult=mult,
                     extra={'attack_type': 'charged', 'common': dmg},
                     apply_tag='ganyu_codex' if label == 'Sagefrost Codex' else 'free')

    def ganyu_burst(self, first_hit=None):
        t = self.now
        n = 'Ganyu'
        b = self.cfg[n]['burst']
        giant = not self.has_two_cryo
        interval = b['giant_interval_s' if giant else 'normal_interval_s']
        first = t if first_hit is None else first_hit
        # Snapshot Ganyu's on-field stats before she swaps out; Burst field/A4/C4 start at snapshot time.
        self.ganyu_burst_start = t
        self.ganyu_burst_until = t + b['duration_s']
        snap = self.snapshot(n, t, CRYO, record_sources=True)
        for i in range(int(b['duration_s'] / interval)):
            elapsed = i * interval
            ramp = 0. if giant else b['ramp_bonus_per_step'] * int(elapsed / b['ramp_interval_s'])
            self.push(first + elapsed, self.ganyu_shard, t, giant, ramp, snap if i == 0 else None)

    def ganyu_shard(self, burst_start, giant, ramp, snap_override=None):
        if burst_start != self.ganyu_burst_start:
            return
        label, key = ('Giant Ice Shard', 'giant_shard') if giant else ('Ice Shard', 'shard')
        self._ganyu_burst_snap_override = snap_override
        try:
            self.add_hit(self.now, 'Ganyu', label, TALENT, CRYO, 'burst', mv_atk=self.mv('Ganyu', key),
                         extra={'ganyu_burst_snapshot': burst_start, 'ganyu_burst_ramp': ramp}, apply_tag='ganyu_shard')
        finally:
            self._ganyu_burst_snap_override = None

    def ganyu_buffs(self, name, t, element, on_field):
        cfg = self.cfg['Ganyu']
        p, c = cfg['passives'], cfg['constellations']
        atk = c['c2_accord_atk'] if name == 'Ganyu' and t < self.ganyu_c2_until else 0.
        cd = p['grand_accord_cd'] if name == 'Ganyu' and t < self.grand_accord_until else 0.
        res = c['c1_res'] if element == CRYO and t < self.ganyu_res_until else 0.
        dmg, cr = 0., 0.
        if t < self.ganyu_burst_until:
            if element == CRYO:
                dmg += p['a4_cryo_dmg']
            if element != NEUTRAL and self.enlightenment_accord and self.enlightenment_alignments[name]:
                dmg += p['a4_enlightened_elemental_dmg']
        current = getattr(self, '_cur', None)
        if name == 'Ganyu' and current and current[0] == name:
            label = current[1]
            if label == 'Frostflake Arrow':
                if t < self.ganyu_a1_until:
                    cr += p['a1_cr']
                if self._ganyu_arrow_c6:
                    cd += c['c6_bloom_cd']
            if label in ('Frostflake Bloom', 'Sagefrost Codex'):
                if self._ganyu_bloom_a1:
                    cr += p['a1_cr']
                if self._ganyu_bloom_c6:
                    cd += c['c6_bloom_cd']
        return atk, dmg, cd, res, cr

    def ganyu_vulnerability(self, t):
        c = self.cfg['Ganyu']['constellations']
        if self.members['Ganyu'].cons < 4 or not self.ganyu_burst_start <= t < self.ganyu_burst_until + c['c4_linger_s']:
            return 0.
        elapsed = min(t, self.ganyu_burst_until) - self.ganyu_burst_start
        stacks = int(elapsed / c['c4_step_s'])
        return min(c['c4_vulnerability_cap'], c['c4_initial_vulnerability'] + c['c4_vulnerability_step'] * stacks)
