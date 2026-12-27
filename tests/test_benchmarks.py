"""Tests for gdu.benchmarks and snapshot importer: dummy, Dire clears, diffing, lookup, and CLI."""
import json
import sys
from pathlib import Path

import pytest

from gdu import benchmarks as B, calibration as K, cli, constants, stygian

ROOT = Path(__file__).resolve().parents[1]


def test_pinned_snapshot_has_full_character_and_weapon_coverage():
    meta = B.load_dummy_meta()
    runs = B.load_dummy_runs()
    assert len(runs) == meta['total_runs'] == 146
    assert meta['confidence'] == 'community'
    assert len(meta['smoke_ids']) == 7

    wmap = B.weapon_lookup()
    seen_ids = set()
    for run in runs:
        assert run['id'] not in seen_ids
        seen_ids.add(run['id'])
        assert len(run['slots']) == 4
        assert run['dps'] > 0
        for ch, cons, wp, ref, lv in run['slots']:
            cn = B.canonical_character(ch)
            assert cn in constants.ELEMENT, f'Unknown character {ch!r} -> {cn!r}'
            assert B.norm_name(wp) in wmap, f'Unknown weapon {wp!r}'
            assert 0 <= int(cons) <= 6
            assert 1 <= int(ref) <= 5
            assert int(lv) >= 1

    smoke_runs = B.load_dummy_runs(smoke=True)
    assert [r['id'] for r in smoke_runs] == meta['smoke_ids']
    assert all(B.is_clean_run(r) for r in smoke_runs)


def test_filtering_and_lunar_archetype_classification():
    clean = B.load_dummy_runs(clean_only=True)
    assert len(clean) == 70
    assert all(not r['red'] and not r['overlevel'] for r in clean)

    c0_clean = B.load_dummy_runs(slices=['c0'], clean_only=True)
    assert len(c0_clean) == 55

    # Comma-separated filter strings inside lists work (matching CLI action='append').
    both = B.load_dummy_runs(carries=['Vesna,Tsaritsa'], clean_only=True)
    assert both
    assert {B.run_characters(r)[0] for r in both} == {'Vesna', 'Tsaritsa'}

    # Columbina teams split cleanly into Lunar-Bloom, Lunar-Charged, and Lunar-Crystallize.
    assert B.classify_archetype(['Flins', 'Ineffa', 'Columbina', 'Sucrose'], 'Flins') == 'Lunar-Charged'
    assert B.classify_archetype(['Zibai', 'Linnea', 'Columbina', 'Illuga'], 'Zibai') == 'Lunar-Crystallize'
    assert B.classify_archetype(['Nefer', 'Lauma', 'Columbina', 'Nilou'], 'Nefer') == 'Lunar-Bloom'
    assert B.classify_archetype(['Vesna', 'Odette', 'Vody', 'Faruzan'], 'Vesna') == 'Stellar-Swirl'

    lc = B.load_dummy_runs(archetypes=['Lunar-Charged'])
    lx = B.load_dummy_runs(archetypes=['Lunar-Crystallize'])
    lb = B.load_dummy_runs(archetypes=['Lunar-Bloom'])
    assert len(lc) == 6
    assert len(lx) == 14
    assert len(lb) == 7


def test_spearman_summarize_diff_and_write_results(tmp_path):
    assert B.spearman_rho([1, 2, 3, 4], [10, 20, 30, 40]) == pytest.approx(1.0)
    assert B.spearman_rho([1, 2, 3, 4], [40, 30, 20, 10]) == pytest.approx(-1.0)
    assert B.spearman_rho([1, 2], [2, 3]) is None

    baseline = [
        {
            'id': 'r1', 'slice': 'c0', 'slot1': 'Vesna', 'archetype': 'Stellar-Swirl', 'coverage': 'hand_only',
            'red': False, 'overlevel': False, 'real_dps': 200000, 'model_dps': 180000.0,
            'model_dps_lv110': 179000.0, 'real_over_model': 1.1111, 'real_over_model_lv110': 1.1173,
            'team_label': 'Vesna team', 'gear': [], 'error': None,
        },
        {
            'id': 'r2', 'slice': 'c0', 'slot1': 'Mavuika', 'archetype': 'Overload', 'coverage': 'mixed',
            'red': False, 'overlevel': False, 'real_dps': 180000, 'model_dps': 100000.0,
            'model_dps_lv110': 97500.0, 'real_over_model': 1.8000, 'real_over_model_lv110': 1.8462,
            'team_label': 'Mavuika team', 'gear': [], 'error': None,
        },
        {
            'id': 'r3', 'slice': 'best_all', 'slot1': 'Durin', 'archetype': 'Melt', 'coverage': 'scripted_only',
            'red': True, 'overlevel': True, 'real_dps': 300000, 'model_dps': None,
            'model_dps_lv110': None, 'real_over_model': None, 'real_over_model_lv110': None,
            'team_label': 'Durin team', 'gear': [], 'error': 'RuntimeError: boom',
        },
    ]
    current = [
        dict(baseline[0], model_dps=170000.0, real_over_model=1.1765),
        dict(baseline[1], model_dps=130000.0, real_over_model=1.3846),
        dict(baseline[2], model_dps=200000.0, model_dps_lv110=195000.0, real_over_model=1.5000, real_over_model_lv110=1.5385, error=None),
    ]

    summary = B.summarize(current)
    assert summary['cohorts']['all']['succeeded'] == 3
    assert summary['cohorts']['clean_lv90_green']['succeeded'] == 2
    assert 'Stellar-Swirl' in summary['by_archetype']
    assert 'Vesna' in summary['by_carry']

    diff = B.diff_results(current, baseline)
    assert diff['shared_runs'] == 3
    assert len(diff['unblocked']) == 1
    assert diff['unblocked'][0]['id'] == 'r3'
    assert diff['improved_count'] == 1
    assert diff['regressed_count'] == 1
    assert diff['top_gains'][0]['id'] == 'r2'
    assert diff['top_drops'][0]['id'] == 'r1'

    out_json, out_csv = B.write_results(current, tmp_path)
    assert out_json.is_file()
    assert out_csv.is_file()
    assert len(B.load_comparison(out_json)) == 3


def test_lookup_team_and_calibration_reference():
    ref = K.stygian_dummy_reference('Stellar-Swirl')
    assert ref is not None
    assert ref['median_real_over_model'] == pytest.approx(1.08)
    assert K.stygian_dummy_reference('Nonexistent') is None

    # Exact 4-character match (Vesna C0 / Odette C0 / Vody C0 / Faruzan C6)
    hit = B.lookup_team(
        [('Vesna', 0, True), ('Odette', 0, False), ('Vody', 0, False), ('Faruzan', 6, False)],
        model_dps=210000.0,
    )
    assert hit['archetype'] == 'Stellar-Swirl'
    assert hit['same_team_count'] > 0
    assert hit['clean_same_team_count'] > 0
    assert hit['exact_cons_count'] > 0
    assert hit['clean_real_over_model'] is not None
    assert hit['matches'][0]['exact_cons'] is True

    # Non-matching 4-char team still surfaces clean carry peers + archetype reference.
    miss = B.lookup_team(['Vesna', 'Odette', 'Qiqi', 'Beidou'], model_dps=150000.0)
    assert miss['same_team_count'] == 0
    assert len(miss['carry_peers']) > 0
    assert miss['archetype_reference']['archetype'] == 'Stellar-Swirl'


def test_evaluate_run_and_cli_bench_and_check_bench(tmp_path, monkeypatch, capsys):
    from gdu import planner

    smoke = B.load_dummy_runs(smoke=True)
    one = smoke[0]
    res = B.evaluate_run(one, include_teams_sim=False)
    assert res['error'] is None
    assert res['model_dps'] > 50000.0
    assert res['model_dps_lv110'] <= res['model_dps']
    assert res['real_over_model'] > 0.5
    assert len(res['gear']) == 4

    # Reuse the real evaluated result to exercise CLI bench, output writing, resume, and diff quickly.
    monkeypatch.setattr(B, 'evaluate_run', lambda run, include_teams_sim=True: dict(res, id=run['id']))
    out_dir = tmp_path / 'bench_out'
    cli.main([
        'bench',
        '--id', one['id'][:8],
        '--workers', '1',
        '--no-teams-sim',
        '--out', str(out_dir),
        '--json',
    ])
    payload = json.loads(capsys.readouterr().out)
    assert payload['count'] == 1
    assert payload['summary']['cohorts']['all']['succeeded'] == 1
    assert (out_dir / 'comparison.json').is_file()
    assert (out_dir / 'comparison.csv').is_file()

    # Diff against the just-written baseline works in text mode and stays ASCII-safe.
    shifted = dict(res, model_dps=round(res['model_dps'] * 1.05, 1), real_over_model=round(res['real_dps'] / (res['model_dps'] * 1.05), 4))
    monkeypatch.setattr(B, 'evaluate_run', lambda run, include_teams_sim=True: dict(shifted, id=run['id']))
    cli.main([
        'bench',
        '--id', one['id'][:8],
        '--workers', '1',
        '--no-teams-sim',
        '--diff', str(out_dir / 'comparison.json'),
        '--quiet',
    ])
    text = capsys.readouterr().out
    assert 'Benchmark summary (stygian.moe DPS Dummy):' in text
    assert 'Diff vs ' in text
    assert 'Top gains:' in text
    text.encode('ascii')

    # gdu check --bench attaches display-only public reference without altering model DPS.
    monkeypatch.setattr(planner, 'my_builds', lambda: {})
    monkeypatch.setattr(planner, 'library', lambda: {'teams': {}})
    members = [['Faruzan', 6, False], ['Odette', 0, False], ['Vesna', 0, True], ['Vody', 0, False]]
    cached_build, cached_src = planner.find_build_generic(members)
    monkeypatch.setattr(planner, 'find_build_generic', lambda _m: (dict(cached_build), cached_src))

    cli.main(['check', 'Faruzan:6:0,Odette:0:0,Vesna:0:1,Vody:0:0', '--mode', 'generic', '--standard', '--json'])
    without_bench = json.loads(capsys.readouterr().out)
    cli.main(['check', 'Faruzan:6:0,Odette:0:0,Vesna:0:1,Vody:0:0', '--mode', 'generic', '--standard', '--bench', '--json'])
    with_bench = json.loads(capsys.readouterr().out)
    assert with_bench['dps'] == pytest.approx(without_bench['dps'])
    assert with_bench['benchmark']['same_team_count'] > 0
    assert 'display-only' in with_bench['benchmark']['note'].lower()

    # Verify text output is ASCII-safe.
    cli.main(['check', 'Faruzan:6:0,Odette:0:0,Vesna:0:1,Vody:0:0', '--mode', 'generic', '--standard', '--bench'])
    check_text = capsys.readouterr().out
    assert 'Public reference (stygian_moe_dummy' in check_text
    assert 'Dire clears (stygian.moe):' in check_text
    check_text.encode('ascii')


def test_pinned_clears_snapshot_and_filtering():
    meta = B.load_clear_meta()
    groups = B.load_clear_runs()
    assert len(groups) == meta['total_runs'] == 40
    assert meta['confidence'] == 'community'
    assert len(meta['smoke_ids']) == 5

    seen = set()
    for g in groups:
        assert g['id'] not in seen
        seen.add(g['id'])
        assert g['boss'] in stygian.BOSSES
        assert g['clears'] >= 1
        assert g['best_s'] > 0 and g['median_s'] >= g['best_s']
        assert len(g['members']) == 4
        for name, cons, sig in g['members']:
            assert B.canonical_character(name) in constants.ELEMENT
            assert 0 <= int(cons) <= 6
            assert isinstance(sig, bool)

    smoke = B.load_clear_runs(smoke=True)
    assert [g['id'] for g in smoke] == meta['smoke_ids']
    assert len({g['boss'] for g in smoke}) == 5
    wb = B.load_clear_runs(bosses=['Wavebinder,Lion'])
    assert wb and {g['boss'] for g in wb} == {'Wavebinder', 'Lion'}


def test_clears_summarize_diff_evaluate_and_cli(tmp_path, monkeypatch, capsys):
    baseline = [
        {
            'id': 'g1', 'boss': 'Wavebinder', 'family': 'Sandrone', 'carry': 'Sandrone', 'clears': 3,
            'best_s': 102.0, 'median_s': 108.0, 'team_label': 'Team 1', 'model_dps': 300000.0,
            'model_s': 115.0, 'hp_share': 1.0, 'cleared': True, 'best_over_model': 0.887,
            'median_over_model': 0.9391, 'gear': [], 'error': None,
        },
        {
            'id': 'g2', 'boss': 'Guardian', 'family': 'Vesna', 'carry': 'Vesna', 'clears': 4,
            'best_s': 116.0, 'median_s': 118.0, 'team_label': 'Team 2', 'model_dps': 200000.0,
            'model_s': None, 'hp_share': 0.92, 'cleared': False, 'best_over_model': None,
            'median_over_model': None, 'gear': [], 'error': None,
        },
    ]
    current = [
        dict(baseline[0], model_s=105.0, best_over_model=round(102.0 / 105.0, 4)),
        dict(baseline[1], model_s=118.0, hp_share=1.0, cleared=True, best_over_model=round(116.0 / 118.0, 4), median_over_model=1.0),
    ]
    summary = B.summarize_clears(current)
    assert summary['overall']['cleared'] == 2
    assert summary['overall']['clear_rate_pct'] == 100.0
    assert 'Wavebinder' in summary['by_boss']

    diff = B.diff_clears(current, baseline)
    assert len(diff['newly_cleared']) == 1
    assert diff['newly_cleared'][0]['id'] == 'g2'
    assert diff['faster_count'] == 1
    assert diff['top_faster'][0]['id'] == 'g1'

    # One real end-to-end Dire clear evaluation + CLI bench --target clears + diff.
    one = B.load_clear_runs(smoke=True)[0]
    res = B.evaluate_clear(one)
    assert res['error'] is None
    assert res['model_dps'] > 50000.0
    assert 0.0 < res['hp_share'] <= 1.0

    monkeypatch.setattr(B, 'evaluate_clear', lambda g: dict(res, id=g['id']))
    out_dir = tmp_path / 'clears_out'
    cli.main(['bench', '--target', 'clears', '--id', one['id'], '--workers', '1', '--out', str(out_dir), '--json'])
    payload = json.loads(capsys.readouterr().out)
    assert payload['target'] == 'clears'
    assert payload['count'] == 1
    assert (out_dir / 'comparison.json').is_file()
    assert (out_dir / 'comparison.csv').is_file()

    cli.main([
        'bench', '--target', 'clears', '--id', one['id'], '--workers', '1',
        '--diff', str(out_dir / 'comparison.json'), '--quiet',
    ])
    out_text = capsys.readouterr().out
    assert 'Benchmark summary (stygian.moe Dire Clears):' in out_text
    assert 'Diff vs ' in out_text
    out_text.encode('ascii')


def test_import_benchmark_snapshot_script(tmp_path):
    sys.path.insert(0, str(ROOT / 'scripts'))
    import import_benchmark_snapshot as IMP

    # Dummy import: deduplicates by ID, merges slices, validates weapons/chars, writes atomically.
    sample_dummy = B.load_dummy_runs(smoke=True)[:2]
    dup = dict(sample_dummy[0], slice='best_c2')
    src_dummy = tmp_path / 'incoming_dummy.jsonl'
    src_dummy.write_text(''.join(json.dumps(r) + '\n' for r in [sample_dummy[0], dup, sample_dummy[1]]), encoding='utf-8')
    out_dummy = tmp_path / 'pinned_dummy.jsonl'
    meta_dummy = tmp_path / 'pinned_dummy.meta.json'

    dry = IMP.import_snapshot('dummy', IMP.load_raw_records(src_dummy), out_file=out_dummy, meta_file=meta_dummy, write=False)
    assert dry['written'] is False
    assert dry['errors'] == []
    assert dry['diff']['incoming'] == 2
    assert not out_dummy.exists()

    written = IMP.import_snapshot(
        'dummy', IMP.load_raw_records(src_dummy), out_file=out_dummy, meta_file=meta_dummy, retrieved='2026-12-27', write=True
    )
    assert written['written'] is True
    saved = B.load_dummy_runs(out_dummy)
    assert len(saved) == 2
    assert set(B.run_slices(saved[0])) == {'c0', 'best_c2'}
    assert json.loads(meta_dummy.read_text(encoding='utf-8'))['retrieved'] == '2026-12-27'

    # Validation rejects unknown characters/weapons when writing.
    bad_dummy = [dict(sample_dummy[0], slots=[['NotARealChar', 0, 'Favonius Sword', 5, 90]] * 4)]
    with pytest.raises(ValueError, match='validation error'):
        IMP.import_snapshot('dummy', bad_dummy, out_file=out_dummy, meta_file=meta_dummy, write=True)

    # Clears import works end-to-end as well.
    sample_clears = B.load_clear_runs(smoke=True)[:2]
    out_clears = tmp_path / 'pinned_clears.jsonl'
    meta_clears = tmp_path / 'pinned_clears.meta.json'
    res_cl = IMP.import_snapshot('clears', sample_clears, out_file=out_clears, meta_file=meta_clears, retrieved='2026-12-27', write=True)
    assert res_cl['errors'] == []
    assert len(B.load_clear_runs(out_clears)) == 2
