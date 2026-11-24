"""Investment rules and gold accounting for the project budget."""
from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations, product
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .data import POOL
from .rotation import ELEMENT, CRYO, ELECTRO, Member

BUDGET = 8
MAX_NORMAL_CONS = 6


def char_gold(name: str, cons: int, signature: bool) -> int:
    """Gold cost of one character. Raises for an illegal state."""
    if name == "Alyosha":
        if cons != 6 or signature:
            raise ValueError("Alyosha is only allowed at C6 R0")
        return 0
    if name == "Yae":
        if cons != 1:
            raise ValueError("Yae is fixed at C1")
        return 1 + int(signature)
    if not 0 <= cons <= MAX_NORMAL_CONS:
        raise ValueError(f"Illegal constellation {cons} for {name}")
    return 1 + cons + int(signature)


@dataclass(frozen=True)
class Allocation:
    """One legal team plus constellation and signature weapon choice per character."""
    members: Tuple[Tuple[str, int, bool], ...]

    @property
    def gold(self) -> int:
        return sum(char_gold(n, c, s) for n, c, s in self.members)

    def as_members(self) -> List[Member]:
        return [Member(n, c, s) for n, c, s in self.members]

    @property
    def names(self) -> Tuple[str, ...]:
        return tuple(n for n, _, _ in self.members)

    def label(self) -> str:
        parts = []
        for n, c, s in self.members:
            if n == "Alyosha":
                parts.append("Alyosha C6R0")
            elif n == "Yae":
                parts.append(f"Yae C1R{int(s)}")
            else:
                parts.append(f"{n} C{c}R{int(s)}")
        return " / ".join(parts)


def violations(members: Sequence[Tuple[str, int, bool]], budget: int = BUDGET) -> List[str]:
    """Reasons a proposed team is illegal. An empty list means it is legal."""
    out: List[str] = []
    names = [m[0] for m in members]
    if len(members) != 4:
        out.append("Team must have exactly four characters")
    if "Sandrone" not in names:
        out.append("Team must include Sandrone")
    others = [n for n in names if n != "Sandrone"]
    bad = [n for n in others if n not in POOL]
    if bad:
        out.append(f"Characters outside the allowed pool: {bad}")
    if len(set(names)) != len(names):
        out.append("Duplicate character")
    gold = 0
    for name, cons, sig in members:
        try:
            gold += char_gold(name, cons, sig)
        except ValueError as exc:
            out.append(str(exc))
    if gold > budget:
        out.append(f"Costs {gold} gold, over the {budget}-gold budget")
    if "Alyosha" in names:
        odette = next((m for m in members if m[0] == "Odette"), None)
        if odette is None or odette[1] < 2:
            out.append("Alyosha C6 requires Odette at C2 or higher")
    elements = {ELEMENT[n] for n in names if n in ELEMENT}
    if ELECTRO not in elements or CRYO not in elements:
        out.append("Team cannot trigger Stellar-Conduct: needs both Cryo and Electro")
    return out


def member_options(name: str, budget: int) -> List[Tuple[str, int, bool]]:
    if name == "Alyosha":
        return [(name, 6, False)]
    if name == "Yae":
        return [(name, 1, False), (name, 1, True)]
    out = []
    for cons in range(0, MAX_NORMAL_CONS + 1):
        for sig in (False, True):
            if 1 + cons + int(sig) <= budget:
                out.append((name, cons, sig))
    return out


def enumerate_allocations(budget: int = BUDGET, exact: bool = False) -> Iterable[Allocation]:
    """Every legal team and investment within budget. Set exact to keep only exact-budget teams."""
    for trio in combinations(POOL, 3):
        names = ("Sandrone",) + trio
        pools = [member_options(n, budget) for n in names]
        for combo in product(*pools):
            if violations(combo, budget):
                continue
            alloc = Allocation(tuple(combo))
            if exact and alloc.gold != budget:
                continue
            yield alloc
