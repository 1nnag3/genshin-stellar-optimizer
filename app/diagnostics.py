"""Per-character energy, field time, and team buff uptime diagnostics for the Streamlit UI."""
from __future__ import annotations

import numpy as np

import engine as E
from gdu.artifacts import team_set_effects
from gdu.energy import burst_summary
from gdu.evaluate import Gear, base_stats
from gdu.optimizer import FightContext
from gdu.weapons import account_effect, breezeborne_mask, elegy_mask, freedom_sworn_mask, weapon_data, window_mask

_TEAM_SETS = (
    ('NO', '4pc Noblesse Oblige'),
    ('ToM', '4pc Tenacity of the Millelith'),
    ('HotF', '4pc Heart of the Furnace'),
    ('INS', '4pc Instructor'),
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
            'missed': s['missed'],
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

        if 'VV' in equipped_sets and 'p_res' in a:
            vv_active = np.any(a['p_res'][:, m] < -1e-9, axis=0)
            buffs.append({'buff': '4pc Viridescent / RES Shred', 'uptime_pct': round(float(np.mean(vv_active) * 100.0), 1)})

        for i, (n, g) in enumerate(zip(tl.names, gear)):
            w = g.weapon
            if w == 'Thrilling Tales of Dragon Slayers':
                starts, last = [], -1e9
                for start, end, who in tl.on_field[:-1]:
                    if who == n and end - last >= 21.0:
                        starts.append(end)
                        last = end
                mask = window_mask(t, starts, 10.0)
            elif w == 'Elegy for the End':
                fx = account_effect(w, weapon_data(w)['effect'], sc)
                mask = elegy_mask(tl, i, fx)
            elif w == 'Breezeborne Refrain':
                fx = account_effect(w, weapon_data(w)['effect'], sc)
                mask = breezeborne_mask(tl, i, fx)
            elif w == 'Freedom-Sworn':
                mask = freedom_sworn_mask(tl, n, t)
            else:
                continue
            buffs.append({'buff': f'{w} ({E.short_display(n)})', 'uptime_pct': round(float(np.mean(mask[m]) * 100.0), 1)})

    return {
        'characters': characters,
        'buffs': buffs,
        'total_missed': sum(r['missed'] for r in characters),
    }
