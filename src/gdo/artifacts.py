"""Artifact sets, main stats and the substat roll budget."""
from __future__ import annotations

from typing import Dict, List

import numpy as np

from .data import artifacts as _artifacts
from .rotation import CRYO, ELEMENT, STELLAR, Timeline
from .weapons import casts, stellar_times, window_mask, zero_effects

ROLL_TYPES = ["atk_pct", "cr", "cd", "em", "er"]
SETS = list(_artifacts()["sets"].keys())


def roll_value(stat: str) -> float:
    tiers = _artifacts()["substat_rolls"]["tiers"][stat]
    return sum(tiers) / len(tiers)


def budget(name: str = "high") -> dict:
    return _artifacts()["roll_budgets"][name]


def set_static(set_key: str) -> Dict[str, float]:
    return dict(_artifacts()["sets"][set_key]["piece2"])


def set_effects(tl: Timeline, owner_idx: int, name: str, set_key: str) -> Dict[str, np.ndarray]:
    """Time-dependent 4-piece effects, excluding shared team buffs handled in team_set_effects."""
    a = tl.arrays
    n = len(a["t"])
    out = zero_effects(n)
    t = a["t"]
    own = a["owner"] == owner_idx
    p4 = _artifacts()["sets"][set_key]["piece4"]
    if set_key == "DDS":
        out["sc_only_stellar"][own] += p4["sc_bonus"]
        out["cr"][own & (a["in_field"] == 1.0)] += p4["cr_vs_affected"]
    elif set_key == "HotF":
        starts = stellar_times(tl, owner_idx) + tl.triggers.get(name, [])
        out["atk"][own & window_mask(t, starts, p4["self_duration_s"])] += p4["self_atk_pct"]
    elif set_key == "Starspark":
        if ELEMENT[name] == CRYO:
            mask = starspark_mask(tl, name, p4) & own
            out["cr"][mask] += p4["cryo_cr"]
            out["cr"][mask & (a["kind"] == STELLAR)] += p4["cryo_stellar_cr"]
    elif set_key == "TF":
        out["sc_only_stellar"][own] += p4["sc_bonus"]
    elif set_key == "GD":
        same = sum(1 for x in tl.names if x != name and ELEMENT[x] == ELEMENT[name])
        other = 3 - same
        mask = own & window_mask(t, tl.triggers.get(name, []), p4["duration_s"])
        out["atk"][mask] += p4["atk_per_same"] * same
        out["em"][mask] += p4["em_per_other"] * other
    return out


def starspark_mask(tl: Timeline, name: str, p4: dict) -> np.ndarray:
    """Starspark uptime. Sparks come from skill and burst casts and drain only while on field."""
    t = tl.arrays["t"]
    gains = sorted(casts(tl, name, "skill", "burst", "coda", "triumph", "entry"))
    segments = sorted((a, b) for a, b, who in tl.on_field if who == name)
    events = [(g, "gain") for g in gains]
    drain = p4["lose_per_s_on_field"]
    for a, b in segments:
        x = a + drain
        while x < b:
            events.append((x, "drain"))
            x += drain
    events.sort()
    sparks = 0
    times, states = [-1e9], [False]
    for time, kind in events:
        sparks = min(sparks + 1, p4["max_sparks"]) if kind == "gain" else max(sparks - 1, 0)
        times.append(time)
        states.append(sparks > 0)
    idx = np.searchsorted(np.array(times), t, side="right") - 1
    return np.array(states)[idx]


def team_set_effects(tl: Timeline, gear) -> Dict[str, np.ndarray]:
    """Shared buffs that do not stack with a second copy of the same set."""
    a = tl.arrays
    n = len(a["t"])
    t = a["t"]
    out = zero_effects(n)
    sets = _artifacts()["sets"]
    furnace = np.zeros(n, dtype=bool)
    millelith = np.zeros(n, dtype=bool)
    noblesse = np.zeros(n, dtype=bool)
    for i, name in enumerate(tl.names):
        key = gear[i].artifact_set
        if key == "HotF":
            starts = stellar_times(tl, i) + tl.triggers.get(name, [])
            furnace |= window_mask(t, starts, sets["HotF"]["piece4"]["self_duration_s"])
        elif key == "ToM":
            hits = t[(a["owner"] == i) & (a["group"] == 1)].tolist()
            millelith |= window_mask(t, hits, sets["ToM"]["piece4"]["duration_s"])
        elif key == "NO":
            noblesse |= window_mask(t, casts(tl, name, "burst"), sets["NO"]["piece4"]["duration_s"])
    out["stellar"][furnace] += sets["HotF"]["piece4"]["team_stellar_bonus"]
    out["atk"][millelith] += sets["ToM"]["piece4"]["team_atk_pct"]
    out["atk"][noblesse] += sets["NO"]["piece4"]["team_atk_pct"]
    return out
