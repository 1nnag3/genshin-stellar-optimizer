"""Pingmo's realms, Cleansing, and constellation effects from the 7.4 datamine."""
from __future__ import annotations

from ..constants import HYDRO, STELLAR, TALENT
from ..data import is_liyue


_SCENERY = {'lotus': 'Lake Lotus', 'pavilion': 'Mountain Pavilion', 'zithersong': 'Arbored Zithersong'}


class PingmoActions:
    def pingmo_init(self):
        if 'Pingmo' not in self.members:
            return
        self.pingmo_cfg = self.cfg['Pingmo']
        self.pingmo_cons = self.members['Pingmo'].cons
        p = self.pingmo_cfg['passives']
        liyue = sum(is_liyue(n) for n in self.names if n != 'Pingmo')
        self.pingmo_interval_reduction = min(liyue, p['liyue_max']) * p['liyue_interval_reduction_s']
        self.pingmo_realm_until = -float('inf')
        self.pingmo_realm_token = 0
        self.pingmo_burst_realm = False
        self.pingmo_pending = 0
        self.pingmo_next_enigma = 0.
        self.pingmo_manifest_times = dict.fromkeys(_SCENERY, -float('inf'))
        self.pingmo_stacks = dict.fromkeys(self.names, 0)
        self.pingmo_stack_until = dict.fromkeys(self.names, -float('inf'))
        self.pingmo_cd_until = dict.fromkeys(self.names, -float('inf'))
        self.pingmo_panorama_until = -float('inf')
        self.pingmo_shred_until = -float('inf')
        self.pingmo_infusion_until = -float('inf')
        self.pingmo_infused_hits = 0
        self.pingmo_quill_recipients = ['Pingmo']
        if self.enlightenment_accord:
            self.pingmo_quill_recipients += [n for n in self.names if n != 'Pingmo' and (
                self.pingmo_cons >= 2 or self.enlightenment_alignments[n]
            )]

    def turn_pingmo(self, t, cycle):
        n = 'Pingmo'
        cfg = self.pingmo_cfg
        timing = cfg['timings']
        t = self.wait_ready(n, 'skill', t)
        self.cast(n, 'skill', t)
        self.set_cd(n, 'skill', t, cfg['skill_cd'])
        self.push(t + timing['skill_hit_s'] * self.ts, self.pingmo_skill)
        t += timing['skill_s'] * self.ts
        when = self.try_burst(n, t) if self.q_this_cycle(n, cycle) else None
        if when is None:
            return t
        self.push(when, self.pingmo_burst_cast)
        self.push(when + timing['burst_hit_s'] * self.ts, self.pingmo_burst_hit)
        t = when + timing['burst_s'] * self.ts
        if self.plan.carry_mode == n and self.pingmo_cons >= 6:
            for step, count in enumerate(cfg['na_instances'], 1):
                for offset in timing['na_hit_s'][step - 1][:count]:
                    self.push(t + offset * self.ts, self.pingmo_normal_hit, step)
                t += timing['na_s'][step - 1] * self.ts
        return t

    def pingmo_open_realm(self, burst):
        t = self.now
        k = self.pingmo_cfg['skill']
        active = t < self.pingmo_realm_until
        if not burst and active and self.pingmo_burst_realm:
            # Recasting Skill during an active Burst realm refreshes duration without downgrading or cancelling Zithersong.
            self.pingmo_realm_until = t + k['duration_s']
            return
        upgrade = burst and active
        self.pingmo_realm_until = t + k['duration_s']
        self.pingmo_burst_realm = burst
        self.pingmo_realm_token += 1
        token = self.pingmo_realm_token
        if not upgrade:
            self.pingmo_pending = 0
            self.pingmo_next_enigma = t + k['initial_enigma_delay_s']
        if self.pingmo_next_enigma <= t:
            self.pingmo_create_enigma(token)
        else:
            self.push(self.pingmo_next_enigma, self.pingmo_create_enigma, token)
        if burst:
            interval = k['zithersong_interval_s'] - self.pingmo_interval_reduction
            self.push(t + interval, self.pingmo_zithersong, token, interval)

    def pingmo_create_enigma(self, token):
        if token != self.pingmo_realm_token or self.now >= self.pingmo_realm_until:
            return
        k = self.pingmo_cfg['skill']
        self.pingmo_pending = min(self.pingmo_pending + 1, k['enigma_max_pending'])
        self.pingmo_next_enigma = self.now + k['creation_interval_s'] - self.pingmo_interval_reduction
        self.push(self.pingmo_next_enigma, self.pingmo_create_enigma, token)

    def pingmo_skill(self):
        t = self.now
        self.add_hit(t, 'Pingmo', 'Sanctifying Strains', TALENT, HYDRO, 'skill',
                     mv_atk=self.mv('Pingmo', 'skill'), apply_tag='free')
        self.emit_particle(t, 'Pingmo', HYDRO, self.pingmo_cfg['skill']['skill_particles'])
        self.pingmo_open_realm(False)

    def pingmo_burst_cast(self):
        t = self.now
        c = self.pingmo_cfg['constellations']
        self.pingmo_panorama_until = t + self.pingmo_cfg['passives']['panorama_duration_s']
        if self.pingmo_cons >= 6:
            self.pingmo_infusion_until = t + c['c6_infusion_duration_s']
            self.pingmo_infused_hits = c['c6_na_hits']

    def pingmo_burst_hit(self):
        t = self.now
        self.pingmo_open_realm(True)
        self.add_hit(t, 'Pingmo', 'Threefold Heart-Strings', TALENT, HYDRO, 'burst',
                     mv_atk=self.mv('Pingmo', 'burst'), apply_tag='free')
        self.pingmo_gain_cleansing(self.pingmo_cfg['skill']['burst_quill_stacks'])

    def pingmo_zithersong(self, token, interval):
        if token != self.pingmo_realm_token or self.now >= self.pingmo_realm_until:
            return
        self.pingmo_manifest('zithersong')
        self.push(self.now + interval, self.pingmo_zithersong, token, interval)

    def pingmo_trigger(self, t, name, label, kind, group):
        if t >= self.pingmo_realm_until or not self.pingmo_pending or kind not in (TALENT, STELLAR):
            return
        if name == 'Pingmo' and label in _SCENERY.values():
            return
        if group == 'na' and self.owner_on_field(name, t):
            scenery = 'lotus'
        elif group in ('skill', 'burst'):
            scenery = 'pavilion'
        else:
            return
        cd = self.pingmo_cfg['skill'][scenery + '_cd_s'] - self.pingmo_interval_reduction
        if t - self.pingmo_manifest_times[scenery] >= cd - 1e-9:
            self.pingmo_pending -= 1
            self.pingmo_manifest(scenery)

    def pingmo_manifest(self, scenery):
        t = self.now
        p = self.pingmo_cfg['passives']
        c = self.pingmo_cfg['constellations']
        self.pingmo_manifest_times[scenery] = t
        if t - min(self.pingmo_manifest_times.values()) <= p['panorama_window_s']:
            self.pingmo_panorama_until = t + p['panorama_duration_s']
        if self.pingmo_cons >= 4:
            self.pingmo_shred_until = t + c['c4_duration_s']
        if self.pingmo_burst_realm:
            self.add_hit(t, 'Pingmo', _SCENERY[scenery], TALENT, HYDRO, 'burst',
                         mv_atk=self.mv('Pingmo', scenery), apply_tag='free')
        else:
            self.apply_element(t, 'Pingmo', HYDRO, 'free', {})
        self.pingmo_gain_cleansing(self.pingmo_cfg['skill']['manifest_quill_stacks'])
        self.tl.resource_events.append(dict(t=t, character='Pingmo', resource=_SCENERY[scenery], value=1))

    def pingmo_gain_cleansing(self, count):
        t = self.now
        k = self.pingmo_cfg['skill']
        c = self.pingmo_cfg['constellations']
        for name in self.pingmo_quill_recipients:
            stacks = self.pingmo_stacks[name] if t < self.pingmo_stack_until[name] else 0
            self.pingmo_stacks[name] = min(stacks + count, k['quill_max_stacks'])
            self.pingmo_stack_until[name] = t + k['quill_duration_s']
            if self.pingmo_cons >= 6:
                self.pingmo_cd_until[name] = t + c['c6_crit_dmg_duration_s']

    def pingmo_quill_ratio(self, t, name, kind, group, on_field):
        if kind != TALENT or not self.pingmo_stacks[name] or t >= self.pingmo_stack_until[name]:
            return 0.
        if on_field and group == 'na':
            key = 'quill_na'
        elif not on_field and group in ('skill', 'burst'):
            key = 'quill_offfield'
        else:
            return 0.
        self.pingmo_stacks[name] -= 1
        multiplier = self.pingmo_cfg['constellations']['c2_quill_multiplier'] if self.pingmo_cons >= 2 else 1.
        return self.mv('Pingmo', key) * multiplier

    def pingmo_buffs(self, name, t):
        p = self.pingmo_cfg['passives']
        c = self.pingmo_cfg['constellations']
        # C2 extends every effect meant for Enlightened members to the whole party.
        shared = self.pingmo_cons >= 2 or self.enlightenment_alignments[name]
        atk = p['grand_accord_atk'] if t < self.grand_accord_until and shared else 0.
        panorama = t < self.pingmo_panorama_until
        if name == 'Pingmo' and self.pingmo_cons >= 1:
            scenery = sum(t - start < c['c1_type_atk_duration_s'] for start in self.pingmo_manifest_times.values())
            atk += c['c1_atk_per_type'] * scenery + c['c1_panorama_atk'] * panorama
        cd = c['c6_crit_dmg'] if t < self.pingmo_cd_until[name] else 0.
        defense = c['c4_def_shred'] if t < self.pingmo_shred_until else 0.
        return atk, cd, panorama, defense

    def pingmo_normal_hit(self, step):
        t = self.now
        n = 'Pingmo'
        c = self.pingmo_cfg['constellations']
        if t >= self.pingmo_infusion_until or not self.pingmo_infused_hits:
            return
        self.pingmo_infused_hits -= 1
        self.add_hit(t, n, f'Infused N{step}', TALENT, HYDRO, 'na', mv_atk=self.mv(n, f'na_{step}'),
                     extra={'pingmo_c6': c['c6_na_mult']}, apply_tag='pingmo_na')
