"""Lunar-Charged team simulator: Flins C2 R1, Ineffa C1 R1, Columbina C2 (Prototype Amber), Sucrose C6 with A Thousand Floating Dreams R2.

Fight(fourth='CMC') puts Cryo Traveler C6 (Exaiphanes Blade R5, Noblesse) in Sucrose's place: her data and assumptions are
in data/lunar/cmc_in_lunar.json. Her Superconducts become Stellar-Conduct, so she opens Polestar Fields (see _cmc_events).

Separate from the Stellar engine, which has no Lunar reactions. Kit numbers, formulas and set effects are in
data/lunar/flins_team.json with their sources. The rotation follows KQM's sample for this exact team. Animation
lengths are not published, so the timings in Plan are assumptions.

A fight is built once as a list of hits (time, owner, kind, element, multiplier, scaling stat) plus buff windows.
Gear only changes the per-hit stats, so scoring a build is vector maths over that list.
"""
from __future__ import annotations
import json
from dataclasses import dataclass, field, replace
from pathlib import Path
import numpy as np
from .constants import ELECTRO, HYDRO, ANEMO, CRYO, NEUTRAL
from .reactions import reaction_multiplier, polestar_bonus
from .damage import res_multiplier, def_multiplier

ROOT = Path(__file__).resolve().parents[2]
D = json.loads((ROOT / 'data/lunar/flins_team.json').read_text(encoding='utf-8'))
DC = json.loads((ROOT / 'data/lunar/cmc_in_lunar.json').read_text(encoding='utf-8'))
NAMES = ('Flins', 'Ineffa', 'Columbina', 'Sucrose')
F, I, C, S = range(4)
TALENT, DIRECT, REACTION, STELLAR = 0, 1, 2, 3
LEVEL_MULT = D['formulas']['level_multiplier_90']
DEF_MULT = def_multiplier(90, 100)
SUB = {'cr': .033, 'cd': .066, 'atk_pct': .04975, 'hp_pct': .04975, 'em': 19.75, 'er': .05475, 'atk': 16.75, 'hp': 254.}
MAIN = {'atk_pct': .466, 'hp_pct': .466, 'em': 186.5, 'cr': .311, 'cd': .622, 'er': .518}


@dataclass(frozen=True)
class Plan:
    """Assumed animation lengths in seconds, and the fight-start Energy rules."""
    skill_s: float = .6
    burst_s: float = 1.5
    sucrose_skill_s: float = .5
    sucrose_burst_s: float = 1.0
    na_s: float = .4  # per Normal Attack hit in Flins's Manifest Flame (the 4th hit is two hits in .4s)
    dash_s: float = .35
    spearstorm_s: float = .6
    short_burst_s: float = .9
    swap_s: float = .1
    tail_na: int = 2
    cloud_interval: float = 2.1
    first_cloud_delay: float = 2.1
    flins_first_short_bursts: int = 2  # zero starting Energy: one fewer short Burst in the first field time
    support_bursts_from: int = 2  # first rotation (1-based) in which Columbina can Burst
    sucrose_burst_from: int = 2
    fight_s: float = 120.


@dataclass
class Build:
    sands: str
    goblet: str
    circlet: str
    rolls: dict = field(default_factory=dict)
    artifact_stats: dict | None = None


SETS = {'Flins': 'NotSU', 'Ineffa': 'Aubade', 'Columbina': 'SMS', 'Sucrose': 'VV'}


class Fight:
    def __init__(self, plan=Plan(), sets=None, columbina_weapon='Sacrificial Jade R5', fourth='Sucrose', cmc_conduct=True):
        # cmc_conduct=False: her Cryo never meets Electro (say it reacts with Hydro instead), so no Stellar-Conduct and no fields.
        assert fourth in ('Sucrose', 'CMC')
        self.cmc_conduct = cmc_conduct
        self.plan = plan
        self.col_weapon = columbina_weapon
        self.fourth = fourth
        self.names = NAMES[:3] + (fourth,)
        base_sets = dict(SETS)
        base_sets.pop('Sucrose')
        base_sets[fourth] = 'VV' if fourth == 'Sucrose' else 'NO'
        self.sets = dict(base_sets, **(sets or {}))
        self.hits = []
        self.w = {k: [] for k in ('flins_field', 'sucrose_swirl', 'sucrose_es', 'sucrose_cast', 'sucrose_q', 'ineffa_e', 'ineffa_q', 'col_q', 'gi', 'flins_q', 'flins_electro', 'active',
                                           'cmc_skill', 'cmc_q', 'cmc_cast', 'cmc_crystal', 'cmc_hit', 'field')}
        self._build()

    # ---- timeline -----------------------------------------------------------------------------------------------
    def hit(self, t, owner, kind, element, mv, stat='atk', tag=''):
        self.hits.append((t, owner, kind, element, mv, stat, tag))

    def _build(self):
        p = self.plan
        t = 0.
        rot = 0
        last_ie = -99.
        last_ce = -99.
        last_sq = -99.
        birgitta_end = -1.
        ripple_end = -1.
        c1_gi = -99.
        su_q_ready = 0.
        col_q_ready = 0.
        ine_q_ready = 0.
        self.cmc_e_ready = 0.
        self.cmc_q_ready = 0.
        while t < p.fight_s:
            rot += 1
            start = t
            # Ineffa E, and her Burst on odd rotations from 3 (alternating with Columbina).
            t = max(t, last_ie + D['Ineffa']['skill_cd'])
            self.w['active'].append((t, I))
            self.hit(t + .3, I, TALENT, ELECTRO, D['Ineffa']['skill'], tag='ineffa_e')
            self.w['ineffa_e'].append(t + .3)
            last_ie = t
            birgitta_from = t + .3
            t += p.skill_s
            if rot >= p.support_bursts_from + 1 and (rot - p.support_bursts_from) % 2 == 1 and t >= ine_q_ready:
                self.hit(t + .4, I, TALENT, ELECTRO, D['Ineffa']['burst'], tag='ineffa_q')
                self.w['ineffa_q'].append(t + .4)
                ine_q_ready = t + D['Ineffa']['burst_cd']
                birgitta_from = t + .4
                t += p.burst_s
            self._birgitta(birgitta_from, birgitta_end)
            birgitta_end = birgitta_from + D['Ineffa']['birgitta_s']
            # Columbina Burst on even rotations from 2, then Skill.
            t += p.swap_s
            self.w['active'].append((t, C))
            if rot >= p.support_bursts_from and (rot - p.support_bursts_from) % 2 == 0 and t >= col_q_ready:
                self.hit(t + .5, C, TALENT, HYDRO, D['Columbina']['burst_hp'], 'hp', 'col_q')
                self.w['col_q'].append(t + .5)
                col_q_ready = t + D['Columbina']['burst_cd']
                t += p.burst_s
            t = max(t, last_ce + D['Columbina']['skill_cd'])
            self.hit(t + .3, C, TALENT, HYDRO, D['Columbina']['skill_hp'], 'hp', 'col_e')
            last_ce = t
            if t + .3 - c1_gi >= D['Columbina']['c1_gi_on_skill_icd']:
                self.w['gi'].append(t + .3)
                c1_gi = t + .3
            self._ripple(t + .3, ripple_end)
            ripple_end = t + .3 + D['Columbina']['ripple_s']
            t += p.skill_s
            # Sucrose: Burst when available, otherwise Skill, then N1. Cryo Traveler: Skill, then Burst.
            t += p.swap_s
            self.w['active'].append((t, S))
            if self.fourth == 'CMC':
                t = self._cmc_turn(t, rot)
            elif rot >= p.sucrose_burst_from and t >= su_q_ready:
                dur = D['Sucrose']['burst_s'] + D['Sucrose']['c2_burst_extra_s']
                for k in range(int(dur / 2)):
                    self.hit(t + 1 + 2 * k, S, TALENT, ANEMO, D['Sucrose']['burst_dot'], tag='suc_q')
                    self.w['sucrose_swirl'].append(t + 1 + 2 * k)
                self.w['sucrose_es'].append(t + 1)
                self.w['sucrose_cast'].append(t)
                self.w['sucrose_q'].append(t)
                su_q_ready = t + 20.
                t += p.sucrose_burst_s
            else:
                self.hit(t + .3, S, TALENT, ANEMO, D['Sucrose']['skill'], tag='suc_e')
                self.w['sucrose_swirl'].append(t + .3)
                self.w['sucrose_es'].append(t + .3)
                self.w['sucrose_cast'].append(t)
                t += p.sucrose_skill_s
            if self.fourth == 'Sucrose':
                t += p.na_s
            # Flins C1 combo: E N2 E sQ N4D N3 E sQ N4D N2 E sQ (N4)
            t += p.swap_s
            self.w['active'].append((t, F))
            fstart = t
            t += p.skill_s
            flame_end = fstart + D['Flins']['manifest_flame_s']
            quota = p.flins_first_short_bursts if rot == 1 else 3
            c2_armed = False
            ss_ready = t
            step = 0
            # E N2, then three Spearstorm + short Burst pairs; Normal Attacks only fill the wait for the 4s cooldown.
            t, c2_armed, step = self._flins_fill(t, t + 2 * p.na_s, c2_armed, step)
            for k in range(3):
                t, c2_armed, step = self._flins_fill(t, ss_ready, c2_armed, step)
                if t >= flame_end:
                    break
                t = max(t, ss_ready)
                self.hit(t + .3, F, TALENT, ELECTRO, D['Flins']['spearstorm'], tag='spearstorm')
                self.w['flins_electro'].append(t + .3)
                ss_ready = t + D['Flins']['spearstorm_cd']['C1']
                c2_armed = True
                t += p.spearstorm_s
                step = 0
                if k >= 3 - quota:
                    self.hit(t + .4, F, DIRECT, ELECTRO, D['Flins']['short_burst_direct'], tag='sq')
                    self.hit(t + .5, F, DIRECT, ELECTRO, D['Flins']['short_burst_extra_direct'], tag='sq')
                    self.w['flins_q'].append(t + .4)
                    t += p.short_burst_s
            # The KQM combo ends with a few attacks to catch the last particle; at least one lands inside the state.
            t, c2_armed, step = self._flins_fill(t, min(flame_end, t + p.tail_na * p.na_s), c2_armed, step)
            self.w['flins_field'].append((fstart, t))
            # Sucrose N1 + Skill at the end of the rotation, to refresh VV and her EM share.
            if self.fourth == 'Sucrose':
                t += p.swap_s
                self.w['active'].append((t, S))
                self.hit(t + .3, S, TALENT, ANEMO, .602, tag='suc_n1')
                t += p.na_s
                self.hit(t + .3, S, TALENT, ANEMO, D['Sucrose']['skill'], tag='suc_e')
                self.w['sucrose_swirl'].append(t + .3)
                self.w['sucrose_es'].append(t + .3)
                self.w['sucrose_cast'].append(t)
                t += p.sucrose_skill_s
        if self.fourth == 'CMC':
            self._cmc_events()
        self._clouds()
        self._gravity()
        self._arrays()

    # ---- Cryo Traveler ------------------------------------------------------------------------------------------
    def _cmc_turn(self, t, rot):
        """Skill, then Burst from the Burst rotation on (Energy assumed met), with the Stellar engine's turn lengths."""
        t = max(t, self.cmc_e_ready)
        self.w['cmc_skill'].append(t)
        self.w['cmc_cast'].append(t)
        self.cmc_e_ready = t + DC['skill_cd']
        t += .65
        if rot >= self.plan.sucrose_burst_from and t >= self.cmc_q_ready:
            self.w['cmc_q'].append(t)
            self.w['cmc_cast'].append(t)
            self.cmc_q_ready = t + DC['burst_cd']
            t += .95
        return t

    def _cmc_events(self):
        """Her hits in time order. Each Cryo application onto Electro triggers Stellar-Conduct and opens or refreshes a
        Polestar Field (7 s + 1 s Radiance grace, matching BASELINE). In a field her crystals stop and javelins deal Stellar DMG."""
        import heapq
        c = DC
        f = c['level13_factor']
        dur = c.get('polestar_s', 7.0)
        grace = c.get('polestar_grace_s', 1.0)
        first_e = min(h[0] for h in self.hits if h[3] == ELECTRO) if self.cmc_conduct else 1e9
        skills = sorted(self.w['cmc_skill'])
        ev = []
        for i, ts in enumerate(skills):
            heapq.heappush(ev, (ts + .15, 0, 'skill', 0))
            end = min(ts + c['star_s'], skills[i + 1] if i + 1 < len(skills) else 1e9)
            k = 1
            while ts + k * c['crystal_interval_s'] <= end:
                heapq.heappush(ev, (ts + k * c['crystal_interval_s'], 1, 'crystal', 0))
                k += 1
        for tq in self.w['cmc_q']:
            heapq.heappush(ev, (tq, 2, 'burst', 0))
        state = dict(field_until=-1e9, frost=0)
        icd = {}
        fields = []
        def applies(tag, x):
            st = icd.get(tag)
            if st is None or x - st[0] >= 2.5:
                icd[tag] = [x, 1]
                return True
            st[1] += 1
            return st[1] % 3 == 1
        def trigger(x):
            if x < first_e:
                return
            if x <= state['field_until'] + grace:
                fields[-1][1] = x + dur
            else:
                fields.append([x, x + dur])
            state['field_until'] = x + dur
        while ev:
            x, _, kind, arg = heapq.heappop(ev)
            if x >= self.plan.fight_s:
                continue
            if kind == 'skill':
                self.hit(x, S, TALENT, CRYO, c['skill'] * f, tag='cmc_e')
                self.w['cmc_hit'].append(x)
                trigger(x)
            elif kind == 'crystal':
                if x <= state['field_until'] + grace:
                    continue
                self.hit(x, S, TALENT, CRYO, c['crystal'] * f, tag='cmc_crystal')
                self.w['cmc_hit'].append(x)
                self.w['cmc_crystal'].append(x)
                state['frost'] = min(8, state['frost'] + 1)
                if applies('crystal', x):
                    trigger(x)
            elif kind == 'burst':
                n = c['javelins_at_8'] if state['frost'] == 8 else c['javelins']
                for k in range(n):
                    heapq.heappush(ev, (x + .25 + .14 * k, 3, 'javelin', state['frost']))
                state['frost'] = 0
            else:
                if x <= state['field_until'] + grace:
                    self.hit(x, S, STELLAR, CRYO, (c['javelin_conduct'] + c['javelin_conduct_per_frostglow'] * arg) * f, tag='cmc_jav_sc')
                else:
                    self.hit(x, S, TALENT, CRYO, (c['javelin'] + c['javelin_per_frostglow'] * arg) * f, tag='cmc_jav')
                    if applies('javelin', x):
                        trigger(x)
                self.w['cmc_hit'].append(x)
        self.w['field'] = [tuple(z) for z in fields]

    def applied(self):
        """Talent hits that apply their element, by a standard 3-hit / 2.5 s ICD per source (owner and tag)."""
        out = np.zeros(len(self.t), dtype=bool)
        icd = {}
        for i, (x, o, k, tg) in enumerate(zip(self.t, self.owner, self.kind, self.tag)):
            if k != TALENT:
                continue
            st = icd.get((o, tg))
            if st is None or x - st[0] >= 2.5:
                icd[(o, tg)] = [x, 1]
                out[i] = True
                continue
            st[1] += 1
            if st[1] % 3 == 1:
                out[i] = True
        return out

    def _polestar(self):
        """Polestar Field mask, reaction multiplier and Cryo/Electro DMG bonus per hit. Windows are 4 s from each field's
        start, and each window's buff comes from the Cryo and Electro applications in the window before (the first
        window gets none). Applications are Cryo and Electro Talent hits, thinned by a 3-hit / 2.5 s ICD per source."""
        n = len(self.t)
        mult = np.ones(n)
        bonus = np.zeros(n)
        field = np.zeros(n, dtype=bool)
        if not self.w['field']:
            return field, mult, bonus
        apps = []
        icd = {}
        for x, o, k, e, tg in zip(self.t, self.owner, self.kind, self.element, self.tag):
            if k != TALENT or e not in (ELECTRO, CRYO):
                continue
            st = icd.get((o, tg))
            if st is None or x - st[0] >= 2.5:
                icd[(o, tg)] = [x, 1]
                apps.append(x)
                continue
            st[1] += 1
            if st[1] % 3 == 1:
                apps.append(x)
        apps = np.array(apps)
        grace = DC.get('polestar_grace_s', 1.0)
        for a, b in self.w['field']:
            field |= (self.t >= a) & (self.t <= b + grace)
            w0 = a
            prev = None
            while w0 < b + grace:
                inw = (self.t >= w0) & (self.t < min(w0 + 4., b + grace + 1e-9))
                if prev is not None:
                    mult[inw] = reaction_multiplier(prev)
                    bonus[inw] = polestar_bonus(prev)
                prev = min(12, int(((apps > a) & (apps >= w0) & (apps < w0 + 4.)).sum()))
                w0 += 4.
        return field, mult, bonus

    def _flins_fill(self, t, until, c2_armed, step):
        """Manifest Flame Normal Attacks until `until`: N1-N4 (the 4th is two hits), then a dash resets the string."""
        mv = D['Flins']['skill_state_na']
        p = self.plan
        while t + p.na_s <= until + 1e-9:
            if step == 4:
                t += p.dash_s
                step = 0
                continue
            parts = [3, 4] if step == 3 else [step]
            for q, part in enumerate(parts):
                self.hit(t + .2 + .15 * q, F, TALENT, ELECTRO, mv[part], tag='flins_na')
                self.w['flins_electro'].append(t + .2)
            if c2_armed:
                self.hit(t + .25, F, DIRECT, ELECTRO, D['Flins']['c2_next_na_direct_atk'], tag='c2')
                c2_armed = False
            t += p.na_s
            step += 1
        return t, c2_armed, step

    def _birgitta(self, start, old_end):
        # Re-summoning resets the duration. Discharges keep their 2s rhythm from the newest summon.
        self.hits = [h for h in self.hits if not (h[6] in ('birgitta', 'ineffa_a1') and h[0] >= start)]
        k = 1
        while start + 2 * k <= start + D['Ineffa']['birgitta_s'] + 1e-9:
            x = start + 2 * k
            self.hit(x, I, TALENT, ELECTRO, D['Ineffa']['birgitta_discharge'], tag='birgitta')
            self.hit(x + .05, I, DIRECT, ELECTRO, D['Ineffa']['a1_direct_atk'], tag='ineffa_a1')
            k += 1

    def _ripple(self, start, old_end):
        self.hits = [h for h in self.hits if not (h[6] == 'ripple' and h[0] >= start)]
        k = 1
        while 2 * k <= D['Columbina']['ripple_s'] + 1e-9:
            self.hit(start + 2 * k, C, TALENT, HYDRO, D['Columbina']['ripple_hp'], 'hp', 'ripple')
            k += 1

    def _clouds(self):
        """Thunderclouds from the first Hydro + Electro pair. Direct LC from Ineffa's A1 and Flins's Burst needs clouds."""
        p = self.plan
        e = min(h[0] for h in self.hits if h[3] == ELECTRO)
        hy = min(h[0] for h in self.hits if h[3] == HYDRO)
        self.lc_start = max(e, hy)
        t = self.lc_start + p.first_cloud_delay
        self.hits = [h for h in self.hits if not (h[2] == DIRECT and h[6] in ('ineffa_a1',) and h[0] < self.lc_start)]
        while t < p.fight_s:
            self.hit(t, -1, REACTION, ELECTRO, 1., '', 'cloud')
            t += p.cloud_interval

    def _gravity(self):
        """Gravity Interference: 20 Gravity per 2s while Lunar reactions happen, 34% faster at C2, fires at 60."""
        c = D['Columbina']
        rate = c['gravity_per_2s'] / 2 * (1 + c['c2_gravity_rate'])
        period = c['gravity_limit'] / rate
        ripples = sorted(h[0] for h in self.hits if h[6] == 'ripple')
        t = max(self.lc_start, min(ripples) - 2.) + period
        while t < self.plan.fight_s:
            self.w['gi'].append(t)
            t += period
        self.w['gi'].sort()
        for x in self.w['gi']:
            self.hit(x, C, DIRECT, ELECTRO, c['gi_lc_hp'], 'hp', 'gi')

    def _arrays(self):
        h = sorted((x for x in self.hits if x[0] < self.plan.fight_s), key=lambda x: x[0])
        self.t = np.array([x[0] for x in h])
        self.owner = np.array([x[1] for x in h])
        self.kind = np.array([x[2] for x in h])
        self.element = np.array([x[3] for x in h])
        self.mv = np.array([x[4] for x in h])
        self.stat = np.array([x[5] for x in h])
        self.tag = np.array([x[6] for x in h])
        self.active = self._active_at(self.t)
        self.lc_live = self.t >= self.lc_start
        W = self.w
        t = self.t
        self.m = {
            'flins_on': self.active == F,
            'vv': self._after(W['sucrose_swirl'], D['artifacts']['VV']['s']),
            'suc_a1': self._after(W['sucrose_swirl'], D['Sucrose']['a1_s']),
            'suc_a4': self._after(W['sucrose_es'], D['Sucrose']['a4_s']),
            'suc_team': self._after(W['sucrose_cast'], D['moonsign_team_bonus']['assumed_duration_s']),
            'ine_e': self._after(W['ineffa_e'], 20.),
            'ine_a4': self._after(W['ineffa_q'], D['Ineffa']['a4_s']),
            'domain': self._after(W['col_q'], D['Columbina']['domain_s']),
            'brilliance': self._after(W['gi'], D['Columbina']['c2_s']),
            'br_lc': self._after(W['flins_q'], 3.5),
            'br_cd': self._within(W['flins_field'], 6., t, segments=True) & self.lc_live,
            'flins_shred': self._after(W['flins_electro'], D['Flins']['c2_shred_s']),
            'jade': self._offfield_buff(C, 5., 10.),
            'suc_c6': self._after([x for x, tg in zip(self.t, self.tag) if tg == 'suc_q'], D['Sucrose']['burst_s'] + 2.),
            'cmc_c2': self._after(self.w['cmc_crystal'], DC['c2_s']),
            'exa': self._after(self.w['cmc_hit'], DC['weapon']['on_hit_s']),
            'cmc_team': self._after(self.w['cmc_cast'], D['moonsign_team_bonus']['assumed_duration_s']),
        }
        self._artifact_windows()
        self.m['field'], self.m['pole_mult'], self.m['pole_bonus'] = self._polestar()
        stacks = np.zeros(len(t))
        for x in W['gi']:
            stacks += (t >= x) & (t < x + 10.)
        self.m['lunacy'] = np.minimum(3, stacks)
        # Contributors to each thundercloud strike: Hydro or Electro applied in the last 5s.
        win = D['formulas']['contributor_window_s']
        self.contrib = np.zeros((4, len(t)), dtype=bool)
        for o in (F, I, C):
            ts = np.array([x for x, oo, e in zip(self.t, self.owner, self.element) if oo == o and e in (ELECTRO, HYDRO)])
            if len(ts):
                idx = np.searchsorted(ts, t, side='right') - 1
                self.contrib[o] = (idx >= 0) & (t - ts[np.maximum(idx, 0)] <= win)
        self.extra = np.where(self.m['domain'], 1 + D['Columbina']['domain_extra_strike_chance'], 1.)

    def _artifact_windows(self):
        """Apply the modeled sets to the characters who are actually wearing them."""
        sets = D['artifacts']
        self.intent = {}
        for key in ('intent', 'devotion', 'noblesse'):
            self.m[key] = np.zeros(len(self.t), dtype=bool)
        # The model uses the thundercloud strikes as the cadence of ongoing Lunar-Charged.
        lc = self.kind == REACTION
        burst_starts = {'Flins': self.w['flins_q'], 'Ineffa': self.w['ineffa_q'],
                        'Columbina': self.w['col_q'], 'CMC': self.w['cmc_q'],
                        'Sucrose': self.w['sucrose_q']}
        for i, name in enumerate(self.names):
            chosen = self.sets[name]
            if chosen == 'NotSU':
                self.intent[name] = self._after(self.t[lc & (self.active == i)], sets[chosen]['intent_s'])
                self.m['intent'] |= self.intent[name]
            elif chosen == 'SMS':
                hit = (self.owner == i) & (self.element != NEUTRAL)
                self.m['devotion'] |= self._after(self.t[hit], sets[chosen]['devotion_s'])
            elif chosen == 'NO':
                self.m['noblesse'] |= self._after(burst_starts[name], DC['noblesse']['s'])

    def _offfield_buff(self, who, after, lost):
        """Sacrificial Jade: on after more than `after` seconds off-field, lost after `lost` seconds on-field."""
        sw = sorted(self.w['active']) + [(self.plan.fight_s + 1, -1)]
        on = False
        since = 0.
        was = None
        spans = []
        start = None
        for (a, o), (b, _) in zip(sw, sw[1:]):
            if o == who:
                if on and b - a >= lost:
                    spans.append((start, a + lost))
                    on = False
                since = None
            else:
                if since is None:
                    since = a
                if not on and b - since > after:
                    on = True
                    start = since + after
        if on:
            spans.append((start, self.plan.fight_s + 1))
        out = np.zeros(len(self.t), dtype=bool)
        for a, b in spans:
            out |= (self.t > a) & (self.t < b)
        return out

    def _active_at(self, t):
        sw = sorted(self.w['active'])
        times = np.array([x for x, _ in sw])
        who = np.array([o for _, o in sw])
        return who[np.maximum(0, np.searchsorted(times, t, side='right') - 1)]

    def _after(self, starts, dur):
        out = np.zeros(len(self.t), dtype=bool)
        for s in starts:
            out |= (self.t >= s) & (self.t < s + dur)
        return out

    def _within(self, segs, linger, t, **_):
        out = np.zeros(len(t), dtype=bool)
        for a, b in segs:
            out |= (t >= a) & (t < b + linger)
        return out

    # ---- stats and damage ---------------------------------------------------------------------------------------
    def stats(self, builds):
        """Per-character stat arrays over hits."""
        n = len(self.t)
        m = self.m
        st = {}
        wf = D['weapons']['Bloodsoaked Ruins R1']
        wi = D['weapons']['Fractured Halo R1']
        wc = D['weapons'][self.col_weapon]
        ws = D['weapons']['A Thousand Floating Dreams R2']
        weap = {'Flins': wf, 'Ineffa': wi, 'Columbina': wc, 'Sucrose': ws, 'CMC': DC['weapon']}
        for k, name in enumerate(self.names):
            b = builds[name]
            base = DC['base'] if name == 'CMC' else D[name]['base']
            a = b.artifact_stats
            if a is None:
                a = {x: (2 + b.rolls.get(x, 0)) * val for x, val in SUB.items()}
                a['flat'] = 311 + a.pop('atk')
                a['hp_flat'] = 4780 + a.pop('hp')
                for stat, slots in (('atk_pct', (b.sands, b.goblet)), ('hp_pct', (b.sands, b.goblet)),
                                    ('em', (b.sands, b.goblet, b.circlet)), ('cr', (b.circlet,)),
                                    ('cd', (b.circlet,)), ('er', (b.sands,))):
                    a[stat] += slots.count(stat) * MAIN[stat]
            atk_pct = base.get('atk_pct', 0.) + a.get('atk_pct', 0.)
            hp_pct = weap[name].get('hp_pct', 0.) + a.get('hp_pct', 0.)
            em = weap[name].get('em', 0.) + a.get('em', 0.)
            cr = .05 + base.get('cr', 0.) + a.get('cr', 0.) + weap[name].get('cr', 0.)
            cd = .50 + base.get('cd', 0.) + a.get('cd', 0.) + weap[name].get('cd', 0.)
            aset = D['artifacts'].get(self.sets[name], {}) if b.artifact_stats is None else {}
            er = 1 + a.get('er', 0.) + aset.get('er2', 0.)
            if name == 'Columbina' and 'offfield_hp_pct' in wc:
                hp_pct = hp_pct + wc['offfield_hp_pct'] * m['jade']
                em = em + wc['offfield_em'] * m['jade']
            em += aset.get('em2', 0.)
            st[name] = dict(base_atk=base['atk'] + weap[name]['atk'], atk_pct=np.full(n, atk_pct), flat_atk=a.get('flat', 0.),
                          base_hp=base['hp'], hp_pct=np.full(n, hp_pct), flat_hp=a.get('hp_flat', 0.),
                          em=np.full(n, em), cr=np.full(n, cr), cd=np.full(n, cd), er=er)
        st['Ineffa']['atk_pct'] = st['Ineffa']['atk_pct'] + wi['atk_pct_after_es'] * m['ine_e']
        st['Columbina']['hp_pct'] = st['Columbina']['hp_pct'] + D['Columbina']['c2_hp_pct'] * m['brilliance']
        if self.fourth == 'CMC':
            st['CMC']['atk_pct'] = st['CMC']['atk_pct'] + DC['weapon']['atk_pct_on_hit'] * m['exa']
        for name in self.names:
            x = st[name]
            x['atk_pct'] += DC['noblesse']['team_atk_pct'] * m['noblesse']
            x['hp'] = x['base_hp'] * (1 + x['hp_pct']) + x['flat_hp']
            x['atk'] = x['base_atk'] * (1 + x['atk_pct']) + x['flat_atk']
        # Columbina C2: the active character gets ATK equal to 1% of her Max HP while Lunar Brilliance lasts.
        bonus_atk = D['Columbina']['c2_active_atk_per_hp'] * st['Columbina']['hp'] * m['brilliance']
        for k, name in enumerate(self.names):
            st[name]['atk'] = st[name]['atk'] + bonus_atk * (self.active == k)
        # EM: own, SMS Devotion, ATFD, Sucrose A1/A4 (or Cryo Traveler C2 and A4), Ineffa A4, Flins A4.
        suc_em = st['Sucrose']['em'].copy() if self.fourth == 'Sucrose' else None
        for k, name in enumerate(self.names):
            x = st[name]
            x['em'] = x['em'] + D['artifacts']['SMS']['party_em_ascendant'] * m['devotion']
            if self.fourth == 'CMC':
                cmc_c2 = np.where(m['field'], DC.get('c2_active_em_radiance', 120), DC['c2_active_em'])
                x['em'] = x['em'] + cmc_c2 * m['cmc_c2'] * (self.active == k)
            elif name != 'Sucrose':
                x['em'] = x['em'] + ws['party_em'] + D['Sucrose']['a4_em_share'] * suc_em * m['suc_a4']
                x['em'] = x['em'] + D['Sucrose']['a1_em'] * m['suc_a1']
        ine_atk = st['Ineffa']['atk']
        for k, name in enumerate(self.names):
            st[name]['em'] = st[name]['em'] + D['Ineffa']['a4_em_per_atk'] * ine_atk * m['ine_a4'] * ((self.active == k) | (k == I))
        if self.fourth == 'CMC':
            st['CMC']['em'] = st['CMC']['em'] + np.minimum(DC['a4_em_cap'], DC['a4_em_per_atk'] * st['CMC']['atk'])
        st['Flins']['em'] = st['Flins']['em'] + np.minimum(D['Flins']['a4_em_cap'], D['Flins']['a4_em_per_atk'] * st['Flins']['atk'])
        for name, mask in self.intent.items():
            st[name]['cr'] += D['artifacts']['NotSU']['cr4_ascendant'] * mask
        st['Flins']['cd'] = st['Flins']['cd'] + wf['cd_after_lc'] * m['br_cd']
        st['Columbina']['cr'] = st['Columbina']['cr'] + D['Columbina']['a1_cr_per_stack'] * m['lunacy']
        return st

    def lunar_terms(self, st):
        """Base bonus, party Lunar reaction bonus and elevation per hit."""
        m = self.m
        base = np.minimum(.14, .007 * st['Flins']['atk'] / 100) + np.minimum(.14, .007 * st['Ineffa']['atk'] / 100) + np.minimum(.07, .002 * st['Columbina']['hp'] / 1000)
        party = D['artifacts']['SMS']['party_lunar'] * m['devotion']
        party = party + D['artifacts']['NotSU']['party_lunar'] * m['intent']
        party = party + D['Columbina']['domain_lunar_bonus'] * m['domain']
        party = party + D['weapons']['Fractured Halo R1']['party_lc_bonus_with_shield'] * m['ine_e']
        party = party + np.minimum(D['Ineffa']['c1_cap'], D['Ineffa']['c1_lc_bonus_per_100_atk'] * st['Ineffa']['atk'] / 100) * m['ine_e']
        if self.fourth == 'Sucrose':
            party = party + np.minimum(D['moonsign_team_bonus']['cap'], D['moonsign_team_bonus']['anemo_per_100_em'] * st['Sucrose']['em'] / 100) * m['suc_team']
        else:
            party = party + np.minimum(DC['moonsign_cap'], DC['moonsign_cryo_per_100_atk'] * st['CMC']['atk'] / 100) * m['cmc_team']
        own = {'Flins': D['Flins']['a1_lc_bonus'] + D['weapons']['Bloodsoaked Ruins R1']['lc_bonus_after_burst'] * m['br_lc'], 'Ineffa': 0., 'Columbina': 0., self.fourth: 0.}
        for name in self.names:
            if self.sets[name] == 'Aubade':
                own[name] = own[name] + D['artifacts']['Aubade']['offfield_lunar'] * (self.active != self.names.index(name))
        elev = D['Columbina']['c1_elevation'] + D['Columbina']['c2_elevation']
        return base, party, own, elev

    def res(self, base_res):
        """base_res: (electro, hydro, other). VV shreds Electro and Hydro; Flins C2 shreds Electro."""
        e, h, o = base_res
        el = self.element
        r = np.where(el == ELECTRO, e, np.where(el == HYDRO, h, o)).astype(float)
        if self.sets.get('Sucrose') == 'VV':
            r -= np.where(np.isin(el, [ELECTRO, HYDRO]), D['artifacts']['VV']['shred'] * self.m['vv'], 0.)
        r -= np.where(el == ELECTRO, D['Flins']['c2_electro_res_shred'] * self.m['flins_shred'], 0.)
        return r

    def damage(self, builds, base_res=(.10, .10, .10), by_owner=False):
        st = self.stats(builds)
        base, party, own, elev = self.lunar_terms(st)
        resm = res_multiplier(self.res(base_res))
        n = len(self.t)
        out = np.zeros((5, n))
        emb = lambda em: 6 * em / (em + 2000)
        talent_burst = np.isin(self.tag, ['ineffa_q', 'col_q', 'suc_q', 'cmc_jav'])
        for k, name in enumerate(self.names):
            x = st[name]
            mask = self.owner == k
            stat = np.where(self.stat == 'hp', x['hp'], x['atk'])
            crit = 1 + np.clip(x['cr'], 0, 1) * x['cd']
            tal = mask & (self.kind == TALENT)
            dmg_bonus = 0.
            has_real = builds[name].artifact_stats is not None
            if name == 'Sucrose':
                dmg_bonus = D['Sucrose']['base']['anemo'] + (D['artifacts']['VV']['anemo2'] if not has_real and self.sets.get('Sucrose') == 'VV' else 0.)
            if name == 'CMC':
                cryo_gob = .466 if not has_real and builds[name].goblet == 'cryo' else 0.
                dmg_bonus = cryo_gob
                sc = mask & (self.kind == STELLAR)
                jub = np.minimum(DC['jubilee_cap'], DC['jubilee_base_per_100_atk'] * x['atk'] / 100)
                out[k, sc] = (self.m['pole_mult'] * x['atk'] * self.mv * (1 + jub) * (1 + emb(x['em'])) * crit * resm)[sc]
            if has_real:
                for element, key in ((ANEMO, 'anemo'), (CRYO, 'cryo'), (ELECTRO, 'electro'), (HYDRO, 'hydro')):
                    dmg_bonus = dmg_bonus + builds[name].artifact_stats.get(key, 0.) * (self.element == element)
                dmg_bonus = dmg_bonus + builds[name].artifact_stats.get('burst_dmg', 0.) * talent_burst
            elif self.sets[name] == 'NO':
                dmg_bonus = dmg_bonus + DC['noblesse']['burst_dmg2'] * talent_burst
            dmg_bonus = dmg_bonus + .20 * self.m['suc_c6'] * np.isin(self.element, [ELECTRO, HYDRO])
            dmg_bonus = dmg_bonus + self.m['pole_bonus'] * np.isin(self.element, [ELECTRO, CRYO])
            out[k, tal] = (stat * self.mv * (1 + dmg_bonus) * crit * resm * DEF_MULT)[tal]
            dr = mask & (self.kind == DIRECT)
            out[k, dr] = (3 * stat * self.mv * (1 + base) * (1 + emb(x['em']) + party + own[name]) * crit * resm * (1 + elev))[dr]
        # Thunderclouds: rank contributors' individual damage.
        cl = self.kind == REACTION
        if cl.any():
            ind = np.zeros((4, n))
            for k, name in enumerate(NAMES[:3]):
                x = st[name]
                crit = 1 + np.clip(x['cr'], 0, 1) * x['cd']
                ind[k] = 1.8 * LEVEL_MULT * (1 + base) * (1 + emb(x['em']) + party + own[name]) * crit * resm * (1 + elev) * self.contrib[k]
            order = -np.sort(-ind, axis=0)
            w = np.array([1, .5, 1 / 12, 1 / 12])[:, None]
            total = (order * w).sum(axis=0) * self.extra
            share = np.where(ind.sum(axis=0) > 0, ind / np.maximum(ind.sum(axis=0), 1e-9), 0)
            for k in range(3):
                out[k, cl] += (total * share[k])[cl]
        return out if by_owner else out.sum(axis=0)

    def dps(self, builds, base_res=(.10, .10, .10)):
        return float(self.damage(builds, base_res).sum() / self.plan.fight_s)


def default_builds(fourth='Sucrose'):
    b = {'Flins': Build('atk_pct', 'atk_pct', 'cd'), 'Ineffa': Build('atk_pct', 'atk_pct', 'cd'), 'Columbina': Build('hp_pct', 'hp_pct', 'cr')}
    b[fourth] = Build('em', 'em', 'em') if fourth == 'Sucrose' else Build('atk_pct', 'atk_pct', 'cr')
    return b


ROLL_CHOICES = {'Flins': ('atk_pct', 'cr', 'cd', 'em'), 'Ineffa': ('atk_pct', 'cr', 'cd', 'em'), 'Columbina': ('hp_pct', 'cr', 'cd', 'em'), 'Sucrose': ('em',),
              'CMC': ('atk_pct', 'cr', 'cd', 'em')}
MAIN_CHOICES = {'Flins': (('atk_pct', 'em'), ('atk_pct', 'em'), ('cr', 'cd')), 'Ineffa': (('atk_pct', 'em'), ('atk_pct', 'em'), ('cr', 'cd')),
              'Columbina': (('hp_pct', 'em'), ('hp_pct', 'em'), ('cr', 'cd')), 'Sucrose': (('em',), ('em',), ('em',)),
              'CMC': (('atk_pct',), ('atk_pct', 'cryo'), ('cr', 'cd'))}
LIQUID = 20
MAX_LIQUID = 10


def allocate(fight, builds, score, name):
    """Greedy: gives each of the 20 liquid rolls to whichever stat raises the score most."""
    b = builds[name]
    b.rolls = {}
    for _ in range(LIQUID):
        best = None
        bv = -1.
        for s in ROLL_CHOICES[name]:
            if b.rolls.get(s, 0) >= MAX_LIQUID:
                continue
            b.rolls[s] = b.rolls.get(s, 0) + 1
            v = score(fight, builds)
            b.rolls[s] -= 1
            if v > bv:
                bv = v
                best = s
        if best is None:
            break  # every useful stat is capped; the rest would go to stats this team doesn't use
        b.rolls[best] = b.rolls.get(best, 0) + 1
    return bv if bv >= 0 else score(fight, builds)


def optimise(fight, score, passes=3):
    """Coordinate search over main stats and greedy rolls, character by character, for a team objective."""
    from itertools import product
    builds = default_builds(fight.fourth)
    for name in fight.names:
        allocate(fight, builds, score, name)
    best = score(fight, builds)
    for _ in range(passes):
        improved = False
        for name in fight.names:
            keep = builds[name]
            for sands, goblet, circlet in product(*MAIN_CHOICES[name]):
                builds[name] = Build(sands, goblet, circlet, dict(keep.rolls))
                v = allocate(fight, builds, score, name)
                if v > best + 1e-6:
                    best = v
                    keep = builds[name]
                    improved = True
                builds[name] = keep
        if not improved:
            break
    return builds, best


def boss_outcome(fight, builds, boss):
    """Scores the team on a gdu.bosses Boss. Lunar-Charged isn't a Stellar reaction. With Cryo Traveler, her Stellar-Conduct
    javelins get the Stellar backlash (they're Cryo, so they don't drain Courage) and her Polestar Fields count as
    Stellar fields for the drink. Cryo is assumed never to sit on the boss as an aura, since Electro is always there."""
    from .bosses import outcome, electro_effects
    dn = fight.damage(builds, boss.res_normal)
    dv = fight.damage(builds, boss.res_valiant)
    z = np.zeros(len(fight.t))
    stellar = fight.kind == STELLAR
    cut = drain = None
    if boss.rules == 'released':
        # Talent hits apply 1 unit, thinned by a standard 3-hit / 2.5 s ICD per source. Lunar-Charged direct and
        # thundercloud damage is Electro DMG that applies nothing. Her Stellar-Conduct javelins are Cryo.
        cut, drain = electro_effects(fight.element == ELECTRO, fight.applied().astype(float), z.astype(bool), boss)
    return outcome(fight.t, dn, dv, stellar, stellar & (fight.element == ELECTRO), fight.m['field'].astype(float), z, boss, fight.plan.fight_s, cut, drain)
