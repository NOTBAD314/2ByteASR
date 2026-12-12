import ast
from contextlib import closing
from pathlib import Path, PureWindowsPath
import sqlite3

import pytest


def test_local_read_only_file_escapes_uri_metacharacters(tmp_path):
    from twobyteasr.storage.sqlite_paths import read_only_uri
    path = tmp_path / "标题 #100%.sqlite"
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE sample(n)")
        db.execute("INSERT INTO sample VALUES (42)")
        db.commit()
    with closing(sqlite3.connect(read_only_uri(path), uri=True)) as db:
        assert db.execute("SELECT * FROM sample").fetchall() == [(42,)]
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            db.execute("DELETE FROM sample")
    assert read_only_uri(PureWindowsPath(r'\\server\share\space # %.sqlite')) == 'file:////server/share/space%20%23%20%25.sqlite?mode=ro'
    assert read_only_uri(PureWindowsPath('Z:/dir/a.sqlite')) == 'file:///Z:/dir/a.sqlite?mode=ro'


def test_no_other_module_constructs_read_only_sqlite_uri():
    base = Path(__file__).resolve().parents[1] / 'twobyteasr'
    offenders = []
    for file in base.rglob('*.py'):
        if file == base/'storage'/'sqlite_paths.py':
            continue
        source = file.read_text(encoding='utf-8-sig')
        if 'mode=ro' not in source:
            continue
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and '?mode=ro' in node.value:
                offenders.append((file.relative_to(base).as_posix(), node.lineno))
    assert not offenders, offenders
