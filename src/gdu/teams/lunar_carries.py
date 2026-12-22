"""Nefer Lunar-Bloom and Zibai Lunar-Crystallize team rotations."""
from __future__ import annotations

from .combat import LEVEL_MULT
from .lunar import LunarCombat

# Seconds between Lumi's attacks in Super Power Form: 274 frames for three, as measured by gcsim.
LUMI_S = 274 / 180


class LunarCarries(LunarCombat):
    def reaction(self, label, owner, element):
        super().reaction(label, owner, element)
        if label != 'Lunar-Bloom':
            return
        if self.live('Nefer: Seeds of Deceit'):
            self.state['seeds'] = min(5, self.state.get('seeds', 0) + 1)
        elif self.live('Nilou: Golden Chalice'):
            self.state['cores'] = min(5, self.state.get('cores', 0) + 1)
            self.later(.42, self.bountiful_core, owner)
        else:
            self.state['cores'] = min(5, self.state.get('cores', 0) + 1)
            self.later(6., self.bountiful_core, owner)

    def bountiful_core(self, owner):
        if not self.state.get('cores', 0) or self.live('Nefer: Seeds of Deceit'):
            return
        self.state['cores'] -= 1
        s = self.stats(owner)
        hp = self.stats('Nilou')['hp']
        golden = self.live('Nilou: Golden Chalice')
        bonus = min(4., max(0., (hp - 30000.) * .00009)) if golden else 0.
        raw = 2. * LEVEL_MULT * (1 + 16 * s['em'] / (s['em'] + 2000.) + bonus)
        self.record(owner, 'Bountiful Core' if golden else 'Dendro Core', 'dendro', 'reaction', 0., raw, reaction='Bloom')
        if self.active:
            self.hp_change(self.active, -min(.25, .05 * raw / self.stats(self.active)['hp']))
        if golden:
            self.buff('Nilou: Court of Dancing Petals', {'em': 100.}, 10.)

    def nefer_rotation(self, combo):
        n = 'Lauma'
        self.swap(n)
        self.note(n, 'N1 · Establish Dendro')
        self.hit(n, 'Lauma N1', .14, .74, 'normal', units=1., icd='Lauma normals')
        self.step(.29)
        self.columbina()
        self.lauma()
        self.nilou()
        self.nefer(combo)
        if self.live('Columbina: Moonlit Melancholy') and (self.state['dew'] >= 1. or self.state.get('moon dew', 0)):
            self.swap('Columbina')
            self.note('Columbina', 'CD · Moondew Cascade')
            self.columbina_charged()
            self.step(.67)
        return 20.6

    def columbina_charged(self):
        n = 'Columbina'
        if self.state['dew'] >= 1.:
            self.state['dew'] -= 1.
        else:
            self.state['moon dew'] -= 1
        # Moondew Cascade is a charged attack with its own Lunar-Bloom multiplier.
        for i in range(3):
            self.hit(n, 'Moondew Cascade', .30 + .10 * i, {'hp': .0190}, 'charged', element='dendro', lunar=True)

    def lauma(self):
        n = 'Lauma'
        self.swap(n)
        hold = int(self.state['dew'])
        label = 'hE · Hymn of Eternal Rest' if hold else 'tE · Frostgrove Sanctuary'
        if self.cast(n, 'skill', 12., label):
            self.state['dew'] -= hold
            self.hit(n, 'Frostgrove Sanctuary', .25, 2.845 if hold else 2.189, 'skill', units=1.)
            if hold:
                self.state['moon song'] = hold
                self.hit(n, 'Hymn of Eternal Rest', .35, {'em': 2.736 * hold}, 'skill', lunar=True)
            level = self.elemental_level(n, 'skill')
            shred = .025 * min(10, level) + .03 * max(0, level - 10)
            self.buff('Lauma: Sanctuary', {}, 15.)
            self.buff('Lauma: Shred', {'dendro_shred': shred, 'hydro_shred': shred}, 10.)
            self.summon('Lauma: Frostgrove', 15., 2., self.frostgrove, shred)
            self.particles(n, 3.)
            self.step(.81 if hold else .52)
        if self.cast(n, 'burst', 15., 'Q · Pale Hymn'):
            self.state['pale hymn'] = 18 + 6 * self.state.pop('moon song', 0)
            self.buff('Lauma: Pale Hymn', {'lunar_elevation': .25} if self.cons(n) >= 6 else {}, 15.)
            self.step(1.02)

    def frostgrove(self, shred):
        n = 'Lauma'
        self.hit(n, 'Frostgrove attack', 0., {'atk': 1.728, 'em': 3.456}, 'skill', units=1., icd='Frostgrove')
        self.buff('Lauma: Shred', {'dendro_shred': shred, 'hydro_shred': shred}, 10.)
        if self.cons(n) >= 6:
            self.hit(n, 'Frostgrove · C6', .1, {'em': 1.85}, 'skill', lunar=True, talent='passive')
            if self.live('Lauma: Pale Hymn'):
                self.state['pale hymn'] += 2

    def nilou(self):
        n = 'Nilou'
        self.swap(n)
        if self.cast(n, 'skill', 18., 'E N2 E · Whirling Steps'):
            for delay, label, mv in ((.20, 'Dance of Haftkarsvar', .0604), (.48, 'Dance N1', .0828),
                                     (.73, 'Dance N2', .0936), (1.03, 'Whirling Steps', .0835)):
                self.hit(n, label, delay, {'hp': mv}, 'skill', units=1., icd='Nilou dance')
            self.later(1.04, self.nilou_ring)
            self.buff('Ascendant Gleam: Hydro teammate', {'lunar_dmg': min(.36, .000006 * self.stats(n)['hp'])}, 20.)
            self.particles(n, 4.5, delay=1.45)
            self.step(1.23)
        if self.cast(n, 'burst', 18., 'Q · Lotus of Distant Waters'):
            self.buff('Ascendant Gleam: Hydro teammate', {'lunar_dmg': min(.36, .000006 * self.stats(n)['hp'])}, 20.)
            self.hit(n, 'Lotus of Distant Waters', .48, {'hp': .3318}, 'burst', units=1.)
            self.hit(n, 'Lingering Aeon', 2.12, {'hp': .4055}, 'burst', units=1.)
            self.step(.95)

    def nilou_ring(self):
        n = 'Nilou'
        self.buff('Nilou: Golden Chalice', {}, 30.)
        duration = 12. + 6. * (self.cons(n) >= 1)
        self.summon('Nilou ring', duration, 1.9, self.apply, n, 'hydro', 1., initial=.10)

    def nefer(self, combo):
        n = 'Nefer'
        self.swap(n)
        if not self.cast(n, 'skill', 9., 'E · Shadow Dance'):
            return
        self.buff('Nefer: Shadow Dance', {}, 9.)
        self.buff('Nefer: Seeds of Deceit', {}, 15.)
        self.state['seeds'] = min(5, self.state.get('seeds', 0) + self.state.pop('cores', 0))
        if self.cons(n) >= 4:
            self.buff('Nefer: Shadows', {'dendro_shred': .20}, 12.)
        if self.cons(n) >= 6:
            self.buff('Nefer: C6', {'lunar_elevation': .15}, 12., n)
        for sequence in range(2):
            if sequence:
                self.note(n, 'E · Renew Shadow Dance')
                self.buff('Nefer: Shadow Dance', {}, 9.)
            self.hit(n, 'Senet Strategy', .23, {'atk': 1.375, 'em': 2.75}, 'skill', units=1.)
            self.particles(n, 3.)
            if self.cons(n) >= 2:
                self.nefer_veil(2)
            self.step(.44)
            for _ in range(3):
                if self.t >= self.seconds:
                    return
                if self.state['dew'] < 1.:
                    self.step(.30)
                if self.state['dew'] < 1. and self.live('Columbina: Moonlit Melancholy') and self.state.get('moon dew', 0):
                    self.state['moon dew'] -= 1
                    self.add_dew(1.)
                self.nefer_phantasm(combo)
        veil = len(self.current_veils())
        if self.cast(n, 'burst', 15., f'Q · Judgment of the False with {veil} Veils'):
            self.state['veil'] = []
            self.buff('Nefer: Burst Veils', {'burst_dmg': .4 * self.talent_ratio(n, 'burst') * veil}, 1.8, n)
            self.hit(n, 'Judgment of the False', .36, {'atk': 4.044, 'em': 8.087}, 'burst', units=1.)
            self.hit(n, 'Judgment of the False · second hit', .78, {'atk': 6.065, 'em': 12.131}, 'burst', units=1.)
            self.step(1.05)

    def nefer_veil(self, stacks):
        old = self.current_veils()
        cap = 5 if self.cons('Nefer') >= 2 else 3
        veil = (old + [self.t] * stacks)[-cap:]
        self.state['veil'] = veil
        if len(veil) >= 3 and stacks:
            self.buff('Nefer: Veil of Falsehood', {'em': 200. if self.cons('Nefer') >= 2 else 100.}, 8., 'Nefer')
        return len(veil)

    def current_veils(self):
        duration = 14. if self.cons('Nefer') >= 2 else 9.
        return [t for t in self.state.get('veil', ()) if self.t - t < duration]

    def nefer_phantasm(self, combo):
        n = 'Nefer'
        veil = self.nefer_veil(self.state.pop('seeds', 0))
        if self.state['dew'] < 1.:
            self.note(n, 'C · Charged Attack while Dew regenerates')
            self.hit(n, 'Nefer Charged Attack', .34, 1.51, 'charged', units=1.)
            self.step(.63)
            return
        self.state['dew'] -= 1.
        self.note(n, 'CD · Phantasm Performance' if combo == 'Dash cancels' else 'C · Phantasm Performance')
        factor = 1 + .08 * veil
        self.hit(n, 'Phantasm Performance · first hit', .26, {'atk': .444, 'em': .887}, 'charged',
                 units=1., icd='Phantasm', talent='skill', factor=factor)
        if self.cons(n) >= 6:
            self.hit(n, 'Phantasm Performance · C6', .37, {'em': .85}, 'charged', lunar=True, talent='passive', factor=factor)
        else:
            self.hit(n, 'Phantasm Performance · second hit', .37, {'atk': .577, 'em': 1.153}, 'charged',
                     units=1., icd='Phantasm', talent='skill', factor=factor)
        c1 = .60 / self.talent_ratio(n, 'skill') if self.cons(n) >= 1 else 0.
        for i, mv in enumerate((1.728, 1.728, 2.304)):
            self.hit(n, f'Phantasm shade {i + 1}', .43 + .085 * i, {'em': mv + c1}, 'charged',
                     lunar=True, talent='skill', factor=factor)
        if self.cons(n) >= 6:
            self.hit(n, 'Phantasm Performance · final C6 hit', .66, {'em': 1.20}, 'charged',
                     lunar=True, talent='passive', factor=factor)
        self.step(.76 if combo == 'Dash cancels' else 1.05)

    def zibai_rotation(self, combo):
        self.linnea(combo == 'Front-loaded Lumi')
        self.columbina()
        n = 'Columbina'
        self.note(n, 'N1 · Establish Hydro')
        self.hit(n, 'Columbina N1', .12, .72, 'normal', units=1.)
        self.step(.30)
        self.illuga()
        self.zibai()
        return 21.5

    def linnea_catalog(self):
        n = 'Linnea'
        if self.cons(n):
            self.state['field catalog'] = min(18, self.state.get('field catalog', 0) + 6) if self.cons(n) < 6 else 18
            self.buff('Linnea: Field Catalog', {}, 10.)
        if self.cons(n) >= 4:
            for name in {n, self.active}:
                if name:
                    self.buff('Linnea: Adaptation', {'def_pct': .25}, 5., name)

    def linnea(self, ultimate=False):
        n = 'Linnea'
        self.swap(n)
        if self.cast(n, 'skill', 18., 'E · Summon Lumi'):
            self.buff('Linnea: Lumi', {'geo_shred': .30}, 25.)
            self.state['lumi step'] = 0
            self.linnea_catalog()
            self.summon('Linnea: Lumi', 25., LUMI_S, self.lumi, initial=.48)
            self.particles(n, 3.)
            self.step(.53)
            if ultimate:
                self.step(.48)
                self.note(n, 'E · Ultimate Power Form')
                self.summons['Linnea: Lumi'] = (-1, self.t)
                self.later(.26, self.lumi, True)
                self.step(.52)
        if self.cast(n, 'burst', 18., 'Q · Survival Guide in Extreme Conditions'):
            self.buff('Linnea: Lumi', {'geo_shred': .30}, 25.)
            self.state['lumi step'] = 0
            self.summon('Linnea: Lumi', 25., LUMI_S, self.lumi, initial=.70)
            for teammate in self.builds:
                self.heal(teammate, (2.88 * self.stats(n)['def'] + 1695.) * self.talent_ratio(n, 'burst'), n)
            self.summon('Linnea: Healing', 12., 2., self.linnea_heal)
            self.step(.93)

    def linnea_heal(self):
        n = 'Linnea'
        amount = (.576 * self.stats(n)['def'] + 339.) * self.talent_ratio(n, 'burst')
        self.heal(self.active, amount, n)

    def lumi(self, ultimate=False):
        n = 'Linnea'
        if self.active:
            self.state['linnea em'] = .05 * self.stats(n)['def']
            self.buff('Linnea: Field Research', {}, 8., self.active)
        if not ultimate:
            # Super Power Form: the Hammer first, then two Pummelers before the next one. It needs a Moondrift.
            step = self.state.get('lumi step', 0)
            hammer = step == 0 and self.live('Lunar-Crystallize: Moondrifts')
            if hammer or step:
                self.state['lumi step'] = (step + 1) % 3
            if not hammer:
                for i in range(2):
                    self.hit(n, 'Lumi Pound-Pound Pummeler', .35 * i, {'def': 1.728}, 'skill', units=1., icd='Lumi')
                return
        if self.live('Lunar-Crystallize: Moondrifts'):
            label = 'Lumi Million Ton Crush' if ultimate else 'Lumi Heavy Overdrive Hammer'
            self.hit(n, label, .30, {'def': 7.20 if ultimate else 1.80}, 'skill', lunar=True)
            if self.cons(n) >= 2:
                self.later(.32, self.moondrift_harmony, set(self.builds))
            if self.weapon(n, 'Golden Frostbound Oath'):
                r = self.refinement(n)
                self.buff('Golden Frostbound Oath: Self', {'geo': .40 * r, 'crystallize_dmg': .40 * r}, 6., n)
                self.buff('Golden Frostbound Oath: Party', {'geo': .20 * r, 'crystallize_dmg': .20 * r}, 6.)
        elif ultimate:
            self.hit(n, 'Lumi Million Ton Crush', .25, {'def': 7.20}, 'skill', units=1.)

    def illuga(self):
        n = 'Illuga'
        self.swap(n)
        if self.cast(n, 'skill', 10., 'E · Dawnstar Piercer'):
            self.hit(n, 'Dawnstar Piercer', .22, {'em': 8.69, 'def': 4.34}, 'skill', units=1.)
            self.particles(n, 3.)
            self.step(.47)
        self.note(n, 'N3 · Ready Aedon')
        for i, mv in enumerate((.845, .857, 1.028)):
            self.hit(n, f'Illuga N{i + 1}', .16 + .27 * i, mv, 'normal', element='phys')
        self.step(.83)
        if self.cast(n, 'burst', 15., 'Q · Nightingale’s Song'):
            self.hit(n, 'Nightingale’s Song', .40, {'em': 14.89, 'def': 7.44}, 'burst', units=2.)
            self.state['song constructs'] = self.live('Lunar-Crystallize: Moondrifts')
            self.state['song stacks'] = 21 + 15 * self.state['song constructs']
            self.state['song used'] = 0
            self.buff('Illuga: Nightingale’s Song', {}, 20.)
            self.step(.84)

    def illuga_song(self, name, lunar):
        n = 'Illuga'
        if name != self.active or not self.live('Illuga: Nightingale’s Song') or not self.state.get('song stacks', 0):
            return 0.
        self.state['song stacks'] -= 1
        self.state['song used'] += 1
        if self.cons(n) >= 2 and self.state['song used'] % 7 == 0:
            self.hit(n, 'Aedon’s coordinated attack', .13, {'em': 4., 'def': 2.}, 'burst', units=1., talent='passive')
        mv = (4.067 if lunar else .605) * self.talent_ratio(n, 'burst') + (1.60 if lunar else .24)
        return mv * self.stats(n)['em']

    def talent_effects(self, name, group, element, s):
        cr, cd, dmg, extra, mult = super().talent_effects(name, group, element, s)
        if self.lunar_kind == 'crystallize' and element == 'geo':
            if self.live('Illuga: Lightkeeper’s Oath', name):
                cr += .10 if self.cons('Illuga') >= 6 else .05
                cd += .30 if self.cons('Illuga') >= 6 else .10
            extra += self.illuga_song(name, lunar=False)
        if self.lunar_kind == 'crystallize' and name == self.active and self.live('Crystallize shield'):
            dmg += .15
        return cr, cd, dmg, extra, mult

    def zibai(self):
        n = 'Zibai'
        self.swap(n)
        if not self.cast(n, 'skill', 18., 'E · Lunar Phase Shift'):
            return
        self.state['radiance'] = 100. if self.cons(n) else 0.
        self.state['zibai stride'] = 0
        self.state['radiance time'] = self.t
        self.buff('Zibai: Lunar Phase Shift', {'crystallize_dmg': .30} if self.cons(n) >= 2 else {}, 15.)
        self.buff('Zibai: Moonfall', {}, 4., n)
        if self.cons('Illuga') >= 4 and self.live('Illuga: Nightingale’s Song'):
            self.buff('Illuga: Moonlight DEF', {'def_flat': 200.}, 20., n)
        self.step(.37)
        if self.cons(n):
            self.stride()
        for i in range(4):
            if not self.live('Zibai: Lunar Phase Shift') or self.t >= self.seconds:
                break
            self.zibai_normals(4)
            if i == 2:
                self.zibai_burst()
            self.stride()
        self.buff('Zibai: Lunar Phase Shift', {}, 0.)

    def zibai_normals(self, length):
        n = 'Zibai'
        self.note(n, f'N{length} · Lunar Phase Shift')
        for i, (parts, duration) in enumerate(zip(((1.018,), (.938,), (.622, .622), (1.569,)),
                                                  (.34, .36, .49, .58))):
            if i >= length or not self.live('Zibai: Lunar Phase Shift'):
                return
            for j, mv in enumerate(parts):
                self.hit(n, f'Lunar Phase N{i + 1}', .18 + .10 * j, {'def': mv}, 'normal', units=1.,
                         icd='Zibai normals', talent='skill')
            if self.proc(n, 'Radiance from normals', .5):
                self.radiance(5.)
            if i == 3:
                factor = 2.5 if self.cons(n) >= 4 and self.state.get('scattermoon', False) else 1.
                self.state['scattermoon'] = False
                self.hit(n, 'Lunar Phase N4 · Ascendant Gleam', .38, {'def': .53}, 'normal', lunar=True,
                         talent='skill', factor=factor)
            self.step(duration)

    def radiance(self, extra=0.):
        self.state['radiance'] = min(100., self.state['radiance'] + 10. * (self.t - self.state['radiance time']) + extra)
        self.state['radiance time'] = self.t
        return self.state['radiance']

    def stride(self):
        n = 'Zibai'
        while self.radiance() < 70. and self.live('Zibai: Lunar Phase Shift') and self.t < self.seconds:
            self.zibai_normals(1)
        if not self.live('Zibai: Lunar Phase Shift') or self.t >= self.seconds:
            return
        self.note(n, 'E · Spirit Steed’s Stride')
        self.tokens[n, 'Radiance from reaction'] = self.t
        radiant = self.state['radiance']
        self.state['radiance'] -= 70.
        level = self.cons(n)
        if level >= 6:
            self.state['radiance'] = 0.
            self.buff('Zibai: Gossamer', {'lunar_elevation': .016 * (radiant - 70.)}, 3., n)
        if not self.state['zibai stride'] and level:
            self.buff('Zibai: First Spirit Steed', {'crystallize_dmg': 2.2}, .36, n)
        self.state['zibai stride'] += 1
        self.state['scattermoon'] = level >= 4
        if self.weapon(n, 'Lightbearing Moonshard'):
            self.buff('Lightbearing Moonshard', {'crystallize_dmg': .64 * self.refinement(n)}, 5., n)
        extra = (5.50 if level >= 2 else .60) * self.stats(n)['def'] if self.live('Zibai: Moonfall', n) else 0.
        self.hit(n, 'Spirit Steed’s Stride', .19, {'def': 3.106}, 'skill', units=1.)
        self.hit(n, 'Spirit Steed’s Stride · lunar hit', .31, {'def': 2.537}, 'skill', lunar=True, additive=extra)
        self.particles(n, .67)
        self.step(.65)

    def zibai_burst(self):
        n = 'Zibai'
        if self.cast(n, 'burst', 15., 'Q · Tri-Sphere Eminence'):
            self.hit(n, 'Tri-Sphere Eminence', .40, {'def': 2.285}, 'burst', units=1.)
            self.hit(n, 'Tri-Sphere Eminence · lunar hit', .67, {'def': 3.199}, 'burst', lunar=True)
            end, buff = self.buffs['Zibai: Lunar Phase Shift', None]
            self.buffs['Zibai: Lunar Phase Shift', None] = end + 1.7, buff
            self.step(.93)
