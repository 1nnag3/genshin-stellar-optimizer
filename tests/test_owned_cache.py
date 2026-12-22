"""The account-file cache in gdu.owned (_cached): read once per process by default, re-checked on every read after
watch() (the app), and invalidate() makes a write show at once either way. Also gdu.weapons.account_refined() follows the
owned weapons. conftest.py replaces owned.weapons() etc. with the example account, so these call _cached on a tmp_path
file. Each test sets the watch flag itself: importing app/engine.py (test_app_engine) turns it on for that process."""
import json
import os
from contextvars import Context

import pytest

import gdu.owned as O
import gdu.weapons as W
from gdu.account import OWNED, member_cost, member_options
from gdu.owned import characters as read_characters, talents as read_talents
from gdu.owned import weapon_copies as read_copies, weapons as read_weapons


def _read(path):
    return O._cached(path, lambda d: dict(d))


def _write(path, data, bump=0):
    path.write_text(json.dumps(data), encoding='utf-8')
    if bump:
        stamp = path.stat().st_mtime + bump
        os.utime(path, (stamp, stamp))  # a clearly different mtime, whatever the file system's resolution


def _start(monkeypatch, tmp_path, watching):
    monkeypatch.setattr(O, '_watching', watching)
    path = tmp_path / 'owned_weapons.json'
    _write(path, {'Favonius Sword': 1})
    O.invalidate()
    assert _read(path) == {'Favonius Sword': 1}
    return path


def test_invalidate_sees_a_write_at_once(monkeypatch, tmp_path):
    path = _start(monkeypatch, tmp_path, watching=False)
    _write(path, {'Favonius Sword': 3}, bump=5)
    O.invalidate()
    assert _read(path) == {'Favonius Sword': 3}


def test_not_watching_reads_once_and_skips_the_file_check(monkeypatch, tmp_path):
    path = _start(monkeypatch, tmp_path, watching=False)
    _write(path, {'Favonius Sword': 5}, bump=5)
    calls = []
    real_stat = type(path).stat
    monkeypatch.setattr(type(path), 'stat', lambda self, *a, **k: calls.append(self) or real_stat(self, *a, **k))
    for _ in range(100):
        assert _read(path) == {'Favonius Sword': 1}   # the copy read first; an outside edit isn't looked for
    assert calls == []


def test_watching_sees_an_outside_edit(monkeypatch, tmp_path):
    path = _start(monkeypatch, tmp_path, watching=True)
    _write(path, {'Favonius Sword': 5}, bump=5)
    assert _read(path) == {'Favonius Sword': 5}


def test_roster_changes_update_account_costs_until_a_study_overrides_it(monkeypatch, tmp_path):
    path = tmp_path / 'account.json'
    monkeypatch.setattr(O, 'ACCOUNT', path)
    monkeypatch.setattr(O, '_cache', {})
    monkeypatch.setattr(O, '_watching', True)
    monkeypatch.setattr(O, 'characters', read_characters)
    monkeypatch.setattr(OWNED, '_override', None)
    _write(path, {'Diona': {'cons': 2}})
    assert dict(OWNED) == {'Diona': (2, False)}
    assert member_options('Diona', 0) == [('Diona', 2, False, 0)]
    assert member_cost('Diona', 2, False) == 0

    _write(path, {'Diona': {'cons': 6}})
    O.invalidate()
    assert dict(OWNED) == {'Diona': (6, False)}
    assert member_options('Diona', 0) == [('Diona', 6, False, 0)]
    assert member_cost('Diona', 6, False) == 0

    assert OWNED.pop('Diona') == (6, False)
    assert not OWNED
    assert member_options('Diona', 0) == []
    assert O.characters() == {'Diona': (6, False)}


def test_account_refined_follows_owned_weapons(monkeypatch):
    # Wandering Evenstar's data is R1 (REFINEMENT_R1), so owning it at R3 scales its passive.
    monkeypatch.setattr(O, 'weapons', lambda: {'Wandering Evenstar': 1})
    low = W.account_refined()
    assert W.account_refined() is low   # built once per set of owned weapons
    monkeypatch.setattr(O, 'weapons', lambda: {'Wandering Evenstar': 3})
    high = W.account_refined()
    assert high is not low
    assert high['Wandering Evenstar']['em_to_atk'] > low['Wandering Evenstar']['em_to_atk']


@pytest.fixture
def watched_account(monkeypatch, tmp_path):
    monkeypatch.setattr(O, 'ACCOUNT', tmp_path / 'account.json')
    monkeypatch.setattr(O, 'WEAPONS', tmp_path / 'owned_weapons.json')
    monkeypatch.setattr(O, '_cache', {})
    monkeypatch.setattr(O, '_watching', True)
    monkeypatch.setattr(O, 'characters', read_characters)
    monkeypatch.setattr(O, 'talents', read_talents)
    monkeypatch.setattr(O, 'weapons', read_weapons)
    monkeypatch.setattr(O, 'weapon_copies', read_copies)
    _write(O.ACCOUNT, {'Diona': {'cons': 2, 'talents': {'skill': 8}}})
    _write(O.WEAPONS, {'Favonius Sword': {'refinement': 3, 'copies': 1}})


def test_search_cache_pins_watched_account_without_stat_calls(watched_account, monkeypatch):
    @O.search_cache()
    def read_search():
        return O.characters(), O.talents(), O.weapons(), O.weapon_copies()

    first = read_search()
    with O.search_cache():
        _write(O.ACCOUNT, {'Diona': {'cons': 5, 'talents': {'skill': 9}}}, bump=5)
        _write(O.WEAPONS, {'Favonius Sword': {'refinement': 4, 'copies': 2}}, bump=5)
        # Another session still watches both files while this search uses the older data.
        other = Context().run(read_search)
        assert other == ({'Diona': (5, False)}, {'Diona': {'skill': 9}}, {'Favonius Sword': 4}, {'Favonius Sword': 2})
        calls = []
        real_stat = type(O.ACCOUNT).stat
        monkeypatch.setattr(type(O.ACCOUNT), 'stat', lambda p, *a, **k: calls.append(p) or real_stat(p, *a, **k))
        for _ in range(10):
            assert read_search() == first
        assert calls == []
    assert read_search() == other
    assert O.ACCOUNT in calls and O.WEAPONS in calls


@pytest.mark.parametrize('source', ['ACCOUNT', 'WEAPONS'])
def test_search_cache_refreshes_engine_only_for_changed_files(watched_account, monkeypatch, source):
    from gdu import optimizer

    with O.search_cache():
        pass
    monkeypatch.setattr(optimizer, '_TEAMS', {'old': {}})
    monkeypatch.setattr(W, '_REFINED_CACHE', {'old': {}})
    with O.search_cache():
        assert 'old' in optimizer._TEAMS and 'old' in W._REFINED_CACHE
    _write(getattr(O, source), {}, bump=5)
    with O.search_cache():
        assert not optimizer._TEAMS and not W._REFINED_CACHE
        assert (O.talents() if source == 'ACCOUNT' else O.weapons()) == {}


def test_search_cache_restores_watching_after_error(watched_account):
    with pytest.raises(RuntimeError):
        with O.search_cache():
            _write(O.ACCOUNT, {'Diona': {'cons': 6}}, bump=5)
            raise RuntimeError('interrupted')
    assert O.characters() == {'Diona': (6, False)}
