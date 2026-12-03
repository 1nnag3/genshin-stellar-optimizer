"""Home overview and quick account summary."""
import json

import streamlit as st

import common as C
import engine as E
from gdu.equipped import available_export


def _pull_plan_summary():
    plan_file = E.DATA / 'pull_plan.json'
    try:
        rows = json.loads(plan_file.read_text(encoding='utf-8')).get('rows', [])
    except (OSError, ValueError, AttributeError):
        return 'Track upcoming banners and your gold budget.'
    if not rows:
        return 'Track upcoming banners and your gold budget.'

    spent = 0
    shortfall = None
    next_pull = None
    for row in rows:
        spend = int(row.get('spend', 0) or 0)
        spent += spend
        left = int(row.get('gold_by_then', 0) or 0) - spent
        banner = row.get('when', 'Banner')
        if shortfall is None and left < 0:
            shortfall = (banner, -left)
        if next_pull is None and spend > 0:
            next_pull = (banner, row.get('pull', '').strip() or f'{spend} gold')
    if shortfall:
        return f'Short by {shortfall[1]} gold at {shortfall[0]}.'
    if next_pull:
        return f'Next pull: {next_pull[1]} ({next_pull[0]}).'
    return 'All planned banners fit your current gold projection.'


C.setup('Home')
st.title('Genshin Planner')
st.write('Estimate team DPS, check Stygian Onslaught clear times, and budget your pulls.')

main, account_col = st.columns(2, gap='medium')
with main:
    with st.container(border=True, height='stretch'):
        st.subheader('Team Calculator')
        st.write('Inspect team DPS, artifact and weapon setups, and Stygian boss clear times from build search or equipped gear.')
        st.page_link('pages/1_Team_Calculator.py', label='Open Team Calculator', icon=':material/arrow_forward:')

with account_col:
    with st.container(border=True, height='stretch'):
        st.subheader('My Account')
        account = E.load_account()
        roster_note = f'{len(account)} characters in roster' + ('' if E.ACCOUNT.exists() else ' (sample)')
        export_date = C.export_info(available_export())
        gear_note = f'Equipped gear ready ({export_date}).' if export_date else 'No Genshin Optimizer export saved yet.'
        st.write(f'{roster_note}. {gear_note}')
        st.page_link('pages/4_My_Account.py', label='Manage account', icon=':material/arrow_forward:')

has_reports = (E.ROOT / 'results/README.md').is_file()
secondary = st.columns(4 if has_reports else 3, gap='medium')

with secondary[0]:
    with st.container(border=True, height='stretch'):
        st.subheader('Best Teams')
        st.write('Rank your strongest account teams at any gold budget, or browse the Generic carry ladder.')
        st.page_link('pages/6_Best_Teams.py', label='Open Best Teams', icon=':material/arrow_forward:')

with secondary[1]:
    with st.container(border=True, height='stretch'):
        st.subheader('Cheapest Clear')
        count = E.saved_build_count()
        scope = f'{count:,} saved builds indexed.' if count else 'Searches teams saved from Team Calculator.'
        st.write(f'Find the lowest-cost saved team that clears a boss. {scope}')
        st.page_link('pages/2_Cheapest_Clear.py', label='Open Cheapest Clear', icon=':material/arrow_forward:')

with secondary[2]:
    with st.container(border=True, height='stretch'):
        st.subheader('Pull Plan')
        st.write(_pull_plan_summary())
        st.page_link('pages/3_Pull_Plan.py', label='Open Pull Plan', icon=':material/arrow_forward:')

if has_reports:
    with secondary[3]:
        with st.container(border=True, height='stretch'):
            st.subheader('Reports')
            st.write('Browse study notes and benchmark write-ups.')
            st.page_link('pages/5_Reports.py', label='Open Reports', icon=':material/arrow_forward:')
