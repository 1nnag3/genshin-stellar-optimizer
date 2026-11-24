"""Edit the planning roster and import equipment from a GOOD export."""
import json

import pandas as pd
import streamlit as st

import common as C
import engine as E
from gdu import equipped as EQ, owned as OW


def roster_view(account):
    rows = [{
        'character': E.display(name), 'key': name, 'element': E.element(name), 'owned': name in account,
        'cons': account.get(name, {}).get('cons', 0), 'signature': account.get(name, {}).get('signature', False),
        'type': 'Standard or 4-star' if name in E.FREE else 'Limited',
    } for name in E.CHARACTERS]
    with st.form('account_roster', border=False):
        editor = st.data_editor(pd.DataFrame(rows), hide_index=True, width='stretch',
                                disabled=['character', 'key', 'element', 'type'],
                                column_order=['character', 'element', 'owned', 'cons', 'signature', 'type'],
                                column_config={
                                    'character': 'Character', 'element': 'Element', 'type': 'Type',
                                    'owned': st.column_config.CheckboxColumn('Owned'),
                                    'cons': st.column_config.NumberColumn('Constellation', min_value=0, max_value=6, step=1),
                                    'signature': st.column_config.CheckboxColumn('Signature'),
                                })
        save = st.form_submit_button('Save roster', type='primary')
    if save:
        updated = {row['key']: {**account.get(row['key'], {}), 'cons': int(row['cons']), 'signature': bool(row['signature'])}
                   for row in editor.to_dict('records') if row['owned']}
        E.save_account(updated)
        st.cache_data.clear()
        st.toast('Roster saved.')

    with st.expander('Sample roster'):
        st.caption('Replace your planning roster with the sample characters.')
        if st.button('Reset roster to sample'):
            E.save_account(E.default_account())
            st.cache_data.clear()
            st.rerun()


def import_view(account):
    st.write('Download your database from Genshin Optimizer’s settings, then select the JSON file here.')
    upload = st.file_uploader('Genshin Optimizer export', type='json')
    if upload is None:
        st.caption('Using a saved gear export.' if EQ.available_export() else 'No gear export saved yet.')
        return
    try:
        snapshot = EQ.validate_good(json.loads(upload.getvalue()))
        found, weapons, missing = OW.from_good(snapshot)
    except (ValueError, TypeError, AttributeError) as error:
        st.error(f'Could not read the export. {error}')
        return

    st.caption(f"{len(found)} supported characters · {len(weapons)} supported weapons · {len(snapshot.get('artifacts', [])):,} artifacts")
    roster, gear = st.columns(2)
    if roster.button('Import roster and weapons', type='primary', help='Updates the account used for planning pulls and searching builds.'):
        E.save_account({**account, **found})
        OW.WEAPONS.write_text(json.dumps(OW.weapon_file(snapshot), indent=1), encoding='utf-8')
        st.cache_data.clear()
        roster.success('Roster and weapons imported.')
    if gear.button('Save equipped gear', help='Updates the gear used by the Team Calculator.'):
        try:
            EQ.save_export(snapshot)
        except OSError as error:
            gear.error(f'Could not save the gear export. {error}')
        else:
            gear.success('Equipped gear saved.')

    with st.expander('Preview import'):
        if found:
            st.dataframe(pd.DataFrame([{'Character': E.display(name), 'Constellation': row['cons'], 'Signature': row['signature']}
                                       for name, row in found.items()]), hide_index=True, width='stretch')
        if missing:
            st.caption('Roster entries kept as entered: ' + ', '.join(E.display(name) for name in missing) + '.')
        if weapons:
            st.dataframe(pd.DataFrame([{'Weapon': name, 'Refinement': rank} for name, rank in sorted(weapons.items())]),
                         hide_index=True, width='stretch')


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
        st.dataframe(pd.DataFrame([{'Weapon': name, 'Highest refinement': rank, 'Copies': copies.get(name, 1)}
                                   for name, rank in sorted(owned.items())]),
                     hide_index=True, width='stretch')
    else:
        st.caption('No supported weapons are listed yet.')
    if not OW.WEAPONS.exists():
        st.caption('Showing sample weapons.')
