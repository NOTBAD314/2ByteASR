"""唯讀盤點：程式在哪裡寫檔、讀不懂時怎麼辦、同一個模組會不會把「讀不懂 = 空的」再寫回去。

用法：python -X utf8 scripts/persistence_audit.py --out <資料夾> [--root <原始碼樹>]
只讀原始碼（AST），不 import 產品模組，不讀也不寫任何使用者資料。
"""
from __future__ import annotations

import argparse
import ast
import csv
from pathlib import Path

SKIP = ('acceptance',)
READERS = {'loads', 'load', 'read_text', 'read_bytes', 'json_object', 'fromstring', 'parse', 'safe_load', 'execute', 'connect'}
SAFE = {'kept_copy.write', 'kept_copy.write_json', 'write_text_atomic', 'write_bytes_atomic', 'atomic_write_json', 'replace_atomic',
        'publish_if_guarded', 'atomic_write_text', 'atomic_write_bytes', '_atomic_write', '_write_atomic'}
PLAIN = {'write_text', 'write_bytes', 'dump', 'save', 'savez', 'savez_compressed', 'copyfile', 'copy2', 'copy', 'move', 'copytree',
         'replace', 'rename', 'link', 'unlink', 'rmtree', 'remove', 'setValue', 'commit', 'truncate'}


def dotted(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr); node = node.value
    parts.append(node.id if isinstance(node, ast.Name) else '?')
    return '.'.join(reversed(parts))


def mode_of(call):
    for value in [*call.args[1:2], *(k.value for k in call.keywords if k.arg == 'mode')]:
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            return value.value
    if isinstance(call.func, ast.Attribute) and call.args and isinstance(call.args[0], ast.Constant) and isinstance(call.args[0].value, str) \
            and set(call.args[0].value) <= set('rwaxbt+'):
        return call.args[0].value
    return ''


def writes(call):
    name = dotted(call.func); last = name.rsplit('.', 1)[-1]
    if last == 'open' or last == 'fdopen':
        mode = mode_of(call)
        return f'open:{mode}' if set(mode) & set('wax+') else ''
    if name in SAFE or last in SAFE or name.startswith('kept_copy.write'):
        return 'safe:' + last if not name.startswith('kept_copy') else 'kept_copy'
    if last in ('write_text', 'write_bytes'):
        return last
    if last == 'dump' and name.split('.')[0] in ('json', 'pickle', 'marshal'):
        return 'dump'
    if name in ('os.replace', 'os.rename', 'os.link', 'shutil.move', 'shutil.copyfile', 'shutil.copy2', 'shutil.copy', 'shutil.copytree', 'shutil.rmtree', 'os.remove', 'os.unlink'):
        return name
    if last == 'connect' and 'sqlite' in name:
        return 'sqlite'
    if last in ('unlink', 'rename', 'replace') and isinstance(call.func, ast.Attribute) and (last == 'unlink' or len(call.args) == 1):
        return 'path.' + last
    if last in ('save', 'savez', 'savez_compressed') and name.split('.')[0] in ('np', 'numpy'):
        return 'np.' + last
    if last == 'setValue' and 'ettings' in name:
        return 'QSettings'
    if last in ('QSaveFile', 'NamedTemporaryFile', 'mkstemp'):
        return last
    return ''


def empty(node):
    if node is None or isinstance(node, ast.Constant) and node.value in (None, '', 0, False, b''):
        return True
    if isinstance(node, (ast.Dict, ast.List, ast.Set, ast.Tuple)):
        inner = node.values if isinstance(node, ast.Dict) else node.elts
        return all(empty(v) or isinstance(v, ast.Constant) for v in inner)
    if isinstance(node, ast.Call):
        name = dotted(node.func).rsplit('.', 1)[-1]
        return name in ('dict', 'list', 'set', 'tuple', 'deepcopy', 'copy', 'default', 'defaults', '_default', '_empty', 'empty') or name.lower().startswith(('default', '_default', 'empty', '_empty'))
    if isinstance(node, ast.Name):
        return any(k in node.id.lower() for k in ('default', 'empty', 'fallback'))
    return False


def scan(path, root):
    text = path.read_text('utf-8-sig', errors='replace')
    tree = ast.parse(text)
    module = path.relative_to(root).as_posix()
    parents = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node

    def owner(node):
        names = []
        while node in parents:
            node = parents[node]
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.append(node.name)
        return '.'.join(reversed(names)) or '<module>'
    found, lenient = [], []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            kind = writes(node)
            if kind:
                found.append(dict(module=module, line=node.lineno, function=owner(node), kind=kind,
                                  code=' '.join((ast.get_source_segment(text, node) or '').split())[:150]))
        if isinstance(node, ast.Try):
            calls = [dotted(c.func).rsplit('.', 1)[-1] for b in node.body for c in ast.walk(b) if isinstance(c, ast.Call)]
            if not set(calls) & READERS:
                continue
            for handler in node.handlers:
                what = ast.unparse(handler.type) if handler.type else 'BARE'
                body = handler.body
                gives = ''
                for item in body:
                    if isinstance(item, ast.Return) and empty(item.value):
                        gives = 'return ' + (ast.unparse(item.value)[:50] if item.value else 'None')
                    elif isinstance(item, ast.Assign) and empty(item.value):
                        gives = 'assign ' + ast.unparse(item)[:60]
                    elif isinstance(item, (ast.Pass, ast.Continue)):
                        gives = gives or type(item).__name__.lower()
                if gives and not any(isinstance(n, ast.Raise) for item in body for n in ast.walk(item)) and what != 'FileNotFoundError':
                    lenient.append(dict(module=module, line=handler.lineno, function=owner(node), catches=what[:70], gives=gives,
                                        reads=','.join(sorted(set(calls) & READERS))))
    return found, lenient


def scan_tree(root):
    files = [p for p in [*root.glob('*.py'), *(root/'twobyteasr').rglob('*.py')] if not set(p.relative_to(root).parts) & set(SKIP)]
    found, lenient = [], []
    for path in files:
        a, b = scan(path, root); found += a; lenient += b
    return files, found, lenient


def read_empty_then_write(found, lenient):
    """同一個模組會把讀不懂的當成空的，也會寫檔：清單的每一個都要有人看過。"""
    wrote = {}
    for row in found:
        if not row['kind'].startswith(('path.unlink', 'os.remove', 'os.unlink', 'shutil.rmtree', 'NamedTemp', 'mkstemp')):
            wrote.setdefault(row['module'], []).append(row)
    return wrote, sorted({r['module'] for r in lenient} & set(wrote))


def main():
    options = argparse.ArgumentParser(description=__doc__)
    options.add_argument('--out', type=Path, required=True); options.add_argument('--root', type=Path, default=Path('.'))
    args = options.parse_args()
    root = args.root.resolve(); args.out.mkdir(parents=True, exist_ok=True)
    files, found, lenient = scan_tree(root)
    for name, rows in (('writes.csv', found), ('lenient_reads.csv', lenient)):
        with open(args.out/name, 'w', encoding='utf-8-sig', newline='') as file:
            writer = csv.DictWriter(file, rows[0].keys()); writer.writeheader(); writer.writerows(rows)
    wrote, both = read_empty_then_write(found, lenient)
    with open(args.out/'read_empty_then_write.txt', 'w', encoding='utf-8', newline='\n') as file:
        for module in both:
            file.write(f'## {module}\n')
            for r in lenient:
                if r['module'] == module: file.write(f"  R {r['line']:5} {r['function']:45} {r['catches']:45} {r['gives']} [{r['reads']}]\n")
            for r in wrote[module]: file.write(f"  W {r['line']:5} {r['function']:45} {r['kind']:20} {r['code'][:90]}\n")
    from collections import Counter
    print(len(files), 'files;', len(found), 'writes in', len({r['module'] for r in found}), 'modules;', len(lenient), 'lenient reads;', len(both), 'modules do both')
    print(Counter(r['kind'].split(':')[0] for r in found).most_common())


if __name__ == '__main__':
    main()
