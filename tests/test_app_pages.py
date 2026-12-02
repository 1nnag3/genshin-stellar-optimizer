"""Streamlit AppTest smoke tests ensuring all seven app pages render without exceptions."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
APP_DIR = ROOT / 'app'
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))


@pytest.mark.parametrize(
    'page',
    [
        'pages/0_Overview.py',
        'pages/1_Team_Calculator.py',
        'pages/2_Cheapest_Clear.py',
        'pages/3_Pull_Plan.py',
        'pages/4_My_Account.py',
        'pages/5_Reports.py',
        'pages/6_Best_Teams.py',
    ],
)
def test_app_page_renders_cleanly(page):
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(APP_DIR / 'Home.py'), default_timeout=30)
    at.run()
    if page != 'pages/0_Overview.py':
        at.switch_page(page).run()
    assert not at.exception, f'{page} raised: {at.exception}'
