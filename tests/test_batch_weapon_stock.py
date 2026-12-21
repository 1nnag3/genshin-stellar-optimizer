"""Exercise account batch screens on synthetic rosters and weapon stock without writing results."""
from dataclasses import replace
from pathlib import Path

import pytest

from gdu import owned


@pytest.fixture
def batches(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / 'scripts'))
    import best_team_by_gold as search
    import mizuki_ssw

    roster = {'Tsaritsa': (2, True), 'Odette': (2, False), 'Qiqi': (2, False), 'Diona': (6, False),
              'Alyosha': (6, False), 'Mizuki': (0, False)}
    stock = {'Favonius Sword': 5, 'Favonius Lance': 5, 'The Stringless': 5, 'Silverdawn': 1, 'The Widsith': 5}
    monkeypatch.setattr(owned, 'characters', lambda: roster)
    monkeypatch.setattr(owned, 'weapons', lambda: stock)
    monkeypatch.setattr(owned, 'weapon_copies', lambda: {w: 2 if w == 'Favonius Sword' else 1 for w in stock})
    monkeypatch.setattr(owned, 'copies_at_refinement', lambda: dict.fromkeys(stock, 1))
    monkeypatch.delenv('BTBG_BUY', raising=False)
    monkeypatch.setattr(search, 'MODE', dict(account=True, tsaritsa_c6=False, roster=roster))
    ladder = search.L
    monkeypatch.setattr(ladder, 'SC', replace(ladder.SC, account=True))
    monkeypatch.setattr(ladder, 'options', search.account_options)
    monkeypatch.setattr(ladder, 'char_gold', search.account_cost)
    monkeypatch.setattr(ladder, 'legal', search.A.valeriy_allowed)
    monkeypatch.setattr(ladder, 'builds', lambda: {})
    monkeypatch.setattr(ladder, 'lower_priority', lambda: None)
    monkeypatch.setattr(mizuki_ssw, 'lower_priority', lambda: None)
    return search, mizuki_ssw


def test_account_batches_skip_unassignable_teams_only(batches, monkeypatch):
    search, mizuki = batches
    two_swords = (('Odette', 2, False), ('Qiqi', 2, False), ('Tsaritsa', 2, True))
    tsaritsa_team = (('Alyosha', 6, False), *two_swords)
    mizuki_team = (('Mizuki', 0, False), *two_swords)
    # An R5 and R1 sword cannot supply two R5 holders. Other teams at the same budget still screen.
    teams = search.all_teams('Tsaritsa', {0})[0]
    assert tsaritsa_team not in teams and not search.ok(tsaritsa_team, 'Tsaritsa')
    assert teams and all(search.L.quick(('Tsaritsa', m))[0] > 0 for m in teams)
    teams = list(mizuki.account_teams([0]))
    assert (0, mizuki_team) not in teams
    assert teams and all(mizuki.screen(('account', g, m))[2] > 0 for g, m in teams)

    monkeypatch.setattr(owned, 'copies_at_refinement', owned.weapon_copies)
    assert tsaritsa_team in search.all_teams('Tsaritsa', {0})[0]
    assert (0, mizuki_team) in list(mizuki.account_teams([0]))


def test_saved_weapon_does_not_take_another_members_only_option(batches, monkeypatch):
    search, _ = batches
    # The account owns Whitelake but plans to pull Odette without buying her signature.
    # CMC can borrow Whitelake. Odette's only option in this allocation is Favonius.
    roster = owned.characters()
    del roster['Odette']
    roster['CMC'] = (6, False)
    owned.weapons()['Whitelake Frostfeather'] = 1
    team = (('Alyosha', 6, False), ('CMC', 6, False), ('Odette', 0, False), ('Tsaritsa', 2, True))
    assert team in search.all_teams('Tsaritsa', {1})[1]
    saved = dict(weapon='Favonius Sword', artifact_set='NO', sands='er', goblet='atk_pct', circlet='cr', rolls={})
    monkeypatch.setattr(search.L, 'builds', lambda: {'CMC': saved})
    gear = search.L.start_gear('Tsaritsa', search.L.team_of(team))
    assert [g.weapon for g in gear[1:3]] == ['Whitelake Frostfeather', 'Favonius Sword']
