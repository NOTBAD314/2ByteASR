"""A module that takes a file it cannot read for an empty one and also writes files is how a glossary, an ease curve list and a
register of runtimes were emptied. A new one has to be looked at by a person first."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]


def test_no_new_module_reads_nothing_and_writes_it_back():
    sys.path.insert(0, str(ROOT / 'scripts'))
    try:
        import persistence_audit as audit
    finally:
        sys.path.remove(str(ROOT / 'scripts'))
    known = {line.split('#')[0].strip() for line in (ROOT / 'tests/fixtures/read_empty_then_write.txt').read_text('utf-8').splitlines()}
    _files, found, lenient = audit.scan_tree(ROOT)
    _wrote, both = audit.read_empty_then_write(found, lenient)
    new = {module: [f"{row['line']} {row['function']}: {row['catches']} -> {row['gives']}" for row in lenient if row['module'] == module]
           for module in both if module not in known}
    assert not new, ('這些模組會把讀不懂的檔案當成空的，又會寫檔。使用者的資料改用 storage/kept_copy.py 或 storage/durable.py；'
                     f'只是快取就照 tests/fixtures/read_empty_then_write.txt 開頭的說明加一行：{new}')
