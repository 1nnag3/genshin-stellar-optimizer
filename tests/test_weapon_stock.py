"""Verify account weapon availability using synthetic GOOD imports and temporary account files."""
import json
from dataclasses import replace

import pytest

from gdu import account, inventory, optimizer, owned, translation
from gdu.evaluate import Gear
from gdu.owned import copies_at_refinement, weapon_copies, weapons
from gdu.rotation import BASELINE, Member, Plan


@pytest.fixture
def weapon_path(tmp_path, monkeypatch):
    path = tmp_path / 'owned_weapons.json'
    monkeypatch.setattr(owned, 'WEAPONS', path)
    monkeypatch.setattr(owned, '_cache', {})
    monkeypatch.setattr(owned, '_watching', True)
    monkeypatch.setattr(owned, 'weapons', weapons)
    monkeypatch.setattr(owned, 'weapon_copies', weapon_copies)
    monkeypatch.setattr(owned, 'copies_at_refinement', copies_at_refinement)
    return path


def _weapon(key, rank):
    return dict(key=key, level=90, refinement=rank)


def _swords(*ranks):
    return {'weapons': [_weapon('FavoniusSword', rank) for rank in ranks]}


def _team():
    members = [Member('Diona', 6), Member('Odette', 2), Member('Qiqi', 2), Member('Tsaritsa', 2, True)]
    plan = Plan([m.name for m in members], [], {m.name: 0 for m in members},
                tsaritsa_mode='honor', honor_pre=2, honor_tail=4)
    return optimizer.FightContext(members, plan, replace(BASELINE, account=True))


def test_mixed_ranks_do_not_duplicate_the_best_copy(weapon_path):
    snapshot = _swords(5, 1)
    snapshot['weapons'].extend([_weapon('TheStringless', 5), _weapon('TheFlute', 3)])
    weapon_path.write_text(json.dumps(owned.weapon_file(snapshot)), encoding='utf-8')
    assert owned.weapon_copies()['Favonius Sword'] == 2
    assert account.weapon_copies_available('Favonius Sword') == 1
    ctx = _team()
    seeds = optimizer.initial_gear(ctx)
    assert sorted(g.weapon for g in seeds[1:3]) == ['Favonius Sword', 'The Flute']
    gear = [Gear(weapon, 'NO') for weapon in ('The Stringless', 'Favonius Sword', 'Favonius Sword', 'Silverdawn')]
    assert account.weapon_clashes(gear[:2], gear[2:]) == ['Favonius Sword']
    with pytest.raises(ValueError, match='No legal weapon assignment'):
        optimizer.search_gear(ctx, gear, fixed_weapons=True, sweeps=0)
    with pytest.raises(ValueError, match='copies of Favonius Sword'):
        translation.freeze_theory(ctx, gear)
    optimizer.search_gear(ctx, gear, sweeps=0)
    assert sorted(g.weapon for g in gear[1:3]) == ['Favonius Sword', 'The Flute']

    snapshot['weapons'].append(_weapon('FavoniusSword', 5))
    weapon_path.write_text(json.dumps(owned.weapon_file(snapshot), indent=2), encoding='utf-8')
    assert owned.weapon_copies()['Favonius Sword'] == 3
    assert account.weapon_copies_available('Favonius Sword') == 2
    gear[1].weapon = 'Favonius Sword'
    gear[2].weapon = 'Favonius Sword'
    optimizer.search_gear(ctx, gear, fixed_weapons=True, sweeps=0)
    assert translation.freeze_theory(ctx, gear)


def test_mixed_ranks_without_an_alternative_cannot_seed_a_team(weapon_path):
    snapshot = _swords(5, 1)
    snapshot['weapons'].append(_weapon('TheStringless', 5))
    weapon_path.write_text(json.dumps(owned.weapon_file(snapshot)), encoding='utf-8')
    with pytest.raises(ValueError, match='No legal weapon assignment'):
        optimizer.initial_gear(_team())


def test_legacy_counts_require_matching_saved_evidence(weapon_path):
    old = {'Favonius Sword': dict(refinement=5, copies=3), 'The Flute': dict(refinement=1, copies=2)}
    weapon_path.write_text(json.dumps(old), encoding='utf-8')
    assert owned.weapon_copies() == {'Favonius Sword': 3, 'The Flute': 2}
    assert owned.copies_at_refinement() == {'Favonius Sword': 1, 'The Flute': 2}
    snapshot = weapon_path.with_name('equipped_good.json')
    for wrong in ['{', json.dumps(_swords(5, 5)), json.dumps(_swords(4, 4, 3))]:
        snapshot.write_text(wrong, encoding='utf-8')
        owned.invalidate()
        assert account.weapon_copies_available('Favonius Sword') == 1
    snapshot.write_text(json.dumps(_swords(1, 5, 5), indent=2), encoding='utf-8-sig')
    with owned.search_cache():
        assert account.weapon_copies_available('Favonius Sword') == 2
        snapshot.write_text(json.dumps(_swords(5, 5, 5)), encoding='utf-8')
        assert account.weapon_copies_available('Favonius Sword') == 2
    assert account.weapon_copies_available('Favonius Sword') == 3


def test_missing_account_checks_the_simulated_default_rank(weapon_path):
    ctx = _team()
    assert not owned.weapons()
    stock = {'weapons': [_weapon('BreezeborneRefrain', 1), _weapon('FavoniusSword', 1),
                         _weapon('ExaiphanesBlade', 5)]}
    assert owned.copies_from_good(stock, refinements={}) == {'Breezeborne Refrain': 1, 'Exaiphanes Blade': 1}
    gear = [Gear(weapon, 'NO') for weapon in ('The Stringless', 'Favonius Sword', 'The Flute', 'Silverdawn')]
    target = translation.freeze_theory(ctx, gear)
    pieces = [dict(id=m.name + slot, slotKey=slot, mainStatKey=main, level=20, rarity=5,
                   setKey='NoblesseOblige', substats=[])
              for m in ctx.members for slot, main in zip(inventory.SLOTS, ('hp', 'atk', 'atk_', 'atk_', 'critRate_'))]
    snapshot = dict(artifacts=pieces, weapons=[_weapon('TheStringless', 5), _weapon('TheFlute', 5),
                                              _weapon('FavoniusSword', 1)])
    assert translation.ArtifactInventory(snapshot).check([target]) == [
        'Favonius Sword needs 1 eligible copies, found 0']
    snapshot['weapons'][-1]['refinement'] = 5
    assert not translation.ArtifactInventory(snapshot).check([target])
