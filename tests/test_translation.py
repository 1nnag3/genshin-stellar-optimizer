"""Exercise frozen theory targets, shared GOOD stock and exact replays with in-memory examples."""
from dataclasses import replace

import pytest

from gdu import inventory as inv, optimizer as opt, owned, translation as tr
from gdu.evaluate import Gear
from gdu.rotation import BASELINE, WHEN_AVAILABLE, Member, Plan, burst_when_ready, default_plan, standard_plan


def _shell(*, cadence=1, pre=0, odette='The Flute'):
    members = [Member('Alyosha', 6), Member('Diona', 6), Member('Odette', 2), Member('Tsaritsa', 2, True)]
    plan = Plan(['Odette', 'Alyosha', 'Diona', 'Tsaritsa'], [],
                dict(Alyosha=0, Diona=WHEN_AVAILABLE, Odette=0, Tsaritsa=cadence),
                tsaritsa_mode='honor', honor_pre=pre, honor_tail=10)
    ctx = opt.FightContext(members, plan, replace(BASELINE, account=True, boss='Shellspinner'))
    weapons = ['Favonius Lance', 'The Stringless', odette, 'Silverdawn']
    gear = [Gear(w, s) for w, s in zip(weapons, ['NO', 'ToM', 'HotF', 'DDS'])]
    opt.fit_er(ctx, gear)
    return ctx, gear


def _guardian():
    members = [Member('Danica', 0, True), Member('Qiqi', 2), Member('Sandrone'), Member('Yae', 1)]
    plan = replace(default_plan(members), q_every={m.name: 0 for m in members})
    ctx = opt.FightContext(members, plan, replace(BASELINE, account=True, boss='Guardian'))
    weapons = ['Torrents of Spring', 'Favonius Sword', 'Prototype Archaic', 'The Widsith']
    return tr.freeze_theory(ctx, [Gear(w, s) for w, s in zip(weapons, ['ToM', 'INS', 'DDS', 'HotF'])])


def _pieces(target, *, tsaritsa_er=22.):
    keys = dict(NO='NoblesseOblige', ToM='TenacityOfTheMillelith', HotF='HeartOfTheFurnace',
                DDS='DisenchantmentInDeepShadow', INS='Instructor')
    mains = ['hp', 'atk', 'atk_', 'atk_', 'critDMG_']
    pieces = []
    for r in target.requirements:
        rarity = 4 if r.artifact_set == 'INS' else 5
        for slot, main in zip(inv.SLOTS, mains):
            er = tsaritsa_er if r.name == 'Tsaritsa' else 11.
            subs = [{'key': 'enerRech_', 'value': er}] if slot == 'plume' else []
            pieces.append(dict(id=r.name + slot, setKey=keys[r.artifact_set], slotKey=slot,
                               mainStatKey=main, rarity=rarity, level=rarity * 4, substats=subs))
    return pieces


def _ids(target):
    return {r.name: [r.name + s for s in inv.SLOTS] for r in target.requirements}


def test_freeze_is_independent_of_mutable_inputs_and_requires_paid_theory():
    ctx, gear = _shell()
    target = tr.freeze_theory(ctx, gear)
    assert target.floors.keys() == {'Tsaritsa'}
    assert target.floors['Tsaritsa'] > 1.
    assert target.opening_caps == ctx.er_cap(gear)
    gear[2].weapon = 'Favonius Sword'
    ctx.plan.q_every['Diona'] = 1
    ctx.plan.order.reverse()
    assert target.context().plan.order[0] == 'Odette'
    assert target.context().plan.q_every['Diona'] == WHEN_AVAILABLE
    assert target.requirements[2].weapon == 'The Flute'
    with pytest.raises(ValueError, match='theory gear'):
        tr.freeze_theory(ctx, [replace(g, artifact_stats={}) for g in gear])
    unpaid, gear = _shell()
    # Silverdawn can eventually pay by itself. Diona has no such refund before her first Burst.
    strict = replace(unpaid.plan, q_every=dict(unpaid.plan.q_every, Diona=1))
    impossible = opt.FightContext(unpaid.members, strict, replace(unpaid.scenario, particle_factor=0.))
    with pytest.raises(ValueError, match='Unpaid'):
        tr.freeze_theory(impossible, gear)


def test_translate_replays_ids_on_theory_opening_policy_and_keeps_contract(monkeypatch):
    ctx, gear = _shell()
    target = tr.freeze_theory(ctx, gear)
    stock = tr.ArtifactInventory({'artifacts': _pieces(target)}, leveled_only=True)
    assert not stock.check([target])

    def forbidden(*args, **kwargs):
        pytest.fail('Artifact translation cannot reoptimize theory or rotation')

    for name in ('_fit_er', 'rotation_trials', 'search_gear', 'refine'):
        monkeypatch.setattr(opt, name, forbidden)
    result = tr.translate_artifacts(iter([target]), stock)
    team, = result.teams
    assert opt.plan_key(team.plan) == opt.plan_key(ctx.plan)
    assert len({pid for row in team.ids.values() for pid in row}) == 20
    assert [(g.weapon, g.artifact_set) for g in team.gear] == [(g.weapon, g.artifact_set) for g in gear]
    assert all(g.artifact_stats is not None for g in team.gear)
    assert team.er['Tsaritsa'] >= target.floors['Tsaritsa']
    ev = target.context().ev(team.gear)
    assert any(n == 'Tsaritsa' for _, n in ev.tl.burst_missed)
    assert not ev.counted_misses()
    assert ev.er_cap == target.opening_caps
    assert ev.dps(team.gear) == pytest.approx(team.score)
    assert tr.replay_artifacts(iter([target]), stock, team.ids) == result.teams


def test_legal_er_totals_do_not_override_a_lost_favonius_proc(monkeypatch):
    refs = {**owned.weapons(), 'Favonius Sword': 1, 'Favonius Lance': 1}
    monkeypatch.setattr(owned, 'weapons', lambda: refs)
    ctx, gear = _shell(pre=2, odette='Favonius Sword')
    gear = [replace(g, sands='atk_pct', circlet='cr', rolls={}) for g in gear]
    target = tr.freeze_theory(ctx, gear)
    assert target.floors['Tsaritsa'] < 1.11
    stock = tr.ArtifactInventory({'artifacts': _pieces(target, tsaritsa_er=11.)})
    assert not stock.check([target])
    # Low CR on the new Favonius holders removes a particle grant despite sufficient static ER.
    with pytest.raises(ValueError, match='Unpaid scheduled Bursts'):
        tr.replay_artifacts([target], stock, _ids(target))
    refs['Favonius Lance'] = 5
    with pytest.raises(ValueError, match='refinements'):
        target.context()


def test_fails_on_missing_set_or_impossible_er_instead_of_substituting_gear():
    ctx, gear = _shell(pre=2)
    target = tr.freeze_theory(ctx, gear)
    stock = tr.ArtifactInventory({'artifacts': _pieces(target, tsaritsa_er=11.)})
    assert any('Tsaritsa' in issue and 'maximum 111.00%' in issue for issue in stock.check([target]))
    gear[-1] = replace(gear[-1], artifact_set='Starspark')
    missing = tr.freeze_theory(ctx, gear)
    with pytest.raises(ValueError, match='Starspark'):
        tr.translate_artifacts([missing], stock)
    with pytest.raises(ValueError, match='requires 4'):
        tr.translate_artifacts([target], tr.ArtifactInventory({'artifacts': []}))


def test_shared_stock_checks_slots_even_with_more_than_eight_pieces():
    targets = [tr.freeze_theory(*_shell()), _guardian()]
    pieces = [p for t in targets for p in _pieces(t)]
    for p in pieces:
        if p['id'] in ('Yaesands', 'Yaegoblet', 'Yaecirclet'):
            p['level'] = 0
    pieces.extend(dict(pieces[10], id=f'extra-{i}') for i in range(5))
    assert not tr.ArtifactInventory({'artifacts': pieces}).check(targets)
    stock = tr.ArtifactInventory({'artifacts': pieces}, leveled_only=True)
    assert any('HotF' in issue and '8 on-set' in issue and 'found 7' in issue for issue in stock.check(targets))


def test_validates_across_rooms_and_within_each_row():
    targets = [tr.freeze_theory(*_shell()), _guardian()]
    pieces = [p for t in targets for p in _pieces(t)]
    stock = tr.ArtifactInventory({'artifacts': pieces}, leveled_only=True)
    ids = {n: row for t in targets for n, row in _ids(t).items()}
    assert len(tr.replay_artifacts(targets, stock, ids)) == 2
    with pytest.raises(ValueError, match='unshared'):
        tr.replay_artifacts(targets, stock, dict(ids, Yae=ids['Odette']))
    with pytest.raises(ValueError, match='ineligible'):
        tr.replay_artifacts(targets, stock, dict(ids, Yae=ids['Yae'][:4] + ['missing']))
    with pytest.raises(ValueError, match='every slot'):
        extra = dict(pieces[-1], id='extra-circlet')
        more = tr.ArtifactInventory({'artifacts': pieces + [extra]})
        tr.replay_artifacts(targets, more, dict(ids, Yae=ids['Yae'][1:] + [extra['id']]))
    with pytest.raises(ValueError, match='character'):
        stock.check(targets + [targets[0]])
    with pytest.raises(ValueError, match='Duplicate artifact'):
        tr.ArtifactInventory({'artifacts': pieces + [pieces[0]]})


def test_weapon_level_refinement_and_planned_signature():
    target = tr.freeze_theory(*_shell())
    weapons = [dict(key=r.weapon, level=90, refinement=owned.weapons()[r.weapon])
               for r in target.requirements if r.name != 'Tsaritsa']
    export = dict(weapons=weapons, artifacts=_pieces(target))
    assert not tr.ArtifactInventory(export, min_weapon_level=90).check([target])
    weapons[0]['level'] = 80
    weapons.append(dict(weapons[0], refinement=1, level=90))
    assert tr.ArtifactInventory(export, min_weapon_level=90).check([target]) == [
        'Favonius Lance needs 1 eligible copies, found 0']
    assert not tr.ArtifactInventory(export).check([target])


def test_joint_search_transfers_contested_piece_across_teams(monkeypatch):
    targets = [tr.freeze_theory(*_shell()), _guardian()]
    pieces = [p for t in targets for p in _pieces(t)]
    for piece in pieces:
        if piece['id'] == 'Odetteflower':
            piece['substats'] = [{'key': 'critRate_', 'value': 13.}]
    stock = tr.ArtifactInventory({'artifacts': pieces})
    # With no spare slots, only a simultaneous exchange can move this flower.
    def score(ctx, gear):
        if 'Yae' in ctx.names:
            cr = gear[ctx.names.index('Yae')].artifact_stats.get('cr', 0.)
            return (1. + cr, 0.)
        return (1000., 0.)

    monkeypatch.setattr(opt, '_score_build', score)
    monkeypatch.setattr(tr, '_options', lambda *args: [])
    monkeypatch.setattr(tr, '_seed_rows', lambda ts, pool: {
        n: tuple(stock.by_id[pid] for pid in row) for t in ts for n, row in _ids(t).items()})
    result = tr.translate_artifacts(targets, stock)
    assert result.exchanges == 1 and result.converged
    assert result.teams[1].ids['Yae'][0] == 'Odetteflower'
    assert result.teams[0].ids['Odette'][0] == 'Yaeflower'


def test_shifted_rotation_rejected_before_scoring_even_if_all_strict_bursts_are_paid(monkeypatch):
    target = tr.freeze_theory(*_shell(cadence=0))
    pieces = _pieces(target)
    # More ER on a flexible wearer can add a Burst and shift later turns.
    sands = next(p for p in pieces if p['id'] == 'Dionasands')
    pieces.append(dict(sands, id='extra-er', mainStatKey='enerRech_'))
    stock = tr.ArtifactInventory({'artifacts': pieces})
    rows = {n: tuple(stock.by_id[pid] for pid in ids) for n, ids in _ids(target).items()}
    room = tr._Room(target, rows)
    changed = list(rows['Diona'])
    changed[2] = stock.by_id['extra-er']
    gear = list(room.gear)
    gear[1] = inv.gear_for(gear[1].weapon, changed)
    ev = room.ctx.ev(gear)
    assert not ev.counted_misses()
    assert tuple(ev.tl.energy_requests) != target.bursts
    monkeypatch.setattr(opt, '_score_build', lambda *args: pytest.fail('Never score a changed rotation'))
    assert room.trial({1: tuple(changed)}) is None
    with pytest.raises(ValueError, match='Changed Burst schedule'):
        tr.replay_artifacts([target], stock, dict(_ids(target), Diona=[p.id for p in changed]))


def test_missed_required_cast_is_never_scored_even_when_every_seed_fails(monkeypatch):
    refs = {**owned.weapons(), 'Favonius Sword': 1, 'Favonius Lance': 1}
    monkeypatch.setattr(owned, 'weapons', lambda: refs)
    ctx, gear = _shell(pre=2, odette='Favonius Sword')
    target = tr.freeze_theory(ctx, [replace(g, sands='atk_pct', circlet='cr', rolls={}) for g in gear])
    stock = tr.ArtifactInventory({'artifacts': _pieces(target, tsaritsa_er=11.)})
    monkeypatch.setattr(opt, '_score_build', lambda *args: pytest.fail('Never score an unpaid rotation'))
    with pytest.raises(ValueError, match='cast schedule'):
        tr.translate_artifacts([target], stock)


def test_flexible_timing_lets_ready_bursts_move_but_not_the_order():
    ctx, gear = _shell()
    fixed = tr.freeze_theory(ctx, gear)
    flexible = tr.freeze_theory(ctx, gear, flexible_timing=True)
    ev = fixed.context().ev(gear)
    assert fixed.rotation_error(ev) is None
    shifted = tuple((n, cycle, start + 1., end + 1.) for n, cycle, start, end in fixed.turns)
    assert replace(fixed, turns=shifted).rotation_error(ev)
    assert replace(flexible, turns=shifted).rotation_error(ev) is None
    swapped = (shifted[1], shifted[0], *shifted[2:])
    assert replace(flexible, turns=swapped).rotation_error(ev) == 'Changed character order'


def _wear(pieces):
    """Put each piece on the character its test ID starts with."""
    return [dict(p, location=next(inv.location_key(n) for n in NAMES if p['id'].startswith(n))) for p in pieces]


NAMES = ('Alyosha', 'Diona', 'Odette', 'Tsaritsa', 'Danica', 'Qiqi', 'Sandrone', 'Yae')


@pytest.mark.slow
def test_theory_first_uses_only_owned_sets_and_returns_exact_pieces():
    ctx, gear = _shell()
    pieces = _pieces(tr.freeze_theory(ctx, gear))
    # Spare Tenacity pieces, one of them already on Diona.
    pieces += [dict(p, id='spare' + p['id'], location='Diona' if p['slotKey'] == 'flower' else '')
               for p in pieces if p['id'].startswith('Diona')]
    export = {'artifacts': pieces}
    stock = tr.ArtifactInventory(export)
    sets = tr.stocked_sets(ctx.names, ctx.scenario, stock)
    assert set().union(*sets.values()) <= {'NO', 'ToM', 'HotF', 'DDS', 'ATK2'}  # ATK2 mixes two of them.
    with pytest.raises(ValueError, match='no usable'):
        tr.stocked_sets(ctx.names, ctx.scenario, tr.ArtifactInventory({'artifacts': []}))
    plan = burst_when_ready(ctx.plan)
    assert plan.q_every == {**ctx.plan.q_every, 'Tsaritsa': WHEN_AVAILABLE}
    scenario = replace(ctx.scenario, boss='')
    result, = tr.optimise_from_theory([(ctx.members, plan)], scenario, export)
    assert opt.plan_key(result['plan']) == opt.plan_key(plan)
    assert all(g.artifact_set in sets[n] for n, g in zip(ctx.names, result['gear']))
    assert len({p['id'] for p in result['pieces']}) == 20
    assert result['dps'] == pytest.approx(opt.FightContext(ctx.members, plan, scenario).dps(result['gear']))
    assert all(p['move'] == (p['from_'] != 'Diona' or p['character'] != 'Diona') for p in result['pieces'])


def test_theory_first_shares_pieces_between_teams_and_keeps_good_worn_sets(monkeypatch):
    ctx, gear = _shell()
    guardian = _guardian()
    members = [Member(*m) for m in guardian.members]
    targets = [tr.freeze_theory(ctx, gear), guardian]
    export = {'artifacts': _wear([p for t in targets for p in _pieces(t)])}
    held = {r.name: r.weapon for t in targets for r in t.requirements}
    # Skip the theory step's improvements, so only the worn sets and weapons can fit these pieces.
    monkeypatch.setattr(opt, 'search_gear', lambda ctx, gear, **kwargs: gear)
    plans = [(ctx.members, burst_when_ready(ctx.plan)), (members, standard_plan(members))]
    # Attack Energy lets Qiqi try one more Burst that her Favonius rarely pays for. The skipped search would fix her gear.
    scenario = replace(ctx.scenario, boss='', attack_energy=False)
    results = tr.optimise_from_theory(plans, scenario, export, worn_weapons=held)
    ids = [p['id'] for r in results for p in r['pieces']]
    assert len(set(ids)) == 40
    assert [g.weapon for r in results for g in r['gear']] == list(held.values())
    assert all(r['dps'] >= r['start_dps'] > 0 for r in results)
    # A mixed worn loadout has no four-piece set to freeze.
    for piece in export['artifacts']:
        if piece['id'] in ('Odetteflower', 'Odetteplume'):
            piece['setKey'] = 'TenacityOfTheMillelith'
    stock = tr.ArtifactInventory(export)
    fresh = opt.FightContext(ctx.members, burst_when_ready(ctx.plan), replace(ctx.scenario, boss=''))
    assert tr._worn_target(fresh, stock, [held[n] for n in ctx.names]) is None


def test_theory_first_respects_fixed_weapons_and_validates_unknown_holder(monkeypatch):
    ctx, gear = _shell()
    target = tr.freeze_theory(ctx, gear)
    export = {'artifacts': _wear(_pieces(target))}
    held = {r.name: r.weapon for r in target.requirements}
    seen_locks = []

    def fake_search(ctx_, gear_, **kwargs):
        seen_locks.append(kwargs.get('fixed_weapons'))
        for i, m in enumerate(ctx_.members):
            if kwargs.get('fixed_weapons') and m.name in kwargs['fixed_weapons']:
                gear_[i] = replace(gear_[i], weapon=kwargs['fixed_weapons'][m.name])
        return gear_

    monkeypatch.setattr(opt, 'search_gear', fake_search)
    plan = burst_when_ready(ctx.plan)
    sc = replace(ctx.scenario, boss='')
    with pytest.raises(ValueError, match='not on any team'):
        tr.optimise_from_theory([(ctx.members, plan)], sc, export, fixed_weapons={'Sandrone': 'Prototype Archaic'})
    results = tr.optimise_from_theory([(ctx.members, plan)], sc, export, worn_weapons=held,
                                      fixed_weapons={'Odette': 'The Flute'})
    assert seen_locks == [{'Odette': 'The Flute'}]
    odette_gear = dict(zip(ctx.names, results[0]['gear']))['Odette']
    assert odette_gear.weapon == 'The Flute'
