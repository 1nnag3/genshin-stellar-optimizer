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
    spend = int(row.get('spend', 0) or 0)
    spent += spend
    available = int(row.get('gold_by_then', 0) or 0)
    schedule.append({
        'Banner': row['when'],
        'Planned pulls': row.get('pull', ''),
        'Gold by banner': available,
        'Spend': spend,
        'Gold left': available - spent,
    })

if schedule:
    next_row = next((row for row in schedule if row['Spend'] > 0), None)
    lowest_left = min(row['Gold left'] for row in schedule)
    c1, c2, c3 = st.columns([1, 2, 1])
    c1.metric('Total spend', f'{spent} gold')
    next_val = 'None'
    next_help = None
    if next_row:
        pulls_text = next_row['Planned pulls'].strip()
        next_val = pulls_text if pulls_text and len(pulls_text) <= 40 else next_row['Banner']
        next_help = f"{next_row['Banner']}: {pulls_text}" if pulls_text else next_row['Banner']
    c2.metric('Next pull', next_val, help=next_help)
    c3.metric('Lowest reserve', f'{lowest_left} gold')

    shortfall = next((row for row in schedule if row['Gold left'] < 0), None)
    if shortfall:
        st.warning(f"Short by {-shortfall['Gold left']} gold at {shortfall['Banner']}.")
    else:
        st.caption('All scheduled pulls fit this projection.')

    st.dataframe(pd.DataFrame(schedule), hide_index=True, width='stretch', height='content', column_config={
        'Gold by banner': st.column_config.NumberColumn(help='Total gold saved by this banner before subtracting scheduled pulls.'),
        'Gold left': st.column_config.NumberColumn(help='Gold remaining after this banner’s pulls.'),
    })
else:
    st.caption('Add a banner below to start a pull plan.')

with st.expander('Edit schedule', expanded=not rows):
    with st.form('edit_schedule', border=False):
        edited = st.data_editor(
            pd.DataFrame(rows, columns=FIELDS).astype({
                'when': 'string', 'pull': 'string', 'gold_by_then': 'Int64', 'spend': 'Int64',
            }),
            num_rows='dynamic',
            hide_index=True,
            width='stretch',
            height='content',
            key='plan_editor',
            column_config={
                'when': st.column_config.TextColumn('Banner', required=True),
                'pull': st.column_config.TextColumn('Planned pulls'),
                'gold_by_then': st.column_config.NumberColumn('Gold by banner', min_value=0, step=1),
                'spend': st.column_config.NumberColumn('Spend', min_value=0, step=1,
                                                       help='Gold spent on this banner.'),
            },
        )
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
