"""Shenhe's support turn and Icy Quills for the shared engine, from the released and 7.4 beta (v7.3.52) kit data."""
from ..constants import ATTACK_TYPE, CRYO, HYDRO, NEUTRAL, TALENT


class ShenheActions:
    def shenhe_init(self):
        self.shenhe_quills = dict.fromkeys(self.names, 0)
        self.shenhe_quill_until = -float('inf')
        self.shenhe_burst_until = -float('inf')
        self.shenhe_burst_token = 0
        self.shenhe_shred = 0.
        self.shenhe_charge_returns = []
        self.shenhe_c4_stacks = 0
        self.shenhe_c4_until = -float('inf')

    def turn_shenhe(self, t, cycle):
        n = 'Shenhe'
        cfg = self.cfg[n]
        capacity = 2 if self.members[n].cons >= 1 else 1
        self.shenhe_charge_returns[:] = [ready for ready in self.shenhe_charge_returns if ready > t]
        if len(self.shenhe_charge_returns) == capacity:
            t = self.shenhe_charge_returns.pop(0)
        double = capacity == 2 and not self.shenhe_charge_returns
        t = self.shenhe_schedule_skill(t, 'tap' if double else 'hold')
        when = self.try_burst(n, t) if self.q_this_cycle(n, cycle) else None
        if when is not None:
            t = when + cfg['timings']['burst_s'] * self.ts
            self.push(when + cfg['timings']['burst_hit_s'] * self.ts, self.shenhe_burst)
        if double:
            t = self.shenhe_schedule_skill(t, 'hold')
        return t

    def shenhe_schedule_skill(self, t, mode):
        n = 'Shenhe'
        cfg = self.cfg[n]
        timing = cfg['timings']
        recharge_from = max(t, self.shenhe_charge_returns[-1]) if self.shenhe_charge_returns else t
        cd = cfg['skill'][mode]['cd']
        if 'Chongyun' in self.members:
            cd = self.chongyun_recovery(n, 'skill', t, cd)
        self.shenhe_charge_returns.append(recharge_from + cd)
        self.cast(n, 'skill', t)
        self.push(t + timing[f'{mode}_hit_s'] * self.ts, self.shenhe_skill, mode)
        return t + timing[f'{mode}_s'] * self.ts

    def shenhe_skill(self, mode):
        t = self.now
        n = 'Shenhe'
        cfg = self.cfg[n]
        c = cfg['constellations']
        entry = cfg['skill'][mode]
        cons = self.members[n].cons
        self.shenhe_quill_until = t + entry['duration']
        quota = entry['quota'] + (entry['c1_extra_quota'] if cons >= 1 else 0)
        self.shenhe_quills = dict.fromkeys(self.names, quota)
        stacks = self.shenhe_c4_stacks if t < self.shenhe_c4_until else 0
        self.shenhe_c4_stacks = 0
        extra = {'aura_units': entry['units'], 'common': c['c4_damage_per_stack'] * stacks}
        if stacks >= c['c4_crit_threshold']:
            extra['shenhe_c4_crit'] = c['c4_crit_rate']
        self.add_hit(t, n, f'Spring Spirit Summoning ({mode})', TALENT, CRYO, 'skill',
                     mv_atk=self.mv(n, f'skill_{mode}'), extra=extra, apply_tag='free')
        self.emit_particle(t, n, CRYO, entry['particles'])

    def shenhe_burst(self):
        t = self.now
        n = 'Shenhe'
        cfg = self.cfg[n]
        cons = self.members[n].cons
        self.add_hit(t, n, "Divine Maiden's Deliverance", TALENT, CRYO, 'burst', mv_atk=self.mv(n, 'burst'), apply_tag='free')
        duration = cfg['burst']['duration'] + (cfg['constellations']['c2_burst_extension_s'] if cons >= 2 else 0.)
        self.shenhe_burst_until = t + duration
        self.shenhe_burst_token += 1
        token = self.shenhe_burst_token
        levels = self.talent_levels(n) or {}
        shred = cfg['burst']['res_shred_by_level']
        level = max(1, int(levels.get('burst', 10)) + (3 if cons >= 5 else 0))
        self.shenhe_shred = shred[min(level, len(shred)) - 1]
        interval = cfg['burst']['tick_interval']
        pair_gap = cfg['timings']['burst_pair_gap_s']
        for pair in range(1, int(duration / interval) + 1):
            for offset in (-pair_gap, 0.):
                self.push(t + pair * interval + offset, self.shenhe_burst_tick, token, t)

    def shenhe_burst_tick(self, token, burst_t):
        if token != self.shenhe_burst_token:
            return
        self.add_hit(self.now, 'Shenhe', 'Talisman Spirit', TALENT, CRYO, 'burst',
                     mv_atk=self.mv('Shenhe', 'burst_tick'), extra={'shenhe_burst_snapshot': burst_t}, apply_tag='shenhe_burst_tick')

    def shenhe_buffs(self, t, name, element, on_field):
        cfg = self.cfg['Shenhe']
        p = cfg['passives']
        c = cfg['constellations']
        atk = p['grand_accord_atk'] if name == 'Shenhe' and t < self.grand_accord_until else 0.
        in_burst = element == CRYO and on_field and t < self.shenhe_burst_until
        dmg = p['a1_cryo_dmg'] if in_burst else 0.
        cd = c['c2_cryo_cd'] if in_burst and self.members['Shenhe'].cons >= 2 else 0.
        res = 0.
        if element in (CRYO, NEUTRAL) and t < self.shenhe_burst_until + cfg['burst']['shred_linger_s']:
            res = self.shenhe_shred
        return atk, dmg, cd, res

    def shenhe_on_hit(self, t, name, kind, element, group, row):
        if t >= self.shenhe_quill_until or kind != TALENT or group not in ('na', 'skill', 'burst'):
            return
        cfg = self.cfg['Shenhe']
        cons = self.members['Shenhe'].cons
        c = cfg['constellations']
        row['shenhe_dmg'] = c['c2_accord_damage'] if cons >= 2 and self.enlightenment_accord else cfg['passives']['a4_damage']
        is_plunge = group == 'na' and row['attack_type'] == ATTACK_TYPE['plunge']
        hydro_quill = (element == HYDRO and self.enlightenment_accord and self.enlightenment_alignments[name]
                       and not is_plunge)
        if element != CRYO and not hydro_quill:
            return
        # C6 (Formless Grace): Normal and Charged Attacks trigger Icy Quill without holding or spending one.
        free = cons >= 6 and group == 'na' and not is_plunge
        if not free:
            if self.shenhe_quills[name] <= 0:
                return
            self.shenhe_quills[name] -= 1
        row['shenhe_quill'] = self.mv('Shenhe', 'quill')
        if cons >= 6 and self.enlightenment_accord:
            row['shenhe_quill_cd'] = c['c6_quill_cd']
        if cons >= 4:
            stacks = self.shenhe_c4_stacks if t < self.shenhe_c4_until else 0
            self.shenhe_c4_stacks = min(c['c4_stack_cap'], stacks + 1)
            self.shenhe_c4_until = t + c['c4_stack_duration_s']
