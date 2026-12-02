"""Rules for skipping teams that can't plausibly win, so searches take less time and fewer cores.

Each rule comes from saved searches. Across five of them, every final top-5 team started at 82% or more of its level's best quick
score, and no team rose more than x1.66 from its quick score to its final one. The default cut keeps everything within 70% of the
leader, plus each team's best allocation and each carry constellation's best, so one quick score can't remove a winner on its own.
Check a rule against a full search before trusting it for a new carry.
"""
from __future__ import annotations

from typing import Callable, Dict, Hashable, Iterable, List, Sequence, Tuple

KEEP_FRACTION = 0.70


def within(rows: Sequence[Tuple[float, object]], fraction: float = KEEP_FRACTION, groups: Callable[[object], Hashable] = None, per_group: int = 1, limit: int | None = None) -> List[Tuple[float, object]]:
    """Rows within fraction of the best, plus the best per_group rows of every group, so a whole team or constellation isn't dropped.

    When limit is set, group representatives are reserved first (up to limit), then remaining slots fill with the highest-scoring rows.
    """
    if not rows:
        return []
    rows = sorted(rows, key=lambda r: -r[0])
    floor = rows[0][0] * fraction
    group_keep: Dict[int, Tuple[float, object]] = {}
    if groups is not None:
        seen: Dict[Hashable, int] = {}
        for r in rows:
            g = groups(r[1])
            if seen.get(g, 0) < per_group:
                seen[g] = seen.get(g, 0) + 1
                group_keep[id(r)] = r
    above = [r for r in rows if r[0] >= floor]
    if limit is None:
        keep = {id(r): r for r in above}
        keep.update(group_keep)
        return sorted(keep.values(), key=lambda r: -r[0])
    chosen = dict(sorted(group_keep.items(), key=lambda kv: -kv[1][0])[:limit])
    for r in above:
        if len(chosen) >= limit:
            break
        chosen.setdefault(id(r), r)
    return sorted(chosen.values(), key=lambda r: -r[0])


def upgrades(members: Sequence[Tuple[str, int, bool]], options: Callable[[str], Iterable[Tuple[str, int, bool]]], cost: Callable[[Tuple[str, int, bool]], int]) -> List[Tuple[Tuple[str, int, bool], ...]]:
    """Every allocation one gold above this one that changes a single character, by one constellation or by adding the signature."""
    out = []
    base = sum(cost(m) for m in members)
    for i, m in enumerate(members):
        for o in options(m[0]):
            if o == m or o[1] < m[1] or (m[2] and not o[2]):
                continue
            trial = tuple(sorted(members[:i] + (o,) + members[i + 1:] if isinstance(members, tuple) else list(members[:i]) + [o] + list(members[i + 1:])))
            if sum(cost(x) for x in trial) == base + 1:
                out.append(trial)
    return out


def frontier(previous_best: Iterable[Sequence[Tuple[str, int, bool]]], fresh: Iterable[Sequence[Tuple[str, int, bool]]], options, cost) -> List[Tuple[Tuple[str, int, bool], ...]]:
    """Candidates for the next gold level: one-gold upgrades of the last level's leaders, plus teams first affordable at this level.

    This replaces screening every allocation at every level. The full screen stays the check: run it once per carry and confirm the
    frontier would have contained each level's winner before relying on it.
    """
    seen = {}
    for m in previous_best:
        for u in upgrades(tuple(sorted(m)), options, cost):
            seen[u] = True
    for m in fresh:
        seen[tuple(sorted(m))] = True
    return list(seen)


class Plateau:
    """Stops random restarts on one target once they stop paying: no gain of at least min_gain in the last patience attempts."""

    def __init__(self, patience: int = 12, min_gain: float = 0.001):
        self.patience, self.min_gain = patience, min_gain
        self.best: Dict[Hashable, float] = {}
        self.since: Dict[Hashable, int] = {}

    def record(self, key: Hashable, value: float) -> None:
        old = self.best.get(key)
        if old is None or value > old * (1 + self.min_gain):
            self.best[key] = value if old is None else max(old, value)
            self.since[key] = 0
        else:
            self.since[key] = self.since.get(key, 0) + 1

    def done(self, key: Hashable) -> bool:
        return self.since.get(key, 0) >= self.patience
