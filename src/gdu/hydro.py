"""Neuvillette C1 R1 and three of Citlali C2 R1, Furina C2 R1, Escoffier C2 R1, Xilonen C0 R1, Vody C2 R1, Kazuha C0 R2,
against the second 7.2 Dire boss, Emperor of Fire and Iron (N6).

A separate standard-damage simulator. Kit and weapon numbers are in data/hydro/neuvillette_team.json and the boss in
data/hydro/emperor_n6.json, each with sources. The rotation follows KQM's sample rotations: supports set up, Neuvillette
uses Skill, Burst and about four Charged Attacks, and Kazuha or Xilonen swap in mid-rotation to refresh.

The boss is simulated hit by hit, because what a hit does depends on the horns:
- Horns intact: all RES +150%; a hit that applies Hydro forward-Vaporizes on the Pyro ward (x2.0 with the EM bonus)
  and takes 2 ward units per Hydro unit (Cryo and Geo take 0.5; Swirl takes none). Three crabs are present.
- A crab whose 12-unit Pyro aura breaks slams the boss: 60% of the Hydro and 10% of the other damage it took,
  capped at 15% of the boss's Max HP, and 12 ward units.
- Ward at zero: the boss takes 10% of its Max HP, its RES drops to base, and it regrows horns 10s later.
"""
from __future__ import annotations
import json
from dataclasses import dataclass, field, replace
from itertools import combinations
from pathlib import Path
import numpy as np
from .damage import res_multiplier, def_multiplier

ROOT = Path(__file__).resolve().parents[2]
D = json.loads((ROOT / 'data/hydro/neuvillette_team.json').read_text(encoding='utf-8'))
B = json.loads((ROOT / 'data/hydro/emperor_n6.json').read_text(encoding='utf-8'))
SUPPORTS = ('Furina', 'Kazuha', 'Citlali', 'Escoffier', 'Xilonen', 'Vody')
ELEM = {'Neuvillette': 'hydro', 'Furina': 'hydro', 'Vody': 'hydro', 'Kazuha': 'anemo', 'Citlali': 'cryo', 'Escoffier': 'cryo', 'Xilonen': 'geo'}
HEALERS = {'Escoffier', 'Vody', 'Xilonen'}
DEF_MULT = def_multiplier(90, 100)
SUB = {'cr': .033, 'cd': .066, 'hp_pct': .04975, 'atk_pct': .04975, 'def_pct': .062, 'em': 19.75}
WARD_PER_UNIT = {'hydro': 2., 'cryo': .5, 'geo': .5, 'anemo': 0., 'pyro': 0.}
CRAB_PER_UNIT = {'hydro': 2., 'cryo': .5, 'geo': .5, 'anemo': 1., 'pyro': 0.}


@dataclass(frozen=True)
class Assume:
    crab_hit_share: float = 1.0  # share of Neuvillette's AoE hits that also land on the crabs
    crab_respawn_s: float = 2.0
    regrow_untargetable_s: float = 2.0
    charge_with_droplets: float = .5
    charge_without: float = 1.5
    swap_s: float = .1
    energy_from_zero: bool = True
    gauge_scale: float = 1.0  # scales every assumed Hydro/Cryo/Geo gauge, for sensitivity
    fight_s: float = 120.


@dataclass
class Hit:
    t: float
    owner: str
    element: str
    mv: float
    stat: str
    group: str
    gauge: float = 0.
    aoe: bool = False
    tag: str = ''


class Team:
    def __init__(self, supports, assume=Assume(), neuv_build=None, artifact_stats=None, starcaller_refinement=1):
        self.sup = tuple(supports)
        self.a = assume
        self.members = ('Neuvillette',) + self.sup
        self.hits = []
        self.win = {}
        self.active = []  # (time, name)
        self.build = neuv_build or NeuvBuild('hp_pct', 'hydro', 'cd', {'hp_pct': 6, 'cr': 8, 'cd': 6})
        self.artifact_stats = artifact_stats
        starcaller = D['weapons']["Starcaller's Watch R1"]
        refinement_scale = 1 + .25 * (starcaller_refinement - 1)
        self.starcaller_dmg = starcaller['active_dmg'] * refinement_scale
        self.starcaller_em = starcaller['em_passive'] * refinement_scale
        self.scroll = next((n for n in ('Xilonen', 'Citlali') if n in self.sup), None)
        self._rotate()

    # ---- rotation ---------------------------------------------------------------------------------------------
    def w(self, key, t):
        self.win.setdefault(key, []).append(t)

    def h(self, *a, **k):
        self.hits.append(Hit(*a, **k))

    def _rotate(self):
        a = self.a
        t = 0.
        rot = 0
        cd = {}
        droplets = 0
        neuv_q_ready = 0.
        def ready(n, s, now):
            return max(now, cd.get((n, s), -99.))
        while t < a.fight_s:
            rot += 1
            bursts = rot >= 2 or not a.energy_from_zero
            # Neuvillette Skill first, for droplets.
            t = self._neuv_skill(ready('Neuvillette', 'e', t), cd)
            droplets += 3
            for n in self._setup_order():
                t += a.swap_s
                t = getattr(self, '_' + n.lower())(ready(n, 'e', t), cd, bursts)
            if 'Furina' in self.sup and bursts:
                t += a.swap_s
                t = self._furina_q(t)
            t += a.swap_s
            self.active.append((t, 'Neuvillette'))
            # C (E) C Q, swap-in refresh, 2[C]
            t, droplets = self._ca(t, droplets)
            if t >= cd.get(('Neuvillette', 'e'), 0):
                t = self._neuv_skill(t, cd, swap=False)
                droplets += 3
            t, droplets = self._ca(t, droplets)
            if bursts and t >= neuv_q_ready:
                self.h(t + .4, 'Neuvillette', 'hydro', D['Neuvillette']['burst_hp'], 'hp', 'burst', 2., True, 'neuv_q')
                for k in (1, 2):
                    self.h(t + 1.0 + .3 * k, 'Neuvillette', 'hydro', D['Neuvillette']['burst_waterfall_hp'], 'hp', 'burst', 1., True, 'neuv_q')
                neuv_q_ready = t + D['Neuvillette']['burst_cd']
                droplets += 6
                t += 1.2
            for n in ('Xilonen', 'Kazuha'):
                if n in self.sup:
                    t += a.swap_s
                    t = getattr(self, '_' + n.lower() + '_refresh')(t)
                    t += a.swap_s
                    self.active.append((t, 'Neuvillette'))
            for _ in range(2):
                t, droplets = self._ca(t, droplets)
            droplets = min(droplets, 6)
        self.hits = [x for x in self.hits if x.t < a.fight_s]
        self.hits.sort(key=lambda x: x.t)

    def _setup_order(self):
        return [n for n in ('Furina', 'Vody', 'Citlali', 'Escoffier', 'Xilonen', 'Kazuha') if n in self.sup]

    def _neuv_skill(self, t, cd, swap=True):
        if swap:
            self.active.append((t, 'Neuvillette'))
        self.h(t + .3, 'Neuvillette', 'hydro', D['Neuvillette']['skill_hp'], 'hp', 'skill', 2., True, 'neuv_e')
        cd[('Neuvillette', 'e')] = t + D['Neuvillette']['skill_cd']
        return t + .5

    def _ca(self, t, droplets):
        use = min(3, droplets)
        charge = self.a.charge_with_droplets if use >= 3 else self.a.charge_without
        t += charge
        n = int(D['Neuvillette']['judgment_s'] / D['Neuvillette']['judgment_tick_s'])
        for k in range(n):
            g = 1. if k % 3 == 0 else 0.  # 1U on the first hit and then every 3 hits
            self.h(t + .5 * k, 'Neuvillette', 'hydro', D['Neuvillette']['judgment_hp'], 'hp', 'ca', g, True, 'judgment')
        self.w('neuv_drain', t)
        return t + D['Neuvillette']['judgment_s'], droplets - use

    def _furina(self, t, cd, bursts):
        f = D['Furina']
        self.active.append((t, 'Furina'))
        self.h(t + .3, 'Furina', 'hydro', f['ousia_bubble_hp'], 'hp', 'skill', 1., True, 'furina_e')
        cd[('Furina', 'e')] = t + f['skill_cd']
        start = t + .5
        # Recasting Skill replaces existing Salon Members rather than overlapping them across rotations.
        self.hits = [h for h in self.hits if not (h.tag == 'salon' and h.t >= start)]
        for name, mv in (('usher', 'usher_hp'), ('chevalmarin', 'chevalmarin_hp'), ('crabaletta', 'crabaletta_hp')):
            iv = f['salon_intervals_s'][name]
            x = start + iv
            k = 0
            while x < start + f['salon_s']:
                self.h(x, 'Furina', 'hydro', f[mv], 'hp', 'salon', 1. if k % 3 == 0 else 0., False, 'salon')
                x += iv
                k += 1
        self.w('salon', t)
        return t + .6

    def _furina_q(self, t):
        self.active.append((t, 'Furina'))
        self.h(t + .5, 'Furina', 'hydro', D['Furina']['burst_hp'], 'hp', 'burst', 1., True, 'furina_q')
        self.w('furina_q', t + .5)
        return t + 1.1

    def _kazuha(self, t, cd, bursts):
        k = D['Kazuha']
        self.active.append((t, 'Kazuha'))
        self.h(t + .3, 'Kazuha', 'anemo', k['press_skill'], 'atk', 'skill', 1., True, 'kaz_e')
        self.w('swirl', t + .3)
        self.h(t + .9, 'Kazuha', 'hydro', k['plunge_absorb_atk'], 'atk', 'plunge', 1., True, 'kaz_p')
        self.w('swirl', t + .9)
        t += 1.0
        if bursts:
            self.h(t + .4, 'Kazuha', 'anemo', k['burst_slash'], 'atk', 'burst', 2., True, 'kaz_q')
            self.w('swirl', t + .4)
            for j in range(4):
                self.h(t + 2 + 2 * j, 'Kazuha', 'anemo', k['burst_dot'], 'atk', 'burst', 1., True, 'kaz_q')
                self.h(t + 2 + 2 * j, 'Kazuha', 'hydro', k['burst_absorb'], 'atk', 'burst', 1., True, 'kaz_q')
                self.w('swirl', t + 2 + 2 * j)
            t += 1.0
        self.w('fs_trigger', t)
        return t

    def _kazuha_refresh(self, t):
        self.active.append((t, 'Kazuha'))
        k = D['Kazuha']
        self.h(t + .3, 'Kazuha', 'anemo', k['press_skill'], 'atk', 'skill', 1., True, 'kaz_e')
        self.w('swirl', t + .3)
        self.h(t + .9, 'Kazuha', 'hydro', k['plunge_absorb_atk'], 'atk', 'plunge', 1., True, 'kaz_p')
        self.w('swirl', t + .9)
        return t + 1.0

    def _citlali(self, t, cd, bursts):
        c = D['Citlali']
        self.active.append((t, 'Citlali'))
        self.h(t + .3, 'Citlali', 'cryo', c['skill'], 'atk', 'skill', 1., True, 'cit_e')
        cd[('Citlali', 'e')] = t + c['skill_cd']
        self.w('itzpapa', t + .3)
        self.w('shield', t + .3)
        t += .9
        if bursts:
            self.h(t + .5, 'Citlali', 'cryo', c['burst_atk'], 'atk', 'burst', 2., True, 'cit_q')
            self.h(t + 2.5, 'Citlali', 'cryo', c['skull_atk'], 'atk', 'burst', 1., True, 'cit_q')
            t += 1.3
            # Opal Fire after the Burst's Nightsoul refill: a Frostfall Storm hit every 2s for the rest of Itzpapa.
            for j in range(8):
                self.h(t + 1 + 2 * j, 'Citlali', 'cryo', c['frostfall_atk'], 'atk', 'skill', 1. if j % 2 == 0 else 0., True, 'frostfall')
        return t

    def _escoffier(self, t, cd, bursts):
        e = D['Escoffier']
        self.active.append((t, 'Escoffier'))
        self.h(t + .3, 'Escoffier', 'cryo', e['skill'], 'atk', 'skill', 1., True, 'esc_e')
        cd[('Escoffier', 'e')] = t + e['skill_cd']
        start = t + .3
        self.hits = [h for h in self.hits if not (h.tag == 'parfait' and h.t >= start)]
        x = start + e['parfait_interval_s']
        k = 0
        while x < start + e['cold_storage_s']:
            self.h(x, 'Escoffier', 'cryo', e['parfait'], 'atk', 'skill', 1. if k % 3 == 0 else 0., False, 'parfait')
            x += e['parfait_interval_s']
            k += 1
        self.w('esc_hit', t + .3)
        t += .6
        if bursts:
            self.h(t + .6, 'Escoffier', 'cryo', e['burst'], 'atk', 'burst', 2., True, 'esc_q')
            self.w('esc_heal', t + .6)
            t += 1.4
        return t

    def _xilonen(self, t, cd, bursts):
        x = D['Xilonen']
        self.active.append((t, 'Xilonen'))
        self.h(t + .3, 'Xilonen', 'geo', x['rush_def'], 'def', 'skill', 1., True, 'xil_e')
        cd[('Xilonen', 'e')] = t + x['skill_cd']
        self.w('xil_samples', t + .9)
        self.w('peak', t + .9)
        t += 1.0
        if bursts:
            self.h(t + .4, 'Xilonen', 'geo', x['burst_def'], 'def', 'burst', 1., True, 'xil_q')
            self.w('xil_heal', t + .4)
            t += 1.0
        return t

    def _xilonen_refresh(self, t):
        self.active.append((t, 'Xilonen'))
        x = D['Xilonen']
        self.h(t + .3, 'Xilonen', 'geo', x['rush_def'], 'def', 'skill', 1., True, 'xil_e')
        self.w('xil_samples', t + .9)
        self.w('peak', t + .9)
        return t + 1.0

    def _vody(self, t, cd, bursts):
        v = D['Vody']
        self.active.append((t, 'Vody'))
        self.h(t + .15, 'Vody', 'hydro', v['skill_hp'], 'hp', 'skill', 1., False, 'vody_e')
        cd[('Vody', 'e')] = t + v['skill_cd']
        start = t + .15
        self.hits = [h for h in self.hits if not (h.tag == 'vody_horn' and h.t >= start)]
        if 'vody_horn' in self.win:
            self.win['vody_horn'] = [x for x in self.win['vody_horn'] if x < start]
        x = t + 3.
        k = 0
        while x < t + v['song_s_c2']:
            self.h(x, 'Vody', 'hydro', v['horn_hp'], 'hp', 'skill', 1., False, 'vody_horn')
            self.w('vody_horn', x)
            x += v['horn_interval_s']
            k += 1
        self.w('vody_song', t)
        t += .7
        if bursts:
            self.h(t + .35, 'Vody', 'hydro', v['burst_hp'], 'hp', 'burst', 2., True, 'vody_q')
            t += 1.2
        return t

    # ---- buffs at time t ----------------------------------------------------------------------------------------
    def after(self, key, t, dur):
        return any(s <= t < s + dur for s in self.win.get(key, []))

    def active_at(self, t):
        cur = 'Neuvillette'
        for s, n in self.active:
            if s <= t:
                cur = n
            else:
                break
        return cur

    def fanfare(self, t):
        f = D['Furina']
        for s in self.win.get('furina_q', []):
            if s <= t < s + f['burst_s']:
                return min(f['fanfare_cap_c1'], f['c1_start_fanfare'] + (f['fanfare_cap_c1'] - f['c1_start_fanfare']) * (t - s) / 2.)
        return 0.

    def has_healer(self):
        return bool({'Escoffier', 'Vody'} & set(self.sup)) or ('Xilonen' in self.sup and self.changed_samples() >= 2)

    def hydro_cryo_count(self):
        return sum(1 for n in self.members if ELEM[n] in ('hydro', 'cryo'))

    def changed_samples(self):
        return min(3, sum(1 for n in self.members if n != 'Xilonen' and ELEM[n] in ('pyro', 'hydro', 'cryo', 'electro')))

    def shred(self, element, t, horns, reacting):
        """Total RES shred on the boss for this element at time t."""
        s = 0.
        if 'Kazuha' in self.sup and element == 'hydro' and self.after('swirl', t, 10.):
            s += .40
        if 'Escoffier' in self.sup and element in ('hydro', 'cryo') and self.after('esc_hit', t, 20. + 12.):
            s += D['Escoffier']['a4_shred_by_hydro_cryo_count'][min(4, self.hydro_cryo_count())]
        if 'Xilonen' in self.sup and self.after('xil_samples', t, 15.):
            elems = {ELEM[n] for n in self.members if n != 'Xilonen'} | {'geo'}
            if element in elems:
                s += D['Xilonen']['res_shred']
        if 'Citlali' in self.sup and element in ('hydro', 'pyro') and reacting and self.after('itzpapa', t, 20.):
            s += .40
        if 'Vody' in self.sup and element in ('hydro', 'cryo') and self.after('vody_horn', t, 6.):
            s += D['Vody']['cryo_hydro_shred']
        return s

    # ---- stats ----------------------------------------------------------------------------------------------------
    def neuv_stats(self, t, healer):
        b = self.build
        n = D['Neuvillette']
        if self.artifact_stats is not None:
            a = self.artifact_stats['Neuvillette']
            tome = D['weapons']['Tome of the Eternal Flow R1']
            hp = n['base']['hp'] * (1 + tome['hp_pct'] + a.get('hp_pct', 0.)) + a.get('hp_flat', 0.)
            dmg = a.get('hydro', 0.) + min(.30, .006 * max(0, (.70 if healer else .50) * 100 - 30))
            return dict(hp=hp, cr=.05 + .36 + a.get('cr', 0.), cd=.50 + n['base']['cd'] + tome['cd'] + a.get('cd', 0.),
                        em=a.get('em', 0.), dmg=dmg)
        r = {k: 2 + b.rolls.get(k, 0) for k in SUB}
        hp = n['base']['hp'] * (1 + .16 + (.466 if b.sands == 'hp_pct' else 0) + (.466 if b.goblet == 'hp_pct' else 0) + r['hp_pct'] * SUB['hp_pct']) + 4780
        cr = .05 + r['cr'] * SUB['cr'] + (.311 if b.circlet == 'cr' else 0) + .36
        cd = .50 + n['base']['cd'] + .882 + r['cd'] * SUB['cd'] + (.622 if b.circlet == 'cd' else 0)
        em = r['em'] * SUB['em']
        dmg = (.466 if b.goblet == 'hydro' else 0) + min(.30, .006 * max(0, (.70 if healer else .50) * 100 - 30))
        return dict(hp=hp, cr=cr, cd=cd, em=em, dmg=dmg)

    def support_stat(self, n):
        """Fixed support builds (KQM-style), used for their own hits and stat-based buffs."""
        if self.artifact_stats is not None:
            a = self.artifact_stats[n]
            base = D[n]['base']
            weapon_map = {
                'Furina': 'Splendor of Tranquil Waters R1',
                'Citlali': "Starcaller's Watch R1",
                'Escoffier': 'Symphonist of Scents R1',
                'Kazuha': 'Freedom-Sworn R2',
                'Xilonen': 'Peak Patrol Song R1',
                'Vody': 'Hymn of the Maelstrom R1',
            }
            weapon = D['weapons'][weapon_map[n]]
            hp_pct = base.get('hp_pct_asc', 0.) + weapon.get('hp_pct', 0.)
            if n == 'Furina':
                hp_pct += weapon['hp_per_stack'] * weapon['hp_stacks']
            atk_pct = weapon['atk_pct'] + weapon['heal_atk'] if n == 'Escoffier' else 0.
            em = base.get('em', 0.) + weapon.get('em', 0.) + a.get('em', 0.)
            if n == 'Citlali':
                em += self.starcaller_em + D['Citlali']['c2_self_em']
            out = dict(hp=base['hp'] * (1 + hp_pct + a.get('hp_pct', 0.)) + a.get('hp_flat', 0.),
                       atk=(base['atk'] + weapon['atk']) * (1 + atk_pct + a.get('atk_pct', 0.)) + a.get('flat', 0.),
                       cr=.05 + base.get('cr', 0.) + weapon.get('cr', 0.) + a.get('cr', 0.),
                       cd=.50 + base.get('cd', 0.) + weapon.get('cd', 0.) + a.get('cd', 0.),
                       dmg=a.get(ELEM[n], 0.) + weapon.get('dmg', 0.), em=em)
            if 'def' in base:
                def_pct = base.get('def_pct', 0.) + weapon.get('def_pct', 0.) + weapon.get('self_def', 0.)
                out['def_'] = base['def'] * (1 + def_pct + a.get('def_pct', 0.)) + a.get('def_flat', 0.)
            return out
        if n == 'Furina':
            return dict(hp=15307 * (1 + .466 + .28 + .20) + 4780, cr=.05 + .192 + .311 + .20, cd=.5 + .882 + .50, dmg=.466, em=40)
        if n == 'Kazuha':
            return dict(atk=(297 + 608) * 1.2 + 311, em=115 + 198 + 3 * 186.5 + 12 * 19.75, cr=.2, cd=.6, dmg=.15 + .125)
        if n == 'Citlali':
            return dict(atk=(127 + 542) * 1.1 + 311, em=115 + 265 + 100 + 125 + 3 * 186.5 + 12 * 19.75, cr=.25, cd=.6, dmg=0.)
        if n == 'Escoffier':
            return dict(atk=(347 + 608) * (1 + .466 + .24 + .30) + 311, cr=.05 + .192 + .311 + .20, cd=.5 + .662 + .50, dmg=.466, em=40)
        if n == 'Xilonen':
            d = 930 * (1 + .36 + .827 + 3 * .583 + .16 + .20) + 50
            return dict(def_=d, atk=(275 + 542) + 311, cr=.2, cd=.6, dmg=.30, em=40)
        if n == 'Vody':
            return dict(hp=14818 * (1 + .288 + .662 + 3 * .466 + .3) + 4780, cr=.15, cd=.6, dmg=.466, em=40)

    # ---- the fight against the boss -----------------------------------------------------------------------------
    def fight(self):
        a = self.a
        hp_max = B['hp']
        base_res = B['res_base']['other']
        inc = B['res_horns_intact_increase']
        cap = B['crabs']['slam_cap_max_hp'] * hp_max
        healer = self.has_healer()
        horns = True
        ward = float(B['horn_ward_units'])
        regrow_at = None
        untarget = (-1., -1.)
        crabs = [dict(aura=float(B['crabs']['aura_units']), taken_h=0., taken_o=0., spawn=0.) for _ in range(3)]
        dealt = 0.
        log = []
        events = []
        kill = None
        sup_stats = {n: self.support_stat(n) for n in self.sup}
        for x in self.hits:
            t = x.t
            if regrow_at is not None and t >= regrow_at:
                horns = True
                ward = float(B['horn_ward_units'])
                regrow_at = None
                for c in crabs:
                    c.update(aura=float(B['crabs']['aura_units']), taken_h=0., taken_o=0., spawn=t + a.crab_respawn_s)
            if untarget[0] <= t < untarget[1]:
                continue
            dmg_boss, dmg_crab, em = self._hit_damage(x, t, horns, healer, sup_stats)
            # Boss
            mult = 1.
            if horns and x.element == 'hydro' and x.gauge > 0:
                mult = 2. * (1 + 2.78 * em / (em + 1400))
            dealt += dmg_boss * mult
            events.append((t, dmg_boss * mult, x.owner, x.tag, horns))
            if horns:
                ward -= x.gauge * a.gauge_scale * WARD_PER_UNIT.get(x.element, 0.)
            # Crabs
            if horns and x.aoe and a.crab_hit_share > 0:
                for c in crabs:
                    if t < c['spawn'] or c['aura'] <= 0:
                        continue
                    cm = 2. * (1 + 2.78 * em / (em + 1400)) if (x.element == 'hydro' and x.gauge > 0) else 1.
                    d = dmg_crab * cm * a.crab_hit_share
                    if x.element == 'hydro':
                        c['taken_h'] += d
                    else:
                        c['taken_o'] += d
                    c['aura'] -= x.gauge * a.gauge_scale * CRAB_PER_UNIT.get(x.element, 0.) * a.crab_hit_share
                    if c['aura'] <= 0:
                        slam = min(cap, B['crabs']['slam_hydro_share'] * c['taken_h'] + B['crabs']['slam_other_share'] * c['taken_o'])
                        dealt += slam
                        events.append((t, slam, 'crab', 'slam', True))
                        ward -= B['crabs']['slam_ward_units']
                        c.update(aura=float(B['crabs']['aura_units']), taken_h=0., taken_o=0., spawn=t + a.crab_respawn_s)
            if horns and ward <= 0:
                horns = False
                dealt += B['horn_break_damage_max_hp'] * hp_max
                events.append((t, B['horn_break_damage_max_hp'] * hp_max, 'boss', 'horn_break', True))
                regrow_at = t + B['regrow_after_break_s']
                untarget = (regrow_at - a.regrow_untargetable_s, regrow_at)
                log.append(('break', t))
            if kill is None and dealt >= hp_max:
                kill = t
        self.events = events
        self.breaks = [t for k, t in log if k == 'break']
        return dict(damage=dealt, share=dealt / hp_max, kill=kill, breaks=self.breaks,
                    by=self._by(events), slams=sum(1 for e in events if e[3] == 'slam'), slam_damage=sum(e[1] for e in events if e[3] == 'slam'))

    def dummy_dps(self, by_owner=False):
        """Team DPS on a standard 10%-RES dummy with no Pyro aura, horns or crabs, for comparison."""
        healer = self.has_healer()
        sup = {n: self.support_stat(n) for n in self.sup}
        damage = {name: 0. for name in self.members}
        for x in self.hits:
            damage[x.owner] += self._hit_damage(x, x.t, False, healer, sup, dummy=True)[1]
        if by_owner:
            return {name: value / self.a.fight_s for name, value in damage.items()}
        return sum(damage.values()) / self.a.fight_s

    def _by(self, events):
        out = {}
        for t, d, o, tag, h in events:
            out[o] = out.get(o, 0.) + d
        return out

    def _hit_damage(self, x, t, horns, healer, sup, dummy=False):
        """Damage of one hit on the boss (before Vaporize) and on a crab, plus the attacker's EM for Vaporize."""
        on = self.active_at(t)
        el = x.element
        reacting = True  # with horns or crabs there is always Pyro to Melt; without, Hydro to Freeze
        res_b = base = B['res_base']['other'] + (B['res_horns_intact_increase'] if horns else 0.) - self.shred(el, t, horns, reacting)
        res_c = B['res_base']['other'] - self.shred(el, t, horns, reacting)
        dmg = 0.
        flat = 0.
        # Party buffs
        if 'Furina' in self.sup:
            dmg += self.fanfare(t) * D['Furina']['fanfare_dmg_per_point']
        if 'Kazuha' in self.sup and el == 'hydro' and self.after('swirl', t, 8.):
            dmg += D['Kazuha']['a4_dmg_per_em'] * sup['Kazuha']['em']
        if 'Kazuha' in self.sup and x.group in ('ca', 'na', 'plunge') and self.after('fs_trigger', t, 12.):
            dmg += D['weapons']['Freedom-Sworn R2']['party_ca']
        if 'Xilonen' in self.sup and self.after('peak', t, 15.):
            dmg += min(.256, .08 * sup['Xilonen']['def_'] / 1000)
        if self.scroll and self.after('itzpapa' if self.scroll == 'Citlali' else 'xil_samples', t, 15.):
            # Scroll buffs the reacted elements: Pyro with Cryo/Geo while the horns stand, Hydro with them once broken.
            if (el == 'hydro' and not horns) or el in (ELEM[self.scroll],):
                dmg += .40
        if 'Citlali' in self.sup and on == x.owner and self.after('shield', t, 15.):
            dmg += self.starcaller_dmg
        em = 0.
        if x.owner == 'Neuvillette':
            s = self.neuv_stats(t, healer)
            stat = s['hp']
            cr, cd = s['cr'], s['cd']
            dmg += s['dmg']
            em = s['em']
            if 'Citlali' in self.sup and self.after('itzpapa', t, 20.):
                em += D['Citlali']['c2_party_em']
            if x.group == 'ca':
                other_elems = {ELEM[n] for n in self.sup if ELEM[n] != 'hydro'}
                if not dummy:
                    other_elems.add('pyro')
                stacks = min(3, D['Neuvillette']['c1_stack_on_field'] + len(other_elems))
                stat_mult = D['Neuvillette']['a1_mult'][stacks]
                tome = D['weapons']['Tome of the Eternal Flow R1']
                dmg += tome['ca_per_stack'] * tome['stacks'] + D['artifacts']['MH']['ca']
            else:
                stat_mult = 1.
            if 'Vody' in self.sup and on == 'Neuvillette' and self.after('vody_horn', t, 5.):
                cd += D['Vody']['c2_onfield_hydro_cryo_cd']
            if 'Citlali' in self.sup and x.group == 'ca' and self._stellar_blade(t):
                flat += D['Citlali']['c1_flat_per_em'] * sup['Citlali']['em']
            raw = x.mv * stat * stat_mult + flat
        else:
            s = sup[x.owner]
            cr, cd = s['cr'], s['cd']
            dmg += s.get('dmg', 0.)
            em = s.get('em', 0.)
            stat = {'hp': s.get('hp', 0.), 'atk': s.get('atk', 0.), 'def': s.get('def_', 0.)}[x.stat]
            if x.owner == 'Furina' and any(q + 3. <= t < q + D['Furina']['burst_s'] for q in self.win.get('furina_q', [])):
                stat = stat + D['Furina']['base']['hp'] * D['Furina']['c2_overflow_hp_cap']  # C2: Fanfare above 400 adds up to 140% Max HP
            if x.owner == 'Furina' and x.tag == 'salon':
                dmg += D['Furina']['a4_cap'] + .70
                if self.artifact_stats is not None:
                    dmg += D['weapons']['Splendor of Tranquil Waters R1']['skill_per_stack'] * D['weapons']['Splendor of Tranquil Waters R1']['skill_stacks']
                raw = x.mv * stat * (1.40 if healer else 1.10)  # GT 70% Skill DMG, A4 cap, salon boost
            elif x.owner == 'Citlali' and x.tag == 'frostfall':
                raw = x.mv * stat + D['Citlali']['frostfall_em'] * s['em']
            elif x.owner == 'Citlali' and x.tag == 'cit_q':
                raw = x.mv * stat + (D['Citlali']['burst_em'] * s['em'] if x.mv > 5 else 0.)
            else:
                raw = x.mv * stat
            if self.artifact_stats is not None and x.owner == 'Escoffier' and x.group == 'skill':
                gt = D['artifacts']['GT']
                dmg += gt['skill2'] + gt['skill4'] + gt['offfield_skill'] * (on != x.owner)
        crit = 1 + min(1., cr) * cd
        common = raw * (1 + dmg) * crit * DEF_MULT
        return common * res_multiplier(res_b), common * res_multiplier(res_c), em

    def _stellar_blade(self, t):
        """Citlali C1: 10 Stellar Blade stacks per Skill, used one per active-character hit; approximated as the first 10 Charged Attack ticks after each Skill."""
        if not hasattr(self, '_blade'):
            self._blade = set()
            for s in self.win.get('itzpapa', []):
                self._blade |= set([h.t for h in self.hits if h.tag == 'judgment' and s <= h.t < s + 20.][:10])
        return t in self._blade


@dataclass
class NeuvBuild:
    sands: str
    goblet: str
    circlet: str
    rolls: dict = field(default_factory=dict)


def tune(team_supports, assume=Assume()):
    """Greedy Neuvillette substats (20 liquid, max 10 per stat) and circlet, scored on the boss."""
    best = None
    for circ in ('cr', 'cd'):
        b = NeuvBuild('hp_pct', 'hydro', circ, {})
        for _ in range(20):
            opt = None
            ov = -1
            for s in ('hp_pct', 'cr', 'cd'):
                if b.rolls.get(s, 0) >= 10:
                    continue
                b.rolls[s] = b.rolls.get(s, 0) + 1
                v = Team(team_supports, assume, b).fight()['damage']
                b.rolls[s] -= 1
                if v > ov:
                    ov = v
                    opt = s
            b.rolls[opt] = b.rolls.get(opt, 0) + 1
        v = Team(team_supports, assume, b).fight()
        if best is None or v['damage'] > best[1]['damage']:
            best = (NeuvBuild(b.sands, b.goblet, b.circlet, dict(b.rolls)), v)
    return best


def all_teams():
    return list(combinations(SUPPORTS, 3))
