"""Edit the planning roster and import equipment from a GOOD export."""
import json

import pandas as pd
import streamlit as st

import common as C
import engine as E
from gdu import equipped as EQ, owned as OW


def _safe_cons(value):
    return 0 if pd.isna(value) else max(0, min(6, int(value)))


def _merged_roster(account, found, replace_existing):
    if replace_existing or not E.ACCOUNT.exists():
        return dict(found)
    return {**account, **found}


def _roster_row(account, name):
    return {
        'character': E.display(name),
        'key': name,
        'element': E.element(name),
        'owned': name in account,
        'cons': account.get(name, {}).get('cons', 0),
        'signature': account.get(name, {}).get('signature', False),
    }


def roster_view(account):
    owned_count = sum(1 for name in E.CHARACTERS if name in account)
    source_note = '' if E.ACCOUNT.exists() else ' Showing sample roster.'
    st.caption(f'{owned_count} of {len(E.CHARACTERS)} characters in your roster.{source_note}')

    limited_rows = [_roster_row(account, name) for name in E.CHARACTERS if name not in E.FREE]
    standard_rows = [_roster_row(account, name) for name in E.CHARACTERS if name in E.FREE]

    with st.form('account_roster', border=False):
        st.subheader('Limited 5-stars')
        st.caption('Mizuki is a standard-banner 5-star, listed here because her signature weapon can be bought.')
        limited_editor = st.data_editor(
            pd.DataFrame(limited_rows),
            hide_index=True,
            width='stretch',
            height='content',
            disabled=['character', 'key', 'element'],
            column_order=['character', 'element', 'owned', 'cons', 'signature'],
            key='roster_limited_editor',
            column_config={
                'character': 'Character',
                'element': 'Element',
                'owned': st.column_config.CheckboxColumn('Owned'),
                'cons': st.column_config.NumberColumn('Constellation', min_value=0, max_value=6, step=1),
                'signature': st.column_config.CheckboxColumn('Signature'),
            },
        )

        st.subheader('Standard & 4-star characters')
        standard_editor = st.data_editor(
            pd.DataFrame(standard_rows),
            hide_index=True,
            width='stretch',
            height='content',
            disabled=['character', 'key', 'element'],
            column_order=['character', 'element', 'owned', 'cons'],
            key='roster_standard_editor',
            column_config={
                'character': 'Character',
                'element': 'Element',
                'owned': st.column_config.CheckboxColumn('Owned'),
                'cons': st.column_config.NumberColumn('Constellation', min_value=0, max_value=6, step=1),
            },
        )
        save = st.form_submit_button('Save roster', type='primary')

    if save:
        updated = {}
        for row in limited_editor.to_dict('records'):
            if row['owned']:
                updated[row['key']] = {**account.get(row['key'], {}), 'cons': _safe_cons(row['cons']), 'signature': bool(row['signature'])}
        for row in standard_editor.to_dict('records'):
            if row['owned']:
                updated[row['key']] = {**account.get(row['key'], {}), 'cons': _safe_cons(row['cons']), 'signature': False}
        E.save_account(updated)
        C.clear_account_state()
        st.toast('Roster saved.')
        st.rerun()

    with st.expander('Sample roster'):
        st.caption('Replace your planning roster with the default starter characters.')
        if st.button('Reset roster to sample'):
            E.save_account(E.default_account())
            C.clear_account_state()
            st.rerun()


def import_view(account):
    st.write('Export your database from Genshin Optimizer settings, then upload the JSON file here.')
    upload = st.file_uploader('Genshin Optimizer export', type='json')
    if upload is None:
        summary = C.export_info(EQ.available_export(), include_counts=True)
        st.caption(f'Saved gear export: {summary}' if summary else 'No gear export saved yet.')
        return
    try:
        snapshot = EQ.validate_good(json.loads(upload.getvalue().decode('utf-8-sig')))
        found, weapons, missing = OW.from_good(snapshot)
    except (ValueError, TypeError, AttributeError, UnicodeDecodeError) as error:
        st.error(f'Could not read the export. {error}')
        return

    st.caption(f"{len(found)} supported characters · {len(weapons)} supported weapons · {len(snapshot.get('artifacts', [])):,} artifacts")
    replace_existing = st.checkbox(
        'Replace existing roster with this export', value=True,
        help='Uncheck to keep manually added characters that are not in the export (never keeps sample starter entries).',
    ) if E.ACCOUNT.exists() else True
    if st.button('Import roster, weapons & equipped gear', type='primary',
                 help='Updates your planning roster, owned weapons, and equipped gear snapshot together.'):
        E.save_account(_merged_roster(account, found, replace_existing))
        E.write_json_atomic(OW.WEAPONS, OW.weapon_file(snapshot), indent=1)
        OW.invalidate()
        try:
            EQ.save_export(snapshot)
        except OSError as error:
            st.error(f'Roster and weapons updated, but could not save equipped gear. {error}')
        else:
            C.clear_account_state()
            st.toast('Imported roster, weapons, and equipped gear.')
            st.rerun()

    with st.expander('Import separately'):
        roster_col, gear_col = st.columns(2)
        if roster_col.button('Roster & weapons only', help='Updates the account used for planning pulls and searching builds.'):
            E.save_account(_merged_roster(account, found, replace_existing))
            E.write_json_atomic(OW.WEAPONS, OW.weapon_file(snapshot), indent=1)
            OW.invalidate()
            C.clear_account_state()
            st.toast('Roster and weapons imported.')
            st.rerun()
        if gear_col.button('Equipped gear only', help='Updates the equipped gear snapshot used by Team Calculator.'):
            try:
                EQ.save_export(snapshot)
            except OSError as error:
                gear_col.error(f'Could not save the gear export. {error}')
            else:
                C.clear_account_state()
                st.toast('Equipped gear saved.')
                st.rerun()

    with st.expander('Preview import'):
        if found:
            st.dataframe(pd.DataFrame([
                {'Character': E.display(name), 'Constellation': f"C{row['cons']}", 'Signature': row['signature']}
                for name, row in found.items()
            ]), hide_index=True, width='stretch', height='content')
        if missing:
            kept = [name for name in missing if not replace_existing and E.ACCOUNT.exists() and name in account]
            absent = [name for name in missing if name not in kept]
            if kept:
                st.caption('Existing roster entries kept: ' + ', '.join(E.display(name) for name in kept) + '.')
            if absent:
                st.caption('Not in this export: ' + ', '.join(E.display(name) for name in absent) + '.')
        if weapons:
            st.dataframe(pd.DataFrame([
                {'Weapon': name, 'Refinement': f'R{rank}'} for name, rank in sorted(weapons.items())
            ]), hide_index=True, width='stretch', height=C.table_height(len(weapons), max_rows=12))


C.setup('My Account')
st.title('My Account')
account = E.load_account()
default_tab = 'Import' if st.query_params.get('view') == 'import' else 'Roster'
roster, imports, weapons = st.tabs(['Roster', 'Import', 'Weapons'], default=default_tab)
with roster:
    roster_view(account)
with imports:
    import_view(account)
with weapons:
    owned = OW.weapons()
    if owned:
        copies = OW.weapon_copies()
        query = st.text_input('Filter weapons', placeholder='Search by weapon name').strip().casefold()
        rows = [
            {'Weapon': name, 'Highest refinement': f'R{rank}', 'Copies': copies.get(name, 1)}
            for name, rank in sorted(owned.items())
            if not query or query in name.casefold()
        ]
        sample_note = '' if OW.WEAPONS.exists() else ' · Showing sample weapons'
        st.caption(f'{len(rows)} of {len(owned)} supported weapons{sample_note}.')
        if rows:
            st.dataframe(pd.DataFrame(rows), hide_index=True, width='stretch', height=C.table_height(len(rows), max_rows=14))
        else:
            st.caption('No matching weapons.')
    else:
        st.caption('No supported weapons are listed yet.')
