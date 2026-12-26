"""Build the evolution database of a Git repository: commits, file changes, function changes, tests.

Every unique .py blob is parsed once. A function counts as changed when its AST (without docstrings,
comments, line numbers and formatting) differs, so line-ending and formatting commits do not count.

usage: history_db.py REPO OUT.sqlite [--jobs N]
"""
import argparse
import ast
import copy
import hashlib
import json
import re
import sqlite3
import subprocess
import warnings
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor

warnings.filterwarnings('ignore')
SCHEMA = '''
create table commits(n integer primary key, sha text unique, parents text, date text, author text, subject text,
  on_main int, version text, merge int);
create table file_change(sha text, status text, old_path text, path text, old_blob text, new_blob text, ast_changed int);
create table blob_func(blob text, qual text, line int, end int, hash text, nstmt int, asserts int);
create table func_change(sha text, path text, qual text, kind text, from_path text, old_hash text, new_hash text, nstmt int);
create table blob(blob text primary key, ok int, lines int);
create index i1 on file_change(sha); create index i2 on file_change(path); create index i3 on func_change(path,qual);
create index i4 on blob_func(blob); create index i5 on func_change(sha);
'''


def git(repo, *args, data=None):
    return subprocess.run(['git', '-C', repo, *args], input=data, capture_output=True, check=True).stdout


def _strip(node):
    for item in ast.walk(node):
        body = getattr(item, 'body', None)
        if isinstance(body, list) and body and isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Module)):
            first = body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                body[0] = ast.Pass() if len(body) == 1 else None
                item.body = [x for x in body if x is not None]
    return node


def functions(source):
    """(qualname, line, end, hash, statements, asserts) of every function plus '<module>' for the rest."""
    tree = _strip(ast.parse(source))
    out = []

    def visit(body_owner, prefix):
        for child in ast.iter_child_nodes(body_owner):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                emit(child, prefix + child.name)
            elif isinstance(child, ast.ClassDef):
                visit(child, prefix + child.name + '.')
            elif isinstance(child, (ast.If, ast.Try, ast.With)):
                visit(child, prefix)

    def emit(node, qual):
        digest = hashlib.sha1(ast.dump(node).encode('utf8', 'replace')).hexdigest()[:16]
        statements = sum(isinstance(x, ast.stmt) for x in ast.walk(node))
        asserts = sum(isinstance(x, ast.Assert) or (isinstance(x, ast.Attribute) and x.attr == 'raises') for x in ast.walk(node))
        out.append((qual, node.lineno, node.end_lineno, digest, statements, asserts))

    visit(tree, '')
    # What is left once every function body is gone: imports, constants, class attributes, decorators.
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            node.body = [ast.Pass()]
    out.append(('<module>', 1, len(source.splitlines()), hashlib.sha1(ast.dump(tree).encode('utf8', 'replace')).hexdigest()[:16], 0, 0))
    seen = Counter()
    unique = []
    for row in out:
        seen[row[0]] += 1
        unique.append((row[0] if seen[row[0]] == 1 else f'{row[0]}#{seen[row[0]]}', *row[1:]))
    return unique


def parse_batch(job):
    repo, blobs = job
    raw = git(repo, 'cat-file', '--batch', data='\n'.join(blobs).encode() + b'\n')
    result, at = [], 0
    for blob in blobs:
        end = raw.index(b'\n', at)
        size = int(raw[at:end].split()[2])
        text = raw[end + 1:end + 1 + size].decode('utf-8-sig', 'replace')
        at = end + size + 2
        try:
            result.append((blob, 1, text.count('\n') + 1, functions(text)))
        except (SyntaxError, ValueError, RecursionError):
            result.append((blob, 0, text.count('\n') + 1, []))
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('repo')
    parser.add_argument('out')
    parser.add_argument('--main', default='main')
    parser.add_argument('--jobs', type=int, default=4)
    args = parser.parse_args()
    repo = args.repo
    con = sqlite3.connect(args.out)
    con.executescript(SCHEMA)
    main_set = set(git(repo, 'rev-list', args.main).decode().split())
    log = git(repo, 'log', '--all', '--topo-order', '--reverse', '--format=%H%x1f%P%x1f%aI%x1f%an%x1f%s').decode('utf8', 'replace')
    rows = [line.split('\x1f') for line in log.splitlines() if line]
    versions = {}
    for sha, *_ in rows:
        found = subprocess.run(['git', '-C', repo, 'show', f'{sha}:2byteasr_version.json'], capture_output=True)
        try:
            versions[sha] = json.loads(found.stdout or b'{}').get('version')
        except ValueError:
            versions[sha] = None
    con.executemany('insert into commits values(?,?,?,?,?,?,?,?,?)',
                    [(n, sha, parents, date, author, subject, int(sha in main_set), versions[sha], int(' ' in parents))
                     for n, (sha, parents, date, author, subject) in enumerate(rows)])
    changes = []
    empty = git(repo, 'hash-object', '-t', 'tree', '--stdin', data=b'').decode().strip()
    for sha, parents, *_ in rows:
        base = parents.split()[0] if parents else empty
        raw = git(repo, 'diff-tree', '-r', '-z', '-M50%', '-l6000', '--no-commit-id', base, sha).decode('utf8', 'replace').split('\0')
        at = 0
        while at < len(raw) and raw[at]:
            _, _, old, new, status = raw[at].lstrip(':').split(' ')
            if status[0] in 'RC':
                changes.append((sha, status[0], raw[at + 1], raw[at + 2], old, new))
                at += 3
            else:
                changes.append((sha, status[0], raw[at + 1], raw[at + 1], old, new))
                at += 2
    zero = '0' * 40
    blobs = sorted({b for c in changes if c[3].endswith('.py') or c[2].endswith('.py') for b in c[4:6] if b != zero and not set(b) == {'0'}})
    jobs = [(repo, blobs[i:i + 60]) for i in range(0, len(blobs), 60)]
    table = {}
    with ProcessPoolExecutor(args.jobs) as pool:
        for batch in pool.map(parse_batch, jobs):
            for blob, ok, lines, funcs in batch:
                table[blob] = {q: (line, end, h, n, a) for q, line, end, h, n, a in funcs}
                con.execute('insert into blob values(?,?,?)', (blob, ok, lines))
                con.executemany('insert into blob_func values(?,?,?,?,?,?,?)', [(blob, *f) for f in funcs])
    by_commit = defaultdict(list)
    for change in changes:
        by_commit[change[0]].append(change)
    for sha, group in by_commit.items():
        added, removed = defaultdict(list), []
        rows_out = []
        for _, status, old_path, path, old, new in group:
            if not (path.endswith('.py') or old_path.endswith('.py')):
                con.execute('insert into file_change values(?,?,?,?,?,?,?)', (sha, status, old_path, path, old, new, None))
                continue
            before = table.get(old, {})
            after = table.get(new, {})
            changed = 0
            for qual, item in after.items():
                was = before.get(qual)
                if was is None:
                    added[item[2]].append((path, qual, item)); changed = 1
                elif was[2] != item[2]:
                    rows_out.append((sha, path, qual, 'mod', old_path, was[2], item[2], item[3])); changed = 1
            for qual, item in before.items():
                if qual not in after:
                    removed.append((old_path, path, qual, item)); changed = 1
            con.execute('insert into file_change values(?,?,?,?,?,?,?)', (sha, status, old_path, path, old, new, changed))
        for old_path, path, qual, item in removed:
            target = added.get(item[2])
            if target and item[3] >= 2:
                where, name, new_item = target.pop()
                rows_out.append((sha, where, name, 'move', f'{old_path}::{qual}', item[2], item[2], item[3]))
            else:
                rows_out.append((sha, path, qual, 'del', old_path, item[2], None, item[3]))
        for items in added.values():
            for path, qual, item in items:
                rows_out.append((sha, path, qual, 'add', None, None, item[2], item[3]))
        con.executemany('insert into func_change values(?,?,?,?,?,?,?,?)', rows_out)
    con.commit()
    for name in ('commits', 'file_change', 'blob', 'blob_func', 'func_change'):
        print(name, con.execute(f'select count(*) from {name}').fetchone()[0])
    print('unparsed', con.execute('select count(*) from blob where ok=0').fetchone()[0])


if __name__ == '__main__':
    main()
