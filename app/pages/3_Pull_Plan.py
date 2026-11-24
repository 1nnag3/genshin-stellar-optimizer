"""View and edit the pull schedule stored in app/data/pull_plan.json."""
import json

import pandas as pd
import streamlit as st

import common as C
import engine as E


PLAN = E.DATA / 'pull_plan.json'
FIELDS = ('when', 'pull', 'gold_by_then', 'spend')
DEFAULT_ROWS = [dict(when='Next banner', pull='', gold_by_then=0, spend=0)]

C.setup('Pull Plan')
st.title('Pull Plan')
try:
    rows = json.loads(PLAN.read_text(encoding='utf-8'))['rows']
except (OSError, ValueError, KeyError):
    rows = DEFAULT_ROWS

if st.session_state.pop('plan_saved', False):
    st.toast('Pull plan saved.')

spent = 0
schedule = []
for row in rows:
    spent += int(row.get('spend', 0))
    available = int(row.get('gold_by_then', 0))
    schedule.append({'Banner': row['when'], 'Planned pulls': row.get('pull', ''),
                     'Gold by banner': available, 'Spend': row.get('spend', 0), 'Gold left': available - spent})
shortfall = next((row for row in schedule if row['Gold left'] < 0), None)
if shortfall:
    st.warning(f"Short by {-shortfall['Gold left']} gold at {shortfall['Banner']}.")
elif schedule:
    st.caption('All scheduled pulls fit this projection.')

if schedule:
    st.dataframe(pd.DataFrame(schedule), hide_index=True, width='stretch', column_config={
        'Gold by banner': st.column_config.NumberColumn(help='Total gold by this banner, before subtracting scheduled pulls.'),
        'Gold left': st.column_config.NumberColumn(help='Gold remaining after this banner’s pulls.'),
    })
else:
    st.caption('Add a banner to start a pull plan.')

with st.expander('Edit schedule', expanded=not rows):
    with st.form('edit_schedule', border=False):
        edited = st.data_editor(pd.DataFrame(rows, columns=FIELDS).astype({
            'when': 'string', 'pull': 'string', 'gold_by_then': 'Int64', 'spend': 'Int64',
        }), num_rows='dynamic', hide_index=True, width='stretch', key='plan_editor', column_config={
            'when': st.column_config.TextColumn('Banner', required=True),
            'pull': st.column_config.TextColumn('Planned pulls', width='large'),
            'gold_by_then': st.column_config.NumberColumn('Gold by banner', min_value=0, step=1),
            'spend': st.column_config.NumberColumn('Spend on this banner', min_value=0, step=1),
        })
        save = st.form_submit_button('Save schedule', type='primary')
    if save:
        updated = edited.fillna({'when': '', 'pull': '', 'gold_by_then': 0, 'spend': 0}).to_dict('records')
        if any(not row['when'].strip() for row in updated):
            st.error('Give each banner a name before saving.')
        else:
            try:
                PLAN.write_text(json.dumps({'rows': updated}, indent=2), encoding='utf-8')
            except OSError as error:
                st.error(f'Could not save the schedule. {error}')
            else:
                st.session_state['plan_saved'] = True
                st.rerun()

notes = E.DATA / 'recommendations.md'
if notes.is_file():
    with st.expander('Planning notes'):
        st.markdown(notes.read_text(encoding='utf-8'))
        st.page_link('pages/5_Reports.py', label='See the studies')
