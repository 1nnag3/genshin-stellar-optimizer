"""Search saved teams by carry, boss, and gold budget."""
import pandas as pd
import streamlit as st

import common as C
import engine as E

C.setup('Cheapest Clear')
st.title('Cheapest Clear')

bosses = {key: f'{name} · {version}' for version, name, key in E.BOSS_LIST}
with st.form('clear_filters', border=False):
    carry_col, boss_col, budget_col = st.columns([2, 3, 2])
    carry = carry_col.selectbox('Carry', ['Sandrone', 'Vesna', 'Tsaritsa', 'Mitya', 'Danica', 'CMC'], format_func=E.display)
    boss = boss_col.selectbox('Boss', list(bosses), format_func=bosses.get)
    budget = budget_col.number_input('Extra gold', min_value=0, max_value=10, value=8, step=1)
    run = st.form_submit_button('Find a clear', type='primary')

if run:
    bar = st.progress(0., text='Checking saved teams…')
    rows = E.cheapest_clear(carry, boss, E.load_account(), budget, progress=lambda progress: bar.progress(progress))
    bar.empty()
    st.session_state['clear_results'] = carry, boss, budget, rows

search = st.session_state.get('clear_results')
if search is None:
    st.caption('Searches saved builds from your current account. A clear must fit within 120 seconds.')
    st.stop()

carry, boss, budget, rows = search
st.caption(f'{E.display(carry)} / {bosses[boss]} / Up to {budget} gold')
if not rows:
    st.info('No saved teams fit this carry and budget. Try a higher budget or a different carry.')
    st.stop()

clears = [row for row in rows if row['verdict'] == 'Clears']
if clears:
    best = min(clears, key=lambda row: (row['gold'], row['real']))
    st.success(f"{best['gold']} gold · {C.fmt_s(best['real'])} estimated clear")
    st.write(best['team'])
    if st.button('Open team in Calculator'):
        st.session_state['calc_open_team'] = best['members']
        st.switch_page('pages/1_Team_Calculator.py')
else:
    st.info(f'No clear found within {budget} gold. The closest saved builds are below.')

by_gold = {}
for row in sorted(rows, key=lambda r: (r['real'] if r['real'] is not None else float('inf'), -r['share'])):
    by_gold.setdefault(row['gold'], row)
st.dataframe(pd.DataFrame([
    {'Gold': gold, 'Result': C.VERDICT_LABELS[row['verdict']], 'Estimated time': row['real'],
     'HP dealt': row['share'], 'Team': row['team'], 'Dummy DPS': row['dps']}
    for gold, row in sorted(by_gold.items())
]), hide_index=True, width='stretch', column_config={
    'Estimated time': C.TIME_COLUMN,
    'HP dealt': st.column_config.ProgressColumn(min_value=0, max_value=1, format='percent'),
    'Dummy DPS': st.column_config.NumberColumn(format='localized'),
})
with st.expander('Search rules'):
    st.write('Each new limited character, constellation, or signature costs 1 gold. Limited characters are capped at C2. '
             'Each team includes a healer or shielder. The search tests the strongest saved builds at each gold level.')
