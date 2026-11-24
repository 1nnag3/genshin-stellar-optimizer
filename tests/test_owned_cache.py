"""The account-file cache in gdu.owned (_cached): read once per process by default, re-checked on every read after
watch() (the app), and invalidate() makes a write show at once either way. Also gdu.weapons.account_refined() follows the
owned weapons. conftest.py replaces owned.weapons() etc. with the example account, so these call _cached on a tmp_path
file. Each test sets the watch flag itself: importing app/engine.py (test_app_engine) turns it on for that process."""
import json
import os

import gdu.owned as O
import gdu.weapons as W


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


def test_account_refined_follows_owned_weapons(monkeypatch):
    # Wandering Evenstar's data is R1 (REFINEMENT_R1), so owning it at R3 scales its passive.
    monkeypatch.setattr(O, 'weapons', lambda: {'Wandering Evenstar': 1})
    low = W.account_refined()
    assert W.account_refined() is low   # built once per set of owned weapons
    monkeypatch.setattr(O, 'weapons', lambda: {'Wandering Evenstar': 3})
    high = W.account_refined()
    assert high is not low
    assert high['Wandering Evenstar']['em_to_atk'] > low['Wandering Evenstar']['em_to_atk']
