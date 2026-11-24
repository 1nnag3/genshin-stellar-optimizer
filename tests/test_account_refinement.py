"""Owned weapons use the account's refinement in account mode (e.g. Jade Vista R1, Frostbreath R1); R5 data elsewhere."""
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'src')]

from gdu import owned  # noqa: E402
from gdu.weapons import account_effect, weapon_data  # noqa: E402


def test_account_uses_owned_r1(monkeypatch):
    monkeypatch.setattr(owned, 'weapons', lambda: {'Jade Vista': 1, 'Frostbreath': 1})
    acc = SimpleNamespace(account=True)
    jv = account_effect('Jade Vista', weapon_data('Jade Vista')['effect'], acc)
    assert jv['same_em'] == 64 and jv['other_atk_pct'] == 0.12 and jv['jade_vista']
    fb = account_effect('Frostbreath', weapon_data('Frostbreath')['effect'], acc)
    assert fb['self_reaction_atk_pct'] == 0.20 and fb['others_energy'] == 6 and fb['energy_icd'] == 16.0


def test_main_rankings_keep_r5(monkeypatch):
    monkeypatch.setattr(owned, 'weapons', lambda: {'Jade Vista': 1, 'Frostbreath': 1})
    main = SimpleNamespace(account=False)
    assert account_effect('Jade Vista', weapon_data('Jade Vista')['effect'], main)['same_em'] == 128
    assert account_effect('Frostbreath', weapon_data('Frostbreath')['effect'], None)['others_energy'] == 12


def test_data_not_mutated(monkeypatch):
    monkeypatch.setattr(owned, 'weapons', lambda: {'Jade Vista': 1})
    account_effect('Jade Vista', weapon_data('Jade Vista')['effect'], SimpleNamespace(account=True))
    assert weapon_data('Jade Vista')['effect']['same_em'] == 128
