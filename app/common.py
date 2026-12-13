"""Shared controls and display helpers for the planner pages."""
import json
import re
import time
from pathlib import Path

import pandas as pd
import streamlit as st

import engine as E


_THEME_CSS = """<style>
button[data-testid="stBaseButton-primary"],
button[data-testid="stBaseButton-primary"] *,
button[data-testid="stBaseButton-primaryFormSubmit"],
button[data-testid="stBaseButton-primaryFormSubmit"] * {
    color: #151a22 !important;
    font-weight: 600;
}
span[data-baseweb="tag"],
span[data-baseweb="tag"] * {
    color: #151a22 !important;
}
</style>"""


def setup(title):
    st.set_page_config(page_title=f'{title} | Genshin Planner', layout='wide')
    st.markdown(_THEME_CSS, unsafe_allow_html=True)


def table_height(rows, max_rows=None):
    """Return a clean Streamlit table height avoiding clipped rows."""
    if max_rows is None or rows <= max_rows:
        return 'content'
    return min((max_rows + 1) * 35 + 3, 600)


@st.cache_data(show_spinner=False)
def _export_counts(path_str, mtime):
    from equipped_calc import export_characters
    from gdu import owned as OW
    try:
        data = json.loads(Path(path_str).read_text(encoding='utf-8-sig'))
        chars = len(export_characters(data))
        _, weapons, _ = OW.from_good(data)
        artifacts = len(data.get('artifacts', []))
        return chars, len(weapons), artifacts
    except Exception:
        return None


def export_info(snapshot, include_counts=False):
    """Concise export date string, optionally with supported character/weapon/artifact counts."""
    if snapshot is None:
        return None
    date = re.search(r'\d{4}-\d{2}-\d{2}', snapshot.stem)
    date_str = date.group() if date else time.strftime('%Y-%m-%d', time.localtime(snapshot.stat().st_mtime))
    if not include_counts:
        return date_str
    counts = _export_counts(str(snapshot), snapshot.stat().st_mtime)
    if counts is None:
        return date_str
    chars, weapons, artifacts = counts
    return f'{date_str} · {chars} characters, {weapons} weapons, {artifacts:,} artifacts'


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
def _find_generic(key):
    members = [[n, int(c), s == '1'] for n, c, s in (part.split(':') for part in key.split('|'))]
    return E.find_build_generic(members)


def find_generic(members):
    return _find_generic(E.key(members))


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


@st.cache_data(show_spinner=False)
def _diagnostics(build_json):
    import diagnostics as D
    return D.rotation_diagnostics(json.loads(build_json))


def diagnostics(build):
    return _diagnostics(json.dumps(build, sort_keys=True))


def team_picker(prefix, default, names_only=False, options=None, generic=False):
    """Pick four distinct characters and keep per-character overrides in session."""
    state = st.session_state
    pool = list(options) if options is not None else list(E.CHARACTERS)
    pool_set = set(pool)
    selection = f'{prefix}_selection'
    widget_key = f'_{prefix}_names'

    raw_default = state.get(selection, list(default))
    clean_default = [n for n in raw_default if n in pool_set][:4]
    if not clean_default and all(n in pool_set for n in default):
        clean_default = list(default)[:4]

    if widget_key in state:
        filtered = [n for n in state[widget_key] if n in pool_set][:4]
        if filtered != state[widget_key]:
            state[widget_key] = filtered
        choices = st.multiselect('Characters', pool, max_selections=4, format_func=E.display,
                                 placeholder='Choose four characters', key=widget_key)
    else:
        choices = st.multiselect('Characters', pool, default=clean_default, max_selections=4,
                                 format_func=E.display, placeholder='Choose four characters', key=widget_key)

    state[selection] = choices
    if len(choices) != 4:
        st.caption('Select four characters to see results.')
        st.stop()
    if names_only:
        return choices

    # Generic mode ignores your account: free characters at their fixed constellations, Yae from C1, everyone else from C0.
    account = ({n: {'cons': c, 'signature': False} for n, c in {**E.GENERIC_FIXED, **E.GENERIC_STANDARD, 'Yae': 1}.items()}
               if generic else E.load_account())
    settings = {**state.get(f'{prefix}_settings', {})}
    preview = []
    for name in choices:
        owned = account.get(name, {'cons': 0, 'signature': False})
        base_c, base_s = settings.get(name, (min(owned['cons'], 6), owned['signature']))
        if generic and name == 'Yae' and base_c not in (1, 2):
            base_c = 1
        if name in E.STANDARD_SIG:
            # Standard five-star: constellation fixed (yours, or C0 in Generic mode); her signature can be bought.
            c = owned['cons']
            s = bool(state.get(f'_{prefix}_sig_{name}', base_s) and E.signature(name))
        elif name in (E.GENERIC_FIXED if generic else E.FREE):
            c, s = owned['cons'], False
        else:
            c = state.get(f'_{prefix}_cons_{name}', base_c)
            if generic and name == 'Yae' and c not in (1, 2):
                c = 1
            weapon = E.signature(name)
            s = bool(state.get(f'_{prefix}_sig_{name}', base_s) and weapon)
        preview.append((name, c, s))
    if generic:
        from gdu.account import with_partner_cons
        preview = [tuple(m) for m in with_partner_cons(preview)]
    partner = {n: c for n, c, _ in preview}
    summary = ' · '.join(f"{E.short_display(n)} C{c}{'R1' if s else ''}" for n, c, s in preview)

    members = []
    with st.expander(f'Constellations & signatures — {summary}'):
        for name, col in zip(choices, st.columns(4)):
            with col:
                st.markdown(f'**{E.display(name)}**')
                owned = account.get(name, {'cons': 0, 'signature': False})
                cons, signature = settings.get(name, (min(owned['cons'], 6), owned['signature']))
                if name in E.STANDARD_SIG:
                    cons = owned['cons']
                    st.caption(f'C{cons} · standard banner, fixed in Generic mode' if generic else f'C{cons} · From your account (edit in My Account)')
                    weapon = E.readable_weapon(E.signature(name))
                    sig_key = f'_{prefix}_sig_{name}'
                    if sig_key in state:
                        signature = st.checkbox('Signature', disabled=not weapon, help=weapon, key=sig_key)
                    else:
                        signature = st.checkbox('Signature', value=bool(signature and weapon), disabled=not weapon,
                                                help=weapon, key=sig_key)
                elif name in (E.GENERIC_FIXED if generic else E.FREE):
                    cons, signature = (partner[name] if generic else owned['cons']), False
                    rule = {'Alyosha': ' (C6 with Odette C2+, else C2)', 'Valeriy': ' (C6 with Mitya C2+, else C2)'}.get(name, '')
                    st.caption(f'C{cons} · fixed in Generic mode{rule}' if generic else f'C{cons} · From your account (edit in My Account)')
                else:
                    cons_key = f'_{prefix}_cons_{name}'
                    cons_options = [1, 2] if generic and name == 'Yae' else list(range(7))
                    if cons_key in state and state[cons_key] not in cons_options:
                        state[cons_key] = cons_options[0]
                    if cons_key in state:
                        cons = st.selectbox('Constellation', cons_options,
                                            format_func=lambda c: f'C{c}', key=cons_key)
                    else:
                        idx = cons_options.index(cons) if cons in cons_options else 0
                        cons = st.selectbox('Constellation', cons_options, index=idx,
                                            format_func=lambda c: f'C{c}', key=cons_key)
                    weapon = E.readable_weapon(E.signature(name))
                    sig_key = f'_{prefix}_sig_{name}'
                    if sig_key in state:
                        signature = st.checkbox('Signature', disabled=not weapon, help=weapon, key=sig_key)
                    else:
                        signature = st.checkbox('Signature', value=bool(signature and weapon), disabled=not weapon,
                                                help=weapon, key=sig_key)
                settings[name] = cons, signature
                members.append([name, cons, signature])
    state[f'{prefix}_settings'] = settings
    return members


VERDICT_LABELS = {'Clears': 'Clears', 'Tight': 'Over time', 'Fails': 'Falls short', 'not available': 'Unavailable'}
TIME_COLUMN = st.column_config.NumberColumn('Est. clear time', format='%.0f s',
                                            help='Simulated clear time adjusted for calibration.')


def clear_account_state():
    """Drop cached builds and stale account-derived session widgets after a roster/weapon change."""
    st.cache_data.clear()
    state = st.session_state
    for key in ('calc_settings', 'calc_selection', 'clear_results', 'best_result', 'artifact_gap', 'equipped_tuned'):
        state.pop(key, None)
    for key in [k for k in state if k.startswith('_calc_') or k.startswith('_eq_view_')]:
        state.pop(key, None)


def clear_time_column(team_type='stellar'):
    overhead = E.real_play_overhead(team_type)
    if abs(overhead - 1.0) > 1e-6:
        return st.column_config.NumberColumn('Est. clear time', format='%.0f s',
                                            help=f'Simulated time × {overhead:.2f} calibration factor.')
    return st.column_config.NumberColumn('Clear time', format='%.0f s',
                                        help='Simulated clear time. Clears at 120 s or less.')


def boss_table(rows, show_coverage=True, team_type='stellar'):
    overhead = E.real_play_overhead(team_type)
    calibrated = abs(overhead - 1.0) > 1e-6
    if calibrated:
        frame = pd.DataFrame([
            {'Boss': row['boss'], 'Version': row['version'], 'Result': VERDICT_LABELS.get(row['verdict'], row['verdict']),
             'Estimated time': row['real'], 'Model time': row['model'], 'Damage': row['share']}
            for row in rows
        ])
        config = {
            'Estimated time': clear_time_column(team_type),
            'Model time': st.column_config.NumberColumn('Simulated time', format='%.0f s'),
            'Damage': st.column_config.ProgressColumn('HP dealt in 120 s', min_value=0, max_value=1, format='percent'),
        }
    else:
        frame = pd.DataFrame([
            {'Boss': row['boss'], 'Version': row['version'], 'Result': VERDICT_LABELS.get(row['verdict'], row['verdict']),
             'Clear time': row['model'], 'Damage': row['share']}
            for row in rows
        ])
        config = {
            'Clear time': clear_time_column(team_type),
            'Damage': st.column_config.ProgressColumn('HP dealt in 120 s', min_value=0, max_value=1, format='percent'),
        }
    st.dataframe(frame, hide_index=True, width='stretch', height='content', column_config=config)
    with st.expander('How to read these estimates'):
        if calibrated:
            st.write(f'Estimated clear time is simulated time × {overhead:.2f} (from your calibration file). '
                     'A team clears within 120 seconds from 0 Energy.')
        else:
            st.write('A team clears if its simulated time is 120 seconds or less from 0 Energy.')
        for row in rows:
            if row.get('note'):
                st.caption(f"{row['boss']} · {row['note']}")
        if show_coverage:
            for note in E.NOT_MODELLED:
                st.caption(note)
