"""Qingping's Game Board, stone generation, Capture and Enlightenment effects."""
from ..constants import CRYO, STELLAR, TALENT


class QingpingActions:
    def qingping_init(self):
        self.qingping_board_until = -1.
        self.qingping_board_token = 0
        self.qingping_whites = 0
        self.qingping_black = False
        self.qingping_captures = 0
        self.qingping_a4_ready = False
        self.qingping_a1_drops = 0

    def turn_qingping(self, t, cycle):
        n = 'Qingping'
        cfg = self.cfg[n]
        timing = cfg['timings']
        t = self.wait_ready(n, 'skill', t)
        self.cast(n, 'skill', t)
        self.set_cd(n, 'skill', t, cfg['skill_cd'])
        self.push(t + timing['skill_hit_s'] * self.ts, self.qingping_skill)
        t += timing['skill_s'] * self.ts
        when = self.try_burst(n, t) if self.q_this_cycle(n, cycle) else None
        if when is not None:
            self.qingping_a4_ready = True
            self.push(when + timing['burst_hit_s'] * self.ts, self.qingping_burst)
            t = when + timing['burst_s'] * self.ts
        return t

    def qingping_skill(self):
        n = 'Qingping'
        t = self.now
        cfg = self.cfg[n]
        skill = cfg['skill']
        cons = cfg['constellations']
        c = self.members[n].cons
        self.qingping_board_until = t + skill['board_s'] + (cons['c1_board_extension_s'] if c >= 1 else 0.)
        self.qingping_board_token += 1
        self.qingping_whites = 0
        self.qingping_black = True
        self.qingping_captures = 0
        self.qingping_a1_drops = 0
        self.add_hit(t, n, 'Skill', TALENT, CRYO, 'skill', mv_atk=self.mv(n, 'skill'), apply_tag='free')
        self.emit_particle(t, n, CRYO, skill['skill_particles'])
        if c >= 1:
            self.push(t + cons['c1_white_stone_interval_s'], self.qingping_c1_stone, self.qingping_board_token)

    def qingping_burst(self):
        n = 'Qingping'
        self.add_hit(self.now, n, 'Burst', TALENT, CRYO, 'burst', mv_atk=self.mv(n, 'burst'), apply_tag='free')
        self.qingping_drop_stones(self.cfg[n]['skill']['burst_white_stones'])

    def qingping_c1_stone(self, token):
        t = self.now
        if token != self.qingping_board_token or t >= self.qingping_board_until:
            return
        self.qingping_drop_stones(1)
        interval = self.cfg['Qingping']['constellations']['c1_white_stone_interval_s']
        self.push(t + interval, self.qingping_c1_stone, token)

    def qingping_on_hit(self, t, name, label, kind):
        if t >= self.qingping_board_until or kind not in (TALENT, STELLAR):
            return
        n = 'Qingping'
        if name == n and label == 'Capture':
            return
        skill = self.cfg[n]['skill']
        on_field = self.owner_on_field(name, t)
        interval = skill['active_interval_s'] if on_field else skill['off_field_interval_s']
        if self.proc_ready(n, ('white stone', on_field), interval - 1e-9, t):
            self.qingping_drop_stones(1)

    def qingping_drop_stones(self, count):
        t = self.now
        if t >= self.qingping_board_until:
            return
        n = 'Qingping'
        cfg = self.cfg[n]
        c = self.members[n].cons
        cons = cfg['constellations']
        if c >= 4 and self.proc_ready(n, 'Qingping C4', cons['c4_cooldown_s'] - 1e-9, t):
            self.add_flat(t, n, cons['c4_energy'], 'Qingping C4')
        cost = cfg['skill']['white_stones_per_capture']
        # Apply each stone in order so a Capture within a multi-stone drop only sees buffs already granted.
        for _ in range(count):
            self.qingping_a1_drops += 1
            self.qingping_whites += 1
            if self.qingping_whites < cost:
                continue
            self.qingping_whites -= cost
            self.qingping_captures += 1
            mv = self.mv(n, 'capture')
            if self.qingping_black:
                mv += self.mv(n, 'black_stone')
                self.qingping_black = False
            if self.qingping_a4_ready:
                mv += cfg['passives']['a4_atk_ratio']
                self.qingping_a4_ready = False
            self.add_hit(t, n, 'Capture', TALENT, CRYO, 'skill', mv_atk=mv, apply_tag='qingping_capture')

    def qingping_foresight(self, name, t):
        """Expected per-category A1 bonus, using symmetry of the three uniformly selected stats."""
        if t >= self.qingping_board_until or self.qingping_a1_drops == 0:
            return 0.
        n = 'Qingping'
        p = self.cfg[n]['passives']
        if name == n:
            share = 1.
        elif t < self.grand_accord_until and self.enlightenment_alignments[name]:
            share = p['grand_accord_share']
        else:
            return 0.
        cap = p['accord_stack_cap'] if self.enlightenment_accord else p['a1_stack_cap']
        rate = p['a1_bonus_per_stack']
        if self.members[n].cons >= 6:
            rate *= self.cfg[n]['constellations']['c6_a1_multiplier']
        return min(self.qingping_a1_drops / 3., cap) * rate * share

    def qingping_c2_damage(self, name, t):
        if name != 'Qingping' or t >= self.qingping_board_until or self.members[name].cons < 2:
            return 0.
        c = self.cfg[name]['constellations']
        return min(self.qingping_captures, c['c2_max_stacks']) * c['c2_dmg_per_capture']
