"""Reads what actually happened to energy during a simulated fight."""
from __future__ import annotations

from typing import Dict, List

from .rotation import Timeline


def burst_summary(tl: Timeline) -> Dict[str, dict]:
    """Bursts cast and missed inside the fight window, per character."""
    out = {}
    for name in tl.names:
        casts = sorted(t for t, n in tl.energy_requests if n == name and t < tl.fight)
        missed = [t for t, n in tl.burst_missed if n == name and t < tl.fight]
        gaps = [b - a for a, b in zip(casts, casts[1:])]
        out[name] = dict(
            cast=len(casts),
            missed=len(missed),
            first_cast=round(casts[0], 1) if casts else None,
            average_gap=round(sum(gaps) / len(gaps), 1) if gaps else None,
            wasted_energy=round(tl.energy_wasted.get(name, 0.0), 1),
        )
    return out


def energy_sources(tl: Timeline, name: str) -> List[tuple]:
    """Energy a character received by source during the fight, before Energy Recharge."""
    rows = [(source, value) for (who, source), value in tl.energy_by_source.items() if who == name]
    return sorted(rows, key=lambda r: -r[1])
