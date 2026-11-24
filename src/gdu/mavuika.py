"""Mavuika C2 R1 / Bennett C6 (Aquila Favonia) / Xilonen C0 R1 / Citlali C2 R1, as standard (non-Stellar) damage.

Kit numbers: Gachabase v7.2.50 (Mavuika 10000106, Bennett 10000032, A Thousand Blazing Suns, Aquila Favonia), with
Citlali and Xilonen from data/hydro/neuvillette_team.json. Talents 10/10/10; Bennett's C3/C5 raise Skill and Burst
to 13, approximated as x1.18 on their talent values.

The rotation follows the usual national-team order: Citlali E (Q), Xilonen E N2 (Q), Bennett Q E, Mavuika hold-E Q,
then Flamestrider Normal Attacks through Crucible of Death and Life and until her Burst is ready again (18s).
Animation lengths, Fighting Spirit at each Burst, and the share of Mavuika's hits that Melt are assumptions.
Zero starting Energy: no support Bursts in the first rotation, and her first Burst has 100 Fighting Spirit.
"""
from __future__ import annotations
import json
from dataclasses import dataclass, field
from pathlib import Path
import numpy as np
from .damage import res_multiplier, def_multiplier

ROOT = Path(__file__).resolve().parents[2]
H = json.loads((ROOT / 'data/hydro/neuvillette_team.json').read_text(encoding='utf-8'))
DEF_MULT = def_multiplier(90, 100)
NAMES = ('Mavuika', 'Bennett', 'Xilonen', 'Citlali')
ELEM = {'Mavuika': 'pyro', 'Bennett': 'pyro', 'Xilonen': 'geo', 'Citlali': 'cryo', 'Kazuha': 'anemo'}
KAZ = dict(atk=(297 + 608) * 1.25 + 311, em=115 + 198 + 3 * 186.5 + 12 * 19.75, e=3.46, q=4.72, dot=2.16, absorb=.65, plunge_absorb=2.0, fs_na_ca=.20, fs_atk=.25)
M = dict(base_atk=359, base_hp=12552, cd=.384, sig_atk=741, sig_cr=.11,
       skill=1.339, bike_na=[1.132, 1.169, 1.383, 1.378, 1.799], burst=8.006, burst_per_fs=.029, na_per_fs=.0051,
       c2_base_atk=200, c2_na_atk=.60, c2_burst_atk=1.20, a1_atk=.30, c1_atk=.40, a4_per_fs=.002, a4_cap=.40, crucible_s=7., q_cd=18.)
BEN = dict(base_atk=191, aquila=674, q_atk_ratio=1.01 * 1.18, c1=.20, c6_pyro=.15, field_s=12., q=4.19 * 1.18, e=2.48 * 1.18)


@dataclass(frozen=True)
class Plan:
    melt_share: float = .15  # share of Mavuika's hits that land on a Cryo aura and forward-Melt
    na_s: float = .46  # per Flamestrider Normal Attack hit
    first_fs: float = 100.
    fs: float = 200.
    fight_s: float = 120.


@dataclass
class Hit:
    t: float
    owner: str
    element: str
    mv: float
    stat: str
    tag: str
    flat_atk: float = 0.
    mav_group: str = ''


class Fight:
    def __init__(self, plan=Plan(), rolls=None, circlet='cr', fourth='Citlali'):
        self.fourth = fourth
        self.names = ('Mavuika', 'Bennett', 'Xilonen', fourth)
        if fourth == 'Kazuha' and plan.melt_share:
            plan = Plan(**{**plan.__dict__, 'melt_share': 0.})  # no Cryo to Melt
        self.p = plan
        self.rolls = rolls or {'atk_pct': 4, 'cr': 8, 'cd': 8}
        self.circlet = circlet
        self.hits = []
        self.win = {}
        self.active = []
        self._rotate()

    def w(self, k, t):
        self.win.setdefault(k, []).append(t)

    def after(self, k, t, d):
        return any(s <= t < s + d for s in self.win.get(k, []))

    def _rotate(self):
        p = self.p
        t = 0.
        rot = 0
        last_q = -99.
        while t < p.fight_s:
            rot += 1
            bursts = rot >= 2
            start = t
            if self.fourth == 'Citlali':
                c = H['Citlali']
                self.active.append((t, 'Citlali'))
                self.hits.append(Hit(t + .3, 'Citlali', 'cryo', c['skill'], 'atk', 'cit_e'))
                self.w('itzpapa', t + .3)
                self.w('shield', t + .3)
                t += .9
                if bursts:
                    self.hits.append(Hit(t + .5, 'Citlali', 'cryo', c['burst_atk'], 'atk', 'cit_q'))
                    t += 1.3
                    for j in range(8):
                        self.hits.append(Hit(t + 1 + 2 * j, 'Citlali', 'cryo', c['frostfall_atk'], 'atk', 'frostfall'))
            x = H['Xilonen']
            t += .1
            self.active.append((t, 'Xilonen'))
            self.hits.append(Hit(t + .3, 'Xilonen', 'geo', x['rush_def'], 'def', 'xil_e'))
            self.w('samples', t + .9)
            self.w('nightsoul_burst', t + .9)
            self.w('peak', t + .9)
            t += 1.0
            if bursts:
                self.hits.append(Hit(t + .4, 'Xilonen', 'geo', x['burst_def'], 'def', 'xil_q'))
                self.w('xil_heal', t + .4)
                t += 1.0
            t += .1
            self.active.append((t, 'Bennett'))
            if bursts:
                self.hits.append(Hit(t + .4, 'Bennett', 'pyro', BEN['q'], 'atk', 'ben_q'))
                self.w('ben_field', t + .4)
                t += 1.0
            self.hits.append(Hit(t + .2, 'Bennett', 'pyro', BEN['e'], 'atk', 'ben_e'))
            t += .4
            if self.fourth == 'Kazuha':
                t += .1
                self.active.append((t, 'Kazuha'))
                if bursts:
                    self.hits.append(Hit(t + .4, 'Kazuha', 'anemo', KAZ['q'], 'atk', 'kaz_q'))
                    self.w('swirl', t + .4)
                    for j in range(4):
                        self.hits.append(Hit(t + 2 + 2 * j, 'Kazuha', 'anemo', KAZ['dot'], 'atk', 'kaz_q'))
                        self.hits.append(Hit(t + 2 + 2 * j, 'Kazuha', 'pyro', KAZ['absorb'], 'atk', 'kaz_q'))
                        self.w('swirl', t + 2 + 2 * j)
                    t += 1.0
                self.hits.append(Hit(t + .3, 'Kazuha', 'anemo', KAZ['e'], 'atk', 'kaz_e'))
                self.w('swirl', t + .3)
                self.hits.append(Hit(t + .9, 'Kazuha', 'pyro', KAZ['plunge_absorb'], 'atk', 'kaz_p'))
                self.w('swirl', t + .9)
                if not self.win.get('fs') or t - self.win['fs'][-1] >= 20.:
                    self.w('fs', t + .9)
                t += 1.0
            t += .1
            self.active.append((t, 'Mavuika'))
            self.hits.append(Hit(t + .3, 'Mavuika', 'pyro', M['skill'], 'atk', 'mav_e', mav_group='skill'))
            self.w('mav_ns', t)
            t += .6
            t = max(t, last_q + M['q_cd'])
            fs = p.first_fs if rot == 1 else p.fs
            self.hits.append(Hit(t + 1.2, 'Mavuika', 'pyro', M['burst'] + M['burst_per_fs'] * fs, 'atk', 'mav_q', mav_group='burst'))
            self.w('mav_q', t + 1.2)
            last_q = t
            self.fs_at_q = getattr(self, 'fs_at_q', []) + [(t + 1.2, fs)]
            t += 1.5
            end = max(t + M['crucible_s'], start + M['q_cd'])
            k = 0
            while t + p.na_s <= end:
                cru = t < last_q + 1.5 + M['crucible_s']
                self.hits.append(Hit(t + .2, 'Mavuika', 'pyro', M['bike_na'][k % 5] + (M['na_per_fs'] * fs if cru else 0.), 'atk', 'mav_na', mav_group='na'))
                t += p.na_s
                k += 1
            self.w('mav_field_end', t)
        self.hits = [h for h in self.hits if h.t < p.fight_s]
        self.hits.sort(key=lambda h: h.t)

    def active_at(self, t):
        cur = NAMES[3]
        for s, n in self.active:
            if s <= t:
                cur = n
            else:
                break
        return cur

    def mav_atk(self, t):
        r = self.rolls
        pct = .466 + (2 + r.get('atk_pct', 0)) * .04975 + .28 * 1.75 + M['c1_atk']
        if self.after('nightsoul_burst', t, 10.):
            pct += M['a1_atk']
        flat = 311 + (BEN['base_atk'] + BEN['aquila']) * (BEN['q_atk_ratio'] + BEN['c1']) * self.after('ben_field', t, BEN['field_s'])
        return (M['base_atk'] + M['sig_atk'] + M['c2_base_atk']) * (1 + pct) + flat

    def damage(self, cocoon=None, base_res=None):
        """Per-owner damage on the Moongecko's 10% RES (Geo 70% while cocooned). cocoon: name -> (c0,c1,f0,f1)."""
        n = len(self.hits)
        out = np.zeros((4, n))
        names = list(self.names)
        cit_em = 115 + 265 + 100 + 125 + 3 * 186.5 + 12 * 19.75
        xdef = 930 * (1 + .36 + .827 + 3 * .583 + .16 + .20) + 50
        for i, h in enumerate(self.hits):
            t = h.t
            el = h.element
            res = (base_res or {}).get(el, (base_res or {}).get('other', .10)) - (.36 if self.after('samples', t, 15.) and el in ('pyro', 'cryo', 'geo') else 0.) - (.40 if el == 'pyro' and self.after('itzpapa', t, 20.) else 0.)
            if self.fourth == 'Kazuha' and el == 'pyro' and self.after('swirl', t, 10.):
                res -= .40  # VV
            dmg = (min(.256, .08 * xdef / 1000) if self.after('peak', t, 15.) else 0.)
            if self.fourth == 'Citlali' and el in ('pyro', 'cryo') and self.after('itzpapa', t, 15.):
                dmg += .40  # Scroll on Citlali: Melt buffs Pyro and Cryo
            if self.fourth == 'Kazuha' and el in ('pyro', 'geo') and self.after('samples', t, 15.):
                dmg += .40  # Scroll on Xilonen: Pyro Crystallize
            if self.fourth == 'Kazuha' and el == 'pyro' and self.after('swirl', t, 8.):
                dmg += .0004 * KAZ['em']  # Kazuha A4
            on = self.active_at(t)
            if on == h.owner and self.after('shield', t, 15.):
                dmg += .28  # Starcaller's Watch
            cr, cd, mult = .2, .6, 1.
            if h.owner == 'Mavuika':
                atk = self.mav_atk(t)
                r = self.rolls
                cr = .05 + M['sig_cr'] + (2 + r.get('cr', 0)) * .033 + (.311 if self.circlet == 'cr' else 0) + .40
                cd = .5 + M['cd'] + (2 + r.get('cd', 0)) * .066 + (.622 if self.circlet == 'cd' else 0) + .20 * 1.75
                dmg += .466 + .15 + (BEN['c6_pyro'] if self.after('ben_field', t, BEN['field_s']) else 0.)
                q = [s for s in self.win.get('mav_q', []) if s <= t < s + 20.]
                if q:
                    fs = dict(self.fs_at_q)[q[-1]]
                    dmg += min(M['a4_cap'], M['a4_per_fs'] * fs) * (1 - (t - q[-1]) / 20.)
                if self.fourth == 'Kazuha' and self.after('fs', t, 12.):
                    atk += (M['base_atk'] + M['sig_atk'] + M['c2_base_atk']) * KAZ['fs_atk']
                    if h.mav_group == 'na':
                        dmg += KAZ['fs_na_ca']
                raw = h.mv * atk + ({'na': M['c2_na_atk'], 'burst': M['c2_burst_atk']}.get(h.mav_group, 0.)) * atk
                em = (250. if self.fourth == 'Citlali' else 0.) + 40.
                mult = 1 + self.p.melt_share * (2. * (1 + 2.78 * em / (em + 1400)) - 1)
            elif h.owner == 'Bennett':
                raw = h.mv * (BEN['base_atk'] + BEN['aquila']) * (1 + .2 + .466) + 311 * 1.
                dmg += .466
            elif h.owner == 'Xilonen':
                raw = h.mv * xdef
                dmg += .30
            elif h.owner == 'Kazuha':
                raw = h.mv * KAZ['atk']
                dmg += .15 + .125
            else:
                atk = (127 + 542) * 1.1 + 311
                raw = h.mv * atk + (H['Citlali']['frostfall_em'] * cit_em if h.tag == 'frostfall' else H['Citlali']['burst_em'] * cit_em if h.tag == 'cit_q' else 0.)
            if cocoon and h.owner in cocoon:
                c0, c1, f0, f1 = cocoon[h.owner]
                if c0 <= t < c1:
                    cr -= 1.
                    dmg -= .5
                elif f0 is not None and f0 <= t < f1:
                    cr += .15
                    dmg += .5
            crit = 1 + np.clip(cr, 0, 1) * cd
            out[names.index(h.owner), i] = raw * (1 + dmg) * crit * DEF_MULT * res_multiplier(res) * mult
        return out

    def times(self):
        return np.array([h.t for h in self.hits])

    def geo_mask(self):
        return np.array([h.element == 'geo' for h in self.hits])
