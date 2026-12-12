import ast
import json
import subprocess
import sys
from pathlib import Path

from twobyteasr.projects import studio_project as sp


def test_confirmed_damage_is_backed_up_and_preferences_can_be_saved(tmp_path, monkeypatch):
    dest = tmp_path / 'settings.json'
    monkeypatch.setattr(sp, 'studio_settings_path', lambda: dest)
    for original in (b'', b'\0'*200, b'{"broken":', b'[]'):
        dest.write_bytes(original)
        sp.register_recent_project(tmp_path / 'a.2byteproj')
        assert json.loads(dest.read_bytes())['recent_projects'][0]['path'] == str(tmp_path / 'a.2byteproj')
        assert any(p.read_bytes() == original for p in tmp_path.glob('settings.json.damaged-*'))
        from twobyteasr.storage.studio_settings import take_recovery_notice
        backup = take_recovery_notice(dest)
        assert backup.read_bytes() == original and take_recovery_notice(dest) is None


def test_two_writers_keep_all_updates_and_readers_see_complete_json(tmp_path):
    path = tmp_path / 'settings.json'
    path.write_text('{"project_root":"private","shortcuts":{"c":"C"}}')
    source = """
import sys
from pathlib import Path
from twobyteasr.storage.studio_settings import update_settings
for _ in range(120):
    update_settings(Path(sys.argv[1]), lambda d: d.update({sys.argv[2]: d.get(sys.argv[2], 0)+1}))
"""
    children = [subprocess.Popen([sys.executable, '-c', source, str(path), key]) for key in ('a', 'b')]
    try:
        import time
        deadline = time.monotonic() + 15
        while any(child.poll() is None for child in children):
            assert time.monotonic() < deadline
            try:
                raw = path.read_bytes()
            except PermissionError:
                # Windows can briefly deny opening a file while renaming it.
                # Every successful read must still parse and contain the sentinel keys.
                time.sleep(.001)
                continue
            data = json.loads(raw)
            assert data['project_root'] == 'private' and data['shortcuts'] == {'c': 'C'}
            time.sleep(.001)
        assert all(p.returncode == 0 for p in children)
    finally:
        for child in children:
            if child.poll() is None:
                child.kill()
            child.wait(timeout=3)
    assert json.loads(path.read_text()) == dict(project_root='private', shortcuts={'c':'C'}, a=120, b=120)


def test_settings_writers_use_common_transaction():
    package = Path(sp.__file__).parents[1]
    violations = []
    for path in package.rglob('*.py'):
        if 'acceptance' in path.parts:
            continue
        src = path.read_text(encoding='utf-8-sig')
        if not any(word in src for word in ('studio_settings_path', '_settings_file', 'settings_path_fn', '_forget_recent', '_preset_settings')):
            continue
        for fn in ast.walk(ast.parse(src)):
            if not isinstance(fn, ast.FunctionDef):
                continue
            origins = {'studio_settings_path', 'settings_path_fn', '_settings_file', '_preset_settings', 'settings_path'}
            tainted = {'settings'} if fn.name == '_forget_recent' else set()
            def derived(node):
                return any((isinstance(n, ast.Call) and getattr(n.func, 'id', '') in origins)
                           or (isinstance(n, ast.Name) and n.id in tainted) for n in ast.walk(node))
            for node in sorted(ast.walk(fn), key=lambda n: getattr(n, 'lineno', 0)):
                if isinstance(node, ast.Assign) and derived(node.value):
                    tainted.update(n.id for t in node.targets for n in ast.walk(t) if isinstance(n, ast.Name))
                if not isinstance(node, ast.Call):
                    continue
                if ((isinstance(node.func, ast.Attribute) and node.func.attr in ('write_text', 'write_bytes') and derived(node.func.value))
                        or (getattr(node.func, 'id', '') in ('atomic_json', 'write_text_atomic') and node.args and derived(node.args[0]))):
                    violations.append((path.name, fn.name))
    assert not violations, violations
