"""One shared stat/equipment/damage evaluator for either carry and both reactions."""
from dataclasses import dataclass, field
from itertools import product
import numpy as np
from .constants import *
from .data import character, artifacts, mechanics, HOLDERS
from .artifacts import budget, four_star_scales, roll_value, set_effects, set_static, team_set_effects
from .weapons import weapon_data, weapon_static, weapon_effects, window_mask, casts, account_effect
from .damage import stellar_hit, talent_hit, crit_multiplier, res_multiplier, def_multiplier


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


def sacrificial_jade_mask(tl, name, t, off_s=5., cancel_s=10.):
    """Active after more than off_s seconds off field; cancelled after cancel_s seconds on field (five and ten for
    Sacrificial Jade and Blazing Lionfang).

    Each off-field gap is checked on its own, so the buff lapses on re-entry once it runs out
    and only returns five seconds after the wielder leaves again.
    """
    eligible = np.zeros(len(t), dtype=bool)
    previous_end = 0.
    segments = sorted((a, b) for a, b, who in tl.on_field if who == name)
    for start, end in segments:
        if start - previous_end >= off_s:
            eligible |= (t >= previous_end + off_s) & (t < start)
            eligible |= (t >= start) & (t < min(end, start + cancel_s))
        previous_end = end
    eligible |= t >= previous_end + off_s
    return eligible


def freedom_sworn_mask(tl, name, t):
    """Two reactions, 0.5s apart or more, give the party 20% ATK for 12s. No new sigils for 20s after that."""
    sigils = 0
    last = -1e9
    locked = -1e9
    starts = []
    for x in sorted(tl.triggers.get(name, [])):
        if x < locked or x - last < .5:
            continue
        last = x
        sigils += 1
        if sigils == 2:
            starts.append(x)
            sigils = 0
            locked = x + 20.
    return window_mask(t, starts, 12.)


def finale_flat_atk(tl, name, t, hp):
    """Finale of the Deep flat ATK: min(300, 4.8% of the Bond of Life cleared) for 15s.

    A Skill grants a Bond of Life worth 25% of Max HP, once every 10s. Vody and Alyosha heal the
    active character, so the Bond clears on the first heal tick while the wielder is on field.
    """
    heals = sorted(casts(tl, 'Vody', 'heal') + casts(tl, 'Alyosha', 'heal'))
    on_field = sorted((a, b) for a, b, who in tl.on_field if who == name)
    granted = []
    last = -1e9
    for cast in sorted(casts(tl, name, 'skill', 'coda', 'windborne')):
        if cast - last < 10.:
            continue
        last = cast
        clear = next((h for h in heals if h >= cast and any(a <= h < b for a, b in on_field)), None)
        if clear is not None:
            granted.append(clear)
    return window_mask(t, granted, 15.) * np.minimum(300., .048 * .25 * hp)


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
    em = out['Mizuki']['em']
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
        over = np.maximum(0., m['em'] - 500.)
        m['cr'] = m['cr'] + np.minimum(c['c6_self_cr_cap'], c['c6_self_cr_per_em_over_500'] * over)
        m['cd'] = m['cd'] + np.minimum(c['c6_self_cd_cap'], c['c6_self_cd_per_em_over_500'] * over)


class TeamEval:
    def __init__(self, tl, scenario=None, roll_budget='high'):
        self.tl = tl
        self.scenario = scenario or tl.scenario
        self.roll_budget = roll_budget
        self._char_cache = {}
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
        base = {n: base_stats(n, g, tl, self.roll_budget) for n, g in zip(tl.names, gear)}
        teamkey = ('team', tuple(g.artifact_set for g in gear))
        if teamkey not in self._char_cache:
            self._char_cache[teamkey] = team_set_effects(tl, gear)
        teamfx = self._char_cache[teamkey]
        for i, (n, g) in enumerate(zip(tl.names, gear)):
            b = base[n]
            fx = self._effects(i, g)
            x = {}
            for k, p in (('atk_pct', 'atk'), ('cr', 'cr'), ('cd', 'cd'), ('em', 'em')):
                x[k] = np.full(N, b[k]) + a['p_' + p][i] + fx[p] + teamfx[p]
            x['flat'] = np.full(N, b['flat']) + fx['flat']
            x['hp_pct'] = np.full(N, b['hp_pct'])
            x['hp'] = b['hp_base'] * (1 + x['hp_pct']) + b['hp_flat']
            x['stellar'] = a['p_stellar'][i] + fx['stellar'] + teamfx['stellar']
            x['stellar'] += np.where(a['reaction'] == 1, fx['sw_only_stellar'], fx['sc_only_stellar'])
            x['stellar_cd'] = a['p_stellar_cd'][i] + fx['stellar_cd']
            x['talent'] = fx['talent'] + teamfx['talent']
            x['common'] = a['p_common'][i] + fx['common']
            x['er'] = b['er']
            x['base'] = b['base']
            if n == 'Faruzan':
                pass
            if g.weapon == 'Sacrificial Jade':
                eligible = sacrificial_jade_mask(tl, n, t)
                x['hp_pct'] += eligible * .64
                x['em'] += eligible * 80.
            if g.weapon == 'Blazing Lionfang':
                e = account_effect(g.weapon, weapon_data(g.weapon)['effect'], self.scenario)
                active = sacrificial_jade_mask(tl, n, t, e['offfield_s'], e['onfield_cancel_s'])
                x['atk_pct'] += active * e['offfield_atk_pct']
            if n == 'Vody':
                heals = np.array(casts(tl, n, 'heal'))
                recent = np.searchsorted(heals, t, side='right') - np.searchsorted(heals, t - 6., side='right') if len(heals) else np.zeros(N)
                if tl.members[n].cons >= 4:
                    x['hp_pct'] += np.minimum(3, recent) * .20
                x['hymn_count'] = np.minimum(3, np.searchsorted(heals, t, side='right') - np.searchsorted(heals, t - 10., side='right')) if len(heals) else np.zeros(N)
                if g.weapon == 'Hymn of the Maelstrom':
                    x['hp_pct'] += x['hymn_count'] * .04 * np.where(a['p_wandering'][i] > 0, 1.75, 1.)
            x['hp'] = b['hp_base'] * (1 + x['hp_pct']) + b['hp_flat']
            if g.weapon == 'Engulfing Lightning':
                x['atk_pct'] = x['atk_pct'] + min(.8, .28 * max(0., b['er'] - 1.))
            if g.weapon == 'Staff of Homa':
                x['flat'] = x['flat'] + .008 * x['hp']
            if g.weapon == 'Primordial Jade Cutter':
                # meropide.cn: ATK +1.2% of max HP at R1 (the account's refinement in Account mode); its +20% HP is static.
                x['flat'] = x['flat'] + account_effect(g.weapon, weapon_data(g.weapon)['effect'], self.scenario)['hp_to_atk'] * x['hp']
            if g.weapon == 'Staff of the Scarlet Sands':
                own_skill = t[(a['owner'] == i) & np.array([str(l).endswith(('Secret Rite', 'Mortuary Rite')) for l in tl.labels], dtype=bool)]
                stacks = np.minimum(3, np.searchsorted(own_skill, t, side='right') - np.searchsorted(own_skill, t - 10., side='left')) if len(own_skill) else np.zeros(N)
                x['flat'] = x['flat'] + (.52 + .28 * stacks) * x['em']
            x['atk'] = b['base'] * (1 + x['atk_pct']) + x['flat']
            out[n] = x
        if 'Danica' in out:
            for i, n in enumerate(tl.names):
                d = out['Danica']
                out[n]['flat'] += np.minimum(a['p_dan_ratio'][i] * d['atk'], a['p_dan_cap'][i])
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
                    boost = np.where(a['p_wandering'][vi] > 0, 1.75, 1.)
                    out[n]['atk_pct'] += np.minimum(.08, np.maximum(0, v['hp'] - 40000) / 1000 * .004) * v['hymn_count'] * boost * (a['active_owner'] == i)
        # TTDS transfers to the character who actually follows the holder; no pre-fight proc.
        for wi, (n, g) in enumerate(zip(tl.names, gear)):
            if g.weapon != 'Thrilling Tales of Dragon Slayers':
                continue
            last = -1e9
            segments = tl.on_field
            for j, (start, end, who) in enumerate(segments[:-1]):
                if who != n or end - last < 21.:  # meropide.cn: the real cooldown is ~21 s
                    continue
                nextname = segments[j + 1][2]
                out[nextname]['atk_pct'] += window_mask(t, [end], 10.) * .48
                last = end
        breeze_mask = None
        for n, g in zip(tl.names, gear):
            if g.weapon == 'A Thousand Floating Dreams':
                for m in out:
                    if m != n:
                        out[m]['em'] = out[m]['em'] + 40.
            if g.weapon == 'Breezeborne Refrain':
                # meropide.cn: several copies in a team don't stack, so only the union of the holders' windows counts.
                from .weapons import breezeborne_mask
                wi = tl.names.index(n)
                fx = account_effect(g.weapon, weapon_data(g.weapon)['effect'], self.scenario)
                mask = breezeborne_mask(tl, wi, fx).astype(float)
                new = np.maximum(breeze_mask, mask) if breeze_mask is not None else mask
                gain = new - (breeze_mask if breeze_mask is not None else 0.)
                breeze_mask = new
                for m in out:
                    out[m]['stellar'] = out[m]['stellar'] + fx['team_stellar'] * gain
            if g.weapon == 'Elegy for the End':
                # The party buff (EM and ATK%) for every member while the holder's Millennial Movement is up.
                from .weapons import elegy_mask
                fx = account_effect(g.weapon, weapon_data(g.weapon)['effect'], self.scenario)
                mask = elegy_mask(tl, tl.names.index(n), fx).astype(float)
                for m in out:
                    out[m]['em'] = out[m]['em'] + fx['team_em'] * mask
                    out[m]['atk_pct'] = out[m]['atk_pct'] + fx['team_atk_pct'] * mask
            if g.weapon in ('Wandering Evenstar', 'Makhaira Aquamarine'):
                fx = dict(weapon_data(g.weapon)['effect'])
                if getattr(self.scenario, 'account', False):
                    from .weapons import account_refined
                    fx.update(account_refined().get(g.weapon, {}))
                gain = fx['em_to_atk'] * out[n]['em']
                for m in out:
                    out[m]['flat'] = out[m]['flat'] + gain * (1. if m == n else fx['team_share'])
            if g.weapon == 'Freedom-Sworn':
                from .weapons import refinement_scale
                scale = refinement_scale('Freedom-Sworn', self.scenario)   # R1 values in the code; account uses its refinement
                mask = freedom_sworn_mask(tl, n, t)
                for m in out:
                    out[m]['atk_pct'] = out[m]['atk_pct'] + .20 * scale * mask
        # Danica's signature buffs the actual active recipient, while its ATK buff stays personal.
        if 'Danica' in out:
            di = tl.names.index('Danica')
            if gear[di].weapon == 'Torrents of Spring':
                electro = t[(a['owner'] == di) & (a['element'] == ELECTRO)].tolist()
                stellar = t[(a['owner'] == di) & (a['kind'] == STELLAR)].tolist() + tl.triggers.get('Danica', [])
                active_bonus = .20 * window_mask(t, electro, 15.) + .20 * window_mask(t, stellar, 15.)
                for i, n in enumerate(tl.names):
                    out[n]['stellar'] += active_bonus * (a['active_owner'] == i)
                # The old per-holder function also includes the active component for Danica.
                out['Danica']['stellar'] -= active_bonus * (a['active_owner'] == di)
        for i, n in enumerate(tl.names):
            x = out[n]
            b = base[n]
            x['atk'] = b['base'] * (1 + x['atk_pct']) + x['flat']
            if n in ('Sandrone', 'CMC'):
                x['em'] += np.minimum(160., .08 * x['atk'])
            x['special'] = 1 + np.minimum(.30, np.maximum(0, x['atk'] - 1000) * .00015) if n == 'Odette' else np.ones(N)
            if gear[i].weapon == 'Finale of the Deep' and ('Vody' in out or 'Alyosha' in out):
                x['atk'] += finale_flat_atk(tl, n, t, x['hp'])
        if 'Mizuki' in out:
            mizuki_buffs(tl, out)
        return out, base

    def jubilee(self, stats, swirl=False):
        vals = []
        for n, x in stats.items():
            if n not in HOLDERS or (not swirl and n == 'Vesna') or (swirl and n == 'Mitya'):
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

    def character_damage(self, gear, details=False):
        tl = self.tl
        a = tl.arrays
        s = self.scenario
        N = len(a['t'])
        stats, base = self.stat_arrays(gear)
        out = np.zeros((len(tl.names), N))
        reaction = np.isin(a['kind'], [SWIRL_REACTION, VORTEX])
        direct = a['kind'] == STELLAR
        ordinary = a['kind'] == TALENT
        jubi = np.where(a['reaction'] == 1, self.jubilee(stats, True), self.jubilee(stats, False))
        vv = {CRYO: np.zeros(N, dtype=bool), HYDRO: np.zeros(N, dtype=bool), ELECTRO: np.zeros(N, dtype=bool)}
        for i, (n, g) in enumerate(zip(tl.names, gear)):
            if g.artifact_set != 'VV':
                continue
            for elem in vv:
                hitmask = ((a['kind'] == SWIRL_REACTION) & (elem == CRYO)) | ((a['kind'] == ORDINARY_SWIRL) & (a['element'] == elem))
                starts = a['t'][hitmask & (a['owner'] == i) & (a['active_owner'] == i)].tolist()
                vv[elem] |= window_mask(a['t'], starts, 10.)
        vals = []
        exact_swirl = reaction.any() and any(g.artifact_stats is not None for g in gear)
        swirl_cr, swirl_cd = [], []
        for i, (n, g) in enumerate(zip(tl.names, gear)):
            x = stats[n]
            own = self.owner == i
            res = s.enemy_res - a['p_res'][i]
            for elem, mask in vv.items():
                res -= mask * (a['element'] == elem) * .40
            cd = x['cd'] + np.where(a['element'] == ANEMO, a['p_far_bonus'][i] > 0, False) * .40
            critcd = cd + x['stellar_cd']
            elemental = base[n]['elemental'] + x['talent'] + x['common'] + a['p_polestar'][i]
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
            d = talent_hit(raw * a['mult'], 1., elemental, x['cr'], cd, res, def_multiplier(90, 100), ordinary_add)
            out[i, ordinary & own] = d[ordinary & own]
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
            lament = 1. + character('Tsaritsa')['swirl_kit']['passives']['ssw_base_reaction_increase'] if 'Tsaritsa' in stats else 1.  # 10% in the V3 beta, 15% before
            direct_lament = np.where(a['reaction'] == 1, lament, 1.) if 'Tsaritsa' in stats and s.tsaritsa_swirl_a4 == 'all_stellar' else 1.
            sd = stellar_hit(raw * a['mult'] * x['special'] * direct_lament, 1., a['p_react'][i], jubi, x['em'], x['stellar'], x['cr'], critcd, res, elev, add + q)
            out[i, direct & own] = sd[direct & own]
            participant = np.array([n in c for c in tl.contributors])
            reaction_lament = lament
            miz_add = a['miz_c1'] * (a['kind'] == SWIRL_REACTION) * stats['Mizuki']['em'] if 'Mizuki' in stats else 0.  # Mizuki C1
            rd = stellar_hit(1446.85 * a['mult'] * x['special'] * reaction_lament, 1., 1., jubi, x['em'], x['stellar'],
                             0. if exact_swirl else x['cr'], critcd, res, elev, q + miz_add)
            vals.append(rd * participant)
            if exact_swirl:
                swirl_cr.append(x['cr'][reaction] * participant[reaction])
                swirl_cd.append(critcd[reaction])
            sw = .6 * 1446.85 * (1 + 16 * x['em'] / (x['em'] + 2000) + (.60 if g.artifact_set == 'VV' else 0.) + x.get('miz_swirl', 0.))
            if 'Mizuki' in stats:
                # Mizuki C1 additive (1100% of her EM) and C6 Swirl crit (fixed 30% / 100%, expected x1.30) in Dreamdrifter.
                sw = (sw + a['miz_c1'] * (a['kind'] == ORDINARY_SWIRL) * stats['Mizuki']['em']) * x.get('miz_swirl_crit', 1.)
            sw = sw * res_multiplier(res)
            out[i, (a['kind'] == ORDINARY_SWIRL) & own] = sw[(a['kind'] == ORDINARY_SWIRL) & own]
        vals = np.array(vals)
        reaction_vals = vals[:, reaction]
        if exact_swirl:
            out[:, reaction] = expected_swirl_contributions(reaction_vals, np.array(swirl_cr), np.array(swirl_cd))
        else:
            out[:, reaction] = reaction_vals * swirl_rank_weights(reaction_vals)
        out[:, ~self.mask] = 0.
        return (out, stats, base) if details else out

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
        from .data import character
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
                cap = getattr(self, 'er_cap', {}).get(n, self.OPENING_ER_CAP)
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
        if self.scenario.boss:
            from .bosses import BOSSES, evaluate, score
            b = BOSSES[self.scenario.boss]
            value = float(score(evaluate(self, gear, b), b))
        else:
            value = float(self.damage(gear).sum() / self.tl.fight)
        return value * self.burst_factor()

    def burst_factor(self):
        """Scenario.require_bursts: 1 when every Burst the rotation calls for has the Energy for it, else 0. gdu.optimizer.fit_er
        first raises each character's ER to the threshold the rotation needs; a rotation whose threshold can't be met (ER
        rolls and sands at most) is unrealistic and is not considered."""
        if not self.scenario.require_bursts:
            return 1.
        return 0. if self.burst_shortfall() else 1.

    def total_er(self, name, gear_one):
        return base_stats(name, gear_one, self.tl, self.roll_budget)['er']


def optimize_char_rolls(ev, gear, i):
    b = budget(ev.roll_budget)
    er = gear[i].rolls.get('er', 0)
    gear[i].rolls = {'er': er} if er else {}
    choices = ('hp_pct', 'cr', 'cd', 'em', 'atk_pct') if ev.tl.names[i] == 'Vody' else ('atk_pct', 'cr', 'cd', 'em')
    for _ in range(b['liquid'] - er):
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


def optimize_rolls(ev, gear, passes=1):
    for _ in range(passes):
        for i in range(len(gear)):
            optimize_char_rolls(ev, gear, i)
    return gear
