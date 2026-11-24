"""Browse reports listed in the local results index."""
import re

import streamlit as st

import common as C
import engine as E


INDEX = E.ROOT / 'results/README.md'
INDEX_ROW = re.compile(r'\|\s*\[([^\]]+)\]\(([^)]+)\)\s*\|\s*(.*?)\s*\|\s*(.*?)\s*\|\s*$')

C.setup('Reports')
st.title('Reports')
if not INDEX.is_file():
    st.info('Reports are listed here after a study has been run.')
    st.stop()

reports = {}
topic = ''
for line in INDEX.read_text(encoding='utf-8').splitlines():
    if line.startswith('## '):
        topic = re.sub(r'^\d+\.\s*', '', line[3:].strip())
    match = INDEX_ROW.match(line)
    if match and topic:
        name, path, question, status = match.groups()
        reports[path] = dict(name=name, topic=topic, question=question, status=status.replace('**', ''))

search, category = st.columns([3, 2])
term = search.text_input('Search', placeholder='Boss, character, or study').strip().casefold()
topics = list(dict.fromkeys(row['topic'] for row in reports.values()))
category_filter = category.selectbox('Topic', ['All topics', *topics])
show = st.segmented_control('Status', ['Current', 'All reports'], default='Current', required=True)
filtered = [path for path, row in reports.items()
            if (show == 'All reports' or row['status'].startswith('Current'))
            and (category_filter == 'All topics' or row['topic'] == category_filter)
            and all(word in f"{row['question']} {row['name']} {row['topic']}".casefold() for word in term.split())]
if not filtered:
    st.info('No reports match. Try a shorter search or choose All reports.')
    st.stop()

picked = st.selectbox('Report', filtered, index=None, placeholder=f'Choose from {len(filtered)} reports',
                      format_func=lambda path: reports[path]['question'])
if picked:
    report = reports[picked]
    st.caption(f"{report['topic']} · {report['status']}")
    path = (INDEX.parent / picked).resolve()
    if path.is_relative_to(INDEX.parent.resolve()) and path.is_file():
        st.markdown(path.read_text(encoding='utf-8'))
    else:
        st.info('This report file is unavailable.')
