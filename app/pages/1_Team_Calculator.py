"""Score hypothetical builds or the gear equipped in a GOOD export."""
import json

import pandas as pd
import streamlit as st

import common as C
import engine as E
import specialized_teams
from equipped_calc import (
    FLINS,
    NEUVILLETTE,
    RECORDED_DIRE,
    SETUPS,
    TEAM_TYPE,
    artifact_gap_rows,
    default_equipped_team,
    export_characters,
    recorded_dire,
    score,
    score_engine_build,
)
from gdu.equipped import available_export
from gdu.teams import TEAMS


_Q_FREQ = {1: 'Every rotation', 2: 'Every 2nd rotation', 3: 'Every 3rd rotation', -1: 'When energy is ready', 0: 'Skipped'}
_MODE_FIELDS = (
    ('tsaritsa_mode', 'Tsaritsa mode'),
    ('mitya_mode', 'Mitya mode'),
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


def timing_check(build):
    if not build or not st.toggle('Check swap timing'):
        return
    from gdu.stygian import BOSSES

    options = {'': 'Dummy', **{k: name for _, name, k in E.BOSS_LIST if k in BOSSES}}
    boss = st.selectbox('Timing test target', list(options), format_func=options.get)
    report = E.timing_report(build, boss)
    st.caption('Same gear and rotation with an extra 0, 2 or 4 frames per swap at 60 fps. '
               'The average weights each replay equally.')
    if boss:
        st.caption('Boss times use 120 seconds from zero Energy, before calibration. '
                   'A clear also requires reliable Bursts across the full fight.')
        kills = [s.kill for s in report.samples if s.reliable and s.kill is not None]
        st.write(f'**{len(kills)} of {len(report.samples)} reliable clears**')
        if len(kills) == len(report.samples):
            st.write(f'Nominal {report.nominal.kill:.2f} s · Average {sum(kills) / len(kills):.2f} s · '
                     f'Slowest {max(kills):.2f} s')
    else:
        st.write(f'**Dummy DPS** · Nominal {report.nominal.score:,.0f} · Average {report.mean_score:,.0f} · '
                 f'Worst {report.worst_score:,.0f}')
    rows = []
    for sample in report.samples:
        issues = [f'{E.display(n)} missed Burst at {t:.1f} s' for t, n in sample.misses]
        issues.extend(f'{E.display(w.character)} at {w.time:.1f} s ({w.probability:.1%} with Favonius)'
                      for w in sample.unreliable_favonius)
        row = {'Extra frames': sample.delay_frames}
        if boss:
            row['Model kill'] = 'No kill' if sample.kill is None else f'{sample.kill:.2f} s'
        else:
            row['Dummy DPS'] = f'{sample.score:,.0f}'
        row['Burst funding'] = ', '.join(issues) or 'Reliable'
        rows.append(row)
    st.dataframe(rows, hide_index=True, width='stretch', height='content')


def rotation_details(plan, diag=None):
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
            for freq in sorted(groups, key=lambda v: (v == 0, v < 0, v)):
                label = _Q_FREQ.get(freq, f'Every {freq} rotations')
                st.caption(f'{label}: {", ".join(groups[freq])}')

        notes = []
        if plan.get('catch_wait'):
            name, frames = plan['catch_wait']
            notes.append(f'Stay on {E.display(name)} for {frames} frames ({frames / 60:.2f} s) after actions to catch particles')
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

    if diag:
        if diag.get('total_missed'):
            st.warning(f"{diag['total_missed']} Burst request(s) missed due to Energy.")
        if diag.get('characters'):
            st.caption('**Energy & field time**')
            st.dataframe(pd.DataFrame([{
                'Character': E.display(r['character']),
                'Field %': r['field_pct'],
                'Bursts': r['casts'],
                'Missed': r['missed'],
                'First Q': '–' if r['first_cast'] is None else f"{r['first_cast']:.1f} s",
                'Avg gap': '–' if r['avg_gap'] is None else f"{r['avg_gap']:.1f} s",
                'ER%': r['er_pct'],
                'Wasted E': r['wasted_energy'],
            } for r in diag['characters']]), hide_index=True, width='stretch', height='content')
        if diag.get('buffs'):
            st.caption('**Buff uptime (across fight hits)**')
            st.dataframe(pd.DataFrame([{
                'Buff': r['buff'],
                'Uptime %': r['uptime_pct'],
            } for r in diag['buffs']]), hide_index=True, width='stretch', height='content')

    with st.expander('Advanced: raw simulation settings'):
        st.json(plan, expanded=False)


GAP_NOTE = (
    '**What is held constant.** One character at a time, only that character\'s artifacts change: their 4-piece set, '
    'the three main stats and the substats. Everything else stays exactly as scored above: the same four characters, '
    'constellations and talent levels, every weapon and refinement (including this character\'s own), the rotation '
    'plan, the 120 s fight, and the other three characters\' real artifacts. '
    '**Optimal** means the best theorycrafted artifacts for that spot under the optimizer\'s standard KQM-style budget '
    '(2 rolls of every substat plus 20 free rolls, at most 10 in one stat), searched with the teammates on their real '
    'gear. Energy is simulated for each candidate, so Energy Recharge is valued through the real Burst timings. '
    '**Team DPS** is the fair measure: a support\'s best artifacts can lower their own damage to raise the team\'s '
    '(for example Instructor), so their own-damage change can look large. Positive numbers mean your artifacts beat '
    'the standard budget, which real artifacts with more good rolls can do.'
)


def artifact_gap_view(result, snapshot):
    """The 'Artifacts vs optimal' tab: run gdu.artifact_gap on the equipped build when asked, then show the table."""
    st.caption('How much better or worse each character\'s real artifacts are than the optimal theorycrafted '
               'artifacts, with every other variable held constant.')
    build = result['build']
    stamp = (E.key(build['members']), json.dumps(build['plan'], sort_keys=True), str(snapshot),
             snapshot.stat().st_mtime)
    saved = st.session_state.get('artifact_gap')
    gap = saved[1] if saved and saved[0] == stamp else None
    if st.button('Compare with optimal artifacts', type='primary' if gap is None else 'secondary',
                 help='Searches the best standard-budget artifacts for each character in turn. About 15–60 seconds.'):
        bar = st.progress(0., text='Searching optimal artifacts…')

        def progress(done, total, name):
            bar.progress(done / total, text=f'Searched {done} of {total} ({E.display(name)})')

        try:
            gap = E.artifact_gap(build, progress=progress)
        except (ValueError, OSError) as error:
            st.warning(str(error))
            return
        finally:
            bar.empty()
        st.session_state['artifact_gap'] = (stamp, gap)
    if gap is None:
        st.markdown(GAP_NOTE)
        return
    rows = artifact_gap_rows(result, gap)
    st.dataframe(pd.DataFrame(rows), hide_index=True, width='stretch', height='content', column_config={
        'Your artifacts': st.column_config.TextColumn(width='medium'),
        'Optimal artifacts': st.column_config.TextColumn(width='large'),
        'Optimal rolls': st.column_config.TextColumn(width='medium'),
        'Team DPS: yours vs optimal': st.column_config.NumberColumn(format='%+.1f%%'),
        'Own DPS: yours vs optimal': st.column_config.NumberColumn(format='%+.1f%%'),
        'Team DPS, yours on all-optimal team': st.column_config.NumberColumn(format='%+.1f%%'),
        'Team DPS with optimal': st.column_config.NumberColumn(format='localized'),
    })
    if gap.get('all_optimal_dps'):
        st.caption(f"Your team: {gap['real_dps']:,.0f} DPS. Every character on their optimum at once: "
                   f"{gap['all_optimal_dps']:,.0f} DPS. The last column puts one character's real artifacts back "
                   'on that all-optimal team (an estimate: each optimum was searched with teammates on real gear).')
    st.markdown(GAP_NOTE)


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

    custom = 'Custom Stellar team'
    options = [custom] + [f'{c} · 7.2 Dire' for c in ('Flins', 'Neuvillette') if c in SETUPS]
    options += ['Compare 7.2 Dire clears'] if RECORDED_DIRE else []
    choice = custom
    if len(options) > 1:
        choice = st.selectbox('Lineup', options, format_func=lambda name: 'Custom team' if name == custom else name)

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

    if choice == custom:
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

    active_result = result
    view = 'Equipped'
    if result.get('build'):
        base_build = result['build']
        team_key = E.key(base_build['members'])
        tuned_key = (team_key, snapshot.stat().st_mtime)
        tuned_store = st.session_state.setdefault('equipped_tuned', {})
        tuned_entry = tuned_store.get(tuned_key)
        inv_build = E.saved_inventory_build(base_build['members'])
        view_key = f'_eq_view_{team_key}'

        view_options = ['Equipped']
        if tuned_entry is not None:
            view_options.append('Tuned rotation')
        if inv_build is not None:
            view_options.append('Optimized from inventory')
        if len(view_options) > 1:
            if st.session_state.get(view_key) not in view_options:
                st.session_state[view_key] = view_options[-1]
            view = st.segmented_control('Displayed gear & rotation', view_options, key=view_key, required=True)
        if view == 'Tuned rotation' and tuned_entry is not None:
            active_result = score_engine_build(tuned_entry['build'], base_result=result)
        elif view == 'Optimized from inventory' and inv_build is not None:
            active_result = score_engine_build(inv_build)

    delta = None
    if view == 'Tuned rotation':
        delta = f"{active_result['dps'] - result['dps']:+,.0f} vs equipped"
    elif view == 'Optimized from inventory':
        delta = f"{active_result['dps'] - result['dps']:+,.0f} vs equipped"
    st.metric('Dummy DPS', C.fmt_dps(active_result['dps']), delta=delta,
              help='Talent levels come from your imported account (owned characters below level 80 default to 10).')
    if result.get('build'):
        tune, inv = st.columns(2)
        if tune.button('Tune rotation', help='Keeps your equipped gear exactly and searches the rotation (turn order, Bursts, timing).'):
            with st.spinner('Tuning the rotation…'):
                tuned, before = E.tune_rotation(base_build)
            tuned_store[tuned_key] = {'build': tuned, 'before': before}
            st.session_state[view_key] = 'Tuned rotation'
            st.rerun()
        if inv.button('Optimize with my artifacts', help='Picks the best pieces from your whole GOOD inventory for this team, plus weapons and rotation. 2–5 minutes.'):
            try:
                with st.spinner('Searching your artifacts…'):
                    E.optimise_from_inventory(base_build['members'], build=base_build)
            except ValueError as error:
                st.warning(str(error))
            else:
                st.session_state[view_key] = 'Optimized from inventory'
                st.rerun()
        if view == 'Optimized from inventory' and active_result.get('pieces'):
            moves = [p for p in active_result['pieces'] if p['move']]
            if moves:
                st.caption(f'{len(moves)} pieces to move from your GOOD inventory:')
                st.dataframe(pd.DataFrame([{'To': E.display(p['character']), 'Slot': p['slot'], 'Set': E.readable_set(p['set']),
                                            'Main stat': E.STAT.get(p['main'], p['main']), 'From': p['from_']}
                                           for p in moves]), hide_index=True, width='stretch', height='content')
            else:
                st.caption('Everything is already on the right character.')
            st.caption('Weapons: ' + E.weapons_line(active_result['build']['members'], active_result['build']['gear']))
    labels = ['Bosses', 'Gear', 'Rotation'] + (['Artifacts vs optimal'] if active_result.get('build') else [])
    tabs = st.tabs(labels)
    bosses, gear, rotation = tabs[:3]
    if active_result.get('build'):
        with tabs[3]:
            artifact_gap_view(active_result, snapshot)
    with bosses:
        team_type = TEAM_TYPE.get(choice.split(' · ')[0], 'stellar')
        C.boss_table(active_result['bosses'], show_coverage=choice == custom, team_type=team_type)
    with gear:
        gear_table([{
            'Character': row['character'], 'Cons': f"C{row['constellation']}",
            'Weapon': f"{row['weapon']} R{row['refinement']}",
            'Artifacts': row['sets'], 'Sands': row['sands'],
            'Goblet': row['goblet'], 'Circlet': row['circlet'], 'DPS': row['dps'],
        } for row in active_result['builds']])
    with rotation:
        rotation_details(active_result['plan'], C.diagnostics(active_result['build']) if active_result.get('build') else None)
        timing_check(active_result.get('build'))


def build_search_view(fight, generic=False):
    if generic:
        st.caption('Generic mode: a hypothetical account. Nothing owned, gold counted from scratch, talents at 10, '
                   'four-stars at R5 (weapon-banner ones at R1), signatures bought with the character. Stygian fight.')
        members = C.team_picker('generic', ('Tsaritsa', 'Odette', 'Mitya', 'Alyosha'), generic=True)
        gold, why = E.generic_gold(members)
    else:
        members = C.team_picker('calc', E.default_team(E.load_account()))
        gold, why = E.gold_cost(members, E.load_account())
    if E.names_has(members, 'Pingmo'):
        st.caption('Pingmo uses a pre-release 7.4 kit with estimated rotation timings.')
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
        rotation_details(build['plan'], C.diagnostics(build))
        timing_check(build)

    problems = E.rule_problems(members)
    if problems:
        with st.expander('Team notes'):
            for problem in problems:
                st.write(problem)


C.setup('Team Calculator')
st.title('Team Calculator')

state = st.session_state
incoming = state.pop('calc_open_team', None)
incoming_mode = state.pop('calc_open_mode', 'Build search')
if incoming:
    prefix = 'generic' if incoming_mode == 'Generic' else 'calc'
    state[f'{prefix}_selection'] = [name for name, _, _ in incoming]
    state[f'{prefix}_settings'] = {name: (cons, signature) for name, cons, signature in incoming}
    state['calc_last_mode'] = incoming_mode
    state.pop(f'_{prefix}_names', None)
    state.pop('_calc_mode', None)
    state['_calculator_archetype'] = 'stellar'
    for name, _, _ in incoming:
        state.pop(f'_{prefix}_cons_{name}', None)
        state.pop(f'_{prefix}_sig_{name}', None)

archetype = st.selectbox('Archetype', ('stellar', *TEAMS), key='_calculator_archetype',
                         format_func=lambda key: 'General / Stellar' if key == 'stellar' else TEAMS[key].title)
if archetype != 'stellar':
    specialized_teams.show(archetype)
    st.stop()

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
