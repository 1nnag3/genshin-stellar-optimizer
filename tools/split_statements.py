"""Readability pass: put one statement on each line, and space top-level assignments.

    python tools/split_statements.py [paths...]        # rewrite in place
    python tools/split_statements.py --check [paths...] # only report what would change

What it does, per logical line (via the tokenizer, so strings and comments are never touched):
  - `a; b; c`              -> three lines
  - `if x: a; b` (and for/while/with/def/class/try/except/else/elif/finally one-liners) -> a header and an indented body
  - `x=1`, `x+=1` at the top level of a statement -> `x = 1`, `x += 1`
Anything inside brackets keeps its original layout.

Safety: a file is only written when its parsed structure (ast.dump) is identical before and after, so the rewrite
can't change behaviour. Files that would differ are reported and left alone.
"""
from __future__ import annotations

import argparse
import ast
import io
import sys
import tokenize
from pathlib import Path

HEADERS = {'if', 'elif', 'else', 'for', 'while', 'with', 'try', 'except', 'finally', 'def', 'class', 'async'}
ASSIGN = {'=', '+=', '-=', '*=', '/=', '//=', '%=', '**=', '|=', '&=', '^=', '>>=', '<<=', '@='}
SKIP = {tokenize.NL, tokenize.COMMENT, tokenize.INDENT, tokenize.DEDENT, tokenize.ENCODING}


def _offsets(src: str):
    starts, total = [0], 0
    for line in src.splitlines(keepends=True):
        total += len(line)
        starts.append(total)
    return lambda pos: starts[pos[0] - 1] + pos[1]


def _logical_lines(tokens):
    """Yield lists of tokens, one list per logical line (ending with its NEWLINE token)."""
    line = []
    for tok in tokens:
        if tok.type == tokenize.ENDMARKER:
            break
        if not line and tok.type in SKIP:
            continue
        line.append(tok)
        if tok.type == tokenize.NEWLINE:
            yield line
            line = []


def _render(tokens, src, off, space_assign=True):
    """Text of a run of tokens, keeping original spacing except around top-level assignment operators."""
    out, depth, lambdas = [], 0, 0
    for i, tok in enumerate(tokens):
        if i:
            prev = tokens[i - 1]
            gap = src[off(prev.end):off(tok.start)]
            if space_assign and tok.type == tokenize.OP and tok.string in ASSIGN and depth == 0 and not lambdas \
                    and prev.end[0] == tok.start[0]:
                gap = ' '
            elif space_assign and prev.type == tokenize.OP and prev.string in ASSIGN and depth == 0 and not lambdas \
                    and prev.end[0] == tok.start[0]:
                gap = ' '
            out.append(gap)
        out.append(tok.string)
        if tok.type == tokenize.OP:
            if tok.string in '([{':
                depth += 1
            elif tok.string in ')]}':
                depth -= 1
            elif tok.string == ':' and depth == 0 and lambdas:
                lambdas -= 1
        elif tok.type == tokenize.NAME and tok.string == 'lambda' and depth == 0:
            lambdas += 1
    return ''.join(out)


def _split_line(line, src, off):
    """New text for one logical line, or None to keep it as written."""
    body = [t for t in line if t.type not in (tokenize.NEWLINE, tokenize.COMMENT)]
    comment = next((t.string for t in line if t.type == tokenize.COMMENT and t is line[-2]), None)
    if not body:
        return None
    first = body[0]
    indent = src[off((first.start[0], 0)):off(first.start)]
    if indent.strip():          # a statement that doesn't start its physical line: leave alone
        return None
    depth, lambdas, header_end, semis = 0, 0, None, []
    is_header = first.type == tokenize.NAME and first.string in HEADERS
    for i, tok in enumerate(body):
        if tok.type == tokenize.OP:
            if tok.string in '([{':
                depth += 1
            elif tok.string in ')]}':
                depth -= 1
            elif depth == 0 and tok.string == ':':
                if lambdas:
                    lambdas -= 1
                elif is_header and header_end is None:
                    header_end = i
            elif depth == 0 and tok.string == ';':
                semis.append(i)
        elif tok.type == tokenize.NAME and tok.string == 'lambda' and depth == 0:
            lambdas += 1
    inline = header_end is not None and header_end < len(body) - 1
    start = header_end + 1 if inline else 0
    pieces, cur = [], []
    for i in range(start, len(body)):
        if i in semis:
            if cur:
                pieces.append(cur)
            cur = []
        else:
            cur.append(body[i])
    if cur:
        pieces.append(cur)
    new_lines = []
    if inline:
        new_lines.append(indent + _render(body[:header_end + 1], src, off, space_assign=False))
        child = indent + '    '
    else:
        child = indent
    new_lines += [child + _render(p, src, off) for p in pieces]
    code_end = next((t for t in line if t.type == tokenize.COMMENT and t is line[-2]), line[-1]).start
    if '\n'.join(new_lines) == src[off((first.start[0], 0)):off(code_end)].rstrip():
        return None
    if comment:
        new_lines[-1] += '  ' + comment
    return '\n'.join(new_lines)


def rewrite(src: str) -> str:
    off = _offsets(src)
    tokens = list(tokenize.generate_tokens(io.StringIO(src).readline))
    out, pos = [], 0
    for line in _logical_lines(tokens):
        new = _split_line(line, src, off)
        if new is None:
            continue
        first = next(t for t in line if t.type not in (tokenize.NEWLINE, tokenize.COMMENT))
        begin, end = off((first.start[0], 0)), off(line[-1].start)
        out.append(src[pos:begin])
        out.append(new)
        pos = end
    out.append(src[pos:])
    return ''.join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('paths', nargs='*', default=['.'])
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args(argv)
    files = []
    for p in map(Path, a.paths):
        files += [p] if p.is_file() else sorted(p.rglob('*.py'))
    changed = refused = 0
    for f in files:
        raw = f.read_bytes()
        bom = raw.startswith(b'\xef\xbb\xbf')
        src = raw.decode('utf-8-sig')
        try:
            new = rewrite(src)
        except (tokenize.TokenError, IndentationError, SyntaxError) as e:
            print(f'skipped (could not tokenize): {f}: {e}')
            continue
        if chr(13) + chr(10) in src:  # keep Windows line endings consistent
            new = new.replace(chr(13) + chr(10), chr(10)).replace(chr(10), chr(13) + chr(10))
        if new == src:
            continue
        try:
            same = ast.dump(ast.parse(src)) == ast.dump(ast.parse(new))
        except SyntaxError:
            same = False
        if not same:
            refused += 1
            print(f'REFUSED (structure would change): {f}')
            continue
        changed += 1
        if a.check:
            print(f'WOULD CHANGE: {f}')
        else:
            f.write_bytes((b'\xef\xbb\xbf' if bom else b'') + new.encode('utf-8'))
    print(f'{changed} file(s) {"would change" if a.check else "rewritten"}, {refused} refused, {len(files)} checked')
    return 1 if refused or (a.check and changed) else 0


if __name__ == '__main__':
    sys.exit(main())
