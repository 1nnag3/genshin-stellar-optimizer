"""Mavuika Melt, Skirk Freeze, and Neuvillette rotation scripts."""
from __future__ import annotations

from ..damage import def_multiplier
from ..mavuika import M
from .gear import HYDRO
from .supports import Supports


SKIRK_NORMALS = ((2.626,), (2.368,), (1.497, 1.497), (1.592, 1.592), (3.887,))
SKIRK_TIMINGS = (.34, .34, .51, .49, .69)
# Each action describes a timed input: normals, dash cancel, charged attack, or in-stance Q.
SKIRK_COMBOS = {
    'Standard': (5, 'D', 2, 'Q', 5, 'D', 5, 'C', 5),
    'Standard · early Q': (2, 'Q', 5, 'D', 5, 'C', 5, 'D', 5),
    'Easy': (5, 'Q', 5, 'D', 5, 'C', 5),
    'N2 dash cancels': (2, 'D', 2, 'D', 2, 'Q', 2, 'D', 2, 'D', 5, 'D', 2, 'D', 2, 'C', 'D', 2, 'D', 2, 'D', 5),
}


class StandardCombat(Supports):
    def run(self, model, combo):
        rotate = {'mavuika': self.melt_rotation, 'skirk': self.skirk_rotation, 'neuvillette': self.neuv_rotation}[model]
        if model == 'mavuika':
            self.state['spirit'] = 200. if self.full_energy else 0.
        while self.t < self.seconds:
            self.rotations.append(self.t)
            start = self.t
            cycle = rotate(combo)
            # Support skills and the carry's next field window must both be available.
            self.step(max(.01, start + cycle - self.t))
        return self.result()

    def stats(self, name):
        s = super().stats(name)
        if name == 'Mavuika' and self.cons(name) >= 2 and self.live('Nightsoul', name):
            s['base_atk'] += M['c2_base_atk']
            s['atk'] += M['c2_base_atk'] * (1 + s['atk_pct'])
        if name == 'Skirk' and self.cons(name) >= 4:
            stacks = sum(end > self.t for end in self.state.get('deaths crossing', {}).values())
            bonus = (0., .10, .20, .40)[stacks]
            s['atk_pct'] += bonus
            s['atk'] += s['base_atk'] * bonus
        if name == self.active and self.live('Kazuha: Autumn Whirlwind field') and name != 'Kazuha':
            s['em'] += 200.
        if name == 'Neuvillette':
            s['hydro'] += min(.30, .60 * max(0., self.hp[name] - .30))
        if self.weapon(name, 'A Thousand Blazing Suns') and self.live('Scorching Brilliance', name):
            r = self.refinement(name) * (1.75 if self.live('Nightsoul', name) else 1.)
            s['atk'] += s['base_atk'] * .28 * r
            s['cd'] += .20 * r
        return s

    def cast_effects(self, name, group):
        super().cast_effects(name, group)
        if group in ('skill', 'burst') and self.weapon(name, 'A Thousand Blazing Suns'):
            if self.proc(name, 'Scorching Brilliance', 10.):
                self.buff('Scorching Brilliance', {}, 6., name)
                self.state['blazing extension'] = 0

    def reaction(self, label, owner, element):
        super().reaction(label, owner, element)
        if 'Mavuika' in self.builds and label in ('Melt', 'Crystallize', 'Vaporize'):
            if self.weapon('Mavuika', 'Earth Shaker') and (self.element(owner) == 'pyro' or element == 'pyro'):
                self.buff('Earth Shaker', {'skill_dmg': .16 * self.refinement('Mavuika')}, 8., 'Mavuika')

    def after_hit(self, name, group, element, lunar, s):
        super().after_hit(name, group, element, lunar, s)
        if (name == 'Skirk' and self.live('Skirk: Seven-Phase Flash')
                and self.proc(name, 'Seven-Phase Flash particles', 15.)):
            # The first hit in the stance generates four Cryo particles, even though Skirk uses no Energy.
            self.particles(name, 4.)
        if 'Mavuika' in self.builds and group == 'normal' and self.proc('Mavuika', 'Fighting Spirit from normals', .1):
            self.fighting_spirit(1.5)
        elif name == 'Mavuika' and group == 'charged' and self.live('Nightsoul', name):
            # Model base Nightsoul drain between Charged Attack hits outside Crucible.
            if not self.live('Mavuika: Crucible', name):
                self.fighting_spirit(6.)
        if (group in ('normal', 'charged') and self.live('Scorching Brilliance', name)
                and self.state.get('blazing extension', 0) < 3 and self.proc(name, 'Scorching extension', 1.)):
            expiry, effect = self.buffs['Scorching Brilliance', name]
            self.buffs['Scorching Brilliance', name] = expiry + 2., effect
            self.state['blazing extension'] += 1

    def enemy_def(self):
        if self.live('Mavuika: Scorching Ring') or self.live('Mavuika: Ring DEF reduction'):
            return def_multiplier(def_reduction=.20)
        return super().enemy_def()

    def talent_effects(self, name, group, element, s):
        cr, cd, bonus, extra, mult = super().talent_effects(name, group, element, s)
        if name == self.active and self.live('Mavuika: Kiongozi'):
            if self.cons('Mavuika') >= 4:
                bonus += self.state['spirit spent'] * .002 + .10
            else:
                age = self.t - self.state['kiongozi start']
                bonus += self.state['spirit spent'] * .002 * max(0., 1. - age / 20.)
        if self.live('Starcaller’s Watch') and name == self.active:
            bonus += .28 * self.refinement('Citlali')
        if name == 'Skirk':
            stacks = sum(end > self.t for end in self.state.get('deaths crossing', {}).values())
            if group == 'normal' and self.live('Skirk: Seven-Phase Flash'):
                mult *= (1., 1.10, 1.20, 1.70)[stacks]
                window = self.state.get('skirk q hits', 0)
                if window and self.live('Skirk: All Shall Wither') and self.proc(name, 'All Shall Wither stack', .1):
                    extra += s['atk'] * self.state['skirk q mv']
                    self.state['skirk q hits'] -= 1
            if group == 'burst':
                mult *= (1., 1.05, 1.15, 1.60)[stacks]
        if name == 'Neuvillette' and group == 'charged':
            glories = sum(end > self.t for end in self.state.get('glories', {}).values())
            glories = min(3, glories + (self.cons(name) >= 1))
            mult *= HYDRO[name]['a1_mult'][glories]
            if self.weapon(name, 'Tome of the Eternal Flow'):
                bonus += .14 * self.refinement(name) * min(3, sum(self.t - t < 4. for t in self.state.get('tome', ())))
            if self.cons(name) >= 2:
                cd += .14 * glories
        return cr, cd, bonus, extra, mult

    def fighting_spirit(self, amount):
        n = 'Mavuika'
        amount *= 1.25 if self.cons(n) else 1.
        self.state['spirit'] = min(200., self.state['spirit'] + amount)
        if self.cons(n):
            self.buff('Mavuika: Night-Lord', {'atk_pct': .40}, 8., n)

    def melt_rotation(self, combo):
        n = 'Mavuika'
        self.swap(n)
        if self.cast(n, 'skill', 15., 'tE · Ring of Searing Radiance'):
            duration = 12. + 3. * (self.cons(n) >= 1)
            self.buff('Nightsoul', {}, duration, n)
            self.hit(n, 'The Named Moment', .17, M['skill'], 'skill', units=1.)
            self.particles(n, 5.)
            self.summon('Mavuika: Ring', duration, 2., self.ring_tick, initial=1.7)
            self.state['next mavuika ring'] = self.t + 1.7
            if self.cons(n) >= 2:
                self.buff('Mavuika: Ring DEF reduction', {}, duration)
            self.step(.42)
        self.xilonen(burst=False)
        self.bennett()
        self.citlali(normal=True)
        self.swap(n)
        # Wait for a confirmed Cryo aura when Frostfall is running. A cold opener can
        # still Melt off Citlali's manual N1 before her first funded burst.
        self.wait_for_cryo(1.2)
        spirit = self.state['spirit']
        if spirit >= 100. and self.cast(n, 'burst', 18., f'Q · Sunfell Slice at {spirit:.0f} Fighting Spirit', cost=0):
            self.state['spirit'] = 0.
            self.state['spirit spent'] = spirit
            self.state['kiongozi start'] = self.t + .70
            self.buff('Nightsoul', {}, 8., n)
            self.buff('Mavuika: Crucible', {}, 7.70, n)
            self.buff('Obsidian Codex', {}, 6., n)
            self.later(.71, self.buff, 'Mavuika: Kiongozi', {}, 20.)
            self.cancel_ring()
            if self.cons(n) >= 6:
                self.start_scorching_ring()
            extra = M['c2_burst_atk'] / self.talent_ratio(n, 'burst') if self.cons(n) >= 2 else 0.
            self.hit(n, 'Sunfell Slice', .70, M['burst'] + M['burst_per_fs'] * spirit + extra, 'burst', units=2.)
            self.step(.91)
            self.bike_combo(combo, spirit)
        else:
            self.note(n, 'hE · Flamestrider while Fighting Spirit builds')
            self.cancel_ring()
            if self.cons(n) >= 6:
                self.start_scorching_ring()
            self.bike_combo('Continuous spins', 0.)
        # Use the downtime before the next support pass to catch Bennett's own particles.
        if self.t + 2. < self.seconds:
            self.bennett_funnel()
        return 18.6

    def cancel_ring(self):
        self.summons['Mavuika: Ring'] = (-1, self.t)
        self.buff('Mavuika: Ring DEF reduction', {}, 0.)
        self.state.pop('next mavuika ring', None)

    def ring_tick(self):
        n = 'Mavuika'
        self.state['next mavuika ring'] = self.t + 2.
        self.fighting_spirit(10.)
        self.hit(n, 'Searing Radiance', 0., 2.304, 'skill', units=1.)
        if self.cons(n) >= 6:
            self.hit(n, 'Searing Radiance · C6 Flamestrider', .03, 2.00, 'skill', talent='passive')

    def start_scorching_ring(self):
        self.buff('Mavuika: Scorching Ring', {}, 7.7)
        self.summon('Mavuika: Scorching Ring', 7.7, 3., self.scorching_ring, initial=.65)

    def scorching_ring(self):
        self.hit('Mavuika', 'Scorching Ring of Searing Radiance', 0., 5., 'skill', talent='passive')

    def wait_for_cryo(self, maximum):
        end = min(self.seconds, self.t + maximum)
        while self.gauge('cryo') <= 0. and self.live('Citlali: Opal Fire') and self.t < end:
            self.step(min(.10, end - self.t))

    def bike_combo(self, combo, spirit):
        n = 'Mavuika'
        if self.t >= self.seconds:
            return
        # The first press enters the loop; jump-canceling the first loop skips its
        # finisher. A fully held loop ends with the separate finisher hit.
        self.note(n, {'Jump cancel': 'C4 J C4 · Flamestrider',
                      'Jump before spins': 'J C8 · Flamestrider',
                      'Continuous spins': 'C8 F · Flamestrider',
                      'Flamestrider normals': 'N5 D N5 · Flamestrider'}[combo])
        if combo == 'Jump before spins':
            self.step(.32)
            self.wait_for_cryo(.70)
        if combo == 'Flamestrider normals':
            extra = M['c2_na_atk'] if self.cons(n) >= 2 else 0.
            bonus = (.0051 * spirit * self.talent_ratio(n, 'burst') + extra) / self.talent_ratio(n, 'skill')
            for i, delay in enumerate((.29, .32, .39, .40, .57) * 2):
                if i == 5:
                    self.step(.22)
                self.hit(n, f'Flamestrider N{i % 5 + 1}', delay * .74, M['bike_na'][i % 5] + bonus, 'normal',
                         talent='skill', units=1., icd='bike normals')
                self.step(delay)
            return
        extra = M['c2_ca_atk'] if self.cons(n) >= 2 else 0.
        bonus = (.0102 * spirit * self.talent_ratio(n, 'burst') + extra) / self.talent_ratio(n, 'skill')
        for i in range(8 if spirit else 5):
            if i == 4 and combo == 'Jump cancel':
                self.note(n, 'Jump cancel · Reset Flamestrider')
                self.step(.43)
                self.wait_for_cryo(1.2)
            interval = (.67 if i else .72) if combo == 'Jump cancel' else (.72 if i else .69)
            self.hit(n, 'Flamestrider Charged spin', interval * .82, M['bike_ca'] + bonus, 'charged',
                     talent='skill', units=1., icd='bike charged')
            self.step(interval)
        if combo != 'Jump cancel' or not spirit:
            self.hit(n, 'Flamestrider finisher', .28, M['bike_ca_final'] + bonus, 'charged', talent='skill',
                     units=1., icd='bike charged')
            self.step(.55)

    def skirk_rotation(self, combo):
        n = 'Skirk'
        if 'Vody' in self.builds:
            self.escoffier(burst=False)
            self.furina()
            self.escoffier(skill=False)
            self.vody()
        else:
            self.furina()
            self.escoffier()
            self.shenhe()
        self.swap(n)
        if self.cast(n, 'skill', 0., 'tE · Seven-Phase Flash'):
            self.buff('Skirk: Seven-Phase Flash', {}, 12.5, n)
            self.buff('Skirk: Seven-Phase Flash', {}, 12.5)
            self.state['skirk resource'] = 45. + 10. * (self.cons(n) >= 2)
            self.state['skirk entered'] = self.t
            self.step(.37)
            for move in SKIRK_COMBOS[combo]:
                if not self.skirk_has_stance():
                    break
                if isinstance(move, int):
                    self.skirk_normals(move)
                elif move == 'Q':
                    self.skirk_buff()
                elif move == 'C':
                    self.skirk_charged()
                else:
                    self.step(.13)
            end = self.t
            self.state['skirk entered'] = end - 12.5
            self.buff('Skirk: Seven-Phase Flash', {}, 0.)
            self.cooldown[n, 'skill'] = end + 8.
        return 20.7

    def skirk_has_stance(self):
        age = self.t - self.state['skirk entered']
        return self.t < self.seconds and age < 12.5 and self.state['skirk resource'] - 7. * age > 0.

    def absorb_rifts(self):
        n = 'Skirk'
        rifts = self.state.pop('void rifts', [])
        stacks = sum(self.t - t < 15. for t in rifts)
        self.state['skirk resource'] += 8. * stacks
        if self.cons(n) and stacks:
            self.hit(n, 'Havoc: Annihilation', .02, 5.00 * stacks, 'charged', talent='passive')
        if self.cons(n) >= 6 and stacks:
            self.state['sever'] = min(3, stacks + self.state.get('sever', 0))
        return stacks

    def skirk_buff(self):
        n = 'Skirk'
        if not self.cast(n, 'burst', 15., 'Q · All Shall Wither', cost=0):
            return
        stacks = self.absorb_rifts()
        self.state['skirk q hits'] = 10
        self.state['skirk q mv'] = (.08, .12, .16, .20)[stacks] * self.talent_ratio(n, 'burst')
        self.buff('Skirk: All Shall Wither', {}, 12.5)
        if self.cons(n) >= 2:
            self.buff('Skirk: C2', {'atk_pct': .70}, 12.5, n)
        self.step(.12)

    def skirk_normals(self, length):
        n = 'Skirk'
        self.note(n, f'N{length} · Seven-Phase Flash')
        for i, components in enumerate(SKIRK_NORMALS[:length]):
            if not self.skirk_has_stance():
                break
            for j, mv in enumerate(components):
                self.hit(n, f'Seven-Phase N{i + 1}', .19 + .12 * j, mv, 'normal', talent='skill',
                         units=1., icd='seven phase normals')
            if i in (2, 4) and self.cons(n) >= 6 and self.state.get('sever', 0):
                self.state['sever'] -= 1
                for j in range(3):
                    self.hit(n, 'Havoc: Sever', .22 + .08 * j, 1.80, 'normal', talent='passive')
            self.step(SKIRK_TIMINGS[i])

    def skirk_charged(self):
        n = 'Skirk'
        self.note(n, 'C · Absorb nearby Void Rifts')
        self.absorb_rifts()
        for i in range(3):
            self.hit(n, 'Seven-Phase Charged Attack', .18 + .1 * i, .881, 'charged',
                     talent='skill', units=1., icd='seven phase charged')
        self.step(.46)

    def neuv_rotation(self, combo):
        n = 'Neuvillette'
        self.swap(n)
        self.neuv_skill()
        # Put continuous application/healing into play before the short support buffs.
        for support in ('Furina', 'Escoffier', 'Vody', 'Citlali', 'Xilonen', 'Kazuha'):
            if support in self.builds:
                getattr(self, support.lower())()
        self.swap(n)
        # Use the opening Skill's drops before casting Q, leaving the new drops
        # available through the buff refresh and the two late Charged Attacks.
        q_cast = False
        if len(self.droplets()) < 3:
            self.neuv_skill()
            if len(self.droplets()) < 3:
                q_cast = self.neuv_burst()
        self.beam()
        if not q_cast:
            q_cast = self.neuv_burst()
        if len(self.droplets()) < 3 and not self.ready(n, 'skill'):
            wait = self.cooldown[n, 'skill'] - self.t
            # Wait briefly for a funded beam if Skill is close to refreshing.
            if wait <= 2.:
                self.step(max(0., wait))
        self.neuv_skill()
        self.beam()
        if combo == 'Refresh supports':
            if 'Kazuha' in self.builds:
                self.kazuha(burst=False)
            if 'Xilonen' in self.builds:
                self.xilonen(burst=False)
            self.swap(n)
        if not q_cast:
            q_cast = self.neuv_burst()
        if len(self.droplets()) < 3 or combo == 'Four beams':
            if self.ready(n, 'skill'):
                self.neuv_skill()
        self.beam()
        if combo == 'Four beams':
            if self.ready(n, 'skill'):
                self.neuv_skill()
            if len(self.droplets()) >= 3 or (self.cons(n) < 6 and q_cast):
                self.beam()
        return 24. if combo == 'Four beams' else 21.

    def droplets(self):
        droplets = self.state.setdefault('droplets', [])
        droplets[:] = [t for t in droplets if t > self.t]
        return droplets

    def new_droplets(self, amount):
        drops = self.droplets()
        drops.extend([self.t + 15.] * amount)
        del drops[:-12]

    def heal(self, target, amount, source=None):
        super().heal(target, amount, source)
        # Crown of Commiseration also counts overhealing (KQM TCL Neuvillette, C4).
        if (target == 'Neuvillette' and self.active == target and amount > 0. and self.cons(target) >= 4
                and self.proc(target, 'Crown of Commiseration', 4.)):
            self.new_droplets(1)

    def neuv_skill(self):
        n, k = 'Neuvillette', HYDRO['Neuvillette']
        if self.cast(n, 'skill', k['skill_cd'], 'E · O Tears, I Shall Repay'):
            self.hit(n, 'O Tears, I Shall Repay', .28, {'hp': k['skill_hp']}, 'skill', units=1.)
            self.later(.28, self.new_droplets, 3)
            self.particles(n, 4.)
            self.step(.53)

    def neuv_burst(self):
        n, k = 'Neuvillette', HYDRO['Neuvillette']
        if not self.cast(n, 'burst', k['burst_cd'], 'Q · O Tides, I Have Returned'):
            return False
        # The activation and both waterfalls share standard application ICD (KQM TCL Neuvillette).
        self.hit(n, 'O Tides, I Have Returned', .51, {'hp': k['burst_hp']}, 'burst', units=1., icd='neuvillette burst')
        for i in range(2):
            self.hit(n, 'Waterfall', .83 + .16 * i, {'hp': k['burst_waterfall_hp']}, 'burst', units=1.,
                     icd='neuvillette burst')
        self.later(.67, self.new_droplets, 6)
        self.step(1.03)
        return True

    def absorb_droplets(self, amount):
        droplets = self.droplets()
        taken = min(amount, len(droplets))
        del droplets[:taken]
        for _ in range(taken):
            self.heal('Neuvillette', .16 * self.stats('Neuvillette')['hp'])
        return taken

    def drain_neuv(self):
        n = 'Neuvillette'
        if self.hp[n] >= .50:
            self.hp_change(n, -.08)

    def beam(self):
        n = 'Neuvillette'
        if self.t >= self.seconds:
            return
        taken = self.absorb_droplets(3)
        self.note(n, f'CA · Equitable Judgment ({taken} droplets)')
        self.step(4. - taken)
        # Eight damage instances in a three-second beam; HP drain ticks separately.
        length = 3.
        if self.cons(n) >= 6:
            length += self.absorb_droplets(3)
        for i in range(8 + round((length - 3.) / .40)):
            self.hit(n, 'Equitable Judgment', .12 + .40 * i, {'hp': .1447}, 'charged', units=1., icd='judgment')
            if self.cons(n) >= 6 and i % 5 == 0:
                for extra in range(2):
                    self.hit(n, 'Equitable Judgment · C6 current', .12 + .40 * i + .04 * extra,
                             {'hp': .10}, 'charged', talent='passive')
        for i in range(round(length / .5)):
            self.later(.45 + .5 * i, self.drain_neuv)
        self.step(length + .22)
