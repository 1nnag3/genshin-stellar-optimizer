"""Lunar reaction rules, Columbina, and the Flins Lunar-Charged rotation."""
from __future__ import annotations

from collections import Counter
from itertools import product

from .combat import LEVEL_MULT
from .gear import LUNAR
from .supports import Supports


REACTION = {'charged': 'Lunar-Charged', 'bloom': 'Lunar-Bloom', 'crystallize': 'Lunar-Crystallize'}
DIRECT = {'charged': 3., 'bloom': 1., 'crystallize': 1.60}
RANK_WEIGHTS = (1., .5, 1. / 12, 1. / 12)


class LunarCombat(Supports):
    def __init__(self, *args, kind, **kwargs):
        super().__init__(*args, **kwargs)
        self.lunar_kind = kind
        self.lunar_sources = {}
        self.state.update(gravity=0., dew=0., moondrifts=[], harmony=set())
        for name in self.builds:
            if self.weapon(name, 'A Thousand Floating Dreams'):
                other = tuple(n for n in self.builds if n != name)
                r = self.refinement(name)
                same = sum(self.element(n) == self.element(name) for n in other)
                self.buff('A Thousand Floating Dreams: self', {'em': 32. * r * same,
                          self.element(name): .10 * r * (3 - same)}, self.seconds, name)
                for teammate in other:
                    self.buff('A Thousand Floating Dreams:' + name,
                              {'em': 38. + 2. * self.builds[name].refinement}, self.seconds, teammate)
        if kind == 'crystallize':
            geo = sum(self.element(n) == 'geo' for n in self.builds) - 1
            hydro = sum(self.element(n) == 'hydro' for n in self.builds)
            self.buff('Zibai: Layered Peaks', {'def_pct': .15 * geo, 'em': 60. * hydro}, self.seconds, 'Zibai')

    def run(self, model, combo):
        rotate = getattr(self, model + '_rotation')
        while self.t < self.seconds:
            self.rotations.append(self.t)
            start = self.t
            cycle = rotate(combo)
            self.step(max(.01, start + cycle - self.t))
        return self.result()

    def stats(self, name):
        s = super().stats(name)
        if name == 'Flins':
            if self.cons(name) >= 4:
                s['atk'] += .20 * s['base_atk']
                s['em'] += min(220., .10 * s['atk'])
            else:
                s['em'] += min(160., .08 * s['atk'])
        if name == 'Columbina':
            stacks = self.state.get('gravity crit', ())
            s['cr'] += .05 * min(3, sum(self.t - t < 10. for t in stacks))
        if name == 'Linnea' and self.weapon(name, 'Golden Frostbound Oath'):
            s['def'] += .16 * self.refinement(name) * s['base_def']
        return s

    def lunar_base_bonus(self):
        bonus = min(.07, .000002 * self.stats('Columbina')['hp'])
        if self.lunar_kind == 'charged':
            bonus += sum(min(.14, .00007 * self.stats(n)['atk']) for n in ('Flins', 'Ineffa'))
        elif self.lunar_kind == 'bloom':
            bonus += min(.14, .000175 * self.stats('Lauma')['em'])
            bonus += min(.14, .000175 * self.stats('Nefer')['em'])
        else:
            bonus += min(.14, .00007 * self.stats('Zibai')['def'])
            bonus += min(.14, .00007 * self.stats('Linnea')['def'])
        return bonus

    def lunar_value(self, name, s, raw, additive=0., direct=False):
        kind = self.lunar_kind
        bonus = s['lunar_dmg'] + s[kind + '_dmg']
        bonus += .10 * (self.live('Gleaming Moon: Intent') + self.live('Gleaming Moon: Devotion'))
        b = self.builds[name]
        if b.has('AubadeOfMorningstarAndMoon') and (self.active != name or self.t < self.last_swap + 3.):
            bonus += .60
        if name == 'Flins':
            bonus += .20
        if b.weapon == "Prospector's Shovel":
            bonus += .24 * self.refinement(name)
        if self.live('Columbina: Moonlit Melancholy'):
            bonus += self.state['columbina domain bonus']
        elevation = s['lunar_elevation']
        if self.cons('Columbina'):
            elevation += .015
        if self.cons('Columbina') >= 2:
            elevation += .07
        if kind == 'charged' and self.cons('Flins') >= 6:
            elevation += .45 if name == 'Flins' else .10
        cr, cd = s['cr'], s['cd'] + s['lunar_cd']
        if b.has('NightOfTheSkysUnveiling') and self.live('Night: Intent', name):
            cr += .30
        if kind == 'crystallize' and self.live('Illuga: Lightkeeper’s Oath', name):
            cr += .10 if self.cons('Illuga') >= 6 else .05
            cd += .30 if self.cons('Illuga') >= 6 else .10
        if direct:
            additive += self.lunar_additive(name, s)
        raw = raw * (1 + self.lunar_base_bonus()) * (1 + 6 * s['em'] / (s['em'] + 2000.) + bonus) + additive
        return raw * (1 + elevation), min(1., max(0., cr)), cd

    def lunar_additive(self, name, s):
        flat = 0.
        if self.lunar_kind == 'bloom' and self.live('Lauma: Pale Hymn') and self.state['pale hymn']:
            if self.proc('Lauma', 'Pale Hymn stack', .05):
                self.state['pale hymn'] -= 1
                flat += (4. * self.talent_ratio('Lauma', 'burst') + 4. * (self.cons('Lauma') >= 2)) * self.stats('Lauma')['em']
        if self.lunar_kind == 'crystallize':
            flat += self.illuga_song(name, lunar=True)
            if name != 'Linnea' and self.live('Linnea: Field Catalog') and self.state.get('field catalog', 0):
                self.state['field catalog'] -= 1
                flat += .75 * self.stats('Linnea')['def']
        return flat

    def lunar_hit(self, name, label, element, units, raw, additive, stats, resistance):
        raw, cr, cd = self.lunar_value(name, stats, raw * DIRECT[self.lunar_kind], additive, direct=True)
        self.record(name, label, element, 'lunar', units, raw * (1 + cr * cd), resistance, REACTION[self.lunar_kind])
        if units:
            self.apply(name, element, units)
        self.lunar_effects(name)

    def ranked_reaction(self, label, element, names, multiplier):
        names = [n for n in self.builds if n in names]
        if not names:
            return
        values = [self.lunar_value(n, self.stats(n), LEVEL_MULT * multiplier) for n in names]
        contributions = [0.] * len(names)
        # Each contributor rolls crit before their reaction damage is ranked.
        for rolls in product((False, True), repeat=len(names)):
            chance = 1.
            damage = []
            for did_crit, (raw, cr, cd) in zip(rolls, values):
                chance *= cr if did_crit else 1 - cr
                damage.append(raw * (1 + did_crit * cd))
            for i, rank in zip(sorted(range(len(names)), key=damage.__getitem__, reverse=True), RANK_WEIGHTS):
                contributions[i] += chance * rank * damage[i]
        for name, raw in zip(names, contributions):
            self.record(name, label, element, 'reaction', 0., raw, reaction=REACTION[self.lunar_kind])
            self.lunar_effects(name)

    def lunar_application(self, owner, element, units):
        kind = self.lunar_kind
        if kind == 'crystallize' and element == 'geo' and self.gauge('hydro') > 0.:
            names = {owner, self.aura_owner['hydro']}
            self.adjust_aura('hydro', self.gauge('hydro') - .5 * units)
            self.moondrift_application(names)
            self.lunar_reaction(owner, 'hydro')
            return True
        pair = {'charged': ('hydro', 'electro'), 'bloom': ('hydro', 'dendro')}.get(kind, ())
        if element not in pair:
            return False
        other = pair[1 - pair.index(element)]
        if self.gauge(other) <= 0.:
            return False
        if kind == 'charged':
            self.adjust_aura(element, max(self.gauge(element), .8 * units), owner)
            for name in (owner, self.aura_owner[other]):
                self.lunar_sources[name] = self.t + 5.
            if not self.live('Lunar-Charged: cloud'):
                cloud = next(self.serial)
                self.state['cloud token'] = cloud
                self.later(2.1, self.cloud_tick, cloud)
            self.buff('Lunar-Charged: cloud', {}, 5.)
        else:
            self.adjust_aura(other, self.gauge(other) - (2. if element == 'dendro' else .5) * units)
            self.buff('Lunar-Bloom: Dew generation', {}, 2.5)
            if not self.state.get('dew ticking'):
                self.state['dew ticking'] = True
                self.add_dew(1.)
                self.later(2.5, self.dew_tick)
            if self.live('Nefer: Shadow Dance') and self.proc('Nefer', 'Slither', 1.5):
                em = self.stats('Nefer')['em']
                bonus = min(.50, max(0., (em - 500.) * .001))
                self.add_dew(.50 * (1 + bonus + .25 * (self.cons('Nefer') >= 4)))
        self.lunar_reaction(owner, other)
        return True

    def lunar_reaction(self, owner, other):
        self.reaction(REACTION[self.lunar_kind], owner, other)
        self.lunar_effects(owner)
        if self.live('Columbina: Gravity') and self.proc('Columbina', 'Gravity gain', 2.):
            self.state['gravity'] += 20. * (1.34 if self.cons('Columbina') >= 2 else 1.)
            if self.state['gravity'] >= 60.:
                self.state['gravity'] = 0.
                self.gravity_interference()
        # Lunar-Bloom gains 12%, and 12% more in Ascendant Gleam, which every Nefer team here has. The 48% is for Bloom.
        if self.weapon(owner, 'Blackmarrow Lantern'):
            self.buff('Blackmarrow Lantern', {'bloom_dmg': .24 * self.refinement(owner)}, 8., owner)
        if self.weapon(owner, "Nightweaver's Looking Glass"):
            self.buff('Nightweaver: Lunar-Bloom', {'em': 60. * self.refinement(owner)}, 4., owner)
            if self.live('Nightweaver: Skill', owner):
                self.buff('Nightweaver: Both', {'bloom_dmg': .40 * self.refinement(owner)}, 4., owner)
        if self.weapon(owner, 'Moonpiercer') and self.proc(owner, 'Moonpiercer', 20.):
            self.buff('Moonpiercer leaf', {'atk_pct': .16 * self.refinement(owner)}, 12., self.active)

    def lunar_effects(self, name):
        if self.weapon(name, 'Bloodsoaked Ruins'):
            r = self.refinement(name)
            self.buff('Bloodsoaked Ruins: critical damage', {'lunar_cd': .28 * r}, 6., name)
            if self.proc(name, 'Bloodsoaked Ruins: Energy', 14.):
                self.refund(name, 12. + 3. * (self.builds[name].refinement - 1), 'Bloodsoaked Ruins')
        if self.weapon(name, "Nocturne's Curtain Call"):
            rank = self.builds[name].refinement - 1
            self.buff('Nocturne: Lunar hit', {'hp_pct': .14 + .02 * rank, 'lunar_cd': .60 + .20 * rank}, 4., name)
            if self.proc(name, 'Nocturne: Energy', 18.):
                self.refund(name, 14. + rank, "Nocturne's Curtain Call")
        if self.weapon(name, 'Reliquary of Truth'):
            r = self.refinement(name)
            em_bonus = 40. * r if self.live('Secret of Lies', name) else 0.
            cd_bonus = .36 if em_bonus else .24
            self.buff('Reliquary: Lunar hit', {'lunar_cd': cd_bonus * r, 'em': em_bonus}, 4., name)
        if self.builds[name].has('SilkenMoonsSerenade'):
            self.buff('Gleaming Moon: Devotion', {'em': 120.}, 8.)

    def cloud_tick(self, token):
        if token != self.state['cloud token']:
            return
        if not all(self.gauge(e) > 0. for e in ('hydro', 'electro')):
            self.buff('Lunar-Charged: cloud', {}, 0.)
            return
        names = {n for n, end in self.lunar_sources.items() if self.t < end}
        self.ranked_reaction('Thundercloud', 'electro', names, 1.8)
        for element in ('hydro', 'electro'):
            self.adjust_aura(element, self.gauge(element) - .4)
        if self.live('Lunar-Charged: cloud'):
            self.later(2.1, self.cloud_tick, token)

    def add_dew(self, amount):
        self.state['dew'] = min(3., self.state['dew'] + amount)

    def dew_tick(self):
        if self.live('Lunar-Bloom: Dew generation'):
            self.add_dew(1.)
            self.later(2.5, self.dew_tick)
        else:
            self.state['dew ticking'] = False

    def moondrift_application(self, contributors):
        if self.live('Illuga: Nightingale’s Song') and not self.state.get('song constructs'):
            self.state['song constructs'] = True
            self.state['song stacks'] += 15
        self.state['moondrifts'] = [t for t in self.state['moondrifts'] if self.t - t < 15.] + [self.t]
        self.state['harmony'].update(contributors)
        self.buff('Crystallize shield', {}, 12.)
        if len(self.state['moondrifts']) >= 3:
            self.moondrift_harmony(self.state.pop('harmony'))
            self.state['harmony'] = set()
            self.state['moondrifts'] = []
            self.buff('Lunar-Crystallize: Moondrifts', {}, 15.)
        else:
            self.buff('Lunar-Crystallize: Moondrifts', {}, 15.)
        if self.live('Zibai: Lunar Phase Shift') and self.proc('Zibai', 'Radiance from reaction', 4.):
            self.radiance(35.)

    def moondrift_harmony(self, names):
        self.ranked_reaction('Moondrift Harmony', 'geo', names, .96 * 3)
        if self.live('Columbina: Moonlit Melancholy'):
            # Expected-value extra strike at the field's 33% probability.
            self.ranked_reaction('Moonlit Melancholy · extra Moondrift', 'geo', names, .96 * .33)
        self.buff('Zibai: Moonfall', {}, 4., 'Zibai')
        self.linnea_catalog()
        if self.cons('Linnea') >= 2:
            self.buff('Linnea: Harmony critical damage', {'cd': .40}, 8.)

    def columbina(self, reverse=False):
        self.swap('Columbina')
        if reverse:
            self.columbina_burst()
            self.columbina_skill()
        else:
            self.columbina_skill()
            self.columbina_burst()

    def columbina_skill(self):
        n, k = 'Columbina', LUNAR['Columbina']
        if not self.cast(n, 'skill', k['skill_cd'], 'E · Eternal Tides'):
            return
        self.state['gravity'] = 0.
        self.hit(n, 'Eternal Tides', .24, {'hp': k['skill_hp']}, 'skill', units=1.)
        self.buff('Columbina: Gravity', {}, 25.)
        self.summon('Columbina: Ripples', 25., 2., self.columbina_ripple)
        if self.cons(n) and self.proc(n, 'Columbina C1', 15.):
            self.later(.26, self.gravity_interference)
        self.step(.64)

    def columbina_burst(self):
        n, k = 'Columbina', LUNAR['Columbina']
        if self.cast(n, 'burst', k['burst_cd'], 'Q · Moonlit Melancholy'):
            self.hit(n, 'Moonlit Melancholy', .47, {'hp': k['burst_hp']}, 'burst', units=2.)
            level = self.elemental_level(n, 'burst')
            self.state['columbina domain bonus'] = .20 + .02 * min(level, 10) + .015 * max(0, level - 10)
            self.later(.48, self.buff, 'Columbina: Moonlit Melancholy', {}, 20.)
            if self.lunar_kind == 'bloom':
                self.state['moon dew'] = 1
            self.step(1.14)

    def columbina_ripple(self):
        n, k = 'Columbina', LUNAR['Columbina']
        self.hit(n, 'Lunar Ripple', 0., {'hp': k['ripple_hp']}, 'skill', units=1., icd='Lunar Ripple')
        if self.proc(n, 'Columbina particles', 3.5):
            self.particles(n, 1.5)

    def gravity_interference(self):
        n, k = 'Columbina', LUNAR['Columbina']
        if self.cons(n) >= 2:
            self.buff('Moon Ascendant', {'hp_pct': .40}, 8., n)
        if self.lunar_kind == 'charged':
            self.hit(n, 'Gravity Interference · charged', .04, {'hp': k['gi_lc_hp']}, 'skill', element='electro', lunar=True)
            if self.cons(n):
                self.refund(self.active, 6., 'Gravity Interference')
            if self.cons(n) >= 2:
                self.buff('Moon Ascendant: ATK', {'flat': .01 * self.stats(n)['hp']}, 8., self.active)
        elif self.lunar_kind == 'bloom':
            for i in range(5):
                self.hit(n, 'Gravity Interference · bloom', .04 + .10 * i, {'hp': .0253}, 'skill', element='dendro', lunar=True)
            if self.cons(n) >= 2:
                self.buff('Moon Ascendant: EM', {'em': .002 * self.stats(n)['hp']}, 8., self.active)
        else:
            self.hit(n, 'Gravity Interference · crystallize', .04, {'hp': .1588}, 'skill', element='geo', lunar=True)
            if self.cons(n):
                self.buff('Columbina: C1 shield', {}, 8.)
            if self.cons(n) >= 2:
                defense = .01 * self.stats(n)['hp']
                self.buff('Moon Ascendant: DEF', {'def_flat': defense}, 8., self.active)
        self.state.setdefault('gravity crit', []).append(self.t)

    def cast_effects(self, name, group):
        super().cast_effects(name, group)
        if name == 'Illuga' and group in ('skill', 'burst'):
            for target in self.builds:
                if target != name:
                    self.buff('Illuga: Lightkeeper’s Oath', {'em': 80. if self.cons(name) >= 6 else 50.}, 20., target)
        if self.weapon(name, "Nightweaver's Looking Glass") and group == 'skill':
            self.buff('Nightweaver: Skill', {'em': 60. * self.refinement(name)}, 4., name)
        if self.weapon(name, 'Bloodsoaked Ruins') and group == 'burst':
            self.buff('Bloodsoaked Ruins: cast', {'charged_dmg': .36 * self.refinement(name)}, 3.5, name)
        if self.weapon(name, 'Wandering Evenstar') and self.proc(name, 'Wandering Evenstar', 10.):
            attack = .24 * self.refinement(name) * self.stats(name)['em']
            for target in self.builds:
                self.buff('Wandering Evenstar', {'flat': attack if target == name else .30 * attack}, 12., target)

    def after_hit(self, name, group, element, lunar, s):
        super().after_hit(name, group, element, lunar, s)
        if self.active == name and self.builds[name].has('NightOfTheSkysUnveiling'):
            self.buff('Night: Intent', {}, 4., name)
            self.buff('Gleaming Moon: Intent', {}, 4.)
        if self.builds[name].has('SilkenMoonsSerenade') and element != 'phys':
            self.buff('Gleaming Moon: Devotion', {'em': 120.}, 8.)
        if self.weapon(name, 'Key of Khaj-Nisut') and group == 'skill' and self.proc(name, 'Key stack', .3):
            r = self.refinement(name)
            stacks = min(3, self.state.get(('key stacks', name), 0) + 1) if self.live('Key: Self', name) else 1
            self.state['key stacks', name] = stacks
            self.buff('Key: Self', {'em': s['hp'] * .0012 * stacks * r}, 20., name)
            if stacks == 3:
                self.buff('Key: Party', {'em': s['hp'] * .002 * r}, 20.)
        if name == 'Sucrose' and group in ('skill', 'burst'):
            for target in self.builds:
                if target != name:
                    self.buff('Sucrose: Mollis Favonius', {'em': s['em'] * .20}, 8., target)
        if self.lunar_kind == 'crystallize' and (self.live('Crystallize shield') or self.live('Columbina: C1 shield')):
            if self.active == name:
                self.buff('Geo Resonance', {'geo_shred': .20}, 15.)
        if element == 'hydro' and 'Nilou' in self.builds and self.cons('Nilou') >= 2 and self.live('Nilou: Golden Chalice'):
            self.buff('Nilou: Starry Skies Hydro', {'hydro_shred': .35}, 10.)

    def reaction(self, label, owner, element):
        super().reaction(label, owner, element)
        if owner == 'Sucrose' and label == 'Swirl':
            for target in self.builds:
                if self.element(target) == element:
                    self.buff('Sucrose: Catalyst Conversion', {'em': 50.}, 8., target)
        if owner == 'Illuga' and self.active == 'Illuga' and label in ('Crystallize', 'Lunar-Crystallize'):
            if self.cons('Illuga') >= 1 and self.proc('Illuga', 'Illuga C1', 15.):
                self.refund('Illuga', 12., 'Illuga C1')
        if self.lunar_kind == 'bloom' and label == 'Lunar-Bloom':
            self.buff('Dendro Resonance: Bloom', {'em': 30.}, 6.)
            if self.cons('Nilou') >= 2 and self.live('Nilou: Golden Chalice'):
                self.buff('Nilou: Starry Skies', {'dendro_shred': .35}, 10.)
            if self.cons('Lauma') and self.live('Lauma: Sanctuary') and self.proc('Lauma', 'Meadow restoration', 1.9):
                self.heal(self.active, 5. * self.stats('Lauma')['em'], 'Lauma')

    def flins_rotation(self, combo):
        self.ineffa()
        self.columbina(reverse=True)
        self.sucrose(burst=True)
        self.flins(combo)
        self.sucrose(burst=False)
        return 20.5

    def ineffa(self):
        n, k = 'Ineffa', LUNAR['Ineffa']
        self.swap(n)
        if self.cast(n, 'skill', k['skill_cd'], 'E · Cleaning Module'):
            self.hit(n, 'Cleaning Module', .23, k['skill'], 'skill', units=1.)
            self.birgitta()
            self.step(.55)
        if self.cast(n, 'burst', k['burst_cd'], 'Q · Supreme Instruction: Cyclonic Exterminator'):
            self.hit(n, 'Cyclonic Exterminator', .45, k['burst'], 'burst', units=1.)
            if self.cons(n) >= 2:
                self.hit(n, 'Punishment Edict', 1.45, 3., 'burst', element='electro', lunar=True, talent='passive')
            self.birgitta()
            self.step(1.03)

    def birgitta(self):
        n = 'Ineffa'
        self.buff('Ineffa: Birgitta', {}, 20., n)
        self.buff('Ineffa: EM', {'em': .06 * self.stats(n)['atk']}, 20.)
        if self.cons(n):
            self.buff('Ineffa: Rectifying Processor', {'charged_dmg': min(.50, .00025 * self.stats(n)['atk'])}, 20.)
        if self.weapon(n, 'Fractured Halo'):
            self.buff('Fractured Halo: Shield', {'charged_dmg': .40 * self.refinement(n)}, 20.)
        self.summon('Birgitta', 20., 2., self.birgitta_tick, initial=.75)

    def birgitta_tick(self):
        n = 'Ineffa'
        self.hit(n, 'Birgitta · Discharge', 0., LUNAR[n]['birgitta_discharge'], 'skill', units=1.)
        if self.live('Lunar-Charged: cloud'):
            self.hit(n, 'Birgitta · Overclocking Circuit', .04, .65, 'skill', lunar=True, talent='passive')
        if self.proc(n, 'Birgitta particles', 3.5):
            self.particles(n, 1.)

    def sucrose(self, burst):
        n, k = 'Sucrose', LUNAR['Sucrose']
        self.swap(n)
        if burst and self.cast(n, 'burst', 20., 'Q · Forbidden Creation'):
            duration = 8. if self.cons(n) >= 2 else 6.
            absorb = next((e for e in ('hydro', 'electro') if self.gauge(e)), None)
            if absorb and self.cons(n) >= 6:
                self.buff('Sucrose: C6', {absorb: .20}, duration)
            self.summon('Sucrose: Butterfly', duration, 2., self.sucrose_butterfly, absorb, initial=1.05)
            self.step(.68)
        if self.cast(n, 'skill', 15., 'E · Astable Anemohypostasis'):
            self.hit(n, 'Astable Anemohypostasis', .24, k['skill'], 'skill', units=1.)
            self.particles(n, 4.)
            self.step(.49)
            if self.weapon(n, 'Sacrificial Fragments') and self.proc(n, 'Sacrificial Fragments', 30. - 3.5 * (self.builds[n].refinement - 1)):
                self.cooldown[n, 'skill'] = self.t
            elif self.cons(n) and self.proc(n, 'Sucrose C1', 15.):
                self.cooldown[n, 'skill'] = self.t
        if self.t < self.seconds:
            self.note(n, 'N1 · Swirl')
            self.hit(n, 'Wind Spirit N1', .13, .596, 'normal', units=1., icd='wind NA')
            self.step(.30)
        em = self.stats(n)['em']
        self.buff('Ascendant Gleam: Anemo teammate', {'lunar_dmg': min(.36, .000225 * em)}, 20.)

    def sucrose_butterfly(self, absorb):
        n, k = 'Sucrose', LUNAR['Sucrose']
        self.hit(n, 'Forbidden Creation', 0., k['burst_dot'], 'burst', units=1.)
        if absorb:
            self.hit(n, 'Forbidden Creation · absorption', .03, k['burst_absorb'], 'burst', element=absorb, units=1.)

    def flins(self, combo):
        n, k = 'Flins', LUNAR['Flins']
        self.swap(n)
        if combo == 'Full Burst opener' and self.cast(n, 'burst', 15., 'Q · Ancient Ritual: Cometh the Night'):
            self.hit(n, 'Ancient Ritual · initial hit', .47, 4.677, 'burst', units=2.)
            for i in range(4 if self.live('Lunar-Charged: cloud') else 2):
                self.hit(n, 'Ancient Ritual · middle hit', .61 + .11 * i, .292, 'burst', lunar=True)
            self.hit(n, 'Ancient Ritual · final hit', 1.12, 2.105, 'burst', lunar=True)
            self.step(1.38)
        if not self.cast(n, 'skill', 12., 'E · Manifest Flame'):
            return
        self.buff('Flins: Manifest Flame', {}, 10., n)
        self.step(.33)
        self.flins_normals(2 if self.cons(n) else 1)
        self.spearstorm()
        self.flins_normals(4)
        self.step(.15)
        self.flins_normals(3 if self.cons(n) else 4)
        self.step(.15)
        if not self.cons(n):
            self.flins_normals(2)
        self.spearstorm()
        self.flins_normals(4)
        if self.cons(n):
            self.step(.15)
            self.flins_normals(2)
            self.spearstorm()
            self.flins_normals(2)

    def flins_normals(self, length):
        n = 'Flins'
        for i, components in enumerate(((1.048,), (1.058,), (1.311,), (.751, .751), (1.80,))[:length]):
            infused = self.live('Flins: Manifest Flame', n)
            if self.t >= self.seconds or not infused:
                return
            for j, part in enumerate(components):
                self.hit(n, f'Manifest Flame N{i + 1}', .14 + j * .09, part, 'normal', talent='skill', units=1., icd='Flins normals')
            if self.state.pop('flins c2', False):
                self.hit(n, 'Thundered Mandate', .16, .50, 'normal', lunar=True, talent='passive')
                self.buff('Flins: Thundered Mandate', {'electro_shred': .25}, 7.)
            if self.proc(n, 'Manifest Flame particles', 1.9):
                self.particles(n, 1.)
            self.step((.38, .40, .45, .48, .55)[i])

    def spearstorm(self):
        n, k = 'Flins', LUNAR['Flins']
        if self.t >= self.seconds or not self.live('Flins: Manifest Flame', n):
            return
        remaining = self.cooldown.get((n, 'spearstorm'), 0.) - self.t
        if remaining > 0.:
            self.step(remaining)
        if not self.live('Flins: Manifest Flame', n):
            return
        if self.cast(n, 'spearstorm', 4. if self.cons(n) else 6., 'E · Northland Spearstorm'):
            self.hit(n, 'Northland Spearstorm', .25, k['spearstorm'], 'skill', units=1., talent='skill')
            if self.cons(n) and self.proc(n, 'Flins C1', 5.5):
                self.refund(n, 8., 'Flins C1')
            if self.cons(n) >= 2:
                self.state['flins c2'] = True
            self.step(.43)
            if self.cast(n, 'burst', 0., 'sQ · Thunderous Symphony', cost=30.):
                self.hit(n, 'Thunderous Symphony', .27, k['short_burst_direct'], 'burst', lunar=True, units=1.)
                if self.live('Lunar-Charged: cloud'):
                    self.hit(n, 'Thunderous Symphony · Ascendant Gleam', .42, k['short_burst_extra_direct'], 'burst', lunar=True)
                self.step(.65)
