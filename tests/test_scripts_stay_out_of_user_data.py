"""A test, a script or ``python -c`` never opens the operator's settings, projects or 兔白's memory.

On 2026-12-24 the test machine's memory held 11,089 edits: every one came from
scripts run without ``TWOBYTEASR_TEST_ROOT``. Each case below starts a real
process with the operator's own environment and only prints paths.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

from twobyteasr import test_isolation as gate

ROOT = Path(__file__).resolve().parents[1]
PROBE = """
import os, sys
sys.path.insert(0, {root!r})
from twobyteasr.runtime_paths import user_data_root
from twobyteasr.glossary.adaptive_memory import path_for_memory
from twobyteasr.projects.studio_project import studio_data_root
from PySide6.QtCore import QSettings
print('PATHS', user_data_root(), path_for_memory(), studio_data_root(), QSettings('2ByteASR', '2ByteASR').fileName(), sep='|')
"""


def operator_environment(**changes):
    """This account's environment as a new terminal would have it (the pytest one is already redirected)."""
    real = gate.real_local_app_data()
    if real is None:
        pytest.skip('the real folder is only known on Windows')
    env = {k: v for k, v in os.environ.items() if k not in ('TWOBYTEASR_TEST_ROOT', '2BYTEASR_USER_DATA_ROOT', gate.REAL_DATA)}
    env.update(LOCALAPPDATA=str(real), TEMP=str(real / 'Temp'), TMP=str(real / 'Temp'), PYTHONIOENCODING='utf-8',
               QT_QPA_PLATFORM='offscreen', **changes)
    return env, real / '2ByteASR'


def paths(command, env, **kwargs):
    done = subprocess.run([sys.executable, '-X', 'utf8', *command], env=env, capture_output=True, text=True,
                          encoding='utf8', timeout=120, **kwargs)
    line = [x for x in done.stdout.splitlines() if x.startswith('PATHS|')]
    assert line, done.stdout + done.stderr
    return line[-1].split('|')[1:], done.stderr


@pytest.mark.parametrize('how', ['command', 'stdin', 'loose file', 'pytest without conftest'])
def test_a_script_gets_its_own_folder(how, tmp_path):
    env, real = operator_environment()
    probe = PROBE.format(root=str(ROOT))
    if how == 'command':
        found, said = paths(['-c', probe], env)
    elif how == 'stdin':
        found, said = paths(['-'], env, input=probe)
    elif how == 'loose file':
        file = tmp_path / 'try_something.py'
        file.write_text(probe, 'utf8')
        found, said = paths([str(file)], env)
    else:
        file = tmp_path / 'test_loose.py'
        file.write_text('def test_it():\n' + ''.join('    ' + x + '\n' for x in probe.strip().splitlines()), 'utf8')
        found, said = paths(['-m', 'pytest', '-q', '-s', '--noconftest', '-p', 'no:cacheprovider', str(file)], env, cwd=tmp_path)
    assert not any(Path(x).is_relative_to(real) or 'HKEY' in x for x in found), found
    assert gate.REAL_DATA in said


def test_what_a_script_starts_stays_in_the_same_folder(tmp_path):
    env, real = operator_environment()
    probe = PROBE.format(root=str(ROOT))
    parent = tmp_path / 'parent.py'
    parent.write_text(f'import subprocess, sys\nsys.path.insert(0, {str(ROOT)!r})\nimport twobyteasr\n'
                      f'subprocess.run([sys.executable, "-X", "utf8", "-c", {probe!r}])\n', 'utf8')
    found, _ = paths([str(parent)], env)
    assert not any(Path(x).is_relative_to(real) or 'HKEY' in x for x in found), found


def test_a_script_that_only_moved_localappdata_does_not_write_the_registry(tmp_path):
    env, _real = operator_environment()
    env['LOCALAPPDATA'] = str(tmp_path / 'mine')
    found, said = paths(['-c', PROBE.format(root=str(ROOT))], env)
    assert all(Path(x).is_relative_to(tmp_path / 'mine') for x in found), found
    assert gate.REAL_DATA not in said


def test_a_deliberate_run_may_open_the_real_folder():
    env, real = operator_environment(**{gate.REAL_DATA: '1'})
    found, _ = paths(['-c', PROBE.format(root=str(ROOT))], env)
    assert Path(found[0]) == real


@pytest.mark.parametrize('argv, module, expected', [
    (['quick_start.py'], None, True),
    (['check_local.py'], None, False),
    (['test_quick_start.py'], None, False),
    (['twobyteasr/studio/tests/driver.py'], None, False),
    (['x'], 'twobyteasr.studio.test_session', False),
    (['x'], 'twobyteasr.studio.session_test', False),
    (['moss_worker.py'], None, True),
    (['twobyteasr/recognition/queue_process.py'], None, True),
    (['scripts/build_release.py'], None, True),
    (['scripts/verify_daily_20261221c_headed.py'], None, False),
    (['tests/test_adaptive_ui.py'], None, False),
    (['twobyteasr/acceptance/bunny_eval.py'], None, False),
    (['tmp/try.py'], None, False),
    (['../elsewhere.py'], None, False),
    (['-c'], None, False), ([''], None, False), (['-'], None, False),
    (['x'], 'twobyteasr.playback.video_decode_worker', True),
    (['x'], 'twobyteasr.acceptance.bunny_eval', False),
    (['x'], 'pytest.__main__', False),
    (['x'], 'PyInstaller.__main__', False),
])
def test_who_counts_as_the_program(argv, module, expected):
    line = [str(ROOT / argv[0]) if argv[0].endswith('.py') else argv[0]]
    assert gate.program_process(line, line[0] if line[0].endswith('.py') else None, module, ROOT) is expected


def test_the_tools_that_keep_the_real_environment_exist_and_open_no_user_data():
    opens = ('adaptive_memory', 'adaptive_service', 'QApplication', 'load_project', 'save_project', 'studio_ui')
    for name in sorted(gate.TOOLS):
        source = (ROOT / 'scripts' / f'{name}.py').read_text('utf8')
        found = [x for x in opens if x in source]
        assert not found, f'{name} uses {found}: take it off TOOLS so it runs in its own folder'


def test_every_source_probe_is_classified_before_starting_it():
    """Cover direct, module and pyw launches, without executing any operator script."""
    total = 0
    for folder in ('tests', 'scripts', 'twobyteasr/acceptance'):
        for suffix in ('*.py', '*.pyw'):
            for path in (ROOT/folder).rglob(suffix):
                if path.parent == ROOT/'scripts' and path.stem in gate.TOOLS:
                    continue
                total += 1
                name = '.'.join(path.relative_to(ROOT).with_suffix('').parts)
                assert not gate.program_process([str(path)], path, None, ROOT), path
                assert not gate.program_process(['-m'], path, name, ROOT), name
    assert total


def test_a_window_test_that_names_no_folder_is_refused(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / 'scripts'))
    import isolated_windows_desktop as desktop
    env, _real = operator_environment()
    with pytest.raises(RuntimeError, match='TWOBYTEASR_TEST_ROOT'):
        desktop.run_on_desktop(['never-started.exe'], cwd=tmp_path, env=env, output=tmp_path / 'out', timeout=5)
    assert not (tmp_path / 'out').exists()
    desktop.require_own_data({**env, 'TWOBYTEASR_TEST_ROOT': str(tmp_path)})
    desktop.require_own_data({**env, '2BYTEASR_USER_DATA_ROOT': str(tmp_path)})
    desktop.require_own_data({**env, 'LOCALAPPDATA': str(tmp_path)})
