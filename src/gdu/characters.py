"""Investment rules and gold accounting for the project budget."""
from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations, product
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .data import POOL, character, free_constellation
from .rotation import ELEMENT, CRYO, ELECTRO, Member

BUDGET = 8
MAX_NORMAL_CONS = 6


def char_gold(name: str, cons: int, signature: bool) -> int:
    """Gold cost of one character. Raises for an illegal state."""
    if signature and character(name).get("signature") is None:
        raise ValueError(f"{name} has no signature weapon in the data")  # e.g. Escoffier: nothing to buy
    if name in ('Qiqi', 'Valeriy'):
        return 0
    if name == 'Keqing':
        if cons != 0 or signature:
            raise ValueError('Keqing is only allowed at C0 R0 in Generic mode')
        return 0
    if free_constellation(name) is not None:
        # Four-stars, standard five-stars and Traveler: fixed constellation. A buyable signature costs 1 gold.
        if cons != free_constellation(name):
            raise ValueError(f"{name} is C{free_constellation(name)} in Generic mode")
        return int(signature)
    if name == 'Mizuki':
        # Standard-banner five-star: C0 in Generic mode (gdu.account.STANDARD_GENERIC_CONS); her signature costs 1 gold.
        if cons != 0:
            raise ValueError("Mizuki is C0 in Generic mode (standard banner; constellations aren't bought)")
        return int(signature)
    if name == 'CMC':
        # Traveler's constellations cost no gold. The player's is C4 for now, and C6 is the project default.
        if cons not in (4, 6) or signature:
            raise ValueError("CMC is only allowed at C4 or C6 R0")
        return 0
    if name == 'Alyosha':
        # C2 or C6, set by Odette's constellation in Generic mode (gdu.account.partner_cons).
        if cons not in (2, 6) or signature:
            raise ValueError("Alyosha is only allowed at C2 or C6 R0")
        return 0
    if name in ('Faruzan', 'Diona', 'Beidou', 'Sucrose', 'Qingping', 'Yanfei', 'Chongyun', 'Bennett', 'Xiangling'):
        if cons != 6 or signature:
            raise ValueError(f"{name} is only allowed at C6 R0")
        return 0
    if name == "Yae":
        if cons not in (1, 2):
            raise ValueError("Yae is searched at C1 or C2")
        return cons + int(signature)
    if not 0 <= cons <= MAX_NORMAL_CONS:
        raise ValueError(f"Illegal constellation {cons} for {name}")
    return 1 + cons + int(signature)


@dataclass(frozen=True)
class Allocation:
    """One legal team plus constellation and signature weapon choice per character."""
    members: Tuple[Tuple[str, int, bool],...]

    @property
    def gold(self) -> int:
        return sum(char_gold(n, c, s) for n, c, s in self.members)

    def as_members(self) -> List[Member]:
        return [Member(n, c, s) for n, c, s in self.members]

    @property
    def names(self) -> Tuple[str,...]:
        return tuple(n for n, _, _ in self.members)

    def label(self) -> str:
        parts = []
        for n, c, s in self.members:
            parts.append(f"{n} C{c}R{int(s)}")
        return " / ".join(parts)


def violations(members: Sequence[Tuple[str, int, bool]], budget: int = BUDGET) -> List[str]:
    """Reasons a proposed team is illegal. An empty list means it is legal."""
    out: List[str] = []
    names = [m[0] for m in members]
    if len(members) != 4:
        out.append("Team must have exactly four characters")
    target = 'Vesna' if 'Vesna' in names else 'Sandrone'
    if target not in names:
        out.append('Team must include a legal optimization target')
    pool = ['Tsaritsa', 'CMC', 'Faruzan', 'Vody', 'Odette'] if target == 'Vesna' else POOL
    others = [n for n in names if n != target]
    bad = [n for n in others if n not in pool]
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
    if target == 'Sandrone' and (ELECTRO not in elements or CRYO not in elements):
        out.append("Team cannot trigger Stellar-Conduct: needs both Cryo and Electro")
    return out


def member_options(name: str, budget: int) -> List[Tuple[str, int, bool]]:
    if name == 'Keqing':
        return [(name, 0, False)]
    if name in ("Alyosha", 'CMC', 'Faruzan', 'Qiqi', 'Diona', 'Qingping', 'Yanfei', 'Chongyun', 'Bennett', 'Xiangling'):
        return [(name, 6, False)]
    if name == "Yae":
        return [(name, 1, False), (name, 1, True)]
    has_sig = character(name).get("signature") is not None
    if free_constellation(name) is not None:
        return [(name, free_constellation(name), sig) for sig in ((False, True) if has_sig and budget else (False,))]
    out = []
    for cons in range(0, MAX_NORMAL_CONS + 1):
        for sig in ((False, True) if has_sig else (False,)):
            if 1 + cons + int(sig) <= budget:
                out.append((name, cons, sig))
    return out


def enumerate_allocations(budget: int = BUDGET, exact: bool = False, target='Sandrone') -> Iterable[Allocation]:
    """Every legal team and investment within budget. Set exact to keep only exact-budget teams."""
    pool = ['Tsaritsa', 'CMC', 'Faruzan', 'Vody', 'Odette'] if target == 'Vesna' else POOL
    if target not in ('Sandrone', 'Vesna'):
        raise ValueError(target)
    for trio in combinations(pool, 3):
        names = (target,) + trio
        pools = [member_options(n, budget) for n in names]
        for combo in product(*pools):
            if violations(combo, budget):
                continue
            alloc = Allocation(tuple(combo))
            if exact and alloc.gold != budget:
                continue
            yield alloc
