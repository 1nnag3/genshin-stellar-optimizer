"""One shared stat/equipment/damage evaluator for either carry and both reactions."""
from dataclasses import dataclass, field, replace
from functools import cached_property
from itertools import product
import numpy as np
from .constants import *
from .data import character, artifacts, mechanics
from .artifacts import budget, four_star_scales, roll_value, set_effects, set_static, team_set_effects
from .weapons import (
    account_effect,
    apply_post_hp_weapon_stats,
    apply_pre_hp_weapon_stats,
    apply_team_weapon_effects,
    casts,
    finale_flat_atk,
    freedom_sworn_mask,
    refinement_scale,
    sacrificial_jade_mask,
    weapon_data,
    weapon_effects,
    weapon_static,
    window_mask,
)
from .damage import stellar_hit, talent_hit, crit_multiplier, res_multiplier, def_multiplier

TALENT_DEF_MULT = def_multiplier(90, 100)


@dataclass
class Gear:
    weapon: str
    artifact_set: str
    sands: str = 'atk_pct'
    goblet: str = 'atk_pct'
    circlet: str = 'cr'
    rolls: dict = field(default_factory=dict)
    artifact_stats: dict | None = None  # Exact GOOD totals, including active two-piece stats.


def fixed_rolls(name_budget='high'):
    return budget(name_budget)['fixed_per_type']


def swirl_rank_weights(values):
    order = np.argsort(-values, axis=0, kind='stable')
    weights = np.zeros_like(values)
    for rank, weight in enumerate((.60, .30, .05, .05)[:len(values)]):
        np.put_along_axis(weights, order[rank:rank + 1], weight, axis=0)
    return weights


def expected_swirl_contributions(noncrit, crit_rate, crit_damage):
    # Pinned gcsim Stellar Swirl resolves each contributor's CRIT before ranking.
    # Enumerating the at most 16 outcomes keeps the same weighting for attribution.
    crit_rate = np.clip(crit_rate, 0., 1.)
    expected = np.zeros_like(noncrit)
    for outcome in product((False, True), repeat=len(noncrit)):
        crit = np.array(outcome)[:, None]
        rolled = noncrit * (1. + crit * crit_damage)
        probability = np.where(crit, crit_rate, 1. - crit_rate).prod(axis=0)
        expected += rolled * swirl_rank_weights(rolled) * probability
    return expected


def emblem_bonus(s, gear):
    """Emblem of Severed Fate 4pc: Burst DMG +25% of total Energy Recharge, at most +75% (meropide.cn). Uses the wearer's
    static ER (gear and passives), which is what the stats here hold."""
    if gear.artifact_set == 'EoSF':
        p4 = artifacts()['sets']['EoSF']['piece4']
        s['burst_dmg'] += min(p4['burst_dmg_cap'], p4['burst_dmg_per_er'] * s['er'])
    return s


def base_stats(name, gear, tl, roll_budget='high'):
    c = character(name)
    w = weapon_data(gear.weapon)
    s = dict(base=c['base']['atk'] + w['base'], hp_base=c['base']['hp'], atk_pct=0., flat=0., hp_pct=0., hp_flat=0.,
           em=c['base'].get('em', 0.), cr=.05, cd=.50, er=1., elemental=0., burst_dmg=0., phys=0., physical=0., def_pct=0., def_flat=0.)
    asc = c['ascension']
    s[asc['stat']] = s.get(asc['stat'], 0.) + asc['value']
    sub, value = w['sub']
    s[sub] = s.get(sub, 0.) + value
    for k, v in weapon_static(w, name, tl).items():
        s[k] = s.get(k, 0.) + v
    if gear.artifact_stats is not None:
        for k, v in gear.artifact_stats.items():
            s[k] = s.get(k, 0.) + v
        return emblem_bonus(s, gear)
    a = artifacts()
    b = budget(roll_budget)
    if sum(gear.rolls.values()) > b['liquid'] or any(v < 0 or v > b['max_per_type'] for v in gear.rolls.values()):
        raise ValueError(f'Artifact liquid budget violated for {name}: {gear.rolls}')
    main_k, fixed_k, liquid_k = four_star_scales(gear.artifact_set)   # 4-star sets (Instructor) have lower stats
    s['flat'] += 311. * main_k
    s['hp_flat'] += 4780. * main_k
    for k, v in set_static(gear.artifact_set).items():
        if k in ('anemo', 'electro'):
            if c['element'] == k:
                s['elemental'] += v
        else:
            s[k] = s.get(k, 0.) + v
    for main in (gear.sands, gear.goblet, gear.circlet):
        s[main] += a['main_stats'][main] * main_k
    for k, tiers in a['substat_rolls']['tiers'].items():
        stat = 'flat' if k == 'atk_flat' else k
        s[stat] = s.get(stat, 0.) + sum(tiers) / len(tiers) * b['fixed_per_type'] * fixed_k
    for k, count in gear.rolls.items():
        s['flat' if k == 'atk_flat' else k] += count * roll_value(k) * liquid_k
    return emblem_bonus(s, gear)


def mizuki_buffs(tl, out):
    """Mizuki's buffs that scale with her final EM (kits/mizuki.py; data/unified/characters/mizuki.json).

    Added last, after every EM-to-ATK conversion: meropide says the 10% EM share can't be converted again. In Dreamdrifter
    (row flag miz_dd): party EM +10% of hers (Mizuki included, from her EM before the share), party Stellar Swirl DMG
    +4.5% per 100 EM and Swirl DMG +45% per 100 EM; C2 other members' Hydro/Cryo/Electro DMG +0.04% per EM; C6 party
    Stellar Swirl CRIT +10% / +20%. Always: C6 her own CRIT from EM above 500."""
    a = tl.arrays
    cfg = character('Mizuki')
    sk = cfg['skill']
    c = cfg['constellations']
    cons = tl.members['Mizuki'].cons
    dd = a['miz_dd']
    em = out['Mizuki']['em']
    share = cfg['passives']['radiance_team_em_share'] * em * dd
    for n in out:
        out[n]['em'] = out[n]['em'] + share
    swirl_family = (a['reaction'] == 1) & np.isin(a['kind'], [STELLAR, SWIRL_REACTION, VORTEX])
    stellar_bonus = dd * swirl_family * sk['stellar_swirl_bonus_per_100_em'] * em / 100.
    for n in out:
        x = out[n]
        x['stellar'] = x['stellar'] + stellar_bonus
        x['miz_swirl'] = dd * sk['swirl_bonus_per_100_em'] * em / 100.
        if cons >= 2 and n != 'Mizuki':
            x['miz_elem'] = dd * np.isin(a['element'], [CRYO, ELECTRO, HYDRO]) * c['c2_elemental_per_em'] * em
        if cons >= 6:
            mask = dd * swirl_family
            x['cr'] = x['cr'] + mask * c['c6_party_stellar_cr']
            x['stellar_cd'] = x['stellar_cd'] + mask * c['c6_party_stellar_cd']
            x['miz_swirl_crit'] = 1. + dd * (c['c6_swirl_crit_multiplier'] - 1.)
    if cons >= 6:
        m = out['Mizuki']
        over = np.maximum(0., em - 500.)
        m['cr'] = m['cr'] + np.minimum(c['c6_self_cr_cap'], c['c6_self_cr_per_em_over_500'] * over)
        m['cd'] = m['cd'] + np.minimum(c['c6_self_cd_cap'], c['c6_self_cd_per_em_over_500'] * over)


class TeamEval:
    def __init__(self, tl, scenario=None, roll_budget='high'):
        self.tl = tl
        self.scenario = scenario or tl.scenario
        self.roll_budget = roll_budget
        self._char_cache = {}
        self._res_cache = {}
        self._miss_cache = (None, ())
        self._base_cache = [(None, None) for _ in tl.names]
        self.owner = tl.arrays['owner'].astype(int)
        self.mask = (tl.arrays['t'] >= 0) & (tl.arrays['t'] < tl.fight)
        self.steady = self.mask
        self.is_stellar = tl.arrays['kind'] == STELLAR

    def _effects(self, i, g):
        key = (i, g.weapon, g.artifact_set)
        if key not in self._char_cache:
            w = weapon_effects(self.tl, i, self.tl.names[i], g.weapon, True)
            s = set_effects(self.tl, i, self.tl.names[i], g.artifact_set, True)
            self._char_cache[key] = {k: w[k] + s[k] for k in w}
        return self._char_cache[key]

    def stat_arrays(self, gear):
        tl = self.tl
        a = tl.arrays
        t = a['t']
        N = len(t)
        out = {}
        base = {}
        for i, (name, g) in enumerate(zip(tl.names, gear)):
            previous, stats = self._base_cache[i]
            if previous != g:
                stats = base_stats(name, g, tl, self.roll_budget)
                exact = g.artifact_stats.copy() if g.artifact_stats is not None else None
                self._base_cache[i] = (replace(g, rolls=g.rolls.copy(), artifact_stats=exact), stats)
            base[name] = stats.copy()
        teamkey = ('team', tuple(g.artifact_set for g in gear))
        if teamkey not in self._char_cache:
            self._char_cache[teamkey] = team_set_effects(tl, gear)
        teamfx = self._char_cache[teamkey]
        for i, (n, g) in enumerate(zip(tl.names, gear)):
            b = base[n]
            fx = self._effects(i, g)
            x = {}
            for k, p in (('atk_pct', 'atk'), ('cr', 'cr'), ('cd', 'cd'), ('em', 'em')):
                x[k] = b[k] + a['p_' + p][i] + fx[p] + teamfx[p]
            x['flat'] = b['flat'] + fx['flat']
            x['hp_pct'] = np.full(N, b['hp_pct'])
            x['stellar'] = a['p_stellar'][i] + fx['stellar'] + teamfx['stellar']
            x['stellar'] += np.where(a['reaction'] == 1, fx['sw_only_stellar'], fx['sc_only_stellar'])
            x['stellar_cd'] = a['p_stellar_cd'][i] + fx['stellar_cd']
            x['talent'] = fx['talent'] + teamfx['talent']
            x['common'] = a['p_common'][i] + fx['common']
            x['er'] = b['er']
            x['base'] = b['base']
            apply_pre_hp_weapon_stats(tl, n, g.weapon, x, self.scenario, t)
            if n == 'Vody':
                heals = np.array(casts(tl, n, 'heal'))
                recent = np.searchsorted(heals, t, side='right') - np.searchsorted(heals, t - 6., side='right') if len(heals) else np.zeros(N)
                if tl.members[n].cons >= 4:
                    x['hp_pct'] += np.minimum(3, recent) * .20
                x['hymn_count'] = np.minimum(3, np.searchsorted(heals, t, side='right') - np.searchsorted(heals, t - 10., side='right')) if len(heals) else np.zeros(N)
                if g.weapon == 'Hymn of the Maelstrom':
                    hymn_scale = refinement_scale('Hymn of the Maelstrom', self.scenario)
                    hymn_boost = (a['p_wandering'][i] > 0) | window_mask(t, getattr(tl, 'freeze_times', []), 5.)
                    x['hymn_boost'] = np.where(hymn_boost, 1.75, 1.)
                    x['hymn_scale'] = hymn_scale
                    x['hp_pct'] += x['hymn_count'] * (.04 * hymn_scale) * x['hymn_boost']
            x['hp'] = b['hp_base'] * (1 + x['hp_pct']) + b['hp_flat']
            apply_post_hp_weapon_stats(tl, i, g.weapon, b['er'], x, self.scenario, t)
            if n == 'Danica':
                x['atk'] = b['base'] * (1 + x['atk_pct']) + x['flat']
            out[n] = x
        if 'Danica' in out:
            atk = out['Danica']['atk']
            for i, n in enumerate(tl.names):
                out[n]['flat'] += np.minimum(a['p_dan_ratio'][i] * atk, a['p_dan_cap'][i])
        if 'Sucrose' in out:
            # Sucrose A4: others get 20% of her EM while the share is active (her EM before anyone's share).
            share = character('Sucrose')['passives']['a4_em_share'] * out['Sucrose']['em']
            for i, n in enumerate(tl.names):
                if n != 'Sucrose':
                    out[n]['em'] = out[n]['em'] + a['p_suc_share'][i] * share
        if 'Vody' in out:
            vi = tl.names.index('Vody')
            v = out['Vody']
            vc = tl.members['Vody'].cons
            vg = gear[vi]
            for i, n in enumerate(tl.names):
                if vc >= 1:
                    out[n]['flat'] += a['p_vody_heal'][i] * .008 * v['hp']
                if vg.weapon == 'Hymn of the Maelstrom':
                    boost = v['hymn_boost']
                    hscale = v['hymn_scale']
                    out[n]['atk_pct'] += np.minimum(.08 * hscale, np.maximum(0, v['hp'] - 40000) / 1000 * (.004 * hscale)) * v['hymn_count'] * boost * (a['active_owner'] == i)
        apply_team_weapon_effects(tl, gear, out, self.scenario, t)
        for i, n in enumerate(tl.names):
            x = out[n]
            b = base[n]
            x['atk'] = b['base'] * (1 + x['atk_pct']) + x['flat']
            if n in ('Sandrone', 'CMC'):
                x['em'] += np.minimum(160., .08 * x['atk'])
            x['special'] = 1 + np.minimum(.30, np.maximum(0, x['atk'] - 1000) * .00015) if n == 'Odette' else np.ones(N)
            if gear[i].weapon == 'Finale of the Deep' and ('Vody' in out or 'Alyosha' in out):
                x['atk'] += finale_flat_atk(tl, n, t, x['hp'], self.scenario)
        if 'Danica' in out and tl.members['Danica'].cons >= 6:
            cfg = character('Danica')
            c6 = cfg['constellations']
            guard = window_mask(t, casts(tl, 'Danica', 'entry'), cfg['anchor_duration_s'])
            # 7.3 beta C6: Royal Guard's ATK-scaled bonus applies to the active character's Stellar-Conduct.
            bonus = np.minimum(c6['c6_cap'], c6['c6_per_1000_atk'] * out['Danica']['atk'] / 1000.)
            bonus *= guard & (a['reaction'] == 0.)
            for i, n in enumerate(tl.names):
                out[n]['stellar'] += bonus * (a['active_owner'] == i)
        if 'Mizuki' in out:
            mizuki_buffs(tl, out)
        return out, base

    def jubilee(self, stats, swirl=False):
        vals = []
        linchpins = STELLAR_SWIRL_LINCHPINS if swirl else STELLAR_CONDUCT_LINCHPINS
        for n, x in stats.items():
            if n not in linchpins:
                continue
            p = character(n)['passives']
            if n == 'Mitya':
                v = np.minimum(p['jubilee_cap'], p['jubilee_per_em'] * x['em'])
            else:
                v = np.minimum(p.get('jubilee_cap', 0.), p.get('jubilee_per_100_atk', 0.) * x['atk'] / 100.)
            vals.append(v)
        if not vals:
            return np.zeros(len(self.tl.arrays['t']))
        return sum(vals) if self.scenario.base_bonus == 'stack' else np.maximum.reduce(vals)

    @cached_property
    def _hit_masks(self):
        kind = self.tl.arrays['kind']
        own = self.owner == np.arange(len(self.tl.names))[:, None]
        return (own & (kind == TALENT), own & (kind == STELLAR),
                own & (kind == ORDINARY_SWIRL), np.isin(kind, [SWIRL_REACTION, VORTEX]))

    @cached_property
    def _contributors(self):
        return np.array([[n in c for c in self.tl.contributors] for n in self.tl.names], dtype=bool)

    @cached_property
    def _vv_shred(self):
        """Per-wearer 4pc VV shred on each hit element, from that wearer's on-field Swirls."""
        a = self.tl.arrays
        shred = np.zeros((len(self.tl.names), len(self.owner)), dtype=bool)
        for i in range(len(self.tl.names)):
            on_field = (self.owner == i) & (a['active_owner'] == i)
            for elem in (CRYO, HYDRO, ELECTRO):
                hit = ((a['kind'] == SWIRL_REACTION) & (elem == CRYO)) | ((a['kind'] == ORDINARY_SWIRL) & (a['element'] == elem))
                starts = a['t'][hit & on_field].tolist()
                shred[i] |= window_mask(a['t'], starts, 10.) & (a['element'] == elem)
        return shred

    def _res_multipliers(self, gear, enemy_res):
        enemy_res = np.asarray(enemy_res, dtype=float)
        vv = tuple(i for i, g in enumerate(gear) if g.artifact_set == 'VV')
        key = (vv, enemy_res.shape, enemy_res.tobytes())
        if key not in self._res_cache:
            res = enemy_res - self.tl.arrays['p_res']
            if vv:
                res -= self._vv_shred[list(vv)].any(axis=0) * .40
            self._res_cache[key] = res_multiplier(res)
            if len(self._res_cache) > 8:
                self._res_cache.pop(next(iter(self._res_cache)))
        return self._res_cache[key]

    def character_damage(self, gear, details=False):
        stats, base = self.stat_arrays(gear)
        out = self._character_damage(gear, stats, base, (self.scenario.enemy_res,))[0]
        return (out, stats, base) if details else out

    def damage_at_resistances(self, gear, *resistances):
        """Team damage at several RES readings using the same gear and timeline."""
        stats, base = self.stat_arrays(gear)
        return self._character_damage(gear, stats, base, resistances).sum(axis=1)

    def _character_damage(self, gear, stats, base, resistances):
        tl = self.tl
        a = tl.arrays
        s = self.scenario
        N = len(a['t'])
        out = np.zeros((len(resistances), len(tl.names), N))
        ordinary, direct, swirl, reaction = self._hit_masks
        has_reaction = reaction.any()
        superconduct = a['kind'] == SUPERCONDUCT
        jubi = np.where(a['reaction'] == 1, self.jubilee(stats, True), self.jubilee(stats, False))
        resistance = np.stack([self._res_multipliers(gear, res) for res in resistances])
        vals = []
        exact_swirl = has_reaction and any(g.artifact_stats is not None for g in gear)
        swirl_cr, swirl_cd = [], []
        is_anemo = a['element'] == ANEMO
        far_c6_cd = .40 if 'Faruzan' in tl.members and tl.members['Faruzan'].cons >= 6 else 0.
        lament = 1. + character('Tsaritsa')['swirl_kit']['passives']['ssw_base_reaction_increase'] if 'Tsaritsa' in stats else 1.
        direct_lament = np.where(a['reaction'] == 1, lament, 1.) if 'Tsaritsa' in stats and s.tsaritsa_swirl_a4 == 'all_stellar' else 1.
        miz_add = a['miz_c1'] * (a['kind'] == SWIRL_REACTION) * stats['Mizuki']['em'] if 'Mizuki' in stats else np.zeros(N)
        for i, (n, g) in enumerate(zip(tl.names, gear)):
            x = stats[n]
            own = self.owner == i
            res = resistance[:, i]
            cd = x['cd'] + (is_anemo & (a['p_far_bonus'][i] > 0)) * far_c6_cd
            critcd = cd + x['stellar_cd']
            elemental = base[n]['elemental'] + x['talent'] + x['common'] + a['p_polestar'][i] * np.isin(a['element'], [CRYO, ELECTRO])
            if g.artifact_stats is not None:
                for element, label in ELEMENT_NAMES.items():
                    elemental += base[n].get(label.lower(), 0.) * (a['element'] == element)
                elemental += base[n]['phys'] * (a['element'] == NEUTRAL)
            elemental += base[n]['burst_dmg'] * (a['group'] == 2) + a['p_far_bonus'][i] * (a['element'] == ANEMO)
            elemental += a['p_suc_c6'][i]  # Sucrose C6: absorbed element, ordinary hits only
            elemental += x.get('miz_elem', 0.)  # Mizuki C2
            if n == 'Yae':
                elemental += a['sakura'] * character('Yae')['passives']['a4_sakura_per_em'] * x['em']
            if n == 'Alyosha':
                elemental += np.isin(a['group'], [1, 2]) * min(character(n)['passives']['a4_cap'], character(n)['passives']['a4_per_er'] * x['er'] * 100.)
            raw = a['mv_atk'] * x['atk'] + a['mv_em'] * x['em'] + a['mv_hp'] * x['hp']
            add = a['toast'] * (stats['Danica']['atk'] if 'Danica' in stats else 0.) * own
            if 'Qiqi' in stats:
                add = add + a['glimpse'] * character('Qiqi')['constellations']['c6_glimpse_atk'] * stats['Qiqi']['atk'] * own
            if 'Valeriy' in stats:
                add = add + a['val_ratio'] * stats['Valeriy']['atk'] * own
            if 'Escoffier' in stats:
                # Escoffier C2: 240% of her ATK added to the hit that used a Cold Dish stack.
                add = add + a['esc_c2'] * stats['Escoffier']['atk'] * own
            quill = np.zeros(N)
            if 'Vody' in stats:
                quill = a['p_quill'][i] * np.minimum(25000, np.maximum(0, stats['Vody']['hp'] - 40000)) / 1000
            ordinary_add = add + quill * 140.
            if 'Faruzan' in stats:
                ordinary_add += a.get('far_flat', np.zeros(N)) * .32 * base['Faruzan']['base'] * own
            d = talent_hit(raw * a['mult'], 1., elemental, x['cr'], cd, None, TALENT_DEF_MULT, ordinary_add, res_mult=res)
            out[:, i, ordinary[i]] = d[:, ordinary[i]]
            q = quill * 260.
            if s.quill_special:
                q *= np.where(a['a1_factor'] > 0, a['a1_factor'], 1.) * x['special']
            elev = a['p_elevation'][i]
            if s.elevation == 'multiplicative':
                # Named additive sources in the searched constellations. No hidden shared cap.
                parts = []
                if 'Tsaritsa' in stats and tl.members['Tsaritsa'].cons >= 2:
                    parts.append(np.full(N, .05))
                if 'Odette' in stats and tl.members['Odette'].cons >= 6:
                    parts.append(np.where(elev >= .25, .25, 0.))
                rest = elev - sum(parts, np.zeros(N))
                elev = np.prod(np.array([1 + p for p in parts] + [1 + rest]), axis=0) - 1
            sd = stellar_hit(raw * a['mult'] * x['special'] * direct_lament, 1., a['p_react'][i], jubi, x['em'],
                             x['stellar'], x['cr'], critcd, None, elev, add + q, res_mult=res)
            out[:, i, direct[i]] = sd[:, direct[i]]
            if has_reaction:
                participant = self._contributors[i, reaction]
                rd = stellar_hit((1446.85 * a['mult'] * x['special'] * lament)[reaction], 1., 1., jubi[reaction],
                                 x['em'][reaction], x['stellar'][reaction], 0. if exact_swirl else x['cr'][reaction],
                                 critcd[reaction], None, elev[reaction], (q + miz_add)[reaction], res_mult=res[:, reaction])
                vals.append(rd * participant)
                if exact_swirl:
                    swirl_cr.append(x['cr'][reaction] * participant)
                    swirl_cd.append(critcd[reaction])
            if swirl[i].any():
                sw = .6 * 1446.85 * (1 + 16 * x['em'] / (x['em'] + 2000) + (.60 if g.artifact_set == 'VV' else 0.) + x.get('miz_swirl', 0.))
                if 'Mizuki' in stats:
                    # Mizuki C1 additive and C6 expected Swirl CRIT in Dreamdrifter.
                    sw = (sw + a['miz_c1'] * (a['kind'] == ORDINARY_SWIRL) * stats['Mizuki']['em']) * x.get('miz_swirl_crit', 1.)
                out[:, i, swirl[i]] = sw[swirl[i]] * res[:, swirl[i]]
            conduct = own & superconduct
            if conduct.any():
                em = x['em'][conduct]
                dmg = a['mult'][conduct] * 1446.85 * (1 + 16 * em / (em + 2000))
                out[:, i, conduct] = dmg * res[:, conduct]
        if has_reaction:
            for j, reaction_vals in enumerate(np.stack(vals, axis=1)):
                if exact_swirl:
                    out[j][:, reaction] = expected_swirl_contributions(reaction_vals, np.array(swirl_cr), np.array(swirl_cd))
                else:
                    out[j][:, reaction] = reaction_vals * swirl_rank_weights(reaction_vals)
        out[:, :, ~self.mask] = 0.
        return out

    def damage(self, gear):
        return self.character_damage(gear).sum(axis=0)

    def burst_shortfall(self, name=None):
        """Planned Burst requests that failed for lack of Energy inside the fight window, for one character or the team.
        (A reference fight with unlimited Energy was tried as the target instead, but the rotation adapts to Burst timing, so
        it can cast fewer Bursts than the real fight; a failed request is the direct test of "enough ER to Burst when the
        rotation calls for it".)"""
        return sum(1 for t, n in self.counted_misses() if name is None or n == name)

    OPENING_ER_CAP = 3.0   # fallback when no per-character cap is set (er_cap, from gdu.optimizer.FightContext.ev)

    def counted_misses(self):
        """Failed Burst requests inside the fight window that count against the rotation. Every one counts, except an opening
        request (before the character's first Burst) that no build could pay for: it would need more ER than the character
        can reach (er_cap: an ER sands and every ER roll on their weapon and set) from the particles received so far, since
        everyone starts at 0 Energy. An opening Burst that ER
        can buy still counts, so a build can't cast fewer Bursts than its rotation by missing it."""
        er_cap = getattr(self, 'er_cap', {})
        key = tuple(er_cap.get(n, self.OPENING_ER_CAP) for n in self.tl.names)
        if key != self._miss_cache[0]:
            self._miss_cache = (key, self._counted_misses(er_cap))
        return list(self._miss_cache[1])

    def _counted_misses(self, er_cap):
        out = []
        cast = set()
        flat = {}
        raw = {}
        for e in getattr(self.tl, 'energy_events', []):
            n = e['character']
            if e['t'] >= self.tl.fight:
                continue
            if e['event'] == 'particle':
                er = self.tl.er_profile.get(n, 1.) if hasattr(self.tl, 'er_profile') else 1.
                raw[n] = raw.get(n, 0.) + e['amount'] / max(er, 1e-9)
            elif e['event'] == 'refund':
                flat[n] = flat.get(n, 0.) + e['amount']
            elif e['event'] == 'burst':
                cast.add(n)
                flat[n] = 0.
                raw[n] = 0.
            elif e['event'] == 'missed_burst':
                if n in getattr(self.tl, 'when_available', ()):
                    continue   # Bursts whenever the Energy is there: a Burst it can't afford isn't a failure
                need = character(n)['energy_cost'] - flat.get(n, 0.)
                cap = er_cap.get(n, self.OPENING_ER_CAP)
                if n not in cast and need > raw.get(n, 0.) * cap:
                    continue   # an opening Burst no build could have had the Energy for
                out.append((e['t'], n))
        flexible = getattr(self.tl, 'when_available', set())
        if not getattr(self.tl, 'energy_events', None):
            out = [(t, n) for t, n in self.tl.burst_missed if t < self.tl.fight and n not in flexible]
        # A character asked to Burst who never manages one isn't in an opening: all their failed requests count.
        never = {n for t, n in self.tl.burst_missed if t < self.tl.fight} - cast - flexible
        out += [(t, n) for t, n in self.tl.burst_missed if t < self.tl.fight and n in never and (t, n) not in out]
        return out

    def missed_bursts(self):
        return self.burst_shortfall()

    def dps(self, gear):
        if not self.burst_factor():
            return 0.
        if self.scenario.boss:
            from .bosses import BOSSES, evaluate, score
            b = BOSSES[self.scenario.boss]
            value = float(score(evaluate(self, gear, b), b))
        else:
            value = float(self.damage(gear).sum() / self.tl.fight)
        return value

    def burst_factor(self):
        """Scenario.require_bursts: 1 when every Burst the rotation calls for has the Energy for it, else 0. gdu.optimizer.fit_er
        first raises each character's ER to the threshold the rotation needs; a rotation whose threshold can't be met (ER
        rolls and sands at most) is unrealistic and is not considered."""
        if not self.scenario.require_bursts:
            return 1.
        return 0. if self.burst_shortfall() else 1.

    def total_er(self, name, gear_one):
        return base_stats(name, gear_one, self.tl, self.roll_budget)['er']


def _greedy_rolls(ev, gear, i, choices, seed_rolls, b):
    gear[i].rolls = dict(seed_rolls)
    used = sum(gear[i].rolls.values())
    for _ in range(max(0, b['liquid'] - used)):
        best = None
        score = -1.
        for k in choices:
            if gear[i].rolls.get(k, 0) >= b['max_per_type']:
                continue
            gear[i].rolls[k] = gear[i].rolls.get(k, 0) + 1
            value = ev.dps(gear)
            gear[i].rolls[k] -= 1
            if value > score:
                score = value
                best = k
        if best is None:
            break
        gear[i].rolls[best] = gear[i].rolls.get(best, 0) + 1
    gear[i].rolls = {k: v for k, v in gear[i].rolls.items() if v}
    return ev.dps(gear), dict(gear[i].rolls)


def optimize_char_rolls(ev, gear, i):
    b = budget(ev.roll_budget)
    name = ev.tl.names[i]
    er = gear[i].rolls.get('er', 0)
    base_seed = {'er': er} if er else {}
    choices = ('hp_pct', 'cr', 'cd', 'em', 'atk_pct') if name == 'Vody' else ('atk_pct', 'cr', 'cd', 'em')
    best_dps, best_rolls = _greedy_rolls(ev, gear, i, choices, base_seed, b)
    # Threshold-cliff characters (Vody 40k HP Quills/Hymn, Mizuki C6 500 EM) can stall on +1-roll greedy steps.
    cliff = 'hp_pct' if name == 'Vody' else 'em' if name == 'Mizuki' and ev.tl.members['Mizuki'].cons >= 6 else None
    if cliff and b['liquid'] - er > 0:
        jump = min(b['max_per_type'], b['liquid'] - er)
        alt_seed = {**base_seed, cliff: jump}
        alt_dps, alt_rolls = _greedy_rolls(ev, gear, i, choices, alt_seed, b)
        if alt_dps > best_dps + 1e-6:
            best_dps, best_rolls = alt_dps, alt_rolls
    gear[i].rolls = best_rolls


def optimize_rolls(ev, gear, passes=1):
    for _ in range(passes):
        for i in range(len(gear)):
            optimize_char_rolls(ev, gear, i)
    return gear
