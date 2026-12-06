"""Search saved teams by carry, boss, and gold budget."""
import pandas as pd
import streamlit as st

import common as C
import engine as E

C.setup('Cheapest Clear')
st.title('Cheapest Clear')

if E.saved_build_count() == 0:
    st.info('No saved builds yet. Optimize teams in Team Calculator first, or generate a local build library.')
    st.page_link('pages/1_Team_Calculator.py', label='Open Team Calculator', icon=':material/arrow_forward:')
    st.stop()

bosses = {key: f'{name} · {version}' + (' leak' if key in E.BOSS_NOTES else '')
          for version, name, key in E.BOSS_LIST}
with st.form('clear_filters', border=False):
    carry_col, boss_col, budget_col = st.columns([2, 3, 2])
    carry = carry_col.selectbox('Carry', ['Sandrone', 'Vesna', 'Tsaritsa', 'Mitya', 'Mizuki', 'CMC'], format_func=E.display)
    boss = boss_col.selectbox('Boss', list(bosses), format_func=bosses.get)
    budget = budget_col.number_input('Extra gold', min_value=0, max_value=10, value=8, step=1,
                                     help='Maximum extra gold above your current roster (1 gold per new limited 5-star, constellation, or signature).')

    cap_col, prot_col, _ = st.columns([2, 3, 2], vertical_alignment='center')
    max_cons = cap_col.selectbox('Max constellation', list(range(7)), index=E.LIMITED_CAP,
                                 format_func=lambda c: f'C{c}', help='Highest limited 5-star constellation allowed.')
    require_protector = prot_col.checkbox('Require healer or shielder', value=True,
                                          help='Exclude teams with no healer or shielder.')
    run = st.form_submit_button('Find a clear', type='primary')

if run:
    bar = st.progress(0., text='Checking saved teams…')
    rows = E.cheapest_clear(carry, boss, E.load_account(), budget, progress=lambda progress: bar.progress(progress),
                            require_protector=require_protector, max_cons=max_cons)
    bar.empty()
    st.session_state['clear_results'] = carry, boss, budget, max_cons, require_protector, rows

search = st.session_state.get('clear_results')
if search is None:
    st.caption('Searches saved builds against your current roster. A clear must finish within 120 seconds.')
    st.stop()

carry, boss, budget, search_cons, search_prot, rows = search
prot_tag = 'Healer/shielder required' if search_prot else 'No sustain rule'
st.caption(f'{E.display(carry)} / {bosses[boss]} / Up to {budget} gold · Max C{search_cons} · {prot_tag}')
if boss in E.BOSS_NOTES:
    st.caption(E.BOSS_NOTES[boss])
if not rows:
    st.info('No saved teams fit this carry and budget. Try a higher gold budget or a different carry.')
    st.stop()

clears = [row for row in rows if row['verdict'] == 'Clears']
calibrated = abs(E.real_play_overhead() - 1.0) > 1e-6
by_gold = {}
for row in sorted(rows, key=lambda r: (r['real'] if r['real'] is not None else float('inf'), -r['share'])):
    by_gold.setdefault(row['gold'], row)
ordered = [by_gold[gold] for gold in sorted(by_gold)]

if clears:
    best = min(clears, key=lambda row: (row['gold'], row['real']))
    best_time = best['real'] if calibrated else best['model']
    st.success(f"Cheapest clear: {best['gold']} gold · {C.fmt_s(best_time)} — {best.get('short_team', best['team'])}")
else:
    best = max(ordered, key=lambda row: (row['share'], -row['gold']))
    st.info(f'No clear found within {budget} gold. The closest saved builds are below.')

table_rows = [
    {
        'Gold': row['gold'],
        'Result': C.VERDICT_LABELS[row['verdict']],
        'Clear time': row['real'] if calibrated else row['model'],
        'HP dealt': row['share'],
        'Team': row.get('short_team', row['team']),
        'Dummy DPS': int(round(row['dps'])),
    }
    for row in ordered
]

event = st.dataframe(
    pd.DataFrame(table_rows),
    hide_index=True,
    width='stretch',
    height='content',
    on_select='rerun',
    selection_mode='single-row',
    column_config={
        'Clear time': C.clear_time_column(),
        'HP dealt': st.column_config.ProgressColumn(min_value=0, max_value=1, format='percent'),
        'Team': st.column_config.TextColumn(width='large'),
        'Dummy DPS': st.column_config.NumberColumn(format='localized'),
    },
)

selected_indices = event.selection.rows if event and hasattr(event, 'selection') else []
picked = ordered[selected_indices[0]] if selected_indices else best
with st.container(horizontal=True, vertical_alignment='center'):
    button_label = 'Open selected team in Calculator' if selected_indices else 'Open cheapest clear in Calculator' if clears else 'Open top team in Calculator'
    if st.button(button_label):
        st.session_state['calc_open_team'] = picked['members']
        st.switch_page('pages/1_Team_Calculator.py')
    if selected_indices:
        st.caption(picked.get('short_team', picked['team']))

with st.expander('Search rules'):
    sustain_note = 'Teams without a healer or shielder are excluded.' if search_prot else 'Teams without a healer or shielder are included.'
    st.write(f'Each new limited character, constellation, or signature costs 1 gold. Limited characters are capped at C{search_cons}. '
             f'{sustain_note} Checks the strongest saved builds at each gold level.')
