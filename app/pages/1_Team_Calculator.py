"""Score hypothetical builds or the gear equipped in a GOOD export."""
import json

import pandas as pd
import streamlit as st

import common as C
import engine as E
from equipped_calc import (
    FLINS,
    NEUVILLETTE,
    RECORDED_DIRE,
    SETUPS,
    default_equipped_team,
    export_characters,
    recorded_dire,
    score,
)
from gdu.equipped import available_export


_Q_FREQ = {1: 'Every rotation', 2: 'Every 2nd rotation', 3: 'Every 3rd rotation', 0: 'Skipped'}
_MODE_FIELDS = (
    ('tsaritsa_mode', 'Tsaritsa mode'),
    ('mitya_mode', 'Mitya mode'),
    ('danica_mode', 'Danica mode'),
    ('sandrone_q_mode', 'Sandrone Burst'),
    ('carry_mode', 'Carry mode'),
    ('cmc_combo', 'Cryo Traveler combo'),
)


def gear_table(rows):
    total = sum(row['DPS'] for row in rows)
    formatted = [
        {**row, 'DPS': int(round(row['DPS'])),
         'Share': int(round(100 * row['DPS'] / total)) if total > 0 else 0}
        for row in rows
    ]
    st.dataframe(pd.DataFrame(formatted), hide_index=True, width='stretch', height='content', column_config={
        'Weapon': st.column_config.TextColumn(width='medium'),
        'Artifacts': st.column_config.TextColumn(width='large'),
        'DPS': st.column_config.NumberColumn('DPS', format='localized'),
        'Share': st.column_config.NumberColumn('Share', format='%d%%'),
    })


def rotation_details(plan):
    if plan.get('order'):
        st.write(' → '.join(E.display(name) for name in plan['order']))
        opening = plan.get('opening_order')
        if opening and list(opening) != list(plan['order']):
            st.caption('Opening: ' + ' → '.join(E.display(name) for name in opening))

        q_every = plan.get('q_every', {})
        if q_every:
            groups = {}
            for name in plan['order']:
                if name in q_every:
                    freq = int(q_every[name])
                    groups.setdefault(freq, []).append(E.short_display(name))
            for freq in sorted(groups, key=lambda v: (v == 0, v)):
                label = _Q_FREQ.get(freq, f'Every {freq} rotations')
                st.caption(f'{label}: {", ".join(groups[freq])}')

        notes = []
        active = set(plan['order'])
        for field, title in _MODE_FIELDS:
            val = plan.get(field)
            if not val:
                continue
            owner = field.split('_')[0].capitalize()
            if owner == 'Carry' or owner in active or (field == 'cmc_combo' and 'CMC' in active):
                notes.append(f'{title}: {val}')
        if 'Sandrone' in active and plan.get('ca_beams') is not None:
            notes.append(f"Sandrone Charged Attacks: {plan['ca_beams']}")
        if notes:
            st.caption(' · '.join(notes))

    with st.expander('Advanced: raw simulation settings'):
        st.json(plan, expanded=False)


def equipped_view():
    snapshot = available_export()
    if snapshot is None:
        st.info('Save a Genshin Optimizer export to score your equipped gear.')
        st.page_link('pages/4_My_Account.py', label='Import gear', icon=':material/arrow_forward:', query_params={'view': 'import'})
        return

    with st.container(horizontal=True, horizontal_alignment='distribute', vertical_alignment='center'):
        st.caption(f'Gear export: {C.export_info(snapshot)}')
        st.page_link('pages/4_My_Account.py', label='Update gear', query_params={'view': 'import'})

    try:
        export = json.loads(snapshot.read_text(encoding='utf-8-sig'))
    except (ValueError, OSError) as error:
        st.warning(f'Could not read the gear export. {error}')
        return

    options = ['Custom Stellar team'] + [f'{c} · 7.2 Dire' for c in ('Flins', 'Neuvillette') if c in SETUPS]
    options += ['Compare 7.2 Dire clears'] if RECORDED_DIRE else []
    choice = st.selectbox('Lineup', options) if len(options) > 1 else 'Custom Stellar team'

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
        ]), hide_index=True, width='stretch', height='content', column_config={
            'Recorded': st.column_config.NumberColumn(format='%.0f s'),
            'Estimated time': C.TIME_COLUMN,
            'Model time': st.column_config.NumberColumn('Simulated time', format='%.0f s'),
        })
        for row in comparison:
            if row['note']:
                st.caption(f"{row['team']} · {row['note']}")
        return

    if choice == 'Custom Stellar team':
        available = export_characters(export)
        if len(available) < 4:
            st.info(f'Found {len(available)} supported level-90 characters with weapons in this export. '
                    'Add at least 4 built characters to score an equipped team.')
            return
        lineup = C.team_picker('equipped', default_equipped_team(available), names_only=True, options=available)
    else:
        lineup = FLINS if choice.startswith('Flins') else NEUVILLETTE
        st.caption(' · '.join(E.display(name) for name in lineup))

    try:
        with st.spinner('Calculating equipped build…'):
            result = score(export, lineup)
    except (ValueError, OSError) as error:
        st.warning(str(error))
        return

    st.metric('Dummy DPS', C.fmt_dps(result['dps']),
              help='Talent levels come from your imported account (owned characters below level 80 default to 10).')
    if result.get('build'):
        tune, inv = st.columns(2)
        if tune.button('Tune rotation', help='Keeps your equipped gear exactly and searches the rotation (turn order, Bursts, timing).'):
            with st.spinner('Tuning the rotation…'):
                tuned, before = E.tune_rotation(result['build'])
            st.success(f"Rotation tuned: {before:,.0f} → {tuned['dps']:,.0f} DPS with the same gear.")
            st.session_state['tuned_plan'] = tuned['plan']
        if inv.button('Optimize with my artifacts', help='Picks the best pieces from your whole GOOD inventory for this team, plus weapons and rotation. 2–5 minutes.'):
            acc = E.load_account()
            team = [[n, acc.get(n, {}).get('cons', 0), bool(acc.get(n, {}).get('signature', False))] for n in sorted(lineup)]
            try:
                with st.spinner('Searching your artifacts…'):
                    out = E.optimise_from_inventory(team)
            except ValueError as error:
                st.warning(str(error))
            else:
                st.success(f"With your artifacts: {out['dps']:,.0f} DPS (currently equipped: {out['start_dps']:,.0f}).")
                moves = [p for p in out['pieces'] if p['move']]
                if moves:
                    st.dataframe(pd.DataFrame([{'To': E.display(p['character']), 'Slot': p['slot'], 'Set': p['set'],
                                                'Main stat': E.STAT.get(p['main'], p['main']), 'From': p['from_']}
                                               for p in moves]), hide_index=True, width='stretch')
                st.caption('Weapons: ' + ', '.join(f"{E.display(m[0])}: {g['weapon']}" for m, g in zip(out['members'], out['gear'])))
    bosses, gear, rotation = st.tabs(['Bosses', 'Gear', 'Rotation'])
    with bosses:
        C.boss_table(result['bosses'], show_coverage=choice == 'Custom Stellar team')
    with gear:
        gear_table([{
            'Character': row['character'], 'Cons': f"C{row['constellation']}",
            'Weapon': f"{row['weapon']} R{row['refinement']}",
            'Artifacts': row['sets'], 'Sands': row['sands'],
            'Goblet': row['goblet'], 'Circlet': row['circlet'], 'DPS': row['dps'],
        } for row in result['builds']])
    with rotation:
        rotation_details(result['plan'])


def build_search_view(fight, generic=False):
    if generic:
        st.caption('Generic mode: a hypothetical account. Nothing owned, gold counted from scratch, talents at 10, '
                   'four-stars at R5 (weapon-banner ones at R1), signatures bought with the character. Stygian fight.')
        members = C.team_picker('generic', ('Tsaritsa', 'Odette', 'Mitya', 'Alyosha'), generic=True)
        gold, why = E.generic_gold(members)
    else:
        members = C.team_picker('calc', E.default_team(E.load_account()))
        gold, why = E.gold_cost(members, E.load_account())
    try:
        with st.spinner('Loading build…'):
            build, source = C.find_generic(members) if generic else C.find(members, fight)
    except ValueError as error:
        st.warning(str(error))
        return

    source_caption = {
        'optimised': 'Optimized build',
        'saved': 'Saved library build',
        'adapted': 'Adapted from a saved build of the same team',
        'quick estimate': 'Quick estimate — click Optimize for a deeper gear and rotation search',
        're-scored': 'Stygian build re-scored for this fight — click Optimize to tune for this setting',
    }
    dps, cost, action = st.columns([1, 1, 2], vertical_alignment='center')
    dps.metric('Dummy DPS', C.fmt_dps(build['dps']))
    cost.metric('Gold from scratch' if generic else 'Extra gold', 'Unavailable' if gold is None else gold,
                help=why or ('1 gold per limited 5-star, constellation, or signature.' if generic else
                             '1 gold per new limited 5-star, constellation, or signature beyond your roster.'))
    if action.button('Optimize gear and rotation', type='primary',
                     help='Runs a deeper search and saves the build locally. Usually takes 1–3 minutes.'):
        with st.spinner('Optimizing gear and rotation…'):
            if generic:
                E.optimise_generic(members)
            else:
                E.optimise(members, fight=fight)
        C._find.clear()
        C._find_generic.clear()
        st.rerun()

    status_parts = [source_caption[source]]
    if why:
        status_parts.append(why)
    st.caption(' · '.join(status_parts))

    bosses, gear, rotation = st.tabs(['Bosses', 'Gear', 'Rotation'])
    with bosses:
        if fight != 'stygian':
            st.caption('Boss clear times always use Stygian Onslaught (120 s from 0 Energy).')
        with st.spinner('Calculating clear times…'):
            C.boss_table(C.bosses(build))
    with gear:
        gear_table([{
            'Character': E.display(row['character']), 'Cons': row['constellation'],
            'Weapon': row['weapon'], 'Artifacts': row['artifacts'],
            'Sands': row['sands'], 'Goblet': row['goblet'],
            'Circlet': row['circlet'], 'DPS': row['dps'],
        } for row in C.breakdown(build)])
    with rotation:
        rotation_details(build['plan'])

    problems = E.rule_problems(members)
    if problems:
        with st.expander('Team notes'):
            for problem in problems:
                st.write(problem)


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

mode_col, fight_col = st.columns([2, 3], vertical_alignment='bottom')
with mode_col:
    mode = st.segmented_control('Gear source', ['Build search', 'Equipped gear', 'Generic'],
                                default=state.get('calc_last_mode', 'Build search'), required=True, key='_calc_mode')
state['calc_last_mode'] = mode

if mode == 'Equipped gear':
    equipped_view()
elif mode == 'Generic':
    build_search_view('stygian', generic=True)
else:
    with fight_col:
        fight = st.selectbox('Fight', list(E.FIGHTS), format_func=lambda f: E.FIGHTS[f][0],
                             help='Stygian is the default. Other settings re-score the build; Optimize tunes it for that fight.')
    build_search_view(fight)
