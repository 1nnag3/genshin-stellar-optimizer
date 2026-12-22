"""Data-integrity, weapon-coverage, and deep-optimizer sanity checks."""
import json
from pathlib import Path

import pytest

from gdu.characters import Allocation
from gdu.optimizer import FightContext, _result, alt_gear_seeds, refine
from gdu.rotation import BASELINE, Member, default_plan

ROOT = Path(__file__).resolve().parents[1]
VALID_ELEMENTS = {'cryo', 'electro', 'anemo', 'hydro', 'pyro', 'geo', 'dendro'}
VALID_WEAPONS = {'sword', 'claymore', 'polearm', 'bow', 'catalyst'}
STATIC_WEAPON_KEYS = {
    'atk_pct', 'cr', 'cd', 'hp_pct', 'em', 'er', 'elemental', 'common_dmg',
    'favonius', 'sacrificial', 'jade_vista', 'other_atk_pct', 'same_em', 'healing_bonus',
}


def test_character_jsons_valid():
    from gdu.constants import ELEMENT
    from gdu.data import CHARACTERS

    files = sorted((ROOT / 'data/unified/characters').glob('*.json'))
    assert files
    stems = {path.stem for path in files}
    assert set(CHARACTERS) == stems
    assert {name.lower().replace(' ', '_') for name in ELEMENT} == stems
    for path in files:
        data = json.loads(path.read_text(encoding='utf-8'))
        assert data.get('element') in VALID_ELEMENTS, path.name
        assert data.get('weapon_type') in VALID_WEAPONS, path.name
        assert data['base']['atk'] > 0, path.name
        assert data['energy_cost'] >= 0, path.name
        assert data.get('source'), f'{path.name} missing source'
        assert data.get('confidence'), f'{path.name} missing confidence'


def test_weapons_json_valid_and_handled():
    data = json.loads((ROOT / 'data/unified/weapons/weapons.json').read_text(encoding='utf-8'))
    weapons_src = (ROOT / 'src/gdu/weapons.py').read_text(encoding='utf-8')
    eval_src = (ROOT / 'src/gdu/evaluate.py').read_text(encoding='utf-8')
    combined = weapons_src + '\n' + eval_src

    entries = [(name, w) for name, w in data['signature_weapons'].items()]
    extra = [w for file in ('five_stars.json', 'four_stars.json', 'low_stars.json')
             for w in json.loads((ROOT / 'data/unified/weapons' / file).read_text(encoding='utf-8'))['alternatives']]
    entries += [(w['name'], w) for w in (*data['alternatives'], *extra)]
    assert entries
    for name, w in entries:
        assert w.get('type') in VALID_WEAPONS, name
        assert w.get('star') in (1, 2, 3, 4, 5), name
        assert w.get('base', 0) > 0, name
        assert isinstance(w.get('sub'), list) and len(w['sub']) == 2, name
        assert w.get('source') or w.get('confidence'), f'{name} missing source/confidence provenance'
        effect = w.get('effect', {})
        if effect and not set(effect).issubset(STATIC_WEAPON_KEYS):
            assert name in combined, f'{name} has dynamic effect keys {sorted(effect)} not handled in weapons.py/evaluate.py'


def test_lunar_cmc_matches_unified_cmc_data():
    cmc = json.loads((ROOT / 'data/unified/characters/cmc.json').read_text(encoding='utf-8'))
    lcm = json.loads((ROOT / 'data/lunar/cmc_in_lunar.json').read_text(encoding='utf-8'))
    assert lcm['base']['atk'] == cmc['base']['atk']
    assert lcm['base']['hp'] == cmc['base']['hp']
    assert lcm['c2_active_em'] == cmc['constellations']['c2_em_initial']
    assert lcm['c2_active_em_radiance'] == cmc['constellations']['c2_em_after_stellar']
    assert lcm['polestar_s'] == BASELINE.field_duration
    assert lcm['polestar_grace_s'] == BASELINE.field_grace
    assert lcm['a4_em_per_atk'] == cmc['passives']['em_per_atk']
    assert lcm['a4_em_cap'] == cmc['passives']['em_cap']


def test_named_scenarios_are_distinct_from_baseline():
    from dataclasses import asdict
    from gdu.scenarios import SCENARIOS
    from gdu.unified_analysis import SCENARIOS as ANALYSIS_SCENARIOS

    base_dict = {k: v for k, v in asdict(BASELINE).items() if k != 'name'}
    for key, (sc, budget_name, desc) in SCENARIOS.items():
        assert desc.strip(), key
        if key in ('baseline', 'weak_artifacts'):
            continue
        sc_dict = {k: v for k, v in asdict(sc).items() if k != 'name'}
        assert sc_dict != base_dict, f'scenarios.SCENARIOS[{key!r}] is a no-op vs BASELINE'
    for key, sc in ANALYSIS_SCENARIOS.items():
        if key in ('baseline', 'weak_artifacts'):
            continue
        sc_dict = {k: v for k, v in asdict(sc).items() if k != 'name'}
        assert sc_dict != base_dict, f'unified_analysis.SCENARIOS[{key!r}] is a no-op vs BASELINE'


def test_alt_gear_seeds_produce_legal_gear():
    members = [Member('Odette', 2), Member('Sandrone', 0), Member('Tsaritsa', 2), Member('Yae', 1)]
    ctx = FightContext(members, default_plan(members), BASELINE)
    seeds = alt_gear_seeds(ctx)
    assert len(seeds) == 1
    assert len(seeds[0]) == 4
    assert ctx.dps(seeds[0]) > 0


@pytest.mark.slow
def test_deep_refine_never_regresses_below_seed():
    members = [Member('Odette', 2), Member('Sandrone', 0), Member('Tsaritsa', 2), Member('Yae', 1)]
    alloc = Allocation(tuple((m.name, m.cons, m.signature) for m in members))
    ctx = FightContext(members, default_plan(members), BASELINE)
    seed = _result(alloc, ctx, ctx.ev(alt_gear_seeds(ctx)[0]).tl and alt_gear_seeds(ctx)[0], 'A')
    refined = refine(alloc, seed, BASELINE, deep=True)
    assert refined.dps >= seed.dps - 1e-6


def test_carry_ladder_allocations_skip_missing_signatures():
    import sys
    sys.path.insert(0, str(ROOT / 'scripts'))
    import carry_ladder as L
    from gdu.characters import char_gold
    from gdu.data import POOL
    from gdu.weapons import signature_of
    opts = L.options('Sandrone', 'Escoffier')
    assert {s for _, _, s in opts} == {False, True}
    for n in POOL:
        n_opts = L.options('Sandrone', n)
        if signature_of(n) is None:
            assert all(s is False for _, _, s in n_opts), n
        assert all(char_gold(*p) >= 0 for p in n_opts), n


def test_unified_confidence_tags_use_canonical_levels():
    from gdu.audit import CONFIDENCE_SET, audit_data

    report = audit_data(include_verified=True, include_reference=True)
    assert report['total_tags'] > 100
    assert report['invalid_levels'] == []
    assert set(report['counts_by_level']) <= CONFIDENCE_SET
