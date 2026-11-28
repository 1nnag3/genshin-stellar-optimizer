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
    'favonius', 'jade_vista', 'other_atk_pct', 'same_em', 'healing_bonus',
}


def test_character_jsons_valid():
    files = sorted((ROOT / 'data/unified/characters').glob('*.json'))
    assert files
    for path in files:
        data = json.loads(path.read_text(encoding='utf-8'))
        assert data.get('element') in VALID_ELEMENTS, path.name
        assert data.get('weapon_type') in VALID_WEAPONS, path.name
        assert data['base']['atk'] > 0, path.name
        assert data['energy_cost'] > 0, path.name


def test_weapons_json_valid_and_handled():
    data = json.loads((ROOT / 'data/unified/weapons/weapons.json').read_text(encoding='utf-8'))
    weapons_src = (ROOT / 'src/gdu/weapons.py').read_text(encoding='utf-8')
    eval_src = (ROOT / 'src/gdu/evaluate.py').read_text(encoding='utf-8')
    combined = weapons_src + '\n' + eval_src

    entries = [(name, w) for name, w in data['signature_weapons'].items()]
    entries += [(w['name'], w) for w in data['alternatives']]
    assert entries
    for name, w in entries:
        assert w.get('type') in VALID_WEAPONS, name
        assert w.get('star') in (3, 4, 5), name
        assert w.get('base', 0) > 0, name
        assert isinstance(w.get('sub'), list) and len(w['sub']) == 2, name
        effect = w.get('effect', {})
        if effect and not set(effect).issubset(STATIC_WEAPON_KEYS):
            assert name in combined, f'{name} has dynamic effect keys {sorted(effect)} not handled in weapons.py/evaluate.py'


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
