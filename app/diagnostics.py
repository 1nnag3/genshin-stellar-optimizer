"""Per-character energy, field time, and team buff uptime diagnostics for the Streamlit UI."""
from __future__ import annotations

import numpy as np

import engine as E
from gdu.artifacts import team_set_effects
from gdu.constants import ATTACK_TYPE, CRYO, ELECTRO, GROUP, HYDRO, NEUTRAL, ORDINARY_SWIRL, PYRO, SWIRL_REACTION, TALENT
from gdu.energy import burst_summary
from gdu.evaluate import Gear, base_stats
from gdu.optimizer import FightContext
from gdu.rotation import CRANE_ECHOING_CALL, PINGMO_SIGNATURE, ZHONGLI_SIGNATURE
from gdu.weapons import (
    SKILL_ABILITIES, account_effect, adeptal_cadence_mask, breezeborne_mask, casts, elegy_mask,
    freedom_sworn_mask, weapon_data, window_mask,
)

_TEAM_SETS = (
    ('NO', '4pc Noblesse Oblige'),
    ('ToM', '4pc Tenacity of the Millelith'),
    ('HotF', '4pc Heart of the Furnace'),
    ('INS', '4pc Instructor'),
    ('ES', '4pc Empyrean Sojourn'),
    ('Scroll', '4pc Scroll of the Hero of Cinder City'),
)


def rotation_diagnostics(build: dict) -> dict:
    """Compute field time, energy/burst summary, and key buff uptimes for a build."""
    mem, plan, gear = E._ctx_gear(build)
    sc = E.scenario_of(build)
    ev = FightContext(mem, plan, sc).ev(gear)
    tl = ev.tl
    a = tl.arrays
    t = a['t']
    fight = float(tl.fight)
    summary = burst_summary(tl)
    counted_by_char = {}
    for _, who in ev.counted_misses():
        counted_by_char[who] = counted_by_char.get(who, 0) + 1

    field_s = {n: 0.0 for n in tl.names}
    for start, end, who in tl.on_field:
        lo, hi = max(0.0, float(start)), min(fight, float(end))
        if hi > lo and who in field_s:
            field_s[who] += hi - lo

    characters = []
    for n, g in zip(tl.names, gear):
        s = summary[n]
        er = base_stats(n, g, tl)['er']
        characters.append({
            'character': n,
            'field_pct': round(100.0 * field_s[n] / fight, 1) if fight > 0 else 0.0,
            'casts': s['cast'],
            'missed': counted_by_char.get(n, 0),
            'first_cast': s['first_cast'],
            'avg_gap': s['average_gap'],
            'wasted_energy': s['wasted_energy'],
            'er_pct': round(100.0 * er, 1),
        })

    buffs = []
    m = (t >= 0.0) & (t < fight)
    if np.any(m):
        buffs.append({'buff': 'Field / Radiance', 'uptime_pct': round(float(np.mean(a['in_field'][m] > 0) * 100.0), 1)})

        equipped_sets = {g.artifact_set for g in gear}
        for code, label in _TEAM_SETS:
            if code not in equipped_sets:
                continue
            isolated = [g if g.artifact_set == code else Gear(g.weapon, 'ATK2') for g in gear]
            fx = team_set_effects(tl, isolated)
            active = np.zeros(len(t), dtype=bool)
            for arr in fx.values():
                active |= np.abs(arr) > 1e-9
            buffs.append({'buff': label, 'uptime_pct': round(float(np.mean(active[m]) * 100.0), 1)})

        if 'VV' in equipped_sets:
            vv_any = np.zeros(len(t), dtype=bool)
            for i, g in enumerate(gear):
                if g.artifact_set != 'VV':
                    continue
                for elem in (CRYO, HYDRO, ELECTRO, PYRO):
                    hitmask = ((a['kind'] == SWIRL_REACTION) & (elem == CRYO)) | ((a['kind'] == ORDINARY_SWIRL) & (a['element'] == elem))
                    starts = t[hitmask & (a['owner'] == i) & (a['active_owner'] == i)].tolist()
                    vv_any |= window_mask(t, starts, 10.0) & (a['element'] == elem)
            buffs.append({'buff': '4pc Viridescent Venerer', 'uptime_pct': round(float(np.mean(vv_any[m]) * 100.0), 1)})

        if 'p_res' in a:
            kit_shred = np.any(a['p_res'][:, m] > 1e-9, axis=0)
            if 'zhongli_empyrean_res' in a:
                kit_shred = kit_shred | (a['zhongli_empyrean_res'][m] > 1e-9)
            if np.any(kit_shred):
                buffs.append({'buff': 'Kit RES Shred', 'uptime_pct': round(float(np.mean(kit_shred) * 100.0), 1)})

        owner_id = {name: idx for idx, name in enumerate(tl.names)}
        for i, (n, g) in enumerate(zip(tl.names, gear)):
            w = g.weapon
            label = f'{w} ({E.short_display(n)})'
            if w == 'Thrilling Tales of Dragon Slayers':
                by_recipient = {}
                last = -1e9
                for (_, end, who), (_, _, nxt) in zip(tl.on_field, tl.on_field[1:]):
                    if who == n and nxt != n and end - last >= 20.0 - 1e-9:
                        by_recipient.setdefault(nxt, []).append(end)
                        last = end
                mask = np.zeros(len(t), dtype=bool)
                for recip, starts in by_recipient.items():
                    if recip in owner_id:
                        mask |= window_mask(t, starts, 10.0) & (a['owner'] == owner_id[recip])
                if by_recipient:
                    recips = ', '.join(E.short_display(r) for r in sorted(by_recipient))
                    label = f'{w} ({E.short_display(n)} → {recips})'
            elif w == 'Elegy for the End':
                fx = account_effect(w, weapon_data(w)['effect'], sc)
                mask = elegy_mask(tl, i, fx)
            elif w == 'Breezeborne Refrain':
                fx = account_effect(w, weapon_data(w)['effect'], sc)
                mask = breezeborne_mask(tl, i, fx)
            elif w == 'Freedom-Sworn':
                mask = freedom_sworn_mask(tl, n, t)
            elif w == CRANE_ECHOING_CALL:
                fx = account_effect(w, weapon_data(w)['effect'], sc)
                plunge = (a['kind'] == TALENT) & (a['group'] == GROUP['na']) & (a['attack_type'] == ATTACK_TYPE['plunge'])
                starts = np.flatnonzero(plunge & (a['owner'] == i))
                if len(starts):
                    previous = np.searchsorted(starts, np.arange(len(t)), side='left') - 1
                    mask = (previous >= 0) & (t - t[starts[np.maximum(previous, 0)]] < fx['plunge_dmg_duration_s']) & plunge
                else:
                    mask = np.zeros(len(t), dtype=bool)
            elif w == PINGMO_SIGNATURE:
                fx = account_effect(w, weapon_data(w)['effect'], sc)
                melody = window_mask(t, casts(tl, n, *SKILL_ABILITIES, 'burst'), fx['melody_duration_s'])
                cadence = adeptal_cadence_mask(tl, fx) & (a['element'] != NEUTRAL)
                mask = melody | cadence
                label = f'{E.readable_weapon(w)} ({E.short_display(n)})'
            elif w == ZHONGLI_SIGNATURE:
                fx = account_effect(w, weapon_data(w)['effect'], sc)
                mask = window_mask(t, casts(tl, n, 'shield'), fx['duration_s'])
                label = f'{E.readable_weapon(w)} ({E.short_display(n)})'
            else:
                continue
            buffs.append({'buff': label, 'uptime_pct': round(float(np.mean(mask[m]) * 100.0), 1)})

    return {
        'characters': characters,
        'buffs': buffs,
        'total_missed': sum(r['missed'] for r in characters),
    }
