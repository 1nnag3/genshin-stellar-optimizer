"""Supports shared by the Melt, Freeze and Neuvillette rotations."""
from __future__ import annotations

from .combat import Combat
from .gear import HYDRO


NATLAN = frozenset(('Mavuika', 'Xilonen', 'Citlali'))


class Supports(Combat):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        elements = [self.element(name) for name in self.builds]
        for element, stat, value in (('hydro', 'hp_pct', .25), ('pyro', 'atk_pct', .25)):
            if elements.count(element) >= 2:
                self.buff('Resonance:' + element, {stat: value}, self.seconds)
        if elements.count('dendro') >= 2:
            self.buff('Dendro Resonance', {'em': 50.}, self.seconds)
        if 'Xilonen' in self.builds and self.cons('Xilonen') >= 2:
            for name in self.builds:
                if self.element(name) == 'geo':
                    self.buff('Xilonen: C2 Geo', {'common': .50}, self.seconds, name)

    def stats(self, name):
        s = super().stats(name)
        w = self.builds[name].weapon
        hp_pct = 0.
        if name == 'Furina' and self.live('Furina: Fanfare') and self.cons(name) >= 2:
            hp_pct += min(1.40, .0035 * max(0., self.state['fanfare'] - 400.))
        if w == 'Splendor of Tranquil Waters':
            stacks = self.state.get(('splendor hp', name), ())
            hp_pct += .14 * self.refinement(name) * min(2, sum(self.t - t < 6. for t in stacks))
        if w == 'Hymn of the Maelstrom':
            hp_pct += .04 * self.hymn_stacks() * self.refinement(name)
            s['healing'] += .04 * self.refinement(name)
        s['hp_pct'] += hp_pct
        s['hp'] += s['base_hp'] * hp_pct
        if name == self.active and 'Vody' in self.builds and self.weapon('Vody', 'Hymn of the Maelstrom'):
            heal_hp = s['hp'] if name == 'Vody' else self.stats('Vody')['hp']
            attack = min(.08, .000004 * max(0., heal_hp - 40000.))
            s['atk'] += attack * s['base_atk'] * self.hymn_stacks() * self.refinement('Vody')
        if name != 'Kazuha' and 'Kazuha' in self.builds and self.weapon('Kazuha', "Xiphos' Moonlight"):
            s['er'] += super().stats('Kazuha')['em'] * .000108 * self.refinement('Kazuha')
        if name == self.active and self.hp[name] > .70 and self.live('Bennett: Inspiration'):
            self.bennett_buff(name, s)
        elif name == self.active and self.live('Bennett: Inspiration') and self.cons('Bennett'):
            self.bennett_buff(name, s)
        if name == self.active and self.live('Linnea: Field Research', name):
            s['em'] += self.state['linnea em']
        return s

    def hymn_stacks(self):
        stacks = min(3, sum(self.t - t < 10. for t in self.state.get('hymn heals', ())))
        return stacks * (1.75 if self.live('Hymn of the Maelstrom: reaction') else 1.)

    def bennett_buff(self, name, stats):
        stats['atk'] += self.state['bennett atk']
        if self.cons('Bennett') >= 6 and self.builds[name].kit['weapon_type'] in ('sword', 'polearm', 'claymore'):
            stats['pyro'] += .15

    def elemental_level(self, name, group):
        build = self.builds[name]
        index = 1 if group == 'skill' else 2
        extra = 3 * ((build.cons >= 3 and build.kit.get('c3_target') == group) or
                     (build.cons >= 5 and build.kit.get('c5_target') == group))
        if group == 'skill' and 'Skirk' in self.builds and all(
                self.element(n) in ('hydro', 'cryo') for n in self.builds):
            extra += 1
        return min(15, build.talents[index] + extra)

    def cast_effects(self, name, group):
        super().cast_effects(name, group)
        if name == 'Escoffier' and group in ('skill', 'burst'):
            # Pre-Dinner Dance is a separate 15 s cast buff, unlike her on-hit RES shred.
            if self.cons(name) and all(self.element(n) in ('hydro', 'cryo') for n in self.builds):
                self.buff('Escoffier: Pre-Dinner Dance', {}, 15.)
            if group == 'skill' and self.cons(name) >= 2:
                self.buff('Escoffier: Freshly-Prepped Delicacy', {}, 15.)
                self.state['escoffier garnish'] = 5

    def talent_ratio(self, name, group):
        ratio = self.builds[name].level_multiplier(group)
        if group == 'skill' and 'Skirk' in self.builds and all(
                self.element(n) in ('hydro', 'cryo') for n in self.builds):
            from ..data import talent_ratio
            return talent_ratio({}, 'skill', 0, {'skill': self.elemental_level(name, group)})
        return ratio

    def reaction(self, label, owner, element):
        super().reaction(label, owner, element)
        if owner == 'Kazuha' and label == 'Swirl':
            self.buff('Kazuha:' + element, {element: .0004 * self.stats(owner)['em']}, 8.)
        if label == 'Frozen' and 'Vody' in self.builds and self.weapon('Vody', 'Hymn of the Maelstrom'):
            self.buff('Hymn of the Maelstrom: reaction', {}, 5.)
        if label in ('Frozen', 'Melt') and 'Citlali' in self.builds and self.live('Citlali: Itzpapa'):
            shred = .20 + .20 * (self.cons('Citlali') >= 2)
            self.buff('Citlali: Mamaloaco', {'hydro_shred': shred, 'pyro_shred': shred}, 12.)
            if self.proc('Citlali', 'Mamaloaco', 8.):
                self.citlali_add_points(16)
                if self.cons('Citlali'):
                    self.state['stellar blades'] = self.state.get('stellar blades', 0) + 3
        if label == 'Frozen' and 'Skirk' in self.builds and self.proc('Skirk', 'Void Rift', 2.5):
            rifts = self.state.setdefault('void rifts', [])
            rifts[:] = [t for t in rifts if self.t - t < 15.] + [self.t]
            rifts[:] = rifts[-3:]
        if 'Neuvillette' in self.builds:
            hydro_reacted = label in ('Frozen', 'Vaporize') or (element == 'hydro' and label in ('Swirl', 'Crystallize'))
            if hydro_reacted:
                self.state.setdefault('glories', {})[label] = self.t + 30.

    def talent_effects(self, name, group, element, s):
        cr, cd, dmg, additional, multiplier = super().talent_effects(name, group, element, s)
        if name == 'Furina' and group == 'skill':
            dmg += min(.28, .000007 * s['hp'])
        if element == 'cryo':
            if sum(self.element(n) == 'cryo' for n in self.builds) >= 2 and (self.gauge('cryo') or self.live('Frozen')):
                cr += .15
            if self.live('Shenhe: Icy Quills') and self.state['quills'][name]:
                additional += .822 * self.talent_ratio('Shenhe', 'skill') * self.stats('Shenhe')['atk']
                if self.cons('Shenhe') < 6 or group not in ('normal', 'charged'):
                    self.state['quills'][name] -= 1
            if self.live('Shenhe: Field') and name == self.active:
                dmg += .15
                cd += .15 * (self.cons('Shenhe') >= 2)
            if self.live('Escoffier: Pre-Dinner Dance'):
                cd += .60
            if (name == self.active and name != 'Escoffier' and self.live('Escoffier: Freshly-Prepped Delicacy')
                    and self.state['escoffier garnish']):
                additional += 2.40 * self.stats('Escoffier')['atk']
                self.state['escoffier garnish'] -= 1
        if element in ('hydro', 'cryo') and self.live('Vody: Refrain'):
            charges = self.state['vody charges']
            lead = name == self.active
            if charges[lead]:
                hp = self.stats('Vody')['hp']
                additional += .14 * min(25000., max(0., hp - 40000.))
                charges[lead] -= 1
        if self.active == name and name != 'Citlali' and self.live('Citlali: Itzpapa') and self.state.get('stellar blades', 0):
            additional += 2. * self.stats('Citlali')['em']
            self.state['stellar blades'] -= 1
        if name == self.active and self.live('Song of Days Past: Yearning') and self.state.get('yearning', 0):
            additional += self.state['yearning damage']
            self.state['yearning'] -= 1
        return cr, cd, dmg, additional, multiplier

    def heal(self, target, amount, source=None):
        if target and source and source != 'Furina' and 'Furina' in self.builds:
            before = self.hp[target]
            if target == self.active and amount > (1. - before) * self.stats(target)['hp']:
                if self.proc('Furina', 'Endless Waltz', 4.):
                    self.summon('Furina: Endless Waltz', 4.1, 2., self.endless_waltz)
        super().heal(target, amount, source)
        if not source or target is None:
            return
        if self.weapon(source, 'Hymn of the Maelstrom') and self.proc(source, 'Hymn heal', .3):
            self.state.setdefault('hymn heals', []).append(self.t)
        if self.builds[source].has('SongOfDaysPast'):
            if not self.live('Song of Days Past: Record'):
                self.state['yearning healing'] = 0.
                self.buff('Song of Days Past: Record', {}, 6.)
                self.later(6., self.yearning)
            self.state['yearning healing'] += amount

    def endless_waltz(self):
        for target in self.builds:
            self.heal(target, .02 * self.stats(target)['hp'], 'Furina')

    def yearning(self):
        self.state['yearning damage'] = .08 * min(15000., self.state['yearning healing'])
        self.state['yearning'] = 5
        self.buff('Song of Days Past: Yearning', {}, 10.)

    def furina(self):
        self.swap('Furina')
        self.furina_skill()
        self.furina_burst()

    def furina_skill(self):
        n, k = 'Furina', HYDRO['Furina']
        if not self.cast(n, 'skill', k['skill_cd'], 'E · Salon Solitaire'):
            return
        self.hit(n, 'Ousia bubbles', .2, {'hp': k['ousia_bubble_hp']}, 'skill', units=1.)
        for label, mv, interval in (('Usher', .1073, 2.9), ('Chevalmarin', .0582, 1.6), ('Crabaletta', .1492, 5.0)):
            self.summon(label, 30., interval, self.salon, label, mv)
        self.step(.58)

    def furina_burst(self):
        n, k = 'Furina', HYDRO['Furina']
        if not self.cast(n, 'burst', k['burst_cd'], 'Q · Let the People Rejoice'):
            return
        self.state['fanfare'] = 150. if self.cons(n) else 0.
        self.buff('Furina: Fanfare', {}, 18.)
        self.hit(n, 'Let the People Rejoice', .42, {'hp': k['burst_hp']}, 'burst', units=1.)
        self.step(.83)

    def salon(self, label, mv):
        n = 'Furina'
        hp_cost = {'Usher': .024, 'Chevalmarin': .016, 'Crabaletta': .036}[label]
        above = [name for name, hp in self.hp.items() if hp > .50]
        for name in above:
            self.hp_change(name, -hp_cost)
        self.hit(n, label, 0., {'hp': mv}, 'skill', units=1., icd=label, factor=1 + .10 * len(above))
        if self.proc(n, 'Salon particle', 2.5):
            self.particles(n, 1.)

    def escoffier(self, skill=True, burst=True):
        n, k = 'Escoffier', HYDRO['Escoffier']
        self.swap(n)
        if skill and self.cast(n, 'skill', k['skill_cd'], 'E · Low-Temperature Cooking'):
            self.hit(n, 'Cooking Mek', .24, k['skill'], 'skill', units=1.)
            self.summon('Escoffier: Parfait', 20., 1., self.parfait, initial=1.)
            self.step(.54)
        if burst and self.cast(n, 'burst', k['burst_cd'], 'Q · Scoring Cuts'):
            self.hit(n, 'Scoring Cuts', .55, k['burst'], 'burst', units=1.)
            self.later(.55, self.escoffier_heal, True)
            self.summon('Escoffier: Rehabilitation', 9., 1., self.escoffier_heal, False)
            self.step(1.02)

    def parfait(self):
        n = 'Escoffier'
        self.hit(n, 'Parfait', 0., HYDRO[n]['parfait'], 'skill', units=1., icd='Parfait')
        if self.proc(n, 'Parfait particle', 2.):
            self.particles(n, 1.)

    def escoffier_heal(self, initial):
        n = 'Escoffier'
        attack = self.stats(n)['atk']
        if initial:
            for target in self.builds:
                self.heal(target, (1.72 * attack + 1343.) * self.talent_ratio(n, 'burst'), n)
        else:
            # Rehab Diet heals for 138.24% ATK per tick (KQM TCL Escoffier, A1).
            self.heal(self.active, 1.3824 * attack, n)

    def vody(self, burst=True):
        n, k = 'Vody', HYDRO['Vody']
        self.swap(n)
        if self.cast(n, 'skill', k['skill_cd'], 'E · Song of the Tide'):
            duration = 16. + 9. * (self.cons(n) >= 2)
            self.buff('Vody: Song', {}, duration)
            self.buff('Vody: Refrain', {}, 30.)
            self.state['vody charges'] = {True: 25, False: 10}
            self.hit(n, 'Song of the Tide', .26, {'hp': k['skill_hp']}, 'skill', units=1.)
            self.later(.26, self.vody_shred)
            # Use the same hit timing and generation as the main Vody kit.
            self.summon('Vody horn', duration, 3., self.vody_tick, initial=3.2)
            self.summon('Vody healing', duration, 1.5, self.vody_heal)
            self.step(.68)
        if burst and self.cast(n, 'burst', k['burst_cd'], 'Q · Tide'):
            factor = 1. + .864 * self.talent_ratio(n, 'burst') if self.live('Vody: Song') else 1.
            self.hit(n, 'Tide', .46, {'hp': k['burst_hp']}, 'burst', units=1., factor=factor)
            self.step(.88)

    def vody_shred(self):
        n = 'Vody'
        shred = .30 + .03 * (min(13, self.elemental_level(n, 'skill')) - 10) / 3
        self.buff('Vody: Song reduction', {'cryo_shred': shred, 'hydro_shred': shred}, 6.)

    def vody_tick(self):
        self.hit('Vody', 'Song horn', 0., {'hp': HYDRO['Vody']['horn_hp']}, 'skill', units=1.)
        self.particles('Vody', 1.)
        self.later(0., self.vody_shred)

    def vody_heal(self):
        n = 'Vody'
        if self.cons(n) >= 4:
            stacks = self.state.get('vody hp', 0) if self.live('Vody: HP', n) else 0
            self.state['vody hp'] = min(3, stacks + 1)
            self.buff('Vody: HP', {'hp_pct': .20 * self.state['vody hp']}, 6., n)
        self.heal(self.active, (.0504 * self.stats(n)['hp'] + 593.) * self.talent_ratio(n, 'skill'), n)
        if self.cons(n):
            self.buff('Vody: Song attack', {'flat': .008 * self.stats(n)['hp']}, 5.)
        if self.cons(n) >= 6:
            self.buff('Vody: Song damage', {'hydro': .60, 'cryo': .60}, 5.)
        if self.cons(n) >= 2 and self.active:
            if self.cons(n) >= 6:
                for name in self.builds:
                    if self.element(name) in ('cryo', 'hydro'):
                        self.buff('Vody: Song critical damage', {'cd': .50}, 5., name)
            elif self.element(self.active) in ('cryo', 'hydro'):
                self.buff('Vody: Song critical damage', {'cd': .50}, 5., self.active)

    def shenhe(self):
        n = 'Shenhe'
        self.swap(n)
        c1_tap = (self.cons(n) >= 1 and self.proc(n, 'Shenhe C1 charge', 25.)
                  and self.cast(n, 'skill', 0., 'tE · Spring Spirit Summoning'))
        if c1_tap:
            self.hit(n, 'Spring Spirit Summoning · tap', .20, 2.506, 'skill', units=1.)
            self.state['quills'] = dict.fromkeys(self.builds, 5)
            self.buff('Shenhe: Icy Quills', {}, 10.)
            self.buff('Shenhe: Spirit Communion · tap', {'skill_dmg': .15, 'burst_dmg': .15}, 10.)
            self.particles(n, 3.)
            self.step(.45)
        elif self.cast(n, 'skill', 15., 'hE · Spring Spirit Summoning'):
            self.shenhe_hold()
        if self.cast(n, 'burst', 20., 'Q · Divine Maiden’s Deliverance'):
            duration = 12. + 6. * (self.cons(n) >= 2)
            self.hit(n, 'Divine Maiden’s Deliverance', .42, 1.814, 'burst', units=1.)
            shred = min(.15, .06 + .01 * (self.elemental_level(n, 'burst') - 1))
            self.buff('Shenhe: Field', {'cryo_shred': shred, 'phys_shred': shred}, duration)
            self.summon('Shenhe: Field', duration, 2., self.hit, n, 'Talisman Spirit', 0., .596, 'burst')
            self.schedule_field_application(duration)
            self.step(.93)
        if c1_tap and self.cast(n, 'skill', 15., 'hE · Spring Spirit Summoning'):
            self.shenhe_hold()

    def shenhe_hold(self):
        n = 'Shenhe'
        self.hit(n, 'Spring Spirit Summoning', .24, 3.456, 'skill', units=2.)
        self.state['quills'] = dict.fromkeys(self.builds, 7)
        self.buff('Shenhe: Icy Quills', {}, 15.)
        self.buff('Shenhe: Spirit Communion', {'na_dmg': .15, 'ca_dmg': .15, 'plunge_dmg': .15}, 15.)
        self.particles(n, 4.)
        self.step(.65)

    def schedule_field_application(self, duration):
        for second in range(2, int(duration), 4):
            self.later(second, self.apply, 'Shenhe', 'cryo', 1.)

    def bennett(self):
        n = 'Bennett'
        self.swap(n)
        if self.cast(n, 'skill', 5., 'E · Passion Overload'):
            self.hit(n, 'Passion Overload', .21, 2.475, 'skill', units=2.)
            self.particles(n, 2.25)
            self.step(.42)
        if self.cast(n, 'burst', 15., 'Q · Fantastic Voyage'):
            self.hit(n, 'Fantastic Voyage', .39, 4.19, 'burst', units=2.)
            self.buff('Bennett: Inspiration', {}, 12.)
            strength = 1.008 * self.talent_ratio(n, 'burst') + .20 * (self.cons(n) >= 1)
            self.state['bennett atk'] = strength * self.static[n]['base_atk']
            self.summon('Bennett healing', 12., 1., self.bennett_heal)
            self.step(.75)

    def bennett_funnel(self):
        n = 'Bennett'
        self.swap(n)
        if self.cast(n, 'skill', 5., 'E · Recharge Bennett'):
            self.hit(n, 'Passion Overload', .21, 2.475, 'skill', units=2.)
            self.particles(n, 2.25)
            self.step(.91)

    def bennett_heal(self):
        if self.active and self.hp[self.active] <= .70:
            amount = (.108 * self.stats('Bennett')['hp'] + 1270.) * self.talent_ratio('Bennett', 'burst')
            self.heal(self.active, amount, 'Bennett')

    def xilonen(self, burst=True):
        n, k = 'Xilonen', HYDRO['Xilonen']
        self.swap(n)
        if self.cast(n, 'skill', k['skill_cd'], 'E N2 · Activate Source Samples'):
            self.buff('Nightsoul', {}, 1.0, n)
            self.hit(n, 'Yohual’s Scratch', .20, {'def': k['rush_def']}, 'skill', units=1.)
            self.hit(n, 'Blade Roller N1', .47, {'def': .991}, 'normal', talent='skill', units=1., icd='rollers')
            self.hit(n, 'Blade Roller N2', .70, {'def': .975}, 'normal', talent='skill', units=1., icd='rollers')
            self.later(.71, self.xilonen_samples)
            self.particles(n, 4.)
            self.step(.84)
        if burst and self.cast(n, 'burst', k['burst_cd'], 'Q · Ocelotlicue Point'):
            self.hit(n, 'Ocelotlicue Point', .50, {'def': k['burst_def']}, 'burst', units=1.)
            self.summon('Xilonen healing', 12., 1.5, self.xilonen_heal)
            self.step(.86)

    def xilonen_samples(self):
        n = 'Xilonen'
        level = min(10, self.elemental_level(n, 'skill'))
        shred = .09 + .03 * (level - 1)
        elements = {self.element(name) for name in self.builds} & {'hydro', 'pyro', 'cryo', 'electro'}
        self.buff('Xilonen: Samples', {e + '_shred': shred for e in elements}, 15.)
        if self.cons(n) >= 2:
            c2 = {'pyro': {'atk_pct': .45}, 'hydro': {'hp_pct': .45}, 'cryo': {'cd': .60}}
            for member in self.builds:
                elm = self.element(member)
                if elm in c2:
                    self.buff('Xilonen: C2', c2[elm], 15., member)
                elif elm == 'electro':
                    self.refund(member, 25., 'Xilonen C2')
                    self.cooldown[member, 'burst'] = max(self.t, self.cooldown.get((member, 'burst'), 0.) - 6.)
        if self.weapon(n, 'Peak Patrol Song'):
            r = self.refinement(n)
            self.buff('Peak Patrol Song: Self', {'def_pct': .16 * r, 'common': .20 * r}, 6., n)
            dmg = min(.256, self.stats(n)['def'] * .00008) * r
            self.buff('Peak Patrol Song: Party', {'common': dmg}, 15.)
        if 'Mavuika' in self.builds:
            self.fighting_spirit(90.)

    def xilonen_heal(self):
        n = 'Xilonen'
        amount = (1.872 * self.stats(n)['def'] + 1101.) * self.talent_ratio(n, 'burst')
        self.heal(self.active, amount, n)

    def citlali(self, normal=False):
        n, k = 'Citlali', HYDRO['Citlali']
        self.swap(n)
        if self.cast(n, 'skill', k['skill_cd'], 'E · Dawnfrost Darkstar'):
            self.buff('Nightsoul', {}, 20., n)
            self.buff('Citlali: Itzpapa', {}, 20.)
            self.state['citlali points'] = 24
            if self.cons(n) >= 6:
                self.state['citlali cifra'] = 0
                self.citlali_add_points(0)
            self.state['stellar blades'] = 10 if self.cons(n) else 0
            self.hit(n, 'Dawnfrost Darkstar', .26, k['skill'], 'skill', units=1.)
            self.particles(n, 5.)
            self.summon('Itzpapa', 20., 1., self.frostfall)
            if self.cons(n) >= 2:
                for name in self.builds:
                    self.buff('Citlali: C2', {'em': 125. if name == n else 250.}, 20., name)
            if self.weapon(n, "Starcaller's Watch") and self.proc(n, 'Starcaller', 14.):
                self.buff('Starcaller’s Watch', {}, 15.)
            self.step(.51)
        if self.cast(n, 'burst', k['burst_cd'], 'Q · Edict of Entwined Splendor'):
            self.hit(n, 'Edict of Entwined Splendor', .44, {'atk': k['burst_atk'], 'em': k['burst_em']}, 'burst', units=2.)
            self.hit(n, 'Spiritvessel Skull', .86, k['skull_atk'], 'burst', units=1.)
            self.later(.44, self.citlali_add_points, 24)
            self.later(.86, self.citlali_add_points, 3)
            self.step(.95)
        if normal and self.t < self.seconds:
            self.note(n, 'N1 · Apply Cryo')
            self.hit(n, 'Talisman N1', .13, .735, 'normal', units=1., icd='NA')
            self.step(.27)
            # A cold opener can lack Frostfall. Use the independent Charged
            # Attack application to clear any Pyro left by Bennett and the ring.
            for _ in range(4):
                ring = self.state.get('next mavuika ring', -1.)
                if self.t <= ring <= max(self.t + .10, self.last_swap + 1.):
                    self.step(ring - self.t + .01)
                if self.gauge('cryo') > 0. or self.t >= self.seconds:
                    break
                self.note(n, 'C · Reapply Cryo')
                self.hit(n, 'Talisman Charged Attack', .45, 1.98, 'charged', units=1.)
                self.step(.62)

    def citlali_add_points(self, value):
        n = 'Citlali'
        self.state['citlali points'] = min(100, self.state.get('citlali points', 0) + value)
        if self.cons(n) >= 6:
            spent = self.state['citlali points']
            points = min(40, self.state['citlali cifra'] + spent)
            self.state['citlali cifra'] = points
            self.state['citlali points'] = 0.
            end = self.buffs['Citlali: Itzpapa', None][0] - self.t
            self.buff('Citlali: Cifra', {'hydro': .015 * points, 'pyro': .015 * points}, end)
            self.buff('Citlali: Cifra self', {'common': .025 * points}, end, n)
            if spent and 'Mavuika' in self.builds:
                self.fighting_spirit(spent)
        if self.state['citlali points'] >= 50:
            self.buff('Citlali: Opal Fire', {}, 20.)

    def frostfall(self):
        n, k = 'Citlali', HYDRO['Citlali']
        if self.cons(n) < 6 and (not self.live('Citlali: Opal Fire') or self.state['citlali points'] < 8):
            return
        spent = min(8., self.state['citlali points'])
        self.state['citlali points'] -= spent
        if spent and 'Mavuika' in self.builds:
            self.fighting_spirit(spent)
        self.hit(n, 'Frostfall Storm', 0., {'atk': k['frostfall_atk'], 'em': k['frostfall_em']}, 'skill',
                 units=1., icd=('Frostfall', 3, 1.5))
        if self.cons(n) >= 4 and self.proc(n, 'Citlali: C4', 8.):
            self.hit(n, 'Extra Spiritvessel Skull', .2, {'em': 18.}, 'skill', units=1., talent='passive')
            self.citlali_add_points(16)
            self.refund(n, 8., 'Spiritvessel Skull')

    def kazuha(self, burst=True):
        n, k = 'Kazuha', HYDRO['Kazuha']
        self.swap(n)
        absorb = next((e for e in ('pyro', 'hydro', 'electro', 'cryo') if self.gauge(e)), None)
        self.kazuha_skill(absorb)
        if burst and self.cast(n, 'burst', k['burst_cd'], 'Q · Kazuha Slash'):
            self.hit(n, 'Kazuha Slash', .47, k['burst_slash'], 'burst', units=2.)
            self.summon('Autumn Whirlwind', 9., 1.6, self.kazuha_tick, absorb, initial=1.15)
            if self.cons(n) >= 2:
                self.buff('Kazuha: Autumn Whirlwind', {'em': 200.}, 8., n)
                self.buff('Kazuha: Autumn Whirlwind field', {}, 8.)
            self.step(.98)
            if self.cons(n) >= 1:
                self.cooldown[n, 'skill'] = self.t
                self.kazuha_skill(next((e for e in ('pyro', 'hydro', 'electro', 'cryo') if self.gauge(e)), absorb))

    def kazuha_skill(self, absorb):
        n, k = 'Kazuha', HYDRO['Kazuha']
        cd = 5.4 if self.cons(n) >= 1 else 6.
        if self.cast(n, 'skill', cd, 'tE P · Chihayaburu into Midare Ranzan'):
            self.hit(n, 'Chihayaburu', .17, k['press_skill'], 'skill', units=1.)
            if absorb:
                self.hit(n, 'Absorbed plunge', .47, k['plunge_absorb_atk'], 'plunge', element=absorb, units=1., talent='passive')
            self.hit(n, 'Midare Ranzan', .50, 4.04, 'plunge', units=1.)
            self.particles(n, 3.)
            self.step(.75)

    def kazuha_tick(self, absorb):
        n, k = 'Kazuha', HYDRO['Kazuha']
        if absorb:
            self.hit(n, 'Autumn Whirlwind infusion', 0., k['burst_absorb'], 'burst', element=absorb, units=1., icd='autumn infusion')
        self.hit(n, 'Autumn Whirlwind', .02, k['burst_dot'], 'burst', units=1.)

    def after_hit(self, name, group, element, lunar, s):
        super().after_hit(name, group, element, lunar, s)
        natlan = sum(member in NATLAN for member in self.builds)
        if natlan and element != 'phys' and self.proc('party', 'Nightsoul Burst', {1: 18., 2: 12.}.get(natlan, 9.)):
            for member, build in self.builds.items():
                if dict(build.sets).get('ScrollOfTheHeroOfCinderCity', 0) >= 2:
                    self.refund(member, 6., 'Scroll of the Hero of Cinder City')
            if 'Mavuika' in self.builds:
                self.buff('Mavuika: Gift of Flaming Flowers', {'atk_pct': .30}, 10., 'Mavuika')
        if name == 'Escoffier' and group in ('skill', 'burst'):
            count = sum(self.element(n) in ('hydro', 'cryo') for n in self.builds)
            shred = HYDRO[name]['a4_shred_by_hydro_cryo_count'][count]
            self.buff('Escoffier: Seasoning', {'cryo_shred': shred, 'hydro_shred': shred}, 12.)
        if 'Skirk' in self.builds and name != 'Skirk' and element == self.element(name) and element in ('hydro', 'cryo'):
            self.state.setdefault('deaths crossing', {})[name] = self.t + 20.
