"""GOOD (Genshin Optimizer) import: characters and weapons become the account the engine uses."""
import sys
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'src')]

from gdu import owned, weapons as W  # noqa: E402
from gdu.rotation import BASELINE  # noqa: E402

GOOD = {'format': 'GOOD', 'version': 3, 'source': 'test',
        'characters': [{'key': 'Sandrone', 'constellation': 1, 'level': 90}, {'key': 'YaeMiko', 'constellation': 0},
                       {'key': 'TravelerCryo', 'constellation': 6}, {'key': 'KamisatoAyaka', 'constellation': 6}],
        'weapons': [{'key': 'ATeaspoonOfTranscendence', 'refinement': 1}, {'key': 'JadeVista', 'refinement': 1},
                    {'key': 'JadeVista', 'refinement': 3}, {'key': 'SkywardPride', 'refinement': 2},
                    {'key': 'MistsplitterReforged', 'refinement': 1}, {'key': 'SomethingUnknown', 'refinement': 5}],
        'artifacts': []}


def test_characters_and_signatures():
    chars, wpn, missing = owned.from_good(GOOD)
    assert chars['Sandrone'] == {'cons': 1, 'signature': True}
    assert chars['Yae'] == {'cons': 0, 'signature': False} and chars['CMC']['cons'] == 6
    assert 'Vesna' in missing and 'KamisatoAyaka' not in chars


def test_tsaritsa_imports_from_her_good_key():
    """Genshin Optimizer and Irminsul export Tsaritsa as 'Anastasya'."""
    chars, _, missing = owned.from_good(dict(GOOD, characters=[{'key': 'Anastasya', 'constellation': 1, 'level': 90}]))
    assert chars['Tsaritsa']['cons'] == 1 and 'Tsaritsa' not in missing


def test_weapons_take_the_highest_refinement_and_skip_unknown():
    _, wpn, _ = owned.from_good(GOOD)
    assert wpn['Jade Vista'] == 3 and wpn['Skyward Pride'] == 2 and 'SomethingUnknown' not in wpn


def test_owned_weapons_drive_the_account_pool_and_refinement(monkeypatch):
    _, wpn, _ = owned.from_good(GOOD)
    monkeypatch.setattr(owned, 'weapons', lambda: dict(wpn))
    sc = replace(BASELINE, account=True)
    danica = W.account_weapons('Danica', False, sc)
    assert 'Skyward Pride' in danica and "Wolf's Gravestone" not in danica      # owned / not owned five-stars
    assert 'Mistsplitter Reforged' in W.account_weapons('Odette', False, sc)
    jv = W.account_effect('Jade Vista', W.weapon_data('Jade Vista')['effect'], sc)
    assert jv['same_em'] == 96 and abs(jv['other_atk_pct'] - 0.18) < 1e-12     # R3 = 1.5 x R1
    fb = W.account_effect('Frostbreath', W.weapon_data('Frostbreath')['effect'], sc)
    assert fb['others_energy'] == 12                                             # not owned: data (R5) values


def test_copies_and_weapon_file():
    good = dict(GOOD, weapons=GOOD['weapons'] + [{'key': 'FavoniusSword', 'refinement': 5}, {'key': 'FavoniusSword', 'refinement': 2}])
    assert owned.copies_from_good(good)['Favonius Sword'] == 2 and owned.copies_from_good(good)['Jade Vista'] == 2
    f = owned.weapon_file(good)
    assert f['Favonius Sword'] == {'refinement': 5, 'copies': 2, 'copies_at_refinement': 1}
    assert f['Skyward Pride'] == {'refinement': 2, 'copies': 1}


def test_two_teams_need_enough_copies(monkeypatch):
    from gdu import account
    from gdu.evaluate import Gear
    monkeypatch.setattr(owned, 'weapons', lambda: {'Favonius Sword': 5, 'Skyward Pride': 1})
    monkeypatch.setattr(owned, 'weapon_copies', lambda: {'Favonius Sword': 2, 'Skyward Pride': 1})
    assert account.single_copy_weapons(['Favonius Sword', 'Skyward Pride']) == {'Skyward Pride'}
    a, b = [Gear('Favonius Sword', 'NO', 'atk_pct', 'atk_pct', 'cr', {})], [Gear('Favonius Sword', 'NO', 'atk_pct', 'atk_pct', 'cr', {})]
    assert account.weapon_clashes(a, b) == []
    monkeypatch.setattr(owned, 'weapon_copies', lambda: {'Favonius Sword': 1})
    assert account.weapon_clashes(a, b) == ['Favonius Sword']


def test_owned_refinement_scales_five_stars_and_unowned_weapons_are_unavailable(monkeypatch):
    monkeypatch.setattr(owned, 'weapons', lambda: {"Starcaller's Watch": 2, 'Favonius Codex': 5})
    sc = replace(BASELINE, account=True)
    star = W.account_effect("Starcaller's Watch", W.weapon_data("Starcaller's Watch")['effect'], sc)
    assert abs(star['em'] / W.weapon_data("Starcaller's Watch")['effect']['em'] - 1.25) < 1e-9     # R2 = 1.25 x R1
    pool = W.account_weapons('Yae', False, sc)
    assert pool == ['Favonius Codex', "Starcaller's Watch"] or set(pool) == {'Favonius Codex', "Starcaller's Watch"}
    assert 'The Widsith' not in pool                                                              # not owned


def test_breezeborne_party_bonus_uses_owned_refinement(monkeypatch):
    import numpy as np

    from gdu.evaluate import TeamEval
    from gdu.optimizer import FightContext, initial_gear
    from gdu.rotation import Member, mitya_plan

    bow = 'Breezeborne Refrain'
    inventory = {bow: 1, 'The Widsith': 5, 'Thrilling Tales of Dragon Slayers': 5, 'Favonius Sword': 5}
    monkeypatch.setattr(owned, 'weapons', lambda: inventory)
    scenario = replace(BASELINE, account=True, owned_talents=False)
    members = [Member('Diona', 6), Member('Mitya', 2), Member('Sucrose', 6), Member('Valeriy', 6)]
    fight = FightContext(members, mitya_plan(members), scenario)
    gear = initial_gear(fight)
    gear[0] = replace(gear[0], weapon=bow)
    timeline = fight.ev(gear).tl
    active = W.breezeborne_mask(timeline, 0, W.weapon_data(bow)['effect'])
    assert active.any()
    rank_one, _ = TeamEval(timeline, scenario).stat_arrays(gear)

    inventory[bow] = 5
    rank_five, _ = TeamEval(timeline, scenario).stat_arrays(gear)

    np.testing.assert_allclose(rank_five['Mitya']['stellar'] - rank_one['Mitya']['stellar'], .24 * active)


def test_talent_levels_scale_multipliers_and_c3_adds_three():
    from gdu.data import TALENT_SCALE, character, talent, talent_ratio
    odette = character('Odette')
    assert talent_ratio(odette, 'burst', 2, None) == 1.0                                    # generic: level 10
    assert abs(talent_ratio(odette, 'burst', 2, {'burst': 6}) - TALENT_SCALE[6] / TALENT_SCALE[10]) < 1e-12
    assert abs(talent_ratio(odette, 'burst', 5, {'burst': 6}) - TALENT_SCALE[9] / TALENT_SCALE[10]) < 1e-12   # C5: +3
    assert talent(odette, 'final', 2, {'burst': 10}) == odette['talents_lv10']['final']


def test_account_mode_uses_owned_talents_only_for_owned_characters(monkeypatch):
    from gdu.rotation import Member, Simulator, default_plan
    monkeypatch.setattr(owned, 'talents', lambda: {'Odette': {'na': 1, 'skill': 10, 'burst': 6}})
    ms = [Member('Odette', 2), Member('Sandrone', 0, True), Member('Vody', 2, True), Member('Yae', 1)]
    acc = Simulator(ms, default_plan(ms), replace(BASELINE, account=True))
    gen = Simulator(ms, default_plan(ms), BASELINE)
    off = Simulator(ms, default_plan(ms), replace(BASELINE, account=True, owned_talents=False))
    assert acc.talent_levels('Odette') == {'na': 1, 'skill': 10, 'burst': 6} and acc.talent_levels('Yae') is None
    assert gen.talent_levels('Odette') is None and off.talent_levels('Odette') is None


def test_unbuilt_characters_are_assumed_levelled():
    good = {'characters': [{'key': 'Alyosha', 'constellation': 6, 'level': 20, 'talent': {'auto': 1, 'skill': 1, 'burst': 1}},
                           {'key': 'Odette', 'constellation': 2, 'level': 90, 'talent': {'auto': 1, 'skill': 10, 'burst': 6}}],
            'weapons': []}
    chars, _, _ = owned.from_good(good)
    assert 'talents' not in chars['Alyosha'] and chars['Odette']['talents'] == {'na': 1, 'skill': 10, 'burst': 6}
