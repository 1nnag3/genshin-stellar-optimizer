"""Bennett's Passion Overload, Fantastic Voyage Inspiration Field, healing, and C6 Pyro buffs."""
from __future__ import annotations

from ..constants import PYRO, TALENT


NAME = 'Bennett'
MELEE_WEAPONS = frozenset(('sword', 'claymore', 'polearm'))


class BennettActions:
    def bennett_init(self):
        self.bennett_skill_ready = -float('inf')
        self.bennett_field_until = -float('inf')

    def turn_bennett(self, t, cycle):
        cfg = self.cfg[NAME]
        tm = cfg['timings']
        want_q = self.q_this_cycle(NAME, cycle)
        can_q_now = want_q and (self.energy is None or self.energy[NAME] >= cfg['energy_cost'] - 1e-9)
        if can_q_now:
            when = self.try_burst(NAME, t)
            if when is not None:
                self.push(when + tm['burst_hit_s'] * self.ts, self.bennett_burst)
                t = when + tm['burst_s'] * self.ts
            t = self.bennett_schedule_skill(t)
        else:
            t = self.bennett_schedule_skill(t)
            if want_q:
                when = self.try_burst(NAME, t)
                if when is not None:
                    self.push(when + tm['burst_hit_s'] * self.ts, self.bennett_burst)
                    t = when + tm['burst_s'] * self.ts
        return t

    def bennett_schedule_skill(self, t):
        cfg = self.cfg[NAME]
        tm = cfg['timings']
        if t < self.bennett_skill_ready:
            t = self.bennett_skill_ready
        cd = cfg['skill_cd']
        if 'Chongyun' in self.members:
            cd = self.chongyun_recovery(NAME, 'skill', t, cd)
        self.bennett_skill_ready = t + cd
        self.cast(NAME, 'skill', t)
        self.push(t + tm['skill_hit_s'] * self.ts, self.bennett_skill)
        return t + tm['skill_s'] * self.ts

    def bennett_skill(self):
        t = self.now
        sk = self.cfg[NAME]['skill']
        self.add_hit(t, NAME, 'Passion Overload', TALENT, PYRO, 'skill',
                     mv_atk=self.mv(NAME, 'skill_tap'),
                     extra={'aura_units': sk['tap_aura_units']},
                     apply_tag='free')
        self.emit_particle(t, NAME, PYRO, sk['tap_particles'])

    def bennett_burst(self):
        t = self.now
        b = self.cfg[NAME]['burst']
        self.bennett_field_until = t + b['duration_s']
        self.add_hit(t, NAME, 'Fantastic Voyage', TALENT, PYRO, 'burst',
                     mv_atk=self.mv(NAME, 'burst'),
                     extra={'aura_units': b['aura_units']},
                     apply_tag='free')
        step = b['heal_interval_s']
        ticks = int(b['duration_s'] / step)
        for k in range(1, ticks + 1):
            self.push(t + k * step, self.bennett_heal_tick)

    def bennett_heal_tick(self):
        t = self.now
        target = self.active_char(t)
        if t > self.bennett_field_until + 1e-9 or not target:
            return
        b = self.cfg[NAME]['burst']
        self.cast(NAME, 'heal', t)
        # Bennett heals the active character when at or below 70% HP, ticking up past 70% (modeled to 85%).
        cur_hp = self.party_hp.get(target, 1.0)
        if cur_hp <= b['heal_hp_threshold'] + 1e-9:
            self.change_party_hp(target, b['heal_target_fraction'] - cur_hp, t, healer=NAME)

    def bennett_buffs(self, name, t, element, on_field):
        if not on_field or t >= self.bennett_field_until:
            return 0.0, 0.0
        cfg = self.cfg[NAME]
        cons = self.members[NAME].cons
        # C0 requires >70% HP on the active character; C1 removes the HP restriction and adds +20% Base ATK.
        if cons < 1 and self.party_hp.get(name, 1.0) <= cfg['burst']['heal_hp_threshold'] - 1e-9:
            return 0.0, 0.0
        ratio = self.mv(NAME, 'burst_atk') + (cfg['constellations']['c1_atk_bonus'] if cons >= 1 else 0.0)
        pyro_dmg = cfg['constellations']['c6_pyro_dmg'] if cons >= 6 and element == PYRO else 0.0
        return ratio, pyro_dmg

    def bennett_infuses(self, name, t):
        if self.members[NAME].cons < 6 or t >= self.bennett_field_until or name != self.active_char(t):
            return False
        return self.cfg[name]['weapon_type'] in MELEE_WEAPONS
