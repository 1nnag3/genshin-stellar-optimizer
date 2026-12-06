"""Configuration and results for the six specialized teams."""
from __future__ import annotations

from dataclasses import replace
import json

import pandas as pd
import streamlit as st

import common as C
import engine as E
from equipped_calc import TEAM_TYPE, format_sets
from gdu.artifacts import budget
from gdu.equipped import available_export
from gdu.teams import TEAMS, build_from_good, default_builds, optimize, simulate
from gdu.teams.gear import ROLL_STATS, SLOT_STATS
from gdu.teams.stygian import dire_estimates


STAT_LABELS = {
    'atk_pct': 'ATK%', 'hp_pct': 'HP%', 'def_pct': 'DEF%', 'em': 'Elemental Mastery',
    'er': 'Energy Recharge', 'cr': 'CRIT Rate', 'cd': 'CRIT DMG', 'healing': 'Healing Bonus',
    'phys': 'Physical DMG',
}


def stat_label(stat):
    if stat in ('', '-', '—', None):
        return 'Empty'
    return STAT_LABELS.get(stat, stat.title() + ' DMG')


def choose_build(model, build):
    name = build.name
    prefix = f'_{model}_{name}'
    with st.expander(E.display(name)):
        cons, weapon, refinement = st.columns([1, 3, 1])
        cons = cons.selectbox('Constellation', range(7), format_func=lambda c: f'C{c}', key=prefix + '_cons')
        weapon = weapon.selectbox('Weapon', build.kit['weapons'], index=build.kit['weapons'].index(build.weapon),
                                  key=prefix + '_weapon')
        rank = refinement.selectbox('Refinement', range(1, 6), index=build.refinement - 1 if weapon == build.weapon else 0,
                                    format_func=lambda r: f'R{r}', key=prefix + '_refinement')
        talents = tuple(col.number_input(label, min_value=1, max_value=10, value=value, key=f'{prefix}_{i}')
                        for i, (col, label, value) in enumerate(zip(
                            st.columns(3), ('Normal Attack level', 'Skill level', 'Burst level'), build.talents)))
        sets = build.kit['sets']
        aset = st.selectbox('4-piece set', (*sets, 'Mixed'), index=sets.index(build.sets[0][0]),
                            format_func=lambda s: s if s == 'Mixed' else E.readable_set(s), key=prefix + '_set')
        if aset == 'Mixed':
            allowed = ('None', *sets)
            first, second = st.columns(2)
            set1 = first.selectbox('First 2-piece set', allowed, format_func=E.readable_set, key=prefix + '_set1')
            set2 = second.selectbox('Second 2-piece set', tuple(s for s in allowed if s == 'None' or s != set1),
                                    format_func=E.readable_set, key=prefix + '_set2')
            equipped_sets = tuple((s, 2) for s in (set1, set2) if s != 'None')
        else:
            equipped_sets = ((aset, 4),)
        mains = tuple(col.selectbox(label, options, index=options.index(stat), format_func=stat_label,
                                    key=f'{prefix}_{label}') for col, label, options, stat in zip(
            st.columns(3), ('Sands', 'Goblet', 'Circlet'), SLOT_STATS, build.mains))
        starting = dict(build.rolls)
        limit = budget()['max_per_type']
        columns = st.columns(4) + st.columns(3)
        rolls = tuple((stat, col.number_input(f'{stat_label(stat)} rolls', min_value=0, max_value=limit,
                                              value=starting.get(stat, 0), key=prefix + '_roll_' + stat))
                      for stat, col in zip(ROLL_STATS, columns))
        st.caption(f'{sum(value for _, value in rolls)} of {budget()["liquid"]} assignable substat rolls')
    return replace(build, weapon=weapon, refinement=rank, cons=cons, talents=talents,
                   sets=equipped_sets, mains=mains, rolls=rolls)


def choose_supports(model):
    team = TEAMS[model]
    if model == 'skirk':
        return (st.selectbox('Fourth character', team.support_pool, format_func=E.display,
                             key='_skirk_support'),)
    if model == 'neuvillette':
        return st.multiselect('Neuvillette supports', team.support_pool, default=team.lineup[1:],
                              max_selections=3, format_func=E.display, key='_neuvillette_supports')
    return None


def read_builds(model, supports, gear_source):
    defaults = default_builds(model, supports)
    if gear_source == 'Standard builds':
        return tuple(choose_build(model, b) for b in defaults)
    snapshot = available_export()
    if snapshot is None:
        st.info('Import a GOOD export to score your equipped gear.')
        st.page_link('pages/4_My_Account.py', label='Import gear', query_params={'view': 'import'})
        return None
    st.caption(C.export_info(snapshot))
    export = json.loads(snapshot.read_text(encoding='utf-8-sig'))
    return tuple(build_from_good(export, build.name) for build in defaults)


def stygian_rows(result, team_type):
    estimates = dire_estimates(result)
    overhead = E.real_play_overhead(team_type)
    notes = {
        'Chizhang': 'Listed area attacks contribute 50% damage to the second ruler. The replay uses '
                    'single-target reactions and credits matching Cryo shields from Citlali’s Skill.',
        'Ancient Tree': 'Geo application and modeled blunt hits use estimated ward depletion. '
                        'The player stays close during Taking Root.',
    }
    rows = []
    for version, boss, key in E.BOSS_LIST:
        if key not in estimates:
            continue
        outcome = estimates[key]
        kill = outcome['kill']
        real = kill * overhead if kill is not None else None
        verdict = 'Fails' if real is None else ('Clears' if real <= E.LIMIT_S else 'Tight')
        rows.append(dict(version=version, boss=boss, verdict=verdict, model=kill, real=real,
                         share=outcome['share'], note=f'Unconfirmed 7.4 leak. {notes[key]}'))
    return rows


def result_tables(result, builds, boss_rows, team_type):
    gear, bosses, rotation, hits, energy = st.tabs(['Damage and gear', 'Bosses', 'Rotation', 'Hits', 'Energy'])
    damage = result.damage_by_character
    with gear:
        st.dataframe(pd.DataFrame([{
            'Character': E.display(build.name), 'Cons': f'C{build.cons}',
            'Weapon': f'{build.weapon} R{build.refinement}', 'Talents': '/'.join(map(str, build.talents)),
            'Artifacts': format_sets(dict(build.sets)),
            'Sands': stat_label(build.mains[0]), 'Goblet': stat_label(build.mains[1]), 'Circlet': stat_label(build.mains[2]),
            'DPS': round(damage[build.name] / result.duration),
        } for build in builds]), hide_index=True, width='stretch')
    with bosses:
        st.caption('7.4 Dire estimates use a 120 s fight from empty Energy with the selected build and combo.')
        C.boss_table(boss_rows, show_coverage=False, team_type=team_type)
    with rotation:
        options = range(len(result.rotations))
        i = st.selectbox('Rotation shown', options, format_func=lambda k: f'{k + 1} · {result.rotations[k]:.1f} s')
        start = result.rotations[i]
        end = result.rotations[i + 1] if i + 1 < len(result.rotations) else result.duration
        st.dataframe(pd.DataFrame([{'Time (s)': round(a.t, 2), 'Character': E.display(a.owner), 'Action': a.label}
                                   for a in result.actions if start <= a.t < end]), hide_index=True, width='stretch')
    with hits:
        if result.reactions:
            st.caption(' · '.join(f'{name} ×{count}' for name, count in result.reactions.items()))
        owners = st.multiselect('Show damage from', result.names, default=result.names, format_func=E.display)
        st.dataframe(pd.DataFrame([{'Time (s)': round(h.t, 2), 'Character': E.display(h.owner),
                                    'Hit': h.label, 'Element': h.element.title(), 'Reaction': h.reaction,
                                    'Damage': round(h.amount)}
                                   for h in result.hits if h.owner in owners]), hide_index=True, width='stretch')
    with energy:
        burst_rows = []
        for name in result.names:
            events = [e for e in result.energy if e['character'] == name]
            bursts = [e for e in events if e['event'] == 'burst']
            missed = sum(e['event'] == 'missed_burst' for e in events)
            if bursts or missed:
                burst_rows.append({'Character': E.display(name), 'Bursts': len(bursts), 'Missed': missed,
                                   'First Burst (s)': round(bursts[0]['t'], 2) if bursts else None})
        if burst_rows:
            st.dataframe(pd.DataFrame(burst_rows), hide_index=True, width='stretch')
        if result.energy:
            with st.expander('Particle and Energy events'):
                rows = pd.DataFrame(result.energy).rename(columns={'t': 'Time (s)', 'character': 'Character',
                                                                  'event': 'Event', 'source': 'Source'})
                st.dataframe(rows.round(2), hide_index=True, width='stretch')
        st.caption('Fighting Spirit and other carry resources appear in the Rotation or Hits tab.')


def show(model):
    team = TEAMS[model]
    supports = choose_supports(model)
    if model == 'neuvillette' and len(supports) != 3:
        st.info('Select exactly three supports for Neuvillette.')
        return

    gear, rotation, duration, start = st.columns([1.4, 1.6, 1, 1])
    source = gear.selectbox('Build source', ['Standard builds', 'Equipped gear'], key='_' + model + '_source')
    combo = rotation.selectbox('Combo', team.combos, key='_' + model + '_combo')
    seconds = duration.selectbox('Fight length', (120, 60, 30), format_func=lambda s: f'{s} s')
    energy = start.selectbox('Starting Energy', ('Empty', 'Full'))
    settings = dict(seconds=seconds, full_energy=energy == 'Full')
    with st.expander('Enemy settings'):
        settings['resistance'] = st.number_input('All-element resistance (%)', min_value=-100., max_value=100.,
                                                 value=10., step=5.) / 100.
        settings['freezeable'] = st.checkbox('Enemy can be Frozen', value=False)
    try:
        builds = read_builds(model, supports, source)
        if builds is None:
            return
        result = simulate(model, builds, combo=combo, **settings)
    except (ValueError, OSError) as error:
        st.warning(str(error))
        return

    dps, actions = st.columns([1, 2], vertical_alignment='center')
    dps.metric('Dummy DPS', C.fmt_dps(result.dps))
    selected_combo = combo
    if source == 'Standard builds':
        stamp = (model, builds, combo, settings)
        cache = st.session_state.get('_specialized_search')
        if actions.button('Optimize artifacts and combo', key='_' + model + '_optimize',
                          help='Searches sets, main stats, substat rolls and the listed combos with your selected weapons.'):
            with st.spinner('Scoring artifact and combo alternatives.'):
                best_builds, best_combo, best = optimize(model, builds, combo=combo, **settings)
            cache = (stamp, best_builds, best_combo, best)
            st.session_state['_specialized_search'] = cache
        if cache and cache[0] == stamp:
            _, builds, selected_combo, best = cache
            actions.metric(f'Optimized DPS · {selected_combo}', C.fmt_dps(best.dps), f'{best.dps - result.dps:+,.0f}')
            result = best
    boss_settings = dict(seconds=E.LIMIT_S, full_energy=False, freezeable=False, resistance=.10)
    boss_result = result if settings == boss_settings else simulate(model, builds, combo=selected_combo, **boss_settings)
    team_type = TEAM_TYPE.get(team.lineup[0], model)
    result_tables(result, builds, stygian_rows(boss_result, team_type), team_type)
    st.caption('Single-target estimates use modeled hit timings, aura decay and particle arrival.')
