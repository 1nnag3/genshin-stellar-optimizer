"""The player's account: what is owned, what more would cost, and which teams can be formed.

Existing investments are sunk costs. New limited characters, constellations and signatures cost one gold each.
Standard-banner five-stars, four-stars and Traveler cost nothing. Nothing is ever downgraded.
"""
from __future__ import annotations

from collections.abc import MutableMapping
from itertools import combinations, product
from typing import Iterable, List, Tuple

from . import owned
from .constants import ANEMO, CRYO, ELECTRO, ELEMENT
from .characters import Allocation
from .data import character, free_constellation, scripted_names


class _LegacyRoster(MutableMapping[str, tuple[int, bool]]):
    """Expose the live roster until an older study edits it for a what-if search."""

    def __init__(self):
        self._override = None

    def _current(self):
        return owned.characters() if self._override is None else self._override

    def snapshot(self):
        return owned.characters() if self._override is None else self._override.copy()

    def __getitem__(self, name):
        return self._current()[name]

    def __iter__(self):
        return iter(self._current())

    def __len__(self):
        return len(self._current())

    def __setitem__(self, name, state):
        roster = self._current()
        roster[name] = state
        self._override = roster

    def __delitem__(self, name):
        roster = self._current()
        del roster[name]
        self._override = roster


OWNED = _LegacyRoster()
TARGETS = {'Sandrone': 453764., 'Vesna': 399748.}
FREE_FIXED = {'Qiqi', 'Diona', 'Alyosha', 'CMC', 'Faruzan', 'Valeriy', 'Beidou', 'Sucrose', 'Qingping', 'Yanfei', 'Chongyun',
              'Keqing', 'Bennett', 'Xiangling'}
PULLABLE = ('Danica', 'Tsaritsa', 'Mitya')
# Standard-banner five-stars whose signature is a limited weapon: free at the constellation owned (never bought), but the
# signature costs 1 gold like any other. Mizuki has been on the standard banner since 5.5.
STANDARD_WITH_SIGNATURE = {'Mizuki'}
# Generic mode (nothing owned): standard five-stars at C0 (assumed: none of their constellations can be bought).
STANDARD_GENERIC_CONS = {'Mizuki': 0}
for _name in scripted_names():
    if free_constellation(_name) is None:
        continue
    if character(_name).get('signature'):
        STANDARD_WITH_SIGNATURE.add(_name)
        STANDARD_GENERIC_CONS[_name] = free_constellation(_name)
    else:
        FREE_FIXED.add(_name)
# Every limited five-star stops at C2. Standard-banner constellations are never assumed beyond what is owned.
LIMITED_CAP = 2
# Free four-stars: Sucrose joins every carry except Vesna, and Valeriy only joins Mitya (user, 2026-11-24).
# Faruzan only joins Vesna: his buffs are Anemo-only, and when another carry needs an Anemo Swirler Sucrose is the
# obvious choice (user, 2026-11-25). Beidou joins no pool: she never made a ladder team (user, 2026-11-25).
SANDRONE_POOL = ('Odette', 'Yae', 'Alyosha', 'Qiqi', 'Diona', 'Danica', 'Tsaritsa', 'Mitya', 'Vody', 'Sucrose',
                 'Escoffier', 'Pingmo', 'Shenhe', 'Qingping')
VESNA_POOL = ('Odette', 'Tsaritsa', 'CMC', 'Faruzan', 'Vody', 'Qiqi', 'Diona', 'Escoffier', 'Pingmo', 'Shenhe', 'Qingping')
# Sandrone and Vesna do their damage on field, so a Seal would waste them.
TSARITSA_POOL = ('Odette', 'Yae', 'Alyosha', 'Qiqi', 'Diona', 'Danica', 'Mitya', 'CMC', 'Vody', 'Sucrose',
                 'Escoffier', 'Pingmo', 'Shenhe', 'Qingping')
MITYA_POOL = ('Odette', 'Yae', 'Alyosha', 'Qiqi', 'Diona', 'Danica', 'Tsaritsa', 'CMC', 'Vody', 'Valeriy', 'Sucrose',
              'Escoffier', 'Pingmo', 'Shenhe', 'Qingping')
# Mizuki Stellar Swirl (results/unified/mizuki_ssw/report.md): she drives on field, so no other on-field carry; the team needs
# a Stellar Swirl enabler that can sit off field (Odette or Cryo Traveler; Mobalytics lists Vesna, Odette, Sandrone and Cryo
# Traveler as of 7.1) and Cryo to swirl. Electro is left out: Stellar-Conduct would use up the Cryo she swirls.
MIZUKI_POOL = ('Odette', 'CMC', 'Tsaritsa', 'Qiqi', 'Diona', 'Sucrose', 'Vody', 'Escoffier', 'Pingmo', 'Shenhe', 'Qingping')
STELLAR_SWIRL_ENABLERS = frozenset({'Vesna', 'Odette', 'Sandrone', 'CMC'})
SIGNATURE_CAN_BE_BOUGHT = {'Sandrone', 'Vesna', 'Odette', 'Yae', 'Vody', 'Danica', 'Tsaritsa', 'Mitya', 'Escoffier', 'Pingmo', 'Shenhe',
                           'Hu Tao', 'Xiao', 'Yelan', 'Xianyun', 'Zhongli', 'Furina', 'Mavuika', 'Ayaka'}


def member_cost(name: str, cons: int, sig: bool, *, roster: dict[str, tuple[int, bool]] | None = None) -> int:
    """Additional gold for one character. Raises on a downgrade or an unsupported state."""
    if roster is None:
        roster = OWNED.snapshot()
    if sig and character(name).get("signature") is None:
        raise ValueError(f"{name} has no signature weapon in the data")  # e.g. Escoffier: nothing to buy
    if name in STANDARD_WITH_SIGNATURE:
        if name not in roster:
            raise ValueError(f'{name} is not on the account')
        have_c, have_s = roster[name]
        if cons != have_c or (have_s and not sig):
            raise ValueError(f'{name} is owned at C{have_c}' + (' with the signature' if have_s else ''))
        return int(sig and not have_s)
    if name in FREE_FIXED:
        if name not in roster:
            raise ValueError(f'{name} is not on the account')
        if cons != roster[name][0] or sig:
            raise ValueError(f'{name} is owned at C{roster[name][0]} without a signature')
        return 0
    if cons > LIMITED_CAP:
        raise ValueError(f'{name} is capped at C{LIMITED_CAP}')
    if name in roster:
        have_c, have_s = roster[name]
        if cons < have_c or (have_s and not sig):
            raise ValueError(f'{name} cannot be downgraded')
        return (cons - have_c) + int(sig and not have_s)
    return 1 + cons + int(sig)


def member_options(name: str, gold: int, *, roster: dict[str, tuple[int, bool]] | None = None) -> List[Tuple[str, int, bool, int]]:
    """Every state of one character costing at most gold, as (name, constellation, signature, cost)."""
    if roster is None:
        roster = OWNED.snapshot()
    if name in FREE_FIXED:
        return [(name, roster[name][0], False, 0)] if name in roster else []
    if name in STANDARD_WITH_SIGNATURE:
        if name not in roster:
            return []
        have_c, have_s = roster[name]
        return [(name, have_c, s, int(s and not have_s)) for s in (False, True) if (s or not have_s) and int(s and not have_s) <= gold]
    out = []
    for cons in range(0, LIMITED_CAP + 1):
        for sig in (False, True):
            try:
                cost = member_cost(name, cons, sig, roster=roster)
            except ValueError:
                continue
            if cost <= gold:
                out.append((name, cons, sig, cost))
    return out


def compositions(carry: str, extra: Tuple[str,...] = ()) -> List[Tuple[str,...]]:
    pool = {'Sandrone': SANDRONE_POOL, 'Vesna': VESNA_POOL, 'Tsaritsa': TSARITSA_POOL, 'Mitya': MITYA_POOL, 'Mizuki': MIZUKI_POOL}[carry] + tuple(extra)
    out = []
    for trio in combinations(pool, 3):
        kinds = {ELEMENT[n] for n in trio}
        # Stellar-Conduct needs Cryo on the target for his Electro to react with.
        if carry == 'Mitya' and CRYO not in kinds:
            continue
        # Her Normal Attacks need Radiance, which needs Electro for Stellar-Conduct or Anemo for Stellar Swirl.
        if carry == 'Tsaritsa' and not kinds & {ELECTRO, ANEMO}:
            continue
        if carry == 'Sandrone' and ELECTRO not in kinds:
            continue
        if carry == 'Vesna' and CRYO not in kinds:
            continue
        # Stellar Swirl needs an enabler in the team (Mobalytics, 7.1); Odette and CMC are Cryo, so Cryo is there too.
        if carry == 'Mizuki' and not STELLAR_SWIRL_ENABLERS & set(trio):
            continue
        out.append(trio)
    return out


def allocations_at(carry: str, trio: Tuple[str,...], gold: int) -> Iterable[Allocation]:
    """Every allocation of exactly this much additional gold for one composition."""
    names = tuple(sorted((carry,) + trio))
    roster = OWNED.snapshot()
    for picks in product(*(member_options(n, gold, roster=roster) for n in names)):
        if sum(p[3] for p in picks) == gold:
            yield Allocation(tuple((p[0], p[1], p[2]) for p in picks))


def minimum_gold(carry: str, trio: Tuple[str,...]) -> int:
    roster = OWNED.snapshot()
    return sum(min(p[3] for p in member_options(n, 99, roster=roster)) for n in (carry,) + trio)


# The player requires every team to have at least some healing or shielding (2026-11-10). From the kit text on
# Gachabase v7.2.51: Vody, Qiqi and Alyosha (Tugarin's attacks) heal; Diona heals and shields; Danica, Valeriy and
# Beidou shield. Sandrone, Odette, Tsaritsa, Mitya, Yae, Vesna, Cryo Traveler and Faruzan do neither.
# Mizuki heals: a Snack from her Burst picked up below 70% HP heals instead of exploding (meropide). The damage model
# assumes full HP, so her Snacks always explode there.
PROTECTORS = frozenset({'Vody', 'Qiqi', 'Alyosha', 'Diona', 'Danica', 'Valeriy', 'Beidou', 'Mizuki', 'Escoffier', 'Xianyun', 'Zhongli', 'Bennett',
                        *(n for n in scripted_names() if character(n)['script'].get('protects'))})


def has_protection(members) -> bool:
    """True when the roster has a healer or shielder. Supply Yanfei's/Furina's constellation to check C4/C6."""
    for member in members:
        if isinstance(member, (tuple, list)):
            name, cons = member[:2]
            if name in PROTECTORS or (name == 'Yanfei' and cons >= 4) or (name == 'Furina' and cons >= 6):
                return True
        elif member in PROTECTORS:
            return True
    return False


# Generic mode (user, 2026-11-24): Valeriy is C6 only beside Mitya C2+, and Alyosha C6 only beside Odette C2+; otherwise each is C2.
PARTNER_C6 = {'Valeriy': 'Mitya', 'Alyosha': 'Odette'}


def partner_cons(name, members) -> int:
    """Valeriy's or Alyosha's constellation in Generic mode, from their partner's constellation in the same team."""
    d = {m[0]: m[1] for m in members}
    return 6 if d.get(PARTNER_C6[name], -1) >= 2 else 2


def partner_rule_ok(members) -> bool:
    return all(m[1] == partner_cons(m[0], members) for m in members if m[0] in PARTNER_C6)


def with_partner_cons(members):
    """The team with Valeriy's and Alyosha's constellations set by the Generic partner rule."""
    return [[m[0], partner_cons(m[0], members), m[2]] if m[0] in PARTNER_C6 else list(m) for m in members]


def valeriy_allowed(members) -> bool:
    """The player's own account rule: Valeriy C6 only alongside on-field Mitya at exactly C2. Not used in Generic mode."""
    d = {n: c for n, c, _ in members}
    return 'Valeriy' not in d or d.get('Mitya') == 2


def additional_gold(alloc: Allocation) -> int:
    roster = OWNED.snapshot()
    return sum(member_cost(n, c, s, roster=roster) for n, c, s in alloc.members)


def disjoint(a: Tuple[str,...], b: Tuple[str,...]) -> bool:
    return not set(a) & set(b)


def weapon_copies_available(weapon: str) -> int:
    """How many copies of a weapon two teams fighting at once can draw on.

    With an imported account, count copies at the simulated refinement (a planned signature counts as one). Without one, five-stars,
    weapon-banner four-stars, battle-pass and story weapons are single copies, everything else is plentiful."""
    from .weapons import owned_weapons, weapon_data
    if owned_weapons():
        return owned.copies_at_refinement().get(weapon, 1)
    try:
        d = weapon_data(weapon)
    except KeyError:
        return 1
    single = d['star'] >= 5 or d.get('class') in ('weapon_banner_4star', 'battle_pass', 'story_reward', 'signature')
    return 1 if single else 99


def single_copy_weapons(weapons) -> frozenset:
    """The weapons in a list that can't also be used by a second team at the same time."""
    return frozenset(w for w in weapons if weapon_copies_available(w) < 2)


def weapon_clashes(gear_a, gear_b) -> List[str]:
    """Weapons the two teams need more copies of than the account has."""
    names = [g.weapon for g in gear_a] + [g.weapon for g in gear_b]
    return sorted({w for w in names if names.count(w) > weapon_copies_available(w)})
