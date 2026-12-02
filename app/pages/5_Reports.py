"""Browse reports listed in the local results index."""
from pathlib import Path
import re
from urllib.parse import quote

import streamlit as st

import common as C
import engine as E


INDEX = E.ROOT / 'results/README.md'
INDEX_ROW = re.compile(r'\|\s*\[([^\]]+)\]\(([^)]+)\)\s*\|\s*(.*?)\s*\|\s*(.*?)\s*\|\s*$')
MD_LINK = re.compile(r'(?<!\!)\[([^\]]+)\]\(([^)]+)\)')


def _prepare_report_markdown(text, report_path, index_root, reports_map):
    """Demote headings by one level and resolve relative report links safely."""
    root_resolved = index_root.resolve()
    base_dir = report_path.parent

    def rewrite_link(match):
        label, target = match.groups()
        clean = target.strip()
        if clean.startswith(('http://', 'https://', 'mailto:', '#')):
            return match.group(0)
        rel_part = clean.split('#', 1)[0]
        if not rel_part:
            return match.group(0)
        resolved = (base_dir / rel_part).resolve()
        if resolved.is_relative_to(root_resolved):
            key = resolved.relative_to(root_resolved).as_posix()
            if key in reports_map:
                return f'[{label}](?report={quote(key)})'
        return f'`{label}`'

    out = []
    in_fence = False
    for line in text.splitlines():
        stripped = line.lstrip()
        if stripped.startswith(('```', '~~~')):
            in_fence = not in_fence
            out.append(line)
            continue
        if in_fence:
            out.append(line)
            continue
        line = re.sub(r'^(#{1,5})(\s+)', lambda m: '#' * (len(m.group(1)) + 1) + m.group(2), line)
        line = MD_LINK.sub(rewrite_link, line)
        out.append(line)
    return '\n'.join(out)


C.setup('Reports')
st.title('Reports')
if not INDEX.is_file():
    st.info('Reports are listed here after a study has been run.')
    st.stop()

reports = {}
topic = ''
index_root = INDEX.parent.resolve()
for line in INDEX.read_text(encoding='utf-8').splitlines():
    if line.startswith('## '):
        topic = re.sub(r'^\d+\.\s*', '', line[3:].strip())
    match = INDEX_ROW.match(line)
    if match and topic:
        name, path, question, status = match.groups()
        key = Path(path).as_posix()
        resolved = (INDEX.parent / key).resolve()
        if not (resolved.is_relative_to(index_root) and resolved.is_file()):
            continue
        reports[key] = dict(name=name, topic=topic, question=question, status=status.replace('**', ''))

requested = st.query_params.get('report')
if requested and requested not in reports:
    requested = None

default_status = 'Current'
if requested and not reports[requested]['status'].startswith('Current'):
    default_status = 'All reports'

search, category = st.columns([3, 2])
term = search.text_input('Search', placeholder='Boss, character, or study').strip().casefold()
topics = list(dict.fromkeys(row['topic'] for row in reports.values()))
category_filter = category.selectbox('Topic', ['All topics', *topics])
show = st.segmented_control('Status', ['Current', 'All reports'], default=default_status, required=True)
filtered = [
    path for path, row in reports.items()
    if (show == 'All reports' or row['status'].startswith('Current'))
    and (category_filter == 'All topics' or row['topic'] == category_filter)
    and all(word in f"{row['question']} {row['name']} {row['topic']}".casefold() for word in term.split())
]
if not filtered:
    st.info('No reports match. Try a shorter search or choose All reports.')
    st.stop()

state = st.session_state
if requested and requested in filtered and state.get('_last_report_qp') != requested:
    state['_report_picker'] = requested
    state['_last_report_qp'] = requested
elif state.get('_report_picker') not in filtered:
    state['_report_picker'] = requested if requested in filtered else filtered[0]

picked = st.selectbox('Report', filtered, key='_report_picker', format_func=lambda path: reports[path]['question'])
if picked:
    report = reports[picked]
    st.caption(f"{report['topic']} · {report['status']}")
    path = (INDEX.parent / picked).resolve()
    if path.is_relative_to(INDEX.parent.resolve()) and path.is_file():
        body = _prepare_report_markdown(path.read_text(encoding='utf-8'), path, INDEX.parent, reports)
        st.markdown(body)
    else:
        st.info('This report file is unavailable.')
