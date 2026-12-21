"""Check Favonius reliability during theory freeze, GOOD assignment and replay with synthetic pieces."""
from dataclasses import replace

import pytest

from gdu import inventory as inv, optimizer as opt, translation as tr
from gdu.evaluate import Gear
from gdu.rotation import BASELINE, Member, Plan


def _team(threshold=.9):
    members = [Member('Danica', 0, True), Member('Qiqi', 2), Member('Sandrone'), Member('Yae', 1)]
    plan = Plan(['Yae', 'Danica', 'Qiqi', 'Sandrone'], [3, 3, 3],
                dict(Danica=1, Qiqi=0, Sandrone=1, Yae=0), sandrone_q_mode='start')
    ctx = opt.FightContext(members, plan, replace(BASELINE, account=True, boss='Guardian',
                                                  min_fav_probability=threshold))
    # Both consumers can pay without Qiqi's particles in this theory build.
    gear = [Gear('Torrents of Spring', 'ToM', sands='er', rolls={'er': 10}),
            Gear('Favonius Sword', 'INS', rolls={'cr': 10}),
            Gear('Prototype Archaic', 'DDS', sands='er', rolls={'er': 2}),
            Gear('The Widsith', 'GD')]
    return ctx, gear


def _stock(*, extra_cr=False, extra_er=False):
    sets = dict(Danica='TenacityOfTheMillelith', Qiqi='Instructor',
                Sandrone='DisenchantmentInDeepShadow', Yae='GildedDreams')
    rows = []
    for n, key in sets.items():
        rarity = 4 if n == 'Qiqi' else 5
        sands = 'enerRech_' if n in ('Danica', 'Sandrone') else 'atk_'
        mains = ['hp', 'atk', sands, 'atk_', 'critRate_' if n == 'Qiqi' else 'critDMG_']
        for slot, main in zip(inv.SLOTS, mains):
            subs = []
            if n == 'Qiqi' and slot != 'circlet':
                subs = [dict(key='critRate_', value=7.), dict(key='critDMG_', value=12.)]
            if n in ('Danica', 'Sandrone') and slot != 'sands':
                subs = [dict(key='enerRech_', value=11.), dict(key='critDMG_', value=12.)]
            row = dict(id=n + slot, location=inv.location_key(n), slotKey=slot, setKey=key, rarity=rarity,
                       level=4 * rarity, mainStatKey=main, substats=subs)
            rows.append(row)
            if slot in ('flower', 'plume'):
                if extra_cr and n == 'Qiqi':
                    # Two 14% pieces put the holder over the two-hit threshold even without Cryo resonance.
                    rows.append(dict(row, id='cr' + slot, location='', substats=[dict(key='critRate_', value=14.)]))
                if extra_er and n == 'Danica':
                    rows.append(dict(row, id='er' + slot, location='', substats=[dict(key='enerRech_', value=22.)]))
    return {'artifacts': rows}


def test_freeze_rejects_paid_but_unreliable_theory():
    ctx, gear = _team()
    gear[0] = replace(gear[0], rolls={'er': 6})
    assert not ctx.ev(gear).counted_misses()
    with pytest.raises(ValueError, match=r'Favonius.*Danica.*78\.17%.*90\.00%.*Qiqi.*217\.39%'):
        tr.freeze_theory(ctx, gear)
    relaxed, _ = _team(0.)
    assert tr.freeze_theory(relaxed, gear).scenario.min_fav_probability == 0.


def test_unreliable_paid_assignment_rejected_by_seed_replay_and_joint_search():
    ctx, gear = _team()
    target = tr.freeze_theory(ctx, gear)
    export = _stock()
    stock = tr.ArtifactInventory(export)
    ids = {n: [n + s for s in inv.SLOTS] for n in ctx.names}
    assert not stock.check([target])
    actual = [inv.gear_for(r.weapon, [stock.by_id[k] for k in ids[r.name]]) for r in target.requirements]
    legacy = inv._InventoryContext(ctx.members, ctx.plan, ctx.scenario)
    assert not legacy.ev(actual).counted_misses()
    assert legacy.targets(actual)[0] == pytest.approx(2.173913 - target.requirements[0].base_er, abs=1e-6)
    error = r'Favonius.*Danica.*%.*Qiqi'
    with pytest.raises(ValueError, match=error):
        tr.replay_artifacts([target], stock, ids)
    with pytest.raises(ValueError, match=error):
        tr.translate_artifacts([target], stock)
    with pytest.raises(ValueError, match=error):
        inv.optimise_joint(ctx.members, ctx.plan, ctx.scenario, export, [g.weapon for g in gear],
                           fixed_rotation=True, fixed_weapons=True, passes=0)


@pytest.mark.parametrize('option', ['extra_cr', 'extra_er'])
def test_seed_can_recover_via_holder_cr_or_consumer_er_and_never_scores_bad_trials(option, monkeypatch):
    ctx, gear = _team()
    target = tr.freeze_theory(ctx, gear)
    stock = tr.ArtifactInventory(_stock(**{option: True}))
    scored = opt._score_build

    def checked(ctx, gear):
        assert not ctx.ev(gear).unreliable_favonius()
        return scored(ctx, gear)

    monkeypatch.setattr(opt, '_score_build', checked)
    result, = tr.translate_artifacts([target], stock).teams
    ev = target.context().ev(result.gear)
    assert not target.rotation_error(ev)
    assert result.score > 0
    assert tr.replay_artifacts([target], stock, result.ids) == (result,)
    if option == 'extra_cr':
        assert any(pid.startswith('cr') for pid in result.ids['Qiqi'])
        assert min(w.probability for w in ev.favonius_windows()) >= .9
    else:
        assert result.er['Danica'] >= 2.1739
        assert not ev.favonius_windows()
