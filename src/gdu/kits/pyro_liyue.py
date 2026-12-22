"""Hu Tao and Yanfei turns, timed buffs, and Pyro hits for the shared simulator."""
from __future__ import annotations

from ..constants import NEUTRAL, PYRO, TALENT


class PyroLiyueActions:
    def init_pyro_liyue(self):
        self.ht_hp = 1.0
        self.ht_stance_until = self.ht_flutter_until = self.ht_rouge_until = -1e9
        self.ht_blossom_until = self.ht_c6_until = self.ht_c6_accord_until = -1e9
        self.ht_blossom_token = 0
        self.ht_umbra = self.ht_umbra_attacks = 0
        self.yf_seals = 0
        self.yf_seals_until = self.yf_brilliance_until = self.yf_proviso_until = -1e9
        self.yf_proviso = 0.0
        self.yf_sealed_verdict = False

    def _pyro_talent_level(self, name, group, constellation):
        levels = self.talent_levels(name) or {}
        level = levels.get(group, 10) + (3 if self.members[name].cons >= constellation else 0)
        return min(15, max(1, level))

    def pyro_liyue_buffs(self, name, t, element):
        buffs = dict(common=0.0, cr=0.0, cd=0.0, hu_tao_atk_ratio=0.0,
                     hu_tao_c6=0.0, hu_tao_low_hp=0.0)
        if 'Hu Tao' in self.members:
            cfg = self.cfg['Hu Tao']
            p = cfg['passives']
            stance = t < self.ht_stance_until
            enlightened = self.enlightenment_alignments.get(name)
            if (stance and enlightened) or (name != 'Hu Tao' and t < self.ht_flutter_until):
                buffs['cr'] += p['flutter_cr']
            if name == 'Hu Tao':
                if stance:
                    level = self._pyro_talent_level(name, 'skill', 3)
                    buffs['hu_tao_atk_ratio'] = cfg['skill']['atk_ratio_by_level'][level - 1]
                buffs['hu_tao_low_hp'] = float(self.ht_hp <= cfg['burst']['low_hp_threshold'])
                if element == PYRO:
                    if self.ht_hp <= p['rouge_low_hp_threshold'] or t < self.ht_rouge_until:
                        buffs['common'] += p['rouge_low_hp_pyro']
                    elif self.ht_hp <= p['rouge_upper_hp_threshold']:
                        buffs['common'] += p['rouge_upper_hp_pyro']
                if t < self.grand_accord_until:
                    buffs['cd'] += p['grand_accord_cd']
                if t < max(self.ht_c6_until, self.ht_c6_accord_until):
                    buffs['cr'] += cfg['constellations']['c6_cr']
                buffs['hu_tao_c6'] = float(t < self.ht_c6_accord_until)
        if name == 'Yanfei' and element == PYRO:
            if t < self.yf_proviso_until:
                buffs['common'] += self.yf_proviso
            if t < self.grand_accord_until:
                buffs['common'] += self.cfg[name]['passives']['grand_accord_pyro']
        return buffs

    def turn_hu_tao(self, t, cycle):
        name = 'Hu Tao'
        cfg = self.cfg[name]
        tm = cfg['timings']
        carry = self.plan.carry_mode == name
        t = self.wait_ready(name, 'skill', t)
        end = self.carry_field_end(t) if carry else t
        self.drive(t)
        self.cast(name, 'skill', t)
        self.set_cd(name, 'skill', t, cfg['skill_cd'])
        self.ht_stance_until = t + cfg['skill']['duration_s']
        self.ht_umbra = self.ht_umbra_attacks = 0
        self._hu_tao_change_hp(t, self.ht_hp * (1.0 - cfg['skill']['hp_cost']))
        t += tm['skill_cast_s'] * self.ts
        cons = self.members[name].cons
        combo_s = tm['n2c_dash_cycle_s'] if cons >= 1 else tm['n2c_jump_cycle_s']
        n4c_left = cfg['constellations']['c1_enhanced_charged_attacks'] if (cons >= 1 and self.enlightenment_accord) else 0
        has_xianyun = 'Xianyun' in self.members
        # Queue only complete chains. The Burst can be started immediately after the last hit.
        while carry:
            self.drive(t)
            limit = min(end, self.ht_stance_until)
            use_plunge = (has_xianyun and self.xianyun_assistance > 0 and t < self.xianyun_burst_until
                          and t + tm['plunge_after_n1c_hit_s'] * self.ts < limit)
            if use_plunge:
                self.push(t + tm['na1_hit_s'] * self.ts, self._hu_tao_attack, 'na_1')
                self.push(t + tm['ca_after_na1_hit_s'] * self.ts, self._hu_tao_attack, 'ca')
                self.push(t + tm['plunge_after_n1c_hit_s'] * self.ts, self._hu_tao_attack, 'plunge')
                step_s = tm['n1cjp_cycle_s']
                next_hit_s = tm['plunge_after_n1c_hit_s']
                if t + (step_s + next_hit_s) * self.ts >= limit:
                    t = min(t + step_s * self.ts, self.ht_stance_until - 1e-6)
                    break
                t += step_s * self.ts
                continue
            if n4c_left > 0 and t + tm['ca_after_na4_hit_s'] * self.ts < limit:
                self.push(t + tm['na1_hit_s'] * self.ts, self._hu_tao_attack, 'na_1')
                self.push(t + tm['na2_hit_s'] * self.ts, self._hu_tao_attack, 'na_2')
                self.push(t + tm['na3_hit_s'] * self.ts, self._hu_tao_attack, 'na_3')
                self.push(t + tm['na4_hit_s'] * self.ts, self._hu_tao_attack, 'na_4')
                self.push(t + tm['ca_after_na4_hit_s'] * self.ts, self._hu_tao_attack, 'ca')
                n4c_left -= 1
                step_s = tm['n4c_dash_cycle_s']
                next_hit = tm['ca_after_na4_hit_s'] if n4c_left > 0 else tm['ca_after_na2_hit_s']
                if t + (step_s + next_hit) * self.ts >= limit:
                    t = min(t + step_s * self.ts, self.ht_stance_until - 1e-6)
                    break
                t += step_s * self.ts
                continue
            if t + tm['ca_after_na2_hit_s'] * self.ts >= limit:
                break
            self.push(t + tm['na1_hit_s'] * self.ts, self._hu_tao_attack, 'na_1')
            self.push(t + tm['na2_hit_s'] * self.ts, self._hu_tao_attack, 'na_2')
            hit = t + tm['ca_after_na2_hit_s'] * self.ts
            self.push(hit, self._hu_tao_attack, 'ca')
            if t + (combo_s + tm['ca_after_na2_hit_s']) * self.ts >= limit:
                t = min(t + combo_s * self.ts, self.ht_stance_until - 1e-6)
                break
            t += combo_s * self.ts
        when = self.try_burst(name, t, max_wait=0.0) if self.q_this_cycle(name, cycle) else None
        if when is not None:
            hit = when + tm['burst_hit_s'] * self.ts
            # Spirit Soother started during Paramita Papilio preserves the stance through its snapshot/hit.
            if when < self.ht_stance_until:
                self.ht_stance_until = max(self.ht_stance_until, hit + 1e-6)
            self.push(hit, self._hu_tao_burst)
            t = when + tm['burst_cast_s'] * self.ts
        stop = min(t, self.ht_stance_until)
        self.push(stop, self._hu_tao_exit_stance)
        return t

    def _hu_tao_exit_stance(self):
        self.ht_stance_until = min(self.now, self.ht_stance_until)
        self.ht_flutter_until = self.now + self.cfg['Hu Tao']['passives']['flutter_after_s']

    def _hu_tao_change_hp(self, t, hp):
        name = 'Hu Tao'
        p = self.cfg[name]['passives']
        c = self.cfg[name]['constellations']
        before = self.ht_hp
        self.ht_hp = min(1.0, hp)
        if before == self.ht_hp:
            return
        self.hp_change(name, t, loss=self.ht_hp < before)
        if 'Furina' in self.members:
            self.furina_on_hp_change(self.ht_hp - before, t)
        if before <= p['rouge_low_hp_threshold'] < self.ht_hp:
            self.ht_rouge_until = t + p['rouge_persist_s']
        if self.members[name].cons < 6 or self.ht_hp >= before:
            return
        if self.enlightenment_accord:
            if self.ht_hp <= c['c6_accord_hp_threshold'] and self.proc_ready(name, 'C6 Accord', c['c6_accord_icd_s'], t):
                self.ht_c6_accord_until = t + c['c6_duration_s']
        elif self.ht_hp <= c['c6_hp_threshold'] and self.proc_ready(name, 'C6', c['c6_icd_s'], t):
            self.ht_c6_until = t + c['c6_duration_s']

    def _hu_tao_attack(self, move):
        name = 'Hu Tao'
        t = self.now
        cfg = self.cfg[name]
        p = cfg['passives']
        c = cfg['constellations']
        cons = self.members[name].cons
        infused = t < self.ht_stance_until
        charged = move == 'ca'
        plunge = move == 'plunge'
        accord = infused and self.enlightenment_accord
        mv = self.mv(name, move)
        extra = {'attack_type': 'charged'} if charged else {'attack_type': 'plunge'} if plunge else {}
        if accord and cons >= 1 and not plunge:
            extra['common'] = c['c1_accord_na_ca_dmg']
            if charged:
                add_atk = self.ht_umbra * c['c1_umbra_per_stack']
                if self.ht_umbra == c['c1_umbra_max_stacks']:
                    add_atk += c['c1_umbra_max_bonus']
                if add_atk:
                    extra['hu_tao_add_atk'] = add_atk
                self.ht_umbra = 0
                self.ht_umbra_attacks += 1
            elif self.ht_umbra_attacks < c['c1_enhanced_charged_attacks']:
                self.ht_umbra = min(c['c1_umbra_max_stacks'], self.ht_umbra + 1)
        if accord and cons >= 2 and not plunge and t < self.ht_blossom_until:
            extra['hu_tao_add_hp'] = c['c2_accord_ca_hp'] if charged else c['c2_accord_na_hp']
        mult = 1.0
        if accord and not plunge:
            mult = p['accord_ca_multiplier'] if charged else p['accord_na_multiplier']
        label = 'Charged Attack' if charged else 'High Plunge' if plunge else f'Normal {move[-1]}'
        tag = 'free' if (charged or plunge) else 'hu_tao_na'
        self.add_hit(t, name, label, TALENT, PYRO if infused else NEUTRAL, 'na',
                     mv_atk=mv, mult=mult, extra=extra, apply_tag=tag if infused else None)
        if infused and (charged or (accord and cons >= 2 and not plunge)):
            self._hu_tao_apply_blossom(t)
        if infused and self.proc_ready(name, 'Paramita Papilio particles', cfg['skill']['particle_icd_s'], t):
            self.emit_particle(t, name, PYRO, cfg['skill']['particles'])

    def _hu_tao_apply_blossom(self, t):
        sk = self.cfg['Hu Tao']['skill']
        if t > self.ht_blossom_until:
            self.ht_blossom_token += 1
            self.push(t + sk['blossom_interval_s'], self._hu_tao_blossom_tick, self.ht_blossom_token)
        self.ht_blossom_until = t + sk['blossom_duration_s']

    def _hu_tao_blossom_tick(self, token):
        t = self.now
        name = 'Hu Tao'
        if token != self.ht_blossom_token or t > self.ht_blossom_until:
            return
        cfg = self.cfg[name]
        cons = self.members[name].cons
        extra = {'mv_hp': cfg['constellations']['c2_blossom_hp']} if cons >= 2 else None
        self.add_hit(t, name, 'Blood Blossom', TALENT, PYRO, 'skill',
                     mv_atk=self.mv(name, 'blood_blossom'), extra=extra, apply_tag='hu_tao_blossom')
        self.push(t + cfg['skill']['blossom_interval_s'], self._hu_tao_blossom_tick, token)

    def _hu_tao_burst(self):
        name = 'Hu Tao'
        cfg = self.cfg[name]
        t = self.now
        low_hp = self.ht_hp <= cfg['burst']['low_hp_threshold']
        cons = self.members[name].cons
        mv = self.mv(name, 'burst_low_hp' if low_hp else 'burst')
        if cons >= 4:
            mv += cfg['constellations']['c4_burst_atk']
        self.add_hit(t, name, 'Spirit Soother', TALENT, PYRO, 'burst', mv_atk=mv,
                     apply_tag='free', extra={'aura_units': 2.0})
        if cons >= 2:
            self._hu_tao_apply_blossom(t)
        level = self._pyro_talent_level(name, 'burst', 5)
        heal = cfg['burst']['heal_ratio_by_level'][level - 1]
        if low_hp:
            heal *= cfg['burst']['low_hp_heal_multiplier']
        if self.enlightenment_accord:
            heal *= cfg['burst']['heal_single_target_multiplier']
        self._hu_tao_change_hp(t, self.ht_hp + heal)
        self.cast(name, 'heal', t)

    def turn_yanfei(self, t, cycle):
        name = 'Yanfei'
        cfg = self.cfg[name]
        tm = cfg['timings']
        carry = self.plan.carry_mode == name
        end = self.carry_field_end(t)
        self.yf_seals = 0
        self.yf_seals_until = self.yf_brilliance_until = -1e9
        self.yf_sealed_verdict = False
        when = self.try_burst(name, t, max_wait=0.0) if self.q_this_cycle(name, cycle) else None
        if when is not None:
            self.push(when + tm['burst_hit_s'] * self.ts, self._yanfei_burst)
            t = when + tm['burst_cast_s'] * self.ts
            if carry and t + tm['ca_cast_s'] * self.ts <= end:
                t = self._yanfei_schedule_charge(t)
        if not carry:
            t = self._yanfei_schedule_skill(t)
            self.push(t, self._yanfei_exit)
            return t
        step = 0
        while t < end:
            self.drive(t)
            skill_ready = self.cooldown_ready.get((name, 'skill'), -1e9) <= t
            if skill_ready and t + (tm['skill_cast_s'] + tm['ca_cast_s']) * self.ts <= end:
                t = self._yanfei_schedule_skill(t)
                t = self._yanfei_schedule_charge(t)
                step = 0
                continue
            if self.yf_seals >= self._yanfei_max_seals() and t + tm['ca_cast_s'] * self.ts <= end:
                t = self._yanfei_schedule_charge(t)
                step = 0
                continue
            if t + tm['na_cast_s'][step] * self.ts > end:
                break
            self.push(t + tm['na_hit_s'][step] * self.ts, self._yanfei_normal, step)
            t += tm['na_cast_s'][step] * self.ts
            step = (step + 1) % len(tm['na_hit_s'])
        self.push(t, self._yanfei_exit)
        return t

    def _yanfei_exit(self):
        self.yf_seals = 0
        self.yf_seals_until = self.yf_brilliance_until = -1e9
        self.yf_sealed_verdict = False

    def _yanfei_schedule_skill(self, t):
        name = 'Yanfei'
        cfg = self.cfg[name]
        tm = cfg['timings']
        t = self.wait_ready(name, 'skill', t)
        self.cast(name, 'skill', t)
        self.set_cd(name, 'skill', t, cfg['skill_cd'])
        self.push(t + tm['skill_hit_s'] * self.ts, self._yanfei_skill)
        return t + tm['skill_cast_s'] * self.ts

    def _yanfei_schedule_charge(self, t):
        tm = self.cfg['Yanfei']['timings']
        self.push(t, self._yanfei_charge_start)
        return t + tm['ca_cast_s'] * self.ts

    def _yanfei_max_seals(self):
        cfg = self.cfg['Yanfei']
        c6 = cfg['constellations']['c6_max_seals'] if self.members['Yanfei'].cons >= 6 else 0
        return cfg['seal']['max'] + c6

    def _yanfei_add_seals(self, count):
        t = self.now
        active = self.yf_seals if t < self.yf_seals_until else 0
        max_seals = self._yanfei_max_seals()
        self.yf_seals = min(max_seals, active + count)
        self.yf_seals_until = t + self.cfg['Yanfei']['seal']['duration_s']
        if self.enlightenment_accord and self.yf_seals >= max_seals:
            self.yf_sealed_verdict = True

    def _yanfei_normal(self, index):
        t = self.now
        name = 'Yanfei'
        cfg = self.cfg[name]
        self.add_hit(t, name, f'Normal {index + 1}', TALENT, PYRO, 'na',
                     mv_atk=self.mv(name, f'na_{index + 1}'), apply_tag='yanfei_na')
        active = self.yf_seals if t < self.yf_seals_until else 0
        extra = cfg['constellations']['c6_extra_seal'] if self.members[name].cons >= 6 and active == 0 else 0
        self._yanfei_add_seals(1 + extra)

    def _yanfei_skill(self):
        t = self.now
        name = 'Yanfei'
        self.add_hit(t, name, 'Signed Edict', TALENT, PYRO, 'skill',
                     mv_atk=self.mv(name, 'skill'), apply_tag='free')
        self._yanfei_add_seals(self._yanfei_max_seals())
        self.emit_particle(t, name, PYRO, self.cfg[name]['skill_particles'])

    def _yanfei_burst(self):
        t = self.now
        name = 'Yanfei'
        cfg = self.cfg[name]
        self.add_hit(t, name, 'Done Deal', TALENT, PYRO, 'burst', mv_atk=self.mv(name, 'burst'),
                     apply_tag='free', extra={'aura_units': 2.0})
        self._yanfei_add_seals(self._yanfei_max_seals())
        self.yf_brilliance_until = t + cfg['burst']['brilliance_duration_s']
        if self.members[name].cons >= 4:
            self.cast(name, 'shield', t)
        self.push(t + cfg['burst']['brilliance_interval_s'], self._yanfei_brilliance)

    def _yanfei_brilliance(self):
        t = self.now
        if t >= self.yf_brilliance_until:
            return
        active = self.yf_seals if t < self.yf_seals_until else 0
        extra = self.cfg['Yanfei']['constellations']['c6_extra_seal'] if self.members['Yanfei'].cons >= 6 and active == 0 else 0
        self._yanfei_add_seals(1 + extra)
        self.push(t + self.cfg['Yanfei']['burst']['brilliance_interval_s'], self._yanfei_brilliance)

    def _yanfei_charge_start(self):
        t = self.now
        cfg = self.cfg['Yanfei']
        seals = self.yf_seals if t < self.yf_seals_until else 0
        self.yf_seals = 0
        sealed_verdict = self.yf_sealed_verdict
        self.yf_sealed_verdict = False
        self.yf_proviso = seals * cfg['passives']['proviso_pyro_per_seal']
        self.yf_proviso_until = t + cfg['passives']['proviso_duration_s']
        self.push(t + cfg['timings']['ca_hit_s'] * self.ts, self._yanfei_charged, seals, sealed_verdict)

    def _yanfei_charged(self, seals, sealed_verdict=False):
        t = self.now
        name = 'Yanfei'
        cfg = self.cfg[name]
        mult = cfg['passives']['accord_ca_multiplier'] if self.enlightenment_accord else 1.0
        level = self._pyro_talent_level(name, 'burst', 5)
        brilliance = cfg['burst']['brilliance_dmg_by_level'][level - 1] if t < self.yf_brilliance_until else 0.0
        verdict = cfg['passives']['accord_sealed_verdict_pyro'] if sealed_verdict else 0.0
        c6_cr = seals * cfg['constellations']['c6_ca_cr_per_seal'] if self.members[name].cons >= 6 else 0.0
        ca_extra = {'attack_type': 'charged', 'common': brilliance + verdict, 'yanfei_c6_cr': c6_cr}
        self.add_hit(t, name, f'Charged Attack ({seals} seals)', TALENT, PYRO, 'na',
                     mv_atk=self.mv(name, f'ca_{seals}'), mult=mult, extra=ca_extra, apply_tag='free')
        hit = t + cfg['timings']['a4_hit_delay_s']
        eye_extra = {'attack_type': 'charged', 'common': brilliance, 'yanfei_trigger_c6_cr': c6_cr}
        self.add_hit(hit, name, 'Blazing Eye', TALENT, PYRO, 'na', mv_atk=self.mv(name, 'blazing_eye'),
                     mult=mult, extra=eye_extra, apply_tag='free')
