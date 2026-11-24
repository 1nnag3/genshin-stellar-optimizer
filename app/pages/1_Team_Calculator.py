"""Score hypothetical builds or the gear equipped in a GOOD export."""
import json
import re

import pandas as pd
import streamlit as st

import common as C
import engine as E
from equipped_calc import FLINS, NEUVILLETTE, SANDRONE, recorded_dire, score
from gdu.calibration import mitya_calibrated
from gdu.equipped import available_export


def readable_key(key):
    return re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', key)


def gear_table(rows):
    st.dataframe(pd.DataFrame(rows), hide_index=True, width='stretch', column_config={
        'DPS': st.column_config.NumberColumn('DPS', format='localized'),
    })


def rotation_details(plan):
    if plan.get('order'):
        st.write(' → '.join(E.display(name) for name in plan['order']))
        bursts = ', '.join(E.display(name) for name, every in plan.get('q_every', {}).items() if every)
        st.caption(f'Bursts used: {bursts or "None"}')
    with st.expander('Simulation settings'):
        st.json(plan, expanded=False)


def equipped_view():
    snapshot = available_export()
    if snapshot is None:
        st.info('Save a Genshin Optimizer export to use equipped gear.')
        st.page_link('pages/4_My_Account.py', label='Import gear', icon=':material/arrow_forward:', query_params={'view': 'import'})
        return

    label, link = st.columns([3, 1])
    date = re.search(r'\d{4}-\d{2}-\d{2}', snapshot.stem)
    label.caption(f'Gear export: {date.group()}' if date else 'Using your saved gear export.')
    link.page_link('pages/4_My_Account.py', label='Update gear', query_params={'view': 'import'})
    try:
        export = json.loads(snapshot.read_text(encoding='utf-8-sig'))
    except (ValueError, OSError) as error:
        st.warning(f'Could not read the gear export. {error}')
        return

    from equipped_calc import SETUPS, RECORDED_DIRE
    options = ['Custom Stellar team'] + [f'{c} · 7.2 Dire' for c in ('Flins', 'Neuvillette') if c in SETUPS]
    options += ['Compare 7.2 Dire clears'] if RECORDED_DIRE else []
    choice = st.selectbox('Lineup', options)
    if choice == 'Compare 7.2 Dire clears':
        try:
            with st.spinner('Calculating clear times…'):
                comparison = recorded_dire(export)
        except ValueError as error:
            st.warning(str(error))
            return
        st.dataframe(pd.DataFrame([
            {'Carry': row['team'], 'Boss': row['boss'], 'Recorded': row['actual'],
             'Estimated time': row['real'], 'Model time': row['model']}
            for row in comparison
        ]), hide_index=True, width='stretch', column_config={
            'Recorded': st.column_config.NumberColumn(format='%.0f s'),
            'Estimated time': C.TIME_COLUMN,
            'Model time': st.column_config.NumberColumn('Simulated time', format='%.0f s'),
        })
        for row in comparison:
            if row['note']:
                st.caption(f"{row['team']} · {row['note']}")
        return

    if choice == 'Custom Stellar team':
        lineup = C.team_picker('equipped', SANDRONE, names_only=True)
    else:
        lineup = FLINS if choice.startswith('Flins') else NEUVILLETTE
        st.caption(' · '.join(lineup))
    try:
        with st.spinner('Calculating equipped build…'):
            result = score(export, lineup)
    except (ValueError, OSError) as error:
        st.warning(str(error))
        return

    st.metric('Dummy DPS', C.fmt_dps(result['dps']), help='Talent levels come from your imported account (owned characters below level 80 count as unbuilt, at 10). Rotations follow the simulator.')
    bosses, gear, rotation = st.tabs(['Bosses', 'Gear', 'Rotation'])
    with bosses:
        C.boss_table(result['bosses'], show_coverage=choice == 'Custom Stellar team')
    with gear:
        gear_table([{
            'Character': row['character'], 'Cons.': f"C{row['constellation']}",
            'Weapon': f"{readable_key(row['weapon'])} R{row['refinement']}",
            'Artifacts': readable_key(row['sets']), 'Sands': E.STAT.get(row['sands'], row['sands']),
            'Goblet': E.STAT.get(row['goblet'], row['goblet']), 'Circlet': E.STAT.get(row['circlet'], row['circlet']),
            'DPS': row['dps'],
        } for row in result['builds']])
    with rotation:
        rotation_details(result['plan'])


def build_search_view():
    members = C.team_picker('calc', SANDRONE)
    fight = st.selectbox('Fight', list(E.FIGHTS), format_func=lambda f: E.FIGHTS[f][0],
                         help='Stygian is the default for every result. The other settings re-score the build; Optimize tunes it for that fight.')
    gold, why = E.gold_cost(members, E.load_account())
    try:
        with st.spinner('Loading build…'):
            build, source = C.find(members, fight)
    except ValueError as error:
        st.warning(str(error))
        return

    source_label = {'optimised': 'Optimized', 'saved': 'Saved build', 'adapted': 'Adapted build', 'quick estimate': 'Quick estimate',
                    're-scored': 'Stygian build re-scored for this fight; Optimize to tune it'}
    dps, cost, action = st.columns([1, 1, 2], vertical_alignment='center')
    dps.metric('Dummy DPS', C.fmt_dps(build['dps']), help=source_label[source])
    cost.metric('Extra gold', 'Unavailable' if gold is None else gold, help=why)
    if action.button('Optimize gear and rotation', type='primary', help='Runs a deeper search and saves the build. Usually takes 1–3 minutes.'):
        with st.spinner('Optimizing gear and rotation…'):
            E.optimise(members, fight=fight)
        C._find.clear()
        st.rerun()
    if source == 'quick estimate':
        st.caption('Quick estimate. Optimize to run a deeper search for this team.')
    elif why:
        st.caption(why)

    bosses, gear, rotation = st.tabs(['Bosses', 'Gear', 'Rotation'])
    with bosses:
        if fight != 'stygian':
            st.caption('Boss times always use the Stygian fight (120 s from 0 Energy).')
        with st.spinner('Calculating clear times…'):
            C.boss_table(C.bosses(build))
    with gear:
        gear_table([{
            'Character': E.display(row['character']), 'Cons.': row['constellation'], 'Weapon': row['weapon'],
            'Artifacts': row['artifacts'], 'Sands': row['sands'], 'Goblet': row['goblet'],
            'Circlet': row['circlet'], 'DPS': row['dps'],
        } for row in C.breakdown(build)])
    with rotation:
        rotation_details(build['plan'])

    problems = E.rule_problems(members)
    mitya = any(m[0] == 'Mitya' for m in members) and build['plan'].get('mitya_mode') == 'overload'
    sucrose = any(m[0] == 'Sucrose' for m in members)
    if problems or mitya or sucrose:
        with st.expander('Team notes'):
            for problem in problems:
                st.write(problem)
            if mitya:
                st.caption(f'Mitya’s community-chart benchmark is about {C.fmt_dps(mitya_calibrated(build["dps"]))} dummy DPS. '
                           'Dire clear estimates use the simulator’s damage.')
            if sucrose:
                st.caption('For builds saved before the Nov 20 Sucrose update, optimize again to refresh her gear and rotation.')


C.setup('Team Calculator')
st.title('Team Calculator')

state = st.session_state
incoming = state.pop('calc_open_team', None)
if incoming:
    state['calc_selection'] = [name for name, _, _ in incoming]
    state['calc_settings'] = {name: (cons, signature) for name, cons, signature in incoming}
    state['calc_last_mode'] = 'Build search'
    state.pop('_calc_names', None)
    state.pop('_calc_mode', None)
    for name, _, _ in incoming:
        state.pop(f'_calc_cons_{name}', None)
        state.pop(f'_calc_sig_{name}', None)

mode = st.segmented_control('Gear source', ['Build search', 'Equipped gear'],
                            default=state.get('calc_last_mode', 'Build search'), required=True, key='_calc_mode')
state['calc_last_mode'] = mode
if mode == 'Equipped gear':
    equipped_view()
else:
    build_search_view()
