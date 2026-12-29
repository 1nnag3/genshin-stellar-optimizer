"""One shared stat/equipment/damage evaluator for either carry and both reactions."""
from dataclasses import dataclass, field, replace
from functools import cached_property
from itertools import product
import numpy as np
from .constants import *
from .data import character, artifacts, enlightenment_alignments, mechanics, scales_with
from .artifacts import budget, four_star_scales, roll_value, set_effects, set_static, team_set_effects
from .weapons import (
    account_effect,
    apply_post_hp_weapon_stats,
    apply_pre_hp_weapon_stats,
    apply_team_weapon_effects,
    casts,
    finale_flat_atk,
    freedom_sworn_mask,
    refinement_in,
    refinement_scale,
    sacrificial_jade_mask,
    weapon_data,
    weapon_effects,
    weapon_static,
    window_mask,
)
from . import favonius, kit_buffs, mixed_reactions, passives
from .damage import stellar_hit, talent_hit, crit_multiplier, res_multiplier, def_multiplier
from .kits.yelan import yelan_hp_bonuses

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
    mixed_set_er: float = 0.  # Two-piece ER bonuses already included in mixed artifact_stats, for opening caps.
    mixed_pairs: tuple[str, ...] = ()  # Conditional two-piece effects on mixed GOOD builds.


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


def converted_stats(s, gear, scenario):
    """Stats the weapon converts from other sheet stats (Xiphos' Moonlight: ER from EM), then the Emblem bonus."""
    for rule in passives.weapon_rules(gear.weapon):
        if rule.get('special') == 'em_to_er':
            s['er'] += passives.at_refinement(rule['value'], refinement_in(gear.weapon, scenario)) * s['em']
    return emblem_bonus(s, gear)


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
        return converted_stats(s, gear, getattr(tl, 'scenario', None))
    a = artifacts()
    b = budget(roll_budget)
    if sum(gear.rolls.values()) > b['liquid'] or any(v < 0 or v > b['max_per_type'] for v in gear.rolls.values()):
        raise ValueError(f'Artifact liquid budget violated for {name}: {gear.rolls}')
    main_k, fixed_k, liquid_k = four_star_scales(gear.artifact_set)   # 4-star sets (Instructor) have lower stats
    s['flat'] += 311. * main_k
    s['hp_flat'] += 4780. * main_k
    for k, v in set_static(gear.artifact_set).items():
        if k in ('anemo', 'cryo', 'electro', 'geo', 'hydro', 'pyro'):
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
    return converted_stats(s, gear, getattr(tl, 'scenario', None))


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
        if 'Yanfei' in tl.names:
            self._yanfei_charge = np.array([label.startswith('Yanfei: Charged Attack') for label in tl.labels], dtype=bool)
            self._yanfei_eye = tl.labels == 'Yanfei: Blazing Eye'

    def _effects(self, i, g):
        key = (i, g.weapon, g.artifact_set, tuple(g.mixed_pairs))
        if key not in self._char_cache:
            w = weapon_effects(self.tl, i, self.tl.names[i], g.weapon, True)
            s = set_effects(self.tl, i, self.tl.names[i], g.artifact_set, True, mixed_pairs=g.mixed_pairs)
            self._char_cache[key] = {k: w[k] + s[k] for k in w}
        return self._char_cache[key]

    def _rules(self, g):
        """The (rules, refinement) pairs from this gear's weapon and artifact sets."""
        key = 'rules', g.weapon, g.artifact_set, tuple(g.mixed_pairs)
        if key not in self._char_cache:
            pairs = ((passives.weapon_rules(g.weapon), refinement_in(g.weapon, self.scenario)),
                     (passives.set_rules(g.artifact_set, g.mixed_pairs), 1))
            self._char_cache[key] = [pair for pair in pairs if pair[0]]
        return self._char_cache[key]

    def _extra_hits(self, gear, stats, base, resistances, out):
        """Add weapon and set damage procs to the hits that triggered them (see gdu.passives)."""
        a = self.tl.arrays
        for i, (n, g) in enumerate(zip(self.tl.names, gear)):
            x = stats[n]
            key = 'extra hits', i, g.weapon, g.artifact_set
            if key not in self._char_cache:
                self._char_cache[key] = [hit for rules, r in self._rules(g) for hit in passives.proc_hits(self.tl, i, rules, r)]
            for rows, share, scale in self._char_cache[key]:
                crit = crit_multiplier(base[n]['cr'] + a['p_cr'][i][rows], base[n]['cd'] + a['p_cd'][i][rows])
                damage = x[scale][rows] * share * (1. + base[n]['phys']) * crit * TALENT_DEF_MULT
                for j, res in enumerate(resistances):
                    enemy = np.broadcast_to(np.asarray(res, dtype=float), a['p_res'].shape)[i, rows]
                    np.add.at(out[j, i], rows, damage * res_multiplier(enemy))

    def stat_arrays(self, gear):
        tl = self.tl
        a = tl.arrays
        t = a['t']
        N = len(t)
        out = {}
        base = {}
        elements = [ELEMENT[n] for n in tl.names]
        pyro_resonance = .25 if elements.count(PYRO) >= 2 else 0.
        hydro_resonance = .25 if elements.count(HYDRO) >= 2 else 0.
        yelan_hp, yelan_party_hp = yelan_hp_bonuses(tl, t, len(set(elements))) if 'Yelan' in tl.members else (0., 0.)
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
            x['atk_pct'] += pyro_resonance
            x['flat'] = b['flat'] + fx['flat']
            x['hp_pct'] = np.full(N, b['hp_pct'] + hydro_resonance)
            x['hp_pct'] += yelan_party_hp + (yelan_hp if n == 'Yelan' else 0.) + fx['hp_pct']
            x['stellar'] = a['p_stellar'][i] + fx['stellar'] + teamfx['stellar']
            x['stellar'] += np.where(a['reaction'] == 1, fx['sw_only_stellar'], fx['sc_only_stellar'])
            x['stellar_cd'] = a['p_stellar_cd'][i] + fx['stellar_cd']
            x['talent'] = fx['talent'] + teamfx['talent'] + teamfx.get('scroll_dmg', 0.)
            if enlightenment_alignments(n):
                x['talent'] = x['talent'] + teamfx.get('es_enlightened', 0.)
            x['common'] = a['p_common'][i] + fx['common']
            x['er'] = b['er'] + a['p_er_bonus'][i] if 'p_er_bonus' in a else b['er']
            if self._rules(g):
                x['er'] = x['er'] + fx['er']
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
            if n == 'Zhongli' and tl.members[n].cons >= 4:
                c4 = character(n)['constellations']
                x['hp_pct'] += window_mask(t, casts(tl, n, 'burst'), c4['c4_hp_duration_s']) * c4['c4_hp_pct']
            if 'p_accord_hp' in a:
                x['hp_pct'] += a['p_accord_hp'][i]
            if n == 'Furina' and 'furina_c2_hp' in a:
                x['hp_pct'] += a['furina_c2_hp']
            x['def_pct'] = b['def_pct'] + fx['def_pct']
            if tl.scripted:
                kit_buffs.add_sheet(tl, i, x)
            x['def'] = character(n)['base'].get('def', 0.) * (1. + x['def_pct']) + b['def_flat'] + x.get('kit_def_flat', 0.)
            x['hp'] = b['hp_base'] * (1 + x['hp_pct']) + b['hp_flat'] + x.get('kit_hp_flat', 0.)
            apply_post_hp_weapon_stats(tl, i, g.weapon, x['er'], x, self.scenario, t)
            for rules, r in self._rules(g):
                passives.late_effects(tl, i, rules, r, x)
            for key in ('overload_dmg', 'superconduct_dmg', 'amp_dmg', 'add_atk', 'add_def', 'add_hp', 'add_em', 'reaction_dmg', 'reaction_cr', 'reaction_cd'):
                x[key] = x.get(key, 0.) + fx[key]
            if n == 'Hu Tao':
                cfg = character(n)
                x['flat'] += np.minimum(a['p_hu_tao_atk_ratio'][i] * x['hp'], cfg['skill']['atk_bonus_cap'] * b['base'])
                if g.weapon == 'Staff of Homa':
                    low_hp_atk = 0.008 * refinement_scale(g.weapon, self.scenario) + 0.002
                    x['flat'] += a['p_hu_tao_low_hp'][i] * low_hp_atk * x['hp']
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
        if 'Bennett' in out and 'p_bennett_field' in a:
            ben_base = base['Bennett']['base']
            for i, n in enumerate(tl.names):
                out[n]['flat'] += a['p_bennett_field'][i] * ben_base
        apply_team_weapon_effects(tl, gear, out, self.scenario, t)
        holders = [(i, rules, r) for i, g in enumerate(gear) for rules, r in self._rules(g)]
        passives.apply_party_rules(tl, holders, out)
        passives.apply_team_rules(tl, holders, out)
        if tl.mixed:
            mixed_reactions.moon_sets(tl, gear, out)
        if tl.scripted:
            kit_buffs.add_scaled(tl, out, ('em', 'hp', 'def', 'er', 'base_atk'))
        for i, n in enumerate(tl.names):
            x = out[n]
            b = base[n]
            eff_base = (b['base'] + a['mavuika_c2_base_atk']) if (n == 'Mavuika' and 'mavuika_c2_base_atk' in a) else b['base']
            x['atk'] = eff_base * (1 + x['atk_pct']) + x['flat']
            if gear[i].weapon == 'Finale of the Deep' and ('Vody' in out or 'Alyosha' in out or 'Xianyun' in out or 'Bennett' in out or 'Escoffier' in out or ('Furina' in out and tl.members['Furina'].cons >= 6)):
                x['atk'] += finale_flat_atk(tl, n, t, x['hp'], self.scenario)
        before_atk = {n: (out[n]['atk_pct'], out[n]['flat']) for n in tl.names}
        passives.apply_team_rules(tl, holders, out, after_atk=True)
        if tl.scripted:
            kit_buffs.add_scaled(tl, out, ('atk', 'cr'))
        for i, n in enumerate(tl.names):
            x = out[n]
            old_pct, old_flat = before_atk[n]
            if x['atk_pct'] is not old_pct or x['flat'] is not old_flat:
                b = base[n]
                eff_base = (b['base'] + a['mavuika_c2_base_atk']) if (n == 'Mavuika' and 'mavuika_c2_base_atk' in a) else b['base']
                x['atk'] = x['atk'] + eff_base * (x['atk_pct'] - old_pct) + (x['flat'] - old_flat)
            if n in ('Sandrone', 'CMC'):
                x['em'] += np.minimum(160., .08 * x['atk'])
            x['special'] = 1 + np.minimum(.30, np.maximum(0, x['atk'] - 1000) * .00015) if n == 'Odette' else np.ones(N)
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
        if 'Hu Tao' in out and tl.members['Hu Tao'].cons >= 6:
            idx = tl.names.index('Hu Tao')
            c6 = character('Hu Tao')['constellations']
            s = out['Hu Tao']
            cd = c6['c6_accord_overcrit_conversion'] * np.maximum(0.0, s['cr'] - 1.0)
            s['cd'] += a['p_hu_tao_c6'][idx] * np.minimum(c6['c6_accord_cd_cap'], cd)
        if 'Pingmo' in out:
            p = character('Pingmo')['passives']
            panorama = a['pingmo_panorama'] * (a['element'] != NEUTRAL) * np.minimum(
                p['panorama_dmg_cap'], p['panorama_dmg_per_100_atk'] * out['Pingmo']['atk'] / 100.
            )
            for x in out.values():
                x['common'] = x['common'] + panorama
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
    def _shenhe_burst_source_rows(self):
        arrays = self.tl.arrays
        initial = np.flatnonzero(self.tl.labels == "Shenhe: Divine Maiden's Deliverance")
        initial_times = arrays['t'][initial]
        snapshots = arrays['shenhe_burst_snapshot']
        periodic = (self.tl.labels == 'Shenhe: Talisman Spirit') & np.isin(snapshots, initial_times)
        return periodic, initial[np.searchsorted(initial_times, snapshots[periodic])]

    @cached_property
    def _ganyu_burst_source_rows(self):
        arrays = self.tl.arrays
        is_shard = np.isin(self.tl.labels, ('Ganyu: Ice Shard', 'Ganyu: Giant Ice Shard'))
        periodic = is_shard & (arrays['ganyu_burst_snapshot'] >= 0.)
        if not periodic.any():
            return periodic, np.array([], dtype=int)
        # Prefer dedicated Burst snapshot rows if present; otherwise fall back to the first shard of each Burst.
        snap_rows = np.flatnonzero(self.tl.labels == 'Ganyu: Burst snapshot')
        if len(snap_rows):
            snap_times = arrays['t'][snap_rows]
            valid = periodic & np.isin(arrays['ganyu_burst_snapshot'], snap_times)
            return valid, snap_rows[np.searchsorted(snap_times, arrays['ganyu_burst_snapshot'][valid])]
        indices = np.flatnonzero(periodic)
        _, first, mapping = np.unique(arrays['ganyu_burst_snapshot'][periodic], return_index=True, return_inverse=True)
        source = indices[first[mapping]]
        return periodic, source

    @cached_property
    def _chongyun_skill_source_rows(self):
        arrays = self.tl.arrays
        initial = {t: i for i, t in enumerate(arrays['t']) if self.tl.labels[i] == "Chongyun: Chonghua's Layered Frost"}
        is_a4 = self.tl.labels == 'Chongyun: Rimechaser Blade'
        a4 = np.array([flag and t in initial for flag, t in zip(is_a4, arrays['chongyun_skill_snapshot'])], dtype=bool)
        source = [initial[t] for t in arrays['chongyun_skill_snapshot'][a4]]
        return a4, source

    @cached_property
    def _xiangling_burst_source_rows(self):
        arrays = self.tl.arrays
        swings = np.flatnonzero(self.tl.labels == 'Xiangling: Pyronado Swing 3')
        if not len(swings):
            return np.zeros(len(arrays['t']), dtype=bool), np.array([], dtype=int)
        swing_times = arrays['t'][swings]
        snaps = arrays['xiangling_burst_snapshot']
        periodic = (self.tl.labels == 'Xiangling: Pyronado') & np.isin(snaps, swing_times)
        return periodic, swings[np.searchsorted(swing_times, snaps[periodic])]

    @cached_property
    def _xiangling_guoba_source_rows(self):
        arrays = self.tl.arrays
        is_guoba = self.tl.labels == 'Xiangling: Guoba Attack'
        snaps = arrays['xiangling_guoba_snapshot']
        periodic = is_guoba & (snaps > 0.)
        if not periodic.any():
            return periodic, np.array([], dtype=int)
        indices = np.flatnonzero(periodic)
        _, first, mapping = np.unique(snaps[periodic], return_index=True, return_inverse=True)
        return periodic, indices[first[mapping]]

    @cached_property
    def _ayaka_burst_source_rows(self):
        arrays = self.tl.arrays
        is_burst = np.isin(self.tl.labels, (
            'Ayaka: Soumetsu Cut', 'Ayaka: Soumetsu Mini Cut',
            'Ayaka: Soumetsu Bloom', 'Ayaka: Soumetsu Mini Bloom',
        ))
        snaps = arrays['ayaka_burst_snapshot']
        periodic = is_burst & (snaps > 0.)
        if not periodic.any():
            return periodic, np.array([], dtype=int)
        indices = np.flatnonzero(periodic)
        _, first, mapping = np.unique(snaps[periodic], return_index=True, return_inverse=True)
        return periodic, indices[first[mapping]]

    @cached_property
    def _vv_shred(self):
        """Per-wearer 4pc VV shred on each hit element, from that wearer's on-field Swirls."""
        a = self.tl.arrays
        shred = np.zeros((len(self.tl.names), len(self.owner)), dtype=bool)
        for i in range(len(self.tl.names)):
            on_field = (self.owner == i) & (a['active_owner'] == i)
            for elem in (CRYO, HYDRO, ELECTRO, PYRO):
                hit = ((a['kind'] == SWIRL_REACTION) & (elem == CRYO)) | ((a['kind'] == ORDINARY_SWIRL) & (a['element'] == elem))
                starts = a['t'][hit & on_field].tolist()
                shred[i] |= window_mask(a['t'], starts, 10.) & (a['element'] == elem)
        return shred

    @cached_property
    def _snapshot_rows(self):
        """For each character, the row whose stats each hit uses: the first hit of the same kind from the same cast."""
        a = self.tl.arrays
        out = {}
        for i in range(len(self.tl.names)):
            rows = np.arange(len(a['t']))
            first = {}
            for k in np.flatnonzero((self.owner == i) & (a['snap'] > 0.)):
                rows[k] = first.setdefault((self.tl.labels[k], a['element'][k], a['snap'][k]), k)
            if first:
                out[i] = rows
        return out

    def _with_snapshots(self, i, x):
        rows = self._snapshot_rows.get(i)
        if rows is None:
            return x
        return {k: v[rows] if np.ndim(v) else v for k, v in x.items()}

    def _res_multipliers(self, gear, enemy_res, extra_shred=None):
        enemy_res = np.asarray(enemy_res, dtype=float)
        vv = tuple(i for i, g in enumerate(gear) if g.artifact_set == 'VV')
        deepwood = tuple(i for i, g in enumerate(gear) if g.artifact_set == 'DM') if self.tl.mixed else ()
        if deepwood:
            enemy_res = enemy_res - .30 * mixed_reactions.deepwood_mask(self.tl, deepwood)
        if extra_shred is not None:
            res = enemy_res - self.tl.arrays['p_res'] - extra_shred[None, :]
            if vv:
                res -= self._vv_shred[list(vv)].any(axis=0) * .40
            return res_multiplier(res)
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
        transformative = np.isin(a['kind'], TRANSFORMATIVE)
        lunar_values = []
        amplify = a.get('amplify')
        defense = (a.get('pingmo_def_shred', 0.) + a.get('xianyun_def_shred', 0.)
                   + a.get('mavuika_def_shred', 0.) + a.get('ayaka_def_shred', 0.))
        ignore = 0.
        if tl.scripted:
            defense = defense + a['kit_def_shred']
            ignore = a['kit_def_ignore']
        talent_def = def_multiplier(90, 100, defense, ignore) if np.ndim(defense) else TALENT_DEF_MULT
        jubi = np.where(a['reaction'] == 1, self.jubilee(stats, True), self.jubilee(stats, False))
        extra_res_shred = None
        if 'Zhongli' in stats and 'zhongli_empyrean_res' in a:
            zp = character('Zhongli')['passives']
            extra_res_shred = a['zhongli_empyrean_res'] * np.minimum(
                zp['accord_res_cap'], zp['accord_res_per_1000_hp'] * stats['Zhongli']['hp'] / 1000.
            )
        resistance = np.stack([self._res_multipliers(gear, res, extra_res_shred) for res in resistances])
        vals = []
        exact_swirl = has_reaction and any(g.artifact_stats is not None for g in gear)
        swirl_cr, swirl_cd = [], []
        is_anemo = a['element'] == ANEMO
        far_c6_cd = .40 if 'Faruzan' in tl.members and tl.members['Faruzan'].cons >= 6 else 0.
        lament = 1. + character('Tsaritsa')['swirl_kit']['passives']['ssw_base_reaction_increase'] if 'Tsaritsa' in stats else 1.
        direct_lament = np.where(a['reaction'] == 1, lament, 1.) if 'Tsaritsa' in stats and s.tsaritsa_swirl_a4 == 'all_stellar' else 1.
        miz_add = a['miz_c1'] * (a['kind'] == SWIRL_REACTION) * stats['Mizuki']['em'] if 'Mizuki' in stats else np.zeros(N)
        if 'Pingmo' in stats:
            cfg = character('Pingmo')
            cap = cfg['constellations']['c1_quill_atk_cap'] if tl.members['Pingmo'].cons else cfg['skill']['quill_atk_cap']
            pingmo_add = a['pingmo_quill'] * np.minimum(cap, stats['Pingmo']['atk']) + a['pingmo_c6'] * stats['Pingmo']['atk']
        for i, (n, g) in enumerate(zip(tl.names, gear)):
            x = stats[n]
            if tl.scripted:
                x = self._with_snapshots(i, x)
            own = self.owner == i
            res = resistance[:, i]
            cd = x['cd'] + (is_anemo & (a['p_far_bonus'][i] > 0)) * far_c6_cd
            critcd = cd + x['stellar_cd']
            elemental = base[n]['elemental'] * (a['element'] == ELEMENT[n]) + x['talent'] + x['common'] + a['p_polestar'][i] * np.isin(a['element'], [CRYO, ELECTRO])
            if g.artifact_stats is not None:
                for element, label in ELEMENT_NAMES.items():
                    elemental += base[n].get(label.lower(), 0.) * (a['element'] == element)
            elemental += base[n]['phys'] * (a['element'] == NEUTRAL)
            elemental += base[n]['burst_dmg'] * (a['group'] == 2) + a['p_far_bonus'][i] * (a['element'] == ANEMO)
            if g.artifact_set == 'EoSF' and np.ndim(x['er']):
                effect = artifacts()['sets']['EoSF']['piece4']
                cap, scale = effect['burst_dmg_cap'], effect['burst_dmg_per_er']
                dynamic_emblem = np.minimum(cap, scale * x['er']) - min(cap, scale * base[n]['er'])
                elemental += dynamic_emblem * (a['group'] == GROUP['burst'])
            elemental += a['p_suc_c6'][i]  # Sucrose C6: absorbed element, ordinary hits only
            elemental += x.get('miz_elem', 0.)  # Mizuki C2
            if n == 'Yae':
                elemental += a['sakura'] * character('Yae')['passives']['a4_sakura_per_em'] * x['em']
            if n == 'Alyosha':
                p = character(n)['passives']
                elemental += np.isin(a['group'], [1, 2]) * np.minimum(p['a4_cap'], p['a4_per_er'] * x['er'] * 100.)
            if n == 'Furina':
                p = character(n)['passives']
                salon = (a['group'] == GROUP['skill']) & (tl.labels != 'Furina: Ousia Bubble')
                elemental += salon * np.minimum(p['a4_salon_dmg_cap'], p['a4_salon_dmg_per_1000_hp'] * x['hp'] / 1000.)
            raw = a['mv_atk'] * x['atk'] + a['mv_em'] * x['em'] + a['mv_hp'] * x['hp']
            if tl.scripted:
                raw += a['mv_def'] * x['def']
            if n == 'Shenhe':
                periodic, source_rows = self._shenhe_burst_source_rows
                raw[periodic] = a['mv_atk'][periodic] * x['atk'][source_rows]
            add = a['toast'] * (stats['Danica']['atk'] if 'Danica' in stats else 0.) * own
            if 'kit_add' in x:
                add = add + x['kit_add'] * (a['kind'] == TALENT) * own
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
            if 'Pingmo' in stats:
                ordinary_add += pingmo_add * own
            ordinary_add = ordinary_add + x['add_atk'] * x['atk'] + x['add_def'] * x['def'] + x['add_hp'] * x['hp'] + x['add_em'] * x['em']
            if n == 'Hu Tao' and 'hu_tao_add_atk' in a:
                ordinary_add = ordinary_add + (a['hu_tao_add_atk'] * x['atk'] + a['hu_tao_add_hp'] * x['hp']) * own
            talent_cr = x['cr']
            talent_cd = cd
            if n == 'Ganyu':
                periodic, source = self._ganyu_burst_source_rows
                if periodic.any():
                    raw[periodic] = a['mv_atk'][periodic] * x['atk'][source]
                    elemental[periodic] = elemental[source] + a['ganyu_burst_ramp'][periodic]
                    talent_cr = np.where(periodic, 0., talent_cr)
                    talent_cr[periodic] = x['cr'][source]
                    talent_cd = np.where(periodic, 0., talent_cd)
                    talent_cd[periodic] = cd[source]
            if n == 'Chongyun':
                elemental = elemental + a['chongyun_grand_skill']
                a4, source = self._chongyun_skill_source_rows
                if a4.any():
                    raw[a4] = a['mv_atk'][a4] * x['atk'][source]
                    elemental[a4] = elemental[source]
                    talent_cr = np.where(a4, 0., talent_cr)
                    talent_cr[a4] = x['cr'][source]
                    talent_cd = np.where(a4, 0., talent_cd)
                    talent_cd[a4] = cd[source]
            if n == 'Xiangling':
                for mask_fn in (self._xiangling_burst_source_rows, self._xiangling_guoba_source_rows):
                    snap_mask, source = mask_fn
                    if snap_mask.any():
                        raw[snap_mask] = a['mv_atk'][snap_mask] * x['atk'][source]
                        elemental[snap_mask] = elemental[source]
                        talent_cr = np.where(snap_mask, 0., talent_cr)
                        talent_cr[snap_mask] = x['cr'][source]
                        talent_cd = np.where(snap_mask, 0., talent_cd)
                        talent_cd[snap_mask] = cd[source]
            if n == 'Ayaka':
                snap_mask, source = self._ayaka_burst_source_rows
                if snap_mask.any():
                    raw[snap_mask] = a['mv_atk'][snap_mask] * x['atk'][source]
                    elemental[snap_mask] = elemental[source]
                    talent_cr = np.where(snap_mask, 0., talent_cr)
                    talent_cr[snap_mask] = x['cr'][source]
                    talent_cd = np.where(snap_mask, 0., talent_cd)
                    talent_cd[snap_mask] = cd[source]
            if 'Ganyu' in stats:
                # Ganyu C4 Westward Sojourn is a dynamic additive DMG Bonus taken debuff on talent hits.
                elemental = elemental + a['ganyu_vulnerability']
            if 'Shenhe' in stats:
                ordinary_add += a['shenhe_quill'] * stats['Shenhe']['atk'] * own
                elemental += a['shenhe_dmg']
                talent_cr = talent_cr + a['shenhe_c4_crit']
                talent_cd = talent_cd + a['shenhe_quill_cd']
            if 'Xianyun' in stats:
                cfg = character('Xianyun')
                if tl.members['Xianyun'].cons >= 2:
                    scale = cfg['constellations']['c2_plunge_atk']
                    cap = cfg['constellations']['c2_plunge_cap']
                else:
                    scale = cfg['passives']['plunge_atk']
                    cap = cfg['passives']['plunge_cap']
                ordinary_add += a['xianyun_quill'] * np.minimum(scale * stats['Xianyun']['atk'], cap) * own
                talent_cr = talent_cr + a['xianyun_plunge_cr']
                talent_cd = talent_cd + a['xianyun_plunge_cd'] + a['xianyun_wave_cd']
            if 'Faruzan' in stats:
                ordinary_add += a.get('far_flat', np.zeros(N)) * .32 * base['Faruzan']['base'] * own
            if n == 'Yanfei':
                c = character(n)['constellations']
                cons = tl.members[n].cons
                c2_crit = c['c2_ca_cr'] * (a['t'] >= tl.fight / 2.0) if cons >= 2 else np.zeros(N)
                c6_crit = a.get('yanfei_c6_cr', np.zeros(N)) if cons >= 6 else np.zeros(N)
                trigger_c6_crit = a.get('yanfei_trigger_c6_cr', np.zeros(N)) if cons >= 6 else np.zeros(N)
                # C2 boosts all Charged Attack DMG (including Blazing Eye); C6 boosts the triggering Charged Attack per seal.
                talent_cr = talent_cr + c2_crit * (self._yanfei_charge | self._yanfei_eye) + c6_crit * self._yanfei_charge
            if tl.mixed:
                ordinary_add = ordinary_add + mixed_reactions.catalyze_damage(tl, x)
            d = talent_hit(raw * a['mult'], 1., elemental, talent_cr, talent_cd, None, talent_def, ordinary_add, res_mult=res)
            if n == 'Yanfei':
                # The triggering Charged Attack and the resulting Blazing Eye use separate crit rolls.
                d[:, self._yanfei_eye] *= np.clip(x['cr'] + c2_crit + trigger_c6_crit, 0.0, 1.0)[self._yanfei_eye]
            if amplify is not None:
                d *= np.where(amplify > 0., amplify * (1. + 2.78 * x['em'] / (x['em'] + 1400.) + x['amp_dmg']), 1.)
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
                sw = .6 * 1446.85 * (1 + 16 * x['em'] / (x['em'] + 2000) + (.60 if g.artifact_set == 'VV' else 0.) + x.get('miz_swirl', 0.) + x.get('swirl_dmg', 0.))
                if 'Mizuki' in stats:
                    # Mizuki C1 additive and C6 expected Swirl CRIT in Dreamdrifter.
                    sw = (sw + a['miz_c1'] * (a['kind'] == ORDINARY_SWIRL) * stats['Mizuki']['em']) * x.get('miz_swirl_crit', 1.)
                out[:, i, swirl[i]] = sw[swirl[i]] * res[:, swirl[i]]
            transformed = own & transformative
            if transformed.any():
                out[:, i, transformed] = mixed_reactions.transformative_damage(tl, x, res, transformed)
            if tl.mixed:
                out[:, i] += mixed_reactions.lunar_damage(tl, i, x, raw, res, self._contributors, lunar_values)
        if tl.mixed:
            out += mixed_reactions.rank_shares(lunar_values).transpose(1, 0, 2)
        if has_reaction:
            for j, reaction_vals in enumerate(np.stack(vals, axis=1)):
                if exact_swirl:
                    out[j][:, reaction] = expected_swirl_contributions(reaction_vals, np.array(swirl_cr), np.array(swirl_cd))
                else:
                    out[j][:, reaction] = reaction_vals * swirl_rank_weights(reaction_vals)
        self._extra_hits(gear, stats, base, resistances, out)
        out[:, :, ~self.mask] = 0.
        return out

    def damage(self, gear):
        return self.character_damage(gear).sum(axis=0)

    def burst_shortfall(self, name=None):
        """Planned Burst requests that failed for Energy or cooldown inside the fight window.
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
        extra_er = {}
        for e in getattr(self.tl, 'energy_events', []):
            n = e['character']
            if e['t'] >= self.tl.fight:
                continue
            if e['event'] == 'particle':
                er = self.tl.er_profile.get(n, 1.) if hasattr(self.tl, 'er_profile') else 1.
                bonus = e.get('er_bonus_energy', 0.)
                raw[n] = raw.get(n, 0.) + (e['amount'] - bonus) / max(er, 1e-9)
                extra_er[n] = extra_er.get(n, 0.) + bonus
            elif e['event'] == 'refund':
                flat[n] = flat.get(n, 0.) + e['amount']
            elif e['event'] == 'burst':
                cast.add(n)
                flat[n] = e['after']   # only a cheaper Burst leaves any
                raw[n] = 0.
                extra_er[n] = 0.
            elif e['event'] == 'missed_burst':
                if n in getattr(self.tl, 'when_available', ()):
                    continue   # Bursts whenever the Energy is there: a Burst it can't afford isn't a failure
                need = e.get('cost', character(n)['energy_cost']) - flat.get(n, 0.) - extra_er.get(n, 0.)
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
        # Impossible timings cannot be repaired by ER or waived as a zero-Energy opening.
        for t, n in getattr(self.tl, 'burst_timing_misses', ()):
            if t < self.tl.fight and n not in flexible and (t, n) not in out:
                out.append((t, n))
        out.sort()
        return out

    def favonius_windows(self):
        """Reliability of each realized cast that needs Favonius particles."""
        if not hasattr(self.tl, '_favonius_windows'):
            self.tl._favonius_windows = favonius.windows(self.tl)
        return self.tl._favonius_windows

    def unreliable_favonius(self):
        """Paid casts whose probability falls below the configured per-window minimum."""
        threshold = self.scenario.min_fav_probability
        return tuple(w for w in self.favonius_windows() if w.probability + 1e-12 < threshold)

    def missed_bursts(self):
        return self.burst_shortfall()

    def dps(self, gear):
        if not self.burst_factor():
            return 0.
        if not self.scenario.boss:
            return float(self.damage(gear).sum() / self.tl.fight)
        return self.boss_score_and_kill(gear)[0]

    def boss_score_and_kill(self, gear):
        """Raw fixed-gear boss score and kill time, before Burst reliability checks."""
        from . import bosses, stygian

        key = self.scenario.boss
        if key in bosses.BOSSES:
            boss = bosses.BOSSES[key]
            result = bosses.evaluate(self, gear, boss)
            return float(bosses.score(result, boss, limit=self.tl.fight)), result['kill']

        # Stygian models evaluate individual hits via damage(), bypassing this search objective.
        # As in bosses.score, compare clears by time and unfinished fights by HP removed.
        result = stygian.BOSSES[key](self, gear, limit=self.tl.fight)
        if result['kill'] is None:
            return float(result['damage'] / self.tl.fight), None
        return float(stygian.HP[key] / max(result['kill'], 1e-9)), float(result['kill'])

    def burst_factor(self):
        """In strict mode, reject missed deadlines and unreliable Favonius funding."""
        if not self.scenario.require_bursts:
            return 1.
        return 0. if self.burst_shortfall() or self.unreliable_favonius() else 1.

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


def roll_choices(name):
    """Substats worth trying for a character."""
    main = scales_with(name)
    if main in ('hp', 'def'):
        return f'{main}_pct', 'cr', 'cd', 'em', 'atk_pct'
    return 'atk_pct', 'cr', 'cd', 'em'


def optimize_char_rolls(ev, gear, i):
    b = budget(ev.roll_budget)
    name = ev.tl.names[i]
    er = gear[i].rolls.get('er', 0)
    base_seed = {'er': er} if er else {}
    choices = roll_choices(name)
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
