"""Shared controls and display helpers for the planner pages."""
import json

import pandas as pd
import streamlit as st

import engine as E


def setup(title):
    st.set_page_config(page_title=f'{title} | Genshin Planner', layout='wide')


def fmt_s(value):
    return '–' if value is None else f'{value:.0f} s'


def fmt_dps(value):
    return f'{value:,.0f}'


@st.cache_data(show_spinner=False)
def _find(key, fight='stygian'):
    members = [[n, int(c), s == '1'] for n, c, s in (part.split(':') for part in key.split('|'))]
    return E.find_build(members, fight)


def find(members, fight='stygian'):
    return _find(E.key(members), fight)


@st.cache_data(show_spinner=False)
def _bosses(build_json):
    return E.boss_times(json.loads(build_json))


def bosses(build):
    return _bosses(json.dumps(build, sort_keys=True))


@st.cache_data(show_spinner=False)
def _breakdown(build_json):
    return E.breakdown(json.loads(build_json))


def breakdown(build):
    return _breakdown(json.dumps(build, sort_keys=True))


def team_picker(prefix, default, names_only=False):
    """Pick up to four distinct characters and keep per-character overrides in session."""
    state = st.session_state
    selection = f'{prefix}_selection'
    choices = st.multiselect('Characters', E.CHARACTERS, default=state.get(selection, default),
                             max_selections=4, format_func=E.display, placeholder='Choose four characters',
                             key=f'_{prefix}_names')
    state[selection] = choices
    if len(choices) != 4:
        st.caption('Select four characters to see results.')
        st.stop()
    if names_only:
        return choices

    account = E.load_account()
    settings = {**state.get(f'{prefix}_settings', {})}
    members = []
    with st.expander('Constellations and signature weapons'):
        for name, col in zip(choices, st.columns(4)):
            with col:
                st.markdown(f'**{E.display(name)}**')
                owned = account.get(name, {'cons': 0, 'signature': False})
                cons, signature = settings.get(name, (min(owned['cons'], 6), owned['signature']))
                if name in E.FREE:
                    cons, signature = owned['cons'], False
                    st.caption(f'C{cons} · fixed to your account')
                else:
                    cons = st.selectbox('Constellation', list(range(7)), index=cons,
                                        format_func=lambda c: f'C{c}', key=f'_{prefix}_cons_{name}')
                    weapon = E.signature(name)
                    signature = st.checkbox('Signature', value=bool(signature and weapon), disabled=not weapon,
                                            help=weapon, key=f'_{prefix}_sig_{name}')
                settings[name] = cons, signature
                members.append([name, cons, signature])
    state[f'{prefix}_settings'] = settings
    return members


VERDICT_LABELS = {'Clears': 'Clears', 'Tight': 'Over time', 'Fails': 'Falls short', 'not available': 'Unavailable'}
TIME_COLUMN = st.column_config.NumberColumn('Est. clear time', format='%.0f s',
                                            help='Simulated time × your real-play factor (app/data/calibration.json; 1.00 if you have not calibrated).')


def boss_table(rows, show_coverage=True):
    frame = pd.DataFrame([
        {'Boss': row['boss'], 'Version': row['version'], 'Result': VERDICT_LABELS.get(row['verdict'], row['verdict']),
         'Estimated time': row['real'], 'Model time': row['model'], 'Damage': row['share']}
        for row in rows
    ])
    st.dataframe(frame, hide_index=True, width='stretch', column_config={
        'Estimated time': TIME_COLUMN,
        'Model time': st.column_config.NumberColumn('Simulated time', format='%.0f s'),
        'Damage': st.column_config.ProgressColumn('HP dealt in 120 s', min_value=0, max_value=1, format='percent'),
    })
    with st.expander('How to read these estimates'):
        st.write(f'Estimated clear time is simulated time × {E.REAL_PLAY:.2f} (your calibration; 1.00 means not calibrated). '
                 'A team clears if the estimate is at most 120 seconds.')
        for row in rows:
            if row.get('note'):
                st.caption(f"{row['boss']} · {row['note']}")
        if show_coverage:
            for note in E.NOT_MODELLED:
                st.caption(note)
