"""Entry point for the local Genshin Planner."""
from pathlib import Path
import streamlit as st

st.set_page_config(page_title='Genshin Planner', layout='wide')

pages = [
    st.Page('pages/0_Overview.py', title='Home', default=True),
    st.Page('pages/1_Team_Calculator.py', title='Team Calculator', url_path='Team_Calculator'),
    st.Page('pages/6_Best_Teams.py', title='Best Teams', url_path='Best_Teams'),
    st.Page('pages/2_Cheapest_Clear.py', title='Cheapest Clear', url_path='Cheapest_Clear'),
    st.Page('pages/3_Pull_Plan.py', title='Pull Plan', url_path='Pull_Plan'),
    st.Page('pages/4_My_Account.py', title='My Account', url_path='My_Account'),
]
if (Path(__file__).resolve().parents[1] / 'results/README.md').is_file():
    pages.append(st.Page('pages/5_Reports.py', title='Reports', url_path='Reports'))

st.navigation(pages, position='top').run()
