"""The planner layer (gdu.planner): gold cost, team rules, library lookup, boss rows, and diagnostics."""
import pytest

from gdu import diagnostics as D, planner as E

# A fixed example account (the tests don't depend on whoever's account is imported locally).
ACC = {'Sandrone': dict(cons=2, signature=True), 'Odette': dict(cons=2, signature=False), 'Yae': dict(cons=1, signature=False),
       'Vesna': dict(cons=1, signature=True), 'Vody': dict(cons=2, signature=True), 'Qiqi': dict(cons=2, signature=False),
       'Diona': dict(cons=6, signature=False), 'CMC': dict(cons=6, signature=False), 'Faruzan': dict(cons=6, signature=False),
       'Beidou': dict(cons=6, signature=False), 'Sucrose': dict(cons=6, signature=False), 'Alyosha': dict(cons=6, signature=False)}
SANDRONE = [['Odette', 2, False], ['Sandrone', 2, True], ['Vody', 2, True], ['Yae', 1, False]]


def test_gold_cost():
    assert E.gold_cost(SANDRONE, ACC) == (0, None)
    assert E.gold_cost([['Danica', 1, False], ['Odette', 2, False], ['Sandrone', 2, True], ['Tsaritsa', 2, False]], ACC)[0] == 2 + 3
    assert E.gold_cost([['Danica', 0, True], ['Odette', 2, False], ['Sandrone', 2, True], ['Yae', 1, False]], ACC)[0] == 2
    assert E.gold_cost([['Odette', 2, False], ['Sandrone', 1, False], ['Vody', 2, True], ['Yae', 1, False]], ACC)[0] is None
    assert E.gold_cost([['Odette', 4, False], ['Sandrone', 2, True], ['Vody', 2, True], ['Yae', 1, False]], ACC) == (2, None)
    assert E.gold_cost([['Odette', 4, False], ['Sandrone', 2, True], ['Vody', 2, True], ['Yae', 1, False]], ACC, max_cons=2)[0] is None


def test_rules():
    assert E.rule_problems(SANDRONE) == []
    assert E.rule_problems([['CMC', 6, False], ['Odette', 2, False], ['Sandrone', 2, True], ['Yae', 1, False]])
    assert E.rule_problems([['CMC', 6, False], ['Odette', 2, False], ['Sandrone', 2, True], ['Yae', 1, False]], require_protector=False) == []
    assert E.rule_problems([['Faruzan', 6, False], ['Odette', 2, False], ['Sandrone', 2, True], ['Vody', 2, True]]) == []


def test_readable_names_and_short_label():
    assert E.readable_weapon('ATeaspoonOfTranscendence') == 'A Teaspoon of Transcendence'
    assert E.readable_weapon('AThousandFloatingDreams') == 'A Thousand Floating Dreams'
    assert E.readable_set('DisenchantmentInDeepShadow') == 'Disenchantment in Deep Shadow'
    assert E.readable_set('HeartOfTheFurnace') == 'Heart of the Furnace'
    assert E.short_label(SANDRONE) == 'Odette C2 / Sandrone C2R1 / Vody C2R1 / Yae C1'


def test_library_lookup_and_bosses_synthetic(monkeypatch):
    from gdu.optimizer import FightContext, initial_gear
    from gdu.rotation import Member, default_plan

    members = sorted([Member(n, c, s) for n, c, s in SANDRONE], key=lambda m: m.name)
    plan = default_plan(members)
    ctx = FightContext(members, plan, E.SCENARIO)
    gear = initial_gear(ctx)
    entry = dict(
        members=SANDRONE,
        dps=ctx.dps(gear),
        gear=[dict(g.__dict__) for g in gear],
        plan=dict(plan.__dict__),
    )
    monkeypatch.setattr(E, 'my_builds', lambda: {})
    monkeypatch.setattr(E, 'library', lambda: {'built': '2026-12-02', 'teams': {E.key(SANDRONE): entry}})

    b, src = E.find_build(SANDRONE)
    assert src == 'saved'
    assert b['dps'] > 0
    rows = E.boss_times(b)
    assert {r['boss'] for r in rows} >= {'Chimeric Shellspinner', 'Guardian Blade', 'Wavebinder: Stormfang', 'Radiant Moongecko'}
    assert all(r['verdict'] in ('Clears', 'Tight', 'Fails') for r in rows)
    leaked_rows = {r['boss']: r for r in rows if r['version'] == '7.4'}
    assert set(leaked_rows) == {'Rulers of the Chizhang Mountains', 'Calamity-Spawned Ancient Tree', 'Undying Derivative'}
    for name, boss_key in (('Rulers of the Chizhang Mountains', 'Chizhang'),
                           ('Calamity-Spawned Ancient Tree', 'Ancient Tree')):
        row = leaked_rows[name]
        assert 'unconfirmed 7.4 leak' in row['note']
        assert (row['model'], row['share']) == E.boss_time(b, boss_key)
    assert '7.4 V1 beta' in leaked_rows['Undying Derivative']['note']
    assert (leaked_rows['Undying Derivative']['model'], leaked_rows['Undying Derivative']['share']) == E.boss_time(b, 'Derivative')
    assert {r['boss'] for r in rows} >= {'Devourer', 'Glacial Wolf'}


@pytest.mark.skipif(not E.LIBRARY.exists(), reason='library not built')
def test_library_lookup_and_bosses():
    b, src = E.find_build(SANDRONE)
    assert src in ('saved', 'optimised', 'adapted') and b['dps'] > 400_000
    rows = E.boss_times(b)
    assert {r['boss'] for r in rows} >= {'Chimeric Shellspinner', 'Guardian Blade'}
    assert all(r['verdict'] in ('Clears', 'Tight', 'Fails') for r in rows)


def test_library_build_can_beat_older_personal_optimization(monkeypatch):
    team = [['CMC', 6, False], ['Mitya', 2, True], ['Odette', 2, False], ['Valeriy', 6, False]]
    relative = [['CMC', 6, False], ['Mitya', 2, True], ['Odette', 0, False], ['Valeriy', 6, False]]
    personal_build = dict(members=team, dps=350_000, current_dps=270_000)
    library_build = dict(members=relative, dps=250_000, current_dps=322_000)
    monkeypatch.setattr(E, 'my_builds', lambda: {E.key(team): personal_build})
    monkeypatch.setattr(E, 'library', lambda: {'teams': {E.key(relative): library_build}})
    monkeypatch.setattr(E, '_adapt', lambda members, build: {**build, 'members': members, 'dps': build['current_dps']})

    best, source = E.find_build(team)

    assert source == 'adapted'
    assert best['members'] == team
    assert best['dps'] == 322_000


def test_builds_other_carries_from_scratch():
    # Teams with no Sandrone or Vesna get their own on-field plan (Cryo Traveler here) instead of crashing.
    b, src = E.find_build([['CMC', 4, False], ['Odette', 0, False], ['Qiqi', 6, False], ['Yae', 1, False]])
    assert b['dps'] > 0


@pytest.mark.parametrize('carry, cons, companion, companion_cons', [
    ('Hu Tao', 0, 'Pingmo', 0), ('Xiao', 0, 'Pingmo', 0), ('Keqing', 0, 'Pingmo', 0), ('Yanfei', 6, 'Pingmo', 0),
    ('Ganyu', 0, 'Pingmo', 0), ('Chongyun', 6, 'Pingmo', 0), ('Pingmo', 6, 'Yelan', 0), ('Pingmo', 6, 'CMC', 6),
])
def test_pingmo_rosters_start_in_team_calculator(carry, cons, companion, companion_cons, monkeypatch):
    members = [[carry, cons, False], [companion, companion_cons, False], ['Shenhe', 0, True], ['Qingping', 6, False]]
    monkeypatch.setattr(E, 'my_builds', lambda: {})
    monkeypatch.setattr(E, 'generic_saved', lambda: {})

    assert set(n for n, _, _ in members) <= set(E.CHARACTERS)
    assert E.generic_gold(members)[0] is not None
    build, source = E.find_build_generic(members)

    assert source == 'quick estimate'
    assert build['plan']['carry_mode'] == carry
    assert build['plan']['order'][-1] == carry
    assert build['dps'] > 0


def test_pingmo_signature_label_and_liyue_protection():
    assert E.weapon_label('pingmo_sig', generic=True) == 'Pingmo Signature R1'
    team = [['Pingmo', 0, False], ['Hu Tao', 0, False], ['Yanfei', 3, False], ['Shenhe', 0, False]]
    assert E.rule_problems(team)
    team[2][1] = 4
    assert E.rule_problems(team) == []
    team[2] = ['Xianyun', 0, False]
    assert E.rule_problems(team) == []


def test_traveler_carry_uses_freezing_ice():
    # 2026-11-13: the on-field Traveler turn now casts Freezing Ice (it used to only happen in her support turn).
    from dataclasses import replace
    from gdu.optimizer import FightContext, initial_gear
    from gdu.rotation import BASELINE, Member, carry_plan
    ms = sorted([Member('CMC', 4), Member('Odette', 2), Member('Qiqi', 2), Member('Yae', 1)], key=lambda m: m.name)
    ctx = FightContext(ms, carry_plan(ms, 'CMC'), replace(BASELINE, free_beams=True))
    ev = ctx.ev(initial_gear(ctx))
    assert any('Freezing Ice' in l for l in ev.tl.labels)


def test_rotation_diagnostics():
    from gdu.optimizer import FightContext, initial_gear
    from gdu.rotation import BASELINE, Member, default_plan
    ms = sorted([Member('Odette', 2), Member('Sandrone', 0), Member('Tsaritsa', 2), Member('Yae', 1)], key=lambda m: m.name)
    plan = default_plan(ms)
    gear = initial_gear(FightContext(ms, plan, BASELINE))
    build = dict(
        members=[[m.name, m.cons, m.signature] for m in ms],
        gear=[dict(g.__dict__) for g in gear],
        plan=dict(plan.__dict__),
        mode='generic',
    )
    diag = D.rotation_diagnostics(build)
    assert len(diag['characters']) == 4
    total_field = sum(r['field_pct'] for r in diag['characters'])
    assert 95. <= total_field <= 105.
    assert all(r['casts'] >= 0 and r['missed'] >= 0 and r['er_pct'] >= 100. for r in diag['characters'])
    assert diag['buffs'] and all(0. <= r['uptime_pct'] <= 100. for r in diag['buffs'])


def test_planner_leads_a_team_with_every_data_driven_carry():
    from gdu.data import character, scripted_names
    from gdu.rotation import Member

    leaders = [n for n in scripted_names() if character(n)['script']['role'] in ('carry', 'driver')]
    assert len(leaders) > 40
    for name in leaders:
        members = [Member(n, 0) for n in (name, 'Bennett', 'Zhongli')]
        assert name in E.carry_start_plan(members).order
        assert name in E._generic_plan(members).order


def test_older_bosses_are_listed_only_on_request():
    from gdu.stygian_older import older_bosses

    build, _ = E.find_build_generic([('Flins', 0, False), ('Ineffa', 0, False), ('Columbina', 0, False), ('Sucrose', 6, False)])
    usual = [row['boss'] for row in E.boss_times(build)]
    every = E.boss_times(build, older=True)
    assert [row['boss'] for row in every] == [*usual, *older_bosses()]
    assert not [row for row in every if row['verdict'] == 'not available']


def test_optimizer_allowed_sets_include_dendro_lunar_and_handoff_sets():
    from gdu.optimizer import HANDOFF_SETS, allowed_sets
    from gdu.rotation import BASELINE

    assert {'DM', 'SMS'} <= HANDOFF_SETS
    assert 'DM' in allowed_sets('Zhongli', BASELINE)
    assert 'SMS' in allowed_sets('Sucrose', BASELINE)
    assert 'FoPL' in allowed_sets('Thoma', BASELINE)
    assert 'UR' in allowed_sets('Xiangling', BASELINE)
    assert 'CG' in allowed_sets('Klee', BASELINE)
    assert 'CG' not in allowed_sets('Bennett', BASELINE)


def test_dedicated_hardcoded_carries_keep_field_while_hybrids_support_scripted_carries():
    from gdu.rotation import Member, standard_plan

    # Dedicated hardcoded carries keep field time over scripted carries; hybrid sub-DPS let scripted carries lead.
    hu_tao_team = [Member('Hu Tao', 0), Member('Arlecchino', 0), Member('Yelan', 0), Member('Zhongli', 0)]
    assert standard_plan(hu_tao_team).carry_mode == 'Hu Tao'
    assert E.carry_start_plan(hu_tao_team).carry_mode == 'Hu Tao'
    kinich_team = [Member('Kinich', 0), Member('Mavuika', 0), Member('Emilie', 0), Member('Bennett', 6)]
    assert standard_plan(kinich_team).carry_mode == 'Kinich'
    assert E.carry_start_plan(kinich_team).carry_mode == 'Kinich'
    arle_team = [Member('Arlecchino', 0), Member('Yelan', 0), Member('Bennett', 6), Member('Zhongli', 0)]
    assert standard_plan(arle_team).carry_mode == 'Arlecchino'
    assert E.carry_start_plan(arle_team).carry_mode == 'Arlecchino'
