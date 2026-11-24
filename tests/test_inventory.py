"""The inventory artifact optimizer's building blocks, weapon copies inside one team, and Generic gold."""
from dataclasses import replace

from gdu import inventory as INV
from gdu import owned
from gdu.characters import char_gold
from gdu.evaluate import Gear
from gdu.optimizer import weapon_room
from gdu.rotation import BASELINE


def piece(pid, slot, set_good, main, **stats):
    return INV.Piece(pid, slot, set_good, INV.SET_KEYS.get(INV.norm(set_good)), main, tuple(sorted(stats.items())), '', 20)


def test_gear_for_adds_two_and_four_piece_sets():
    ps = [piece('a', 'flower', 'DisenchantmentInDeepShadow', 'hp_flat', hp_flat=4780, cr=.1),
          piece('b', 'plume', 'DisenchantmentInDeepShadow', 'flat', flat=311),
          piece('c', 'sands', 'DisenchantmentInDeepShadow', 'atk_pct', atk_pct=.466),
          piece('d', 'goblet', 'DisenchantmentInDeepShadow', 'cryo', cryo=.466),
          piece('e', 'circlet', 'GildedDreams', 'cd', cd=.622)]
    g = INV.gear_for('Favonius Sword', ps)
    assert g.artifact_set == 'DDS' and abs(g.artifact_stats['atk_pct'] - (.466 + .18)) < 1e-9
    assert g.artifact_stats['cr'] == .1 and g.sands == 'atk_pct' and g.circlet == 'cd'


def test_candidates_respect_allowed_sets_and_weights():
    pool = [piece(f'{s}{i}', s, 'DisenchantmentInDeepShadow' if i else 'ScarletProof', 'atk_pct', atk_pct=.1 + i * .01, cr=.05 * (1 - i))
            for s in INV.SLOTS for i in (0, 1)]
    w = {'atk_pct': 1., 'cr': 1.}
    cands = INV.candidates(pool, w, sets=['DDS'])
    assert cands and all(len(c) == 5 for c in cands)
    from collections import Counter
    for c in cands:                                      # Scarlet Proof is not an allowed 4-piece here
        assert Counter(p.set_key for p in c)['SP'] < 4


def test_weapon_copies_inside_one_team(monkeypatch):
    acc = replace(BASELINE, account=True)
    gear = [Gear('Favonius Sword', 'NO'), Gear('Favonius Warbow', 'NO')]
    monkeypatch.setattr(owned, 'weapons', lambda: {'Favonius Sword': 5})
    monkeypatch.setattr(owned, 'weapon_copies', lambda: {'Favonius Sword': 2})
    assert weapon_room('Favonius Sword', gear, 1, acc)             # a second copy is owned
    monkeypatch.setattr(owned, 'weapon_copies', lambda: {'Favonius Sword': 1})
    assert not weapon_room('Favonius Sword', gear, 1, acc)
    assert weapon_room('Favonius Sword', gear, 1, BASELINE)        # Generic: plentiful four-stars may repeat


def test_generic_gold_counts_sucrose_as_free():
    assert char_gold('Sucrose', 6, False) == 0 and char_gold('Tsaritsa', 0, True) == 2 and char_gold('Odette', 2, False) == 3
