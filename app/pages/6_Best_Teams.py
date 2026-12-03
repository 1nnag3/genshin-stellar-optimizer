"""Best Teams: the strongest teams on your account today, or the best team per carry at N gold in Generic mode.

On my account: every legal team from your roster (no extra gold), re-scored under today's rules (app/engine.best_account_teams);
the leaders can be optimised with the standard substat budget or with your real artifacts (gdu.inventory).
Generic: runs scripts/best_team_by_gold.py (the same search the reports use) for one carry and gold budget.
"""
import json
import subprocess
import sys

import pandas as pd
import streamlit as st

import common as C
import engine as E

C.setup('Best Teams')
st.title('Best Teams')

mine, generic = st.tabs(['On my account', 'Generic (any account, N gold)'])

with mine:
    st.write('The strongest teams you can field today: your roster, constellations, talents and weapons, no extra gold.')
    a, b = st.columns(2)
    require = a.checkbox('Require a healer or shielder', value=True, key='best_require')
    top = b.slider('How many teams', 5, 25, 10, key='best_top')
    if st.button('Find my best teams', type='primary'):
        bar = st.progress(0., text='Scoring teams…')
        result = E.best_account_teams(top=top, require_protector=require,
                                      progress=lambda i, n: bar.progress(i / n, text=f'Scoring team {i} of {n}…'))
        bar.empty()
        st.session_state['best_result'] = result
    result = st.session_state.get('best_result')
    if result:
        rows = result['rows']
        st.caption(f"{result['checked']} teams with a damage dealer scored (Stygian dummy, quick estimates for teams "
                   'without a saved build; optimise a team for its exact number).')
        if not rows:
            st.info('No legal teams found in your current roster. Add characters in My Account or uncheck the sustain requirement.')
        else:
            st.dataframe(pd.DataFrame([{'#': i + 1, 'Team': r['team'], 'Carry': E.display(r['carry']), 'DPS': round(r['dps']),
                                        'Weapons': r.get('weapons', ''), 'Build': r['source']} for i, r in enumerate(rows)]),
                         hide_index=True, width='stretch', column_config={'DPS': st.column_config.NumberColumn(format='%d')})
            pick = st.selectbox('Team', range(len(rows)), format_func=lambda i: f"#{i + 1}  {rows[i]['team']}")
            team = rows[pick]['members']
            x, y, z = st.columns(3)
            if x.button('Optimize (standard substats)', help='Deeper gear and rotation search with the theorycrafted budget, 1–3 minutes.'):
                with st.spinner('Optimizing…'):
                    out = E.optimise(team)
                C._find.clear()
                rows[pick]['dps'] = out['dps']
                rows[pick]['source'] = 'optimised'
                rows[pick]['weapons'] = E.weapons_line(out['members'], out['gear'])
                st.success(f"{rows[pick]['team']}: {out['dps']:,.0f} DPS (saved; Team Calculator shows it).")
                st.caption('Weapons: ' + E.weapons_line(out['members'], out['gear']))
            if y.button('Optimize with my artifacts', help='Picks real pieces from your GOOD export, team-wide, plus weapons and rotation. 2–5 minutes.'):
                try:
                    with st.spinner('Searching your artifacts…'):
                        E.optimise_from_inventory(team)
                except ValueError as error:
                    st.warning(str(error))
                else:
                    st.rerun()
            if z.button('Open in Team Calculator', key='best_open_mine'):
                st.session_state['calc_open_team'] = team
                st.session_state['calc_open_mode'] = 'Build search'
                st.switch_page('pages/1_Team_Calculator.py')
            saved_inv = E.saved_inventory_build(team)
            if saved_inv:
                st.success(f"With your artifacts: {saved_inv['dps']:,.0f} DPS (currently equipped: {saved_inv['start_dps']:,.0f}).")
                moves = [p for p in saved_inv.get('pieces', []) if p['move']]
                st.write(f'{len(moves)} pieces to move:' if moves else 'Everything is already on the right character.')
                if moves:
                    st.dataframe(pd.DataFrame([{'To': E.display(p['character']), 'Slot': p['slot'], 'Set': E.readable_set(p['set']),
                                                'Main stat': E.STAT.get(p['main'], p['main']), 'From': p['from_']}
                                               for p in moves]), hide_index=True, width='stretch')
                st.caption('Weapons: ' + E.weapons_line(saved_inv['members'], saved_inv['gear']))

with generic:
    ladder = E.generic_ladder()
    if ladder and ladder.get('carries'):
        st.subheader('Ladder: best team per carry, 1–12 gold')
        carries = [c for c in ('Sandrone', 'Vesna', 'Tsaritsa', 'Mitya', 'Mizuki') if c in ladder['carries']]
        levels = sorted({int(g) for c in carries for g in ladder['carries'][c]})
        cell = lambda c, g: ladder['carries'][c].get(str(g))
        st.dataframe(pd.DataFrame([{'Gold': g, **{E.display(c): round(cell(c, g)['dps']) if cell(c, g) else None for c in carries}}
                                   for g in levels]), hide_index=True, width='stretch',
                     column_config={E.display(c): st.column_config.NumberColumn(format='%d') for c in carries})
        which = st.selectbox('Teams for', carries, format_func=lambda c: E.display(c) + (' (on field)' if c in ('Tsaritsa', 'Mitya') else ''))
        ladder_rows = [(g, cell(which, g)) for g in levels if cell(which, g)]
        st.dataframe(pd.DataFrame([{'Gold': g, 'Team': E.label(rec['members']), 'DPS': round(rec['dps']),
                                    'Weapons': E.weapons_line(rec['members'], rec['gear'], generic=True)}
                                   for g, rec in ladder_rows]),
                     hide_index=True, width='stretch', column_config={'DPS': st.column_config.NumberColumn(format='%d')})
        if ladder_rows:
            lcol1, lcol2 = st.columns([3, 1], vertical_alignment='bottom')
            lpick = lcol1.selectbox('Inspect ladder team', range(len(ladder_rows)),
                                    format_func=lambda i: f"{ladder_rows[i][0]}g · {E.label(ladder_rows[i][1]['members'])}")
            if lcol2.button('Open in Calculator', key='open_ladder_team'):
                st.session_state['calc_open_team'] = ladder_rows[lpick][1]['members']
                st.session_state['calc_open_mode'] = 'Generic'
                st.switch_page('pages/1_Team_Calculator.py')
        st.caption(f"Built {ladder.get('built', '?')} by scripts/generic_ladder.py. {ladder.get('rules', '')}")
        st.divider()
        st.subheader('Search one carry and budget')
    st.write('The best team for one carry at a gold budget, from scratch (Generic mode): the same search the reports use. '
             'It runs for up to the time you set and stops early once it stops improving.')
    a, b, c = st.columns(3)
    carry = a.selectbox('Carry', ['Sandrone', 'Vesna', 'Tsaritsa', 'Mitya', 'Mizuki'],
                        format_func=lambda n: E.display(n) + (' (on field)' if n in ('Tsaritsa', 'Mitya') else ''))
    gold = b.slider('Gold', 1, 12, 8)
    minutes = c.slider('Minutes (at most)', 2, 20, 8)
    from gdu.account import MITYA_POOL, MIZUKI_POOL, SANDRONE_POOL, TSARITSA_POOL, VESNA_POOL
    carry_pools = {
        'Sandrone': SANDRONE_POOL,
        'Vesna': VESNA_POOL,
        'Tsaritsa': TSARITSA_POOL,
        'Mitya': MITYA_POOL,
        'Mizuki': MIZUKI_POOL,
    }
    pool = sorted(set(carry_pools[carry]) - {carry})
    ban = st.multiselect('Leave out', pool, format_func=E.display, help='Characters the search may not use, e.g. one you will never pull.')
    if st.button('Run the search', type='primary', key='generic_run'):
        suffix = f'_app_{gold}g' + ('_no_' + '_'.join(sorted(ban)) if ban else '')
        cmd = [sys.executable, str(E.ROOT / 'scripts/best_team_by_gold.py'), '--carries', carry, '--gold', str(gold),
               '--minutes', str(minutes), '--suffix', suffix] + (['--tsaritsa-c6'] if carry == 'Tsaritsa' else [])
        if ban:
            cmd += ['--ban', ','.join(ban)]
        with st.spinner(f'Searching {gold}-gold {E.display(carry)} teams (up to {minutes} minutes)…'):
            run = subprocess.run(cmd, cwd=E.ROOT, capture_output=True, text=True, encoding='utf-8', errors='replace')
        out = E.ROOT / 'results/unified/best_team_by_gold' / f'targets_{carry}{suffix}.json'
        if run.returncode or not out.exists():
            st.error('The search failed.' if run.returncode else 'No legal protected team exists for those filters.')
            if run.stdout or run.stderr:
                st.code(run.stdout[-2000:] + run.stderr[-2000:])
        else:
            st.session_state['generic_result'] = (carry, gold, json.loads(out.read_text(encoding='utf-8')), ban)
            E._GENERIC_CACHE.clear()
            C._find_generic.clear()
    res = st.session_state.get('generic_result')
    if res:
        carry, gold, data, ban = res if len(res) == 4 else (*res, [])
        rows = sorted(data.values(), key=lambda r: -r['dps'])[:10]
        st.dataframe(pd.DataFrame([{'#': i + 1, 'Team': E.label(r['members']), 'DPS': round(r['dps']),
                                    'Weapons': E.weapons_line(r['members'], r['gear'], generic=True)} for i, r in enumerate(rows)]),
                     hide_index=True, width='stretch', column_config={'DPS': st.column_config.NumberColumn(format='%d')})
        if rows:
            gcol1, gcol2 = st.columns([3, 1], vertical_alignment='bottom')
            gpick = gcol1.selectbox('Inspect search result', range(len(rows)),
                                    format_func=lambda i: f"#{i + 1} · {E.label(rows[i]['members'])}")
            if gcol2.button('Open in Calculator', key='open_generic_result'):
                st.session_state['calc_open_team'] = rows[gpick]['members']
                st.session_state['calc_open_mode'] = 'Generic'
                st.switch_page('pages/1_Team_Calculator.py')
        left = f" Left out: {', '.join(E.display(n) for n in ban)}." if ban else ''
        st.caption(f'{gold} gold, {E.display(carry)}.{left}')
