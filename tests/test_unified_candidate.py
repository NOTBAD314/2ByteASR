"""No GUI or packaging. Exercise the candidate boundary in disposable profiles."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from scripts import build_unified_candidate as build
from scripts import unified_candidate_entry as entry


def test_production_spec_and_hook_contract():
    spec = (build.TREE/build.SPEC).read_text('utf8')
    changed = build.candidate_spec(spec)
    compile(changed, 'candidate.spec', 'exec')
    assert '[str(ROOT / "quick_start.py")]' in changed
    assert 'runtime_hooks=[str(ROOT / "packaging/rust_hook.py")]' in changed
    assert 'rc1_runtime_hook.py' not in changed
    assert 'verify_bundled_cpu(ROOT)' in changed and 'native/twobyte-document.exe' in changed
    for path in ('rust-render/snapshot.py', 'twobyteasr/projects/project_fields.json'):
        assert path in changed and (build.TREE / path).is_file()
    with pytest.raises(ValueError):
        build.candidate_spec(changed)


def test_local_dependency_allowlist():
    if not build.BASE.exists():
        pytest.skip('Local reference candidate unavailable')
    files = build.dependencies()
    assert 'cv2/cv2.pyd' in files
    assert 'tools/crispasr/0.8.55/cpu/crispasr.exe' in files
    assert 'tools/ffmpeg/bin/ffmpeg.exe' in files
    assert 'renderer/node_modules/remotion/package.json' in files
    assert not any(name.startswith(('twobyteasr/', 'scripts/', 'RC1-Data/')) for name in files)
    assert all(build.release.release_input_allowed(Path(name)) for name in files)
    assert not any(name.lower().endswith(('.sqlite3', '.2byteproj', '.env')) for name in files)


@pytest.mark.parametrize('tag', ['..', '../dist', 'rc/1', 'C:/daily', 'trials', 'evidence', ''])
def test_no_external_or_reused_targets(tmp_path, tag):
    with pytest.raises(ValueError):
        entry.directory(tmp_path, tag)


def test_private_profile_and_audit_marker(tmp_path):
    assert entry.profile(tmp_path, 'a', {}) != entry.profile(tmp_path, 'b', {})
    audit = tmp_path/'tmp/rust7/j/check'
    audit.mkdir(parents=True)
    env = dict(TWOBYTEASR_RC1_AUDIT_ROOT=str(audit))
    with pytest.raises(ValueError):
        entry.profile(tmp_path, 'a', env)
    (audit/'.rc1-verification').write_text('isolated')
    assert entry.profile(tmp_path, 'a', env) == audit
    env['TWOBYTEASR_STARTUP_PROJECT'] = str(tmp_path/'original.2byteproj')
    with pytest.raises(ValueError):
        entry.profile(tmp_path, 'a', env)
    with pytest.raises(ValueError):
        entry.profile(tmp_path, 'a', dict(TWOBYTEASR_RC1_AUDIT_ROOT=str(tmp_path)))


def test_no_inherited_paths_or_provider_keys(tmp_path):
    app, home = tmp_path/'app', tmp_path/'trial'
    env = dict(TWOBYTEASR_STARTUP_PROJECT='outside', TWOBYTEASR_SETTINGS_PATH='outside',
               TWOBYTEASR_ACCEPTANCE_DIR='outside', EXAMPLE_API_KEY='unused',
               TWOBYTE_DOCUMENT_EXE='outside', TWOBYTE_DISABLE_RUST_RENDER='outside', PYTHONPATH='outside')
    entry.configure(env, app, home)
    assert 'outside' not in env.values() and 'EXAMPLE_API_KEY' not in env
    assert env['TWOBYTE_DOCUMENT_EXE'] == str(app/'native'/entry.WORKER)
    assert env['TWOBYTEASR_GPU_ENGINE'] == str(app/'native'/entry.GPU)
    assert env['TWOBYTEASR_TEST_ROOT'] == env['TWOBYTE_UNIFIED_HOME'] == str(home)
    assert env['TWOBYTE_UNIFIED_STUDIO'] == env['TWOBYTEASR_DISABLE_UPDATE_CHECK'] == '1'


def test_simulated_frozen_hook_and_tamper(tmp_path, monkeypatch):
    """The isolated child installs the real guard once. No executable is launched from the fixture."""
    if not os.environ.get('TWOBYTE_UNIFIED_HOME'):
        pytest.skip('Requires scripts/unified_sandbox.py')
    folder = entry.directory(tmp_path, 'check')
    app = folder/'2ByteASR'
    (app/'native').mkdir(parents=True)
    (app/'scripts').mkdir()
    for script in ('unified_sandbox.py', 'unified_candidate_entry.py'):
        shutil.copyfile(build.TREE/'scripts'/script, app/'scripts'/script)
    hashes = {}
    for name in (entry.WORKER, entry.GPU, 'twobyte-render-worker.exe'):
        data = name.encode()
        (app/'native'/name).write_bytes(data)
        hashes[name] = hashlib.sha256(data).hexdigest()
    info = dict(tag='check', root=str(tmp_path), native=hashes,
                files={'2ByteASR/native/'+k:v for k,v in hashes.items()})
    (app/'rust-render').mkdir()
    (app/'rust-render/snapshot.py').write_bytes(b'bridge')
    info['files']['2ByteASR/rust-render/snapshot.py'] = hashlib.sha256(b'bridge').hexdigest()
    (folder/'candidate.json').write_text(json.dumps(info))
    monkeypatch.setattr(build, 'ROOT', tmp_path)
    assert build.verify(folder) == info
    child = '''import sys, os
from pathlib import Path
app=Path(sys.argv[1])
sys.frozen=True
sys._MEIPASS=str(app)
sys.path[:0]=[str(app), sys.argv[2]]
''' + build.HOOK + '''
from twobyteasr.studio.unified_open import isolated_home
from twobyteasr.projects.unified_document import check_destination
from twobyteasr.runtime_paths import build_runtime_paths
home=isolated_home()
assert home == app.parents[1]/'trials/check/tmp/profile'
assert build_runtime_paths(defer=True).user_data_root==home/'local/2ByteASR'
assert Path(os.environ["TWOBYTE_DOCUMENT_EXE"]).parent==app/'native'
check_destination(home/'inside.2byteproj')
try:
    check_destination(app/'outside.2byteproj')
except PermissionError:
    pass
else:
    raise AssertionError("allowed external save")
'''
    cmd = [sys.executable, '-I', '-B', '-X', 'utf8', '-c', child, str(app), str(build.TREE)]
    proc = subprocess.run(cmd, cwd=tmp_path, capture_output=True, timeout=20)
    assert proc.returncode == 0, proc.stderr.decode('utf8', 'replace')
    (app/'native'/entry.WORKER).write_bytes(b'wrong build')
    with pytest.raises(ValueError, match='changed'):
        build.verify(folder)
    proc = subprocess.run(cmd, cwd=tmp_path, capture_output=True, timeout=20)
    assert proc.returncode and '候選元件不符' in proc.stderr.decode('utf8', 'replace')
