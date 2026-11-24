"""Home links and account status."""
import streamlit as st

import common as C
from gdu.equipped import available_export

C.setup('Home')
st.title('Genshin Planner')
st.write('Build teams for Stygian Onslaught and plan your pulls.')

main, account = st.columns([3, 2], gap='large')
with main:
    with st.container(border=True):
        st.subheader('Team Calculator')
        st.write('Check a team’s DPS and boss clear times with a searched build or your equipped gear.')
        st.page_link('pages/1_Team_Calculator.py', label='Open Team Calculator', icon=':material/arrow_forward:')
with account:
    with st.container(border=True):
        st.subheader('My Account')
        snapshot = available_export()
        if snapshot:
            st.write('Equipped gear is ready to use.')
        else:
            st.write('Import a Genshin Optimizer export to use your equipped gear.')
        st.page_link('pages/4_My_Account.py', label='Manage account')

st.page_link('pages/2_Cheapest_Clear.py', label='Cheapest Clear', help='Find the lowest-cost saved team that clears a boss.')
st.page_link('pages/3_Pull_Plan.py', label='Pull Plan', help='See what you can afford by each banner.')
st.page_link('pages/5_Reports.py', label='Reports', help='Browse the studies behind the planner.')
