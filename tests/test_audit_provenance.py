"""Unit tests for gdu.audit provenance normalization, filtering, team scoping, and CLI."""
import json

import pytest

from gdu import audit as AU, cli


def test_classify_and_normalize_provenance_preserves_notes():
    sample = {
        'confidence': 'beta_datamine: Lv90 multipliers verified, timings pending',
        'nested': [
            {'confidence': 'verified_live'},
            {'confidence': 'assumed (meropide gives no frames)'},
            {'confidence': 'r5_inferred'},
            {'confidence': 'meropide'},
            {'confidence': 'no data used'},
        ],
    }
    normalized, changed = AU.normalize_provenance_data(sample)
    assert changed == 5
    assert normalized['confidence'] == 'beta_datamine'
    assert 'timings pending' in normalized['confidence_note']
    assert [row['confidence'] for row in normalized['nested']] == [
        'verified_live', 'assumed', 'inferred', 'community', 'reference',
    ]
    assert normalized['nested'][1]['confidence_note'] == 'assumed (meropide gives no frames)'
    # Idempotent on second pass.
    again, changed_again = AU.normalize_provenance_data(normalized)
    assert changed_again == 0 and again == normalized


def test_audit_data_team_scoping_filters_and_cli_json(capsys):
    full_beta = AU.audit_data(levels=['beta_datamine'])
    assert full_beta['invalid_levels'] == []
    assert full_beta['findings'] and all(r['confidence'] == 'beta_datamine' for r in full_beta['findings'])

    scoped = AU.audit_data(team=['Pingmo', 'Zhongli'])
    char_files = {r['file'] for r in scoped['findings'] if r['category'] == 'characters'}
    assert char_files <= {'characters/pingmo.json', 'characters/zhongli.json'}

    with pytest.raises(ValueError, match='Unknown confidence level'):
        AU.audit_data(levels=['bogus_level'])

    cli.main(['audit', '--team', 'Odette,Tsaritsa,Vesna,Vody', '--beta', '--assumed', '--json'])
    payload = json.loads(capsys.readouterr().out)
    assert payload['invalid_levels'] == []
    assert all(r['confidence'] in ('beta_datamine', 'assumed') for r in payload['findings'])
