# SPDX-License-Identifier: GPL-3.0-only
"""The released 2.0 program starts wherever people install it. The daily keeps its own, stricter rules."""
import hashlib
import json
import os
from pathlib import Path
import re
from types import SimpleNamespace

import pytest

from scripts import studio_daily_entry as entry
from scripts import studio_worker_identity as workers
from twobyteasr.system import studio_mode

ROOT = Path(__file__).resolve().parents[1]
COMMIT, TREE = 'b' * 40, 'c' * 40
SWITCHES = ('TWOBYTE_UNIFIED_HOME', 'TWOBYTEASR_RC1_AUDIT_ROOT', 'TWOBYTE_DOCUMENT_EXE', 'TWOBYTE_RENDER_WORKER',
            'TWOBYTEASR_GPU_ENGINE', 'TWOBYTEASR_MPV', 'TWOBYTE_UNIFIED_STUDIO', 'TUBAI_JOURNAL_MODE',
            'TWOBYTEASR_DISABLE_UPDATE_CHECK', *entry.RESEARCH)


def installed(app, channel='release-2.0.0', version='2.0.0'):
    """The parts the program looks at, and what its start-up hook was built with."""
    files = {}
    for name in [*map(workers.bundled, workers.NATIVE), 'twobyteasr/projects/project_fields.json',
                 'rust-render/snapshot.py', 'tools/mpv/mpv.exe']:
        path = app / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(name.encode())
        files[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    files.pop('tools/mpv/mpv.exe')
    body = json.dumps(dict(build_channel=channel, app_version=version, git_dirty=False, git_sha=COMMIT,
                           studio_tree=TREE, studio_core=files)).encode()
    (app / '2byteasr_build.json').write_bytes(body)
    return COMMIT, TREE, hashlib.sha256(body).hexdigest()


@pytest.fixture
def start(monkeypatch):
    monkeypatch.setattr(studio_mode, '_daily', False)
    monkeypatch.setattr(studio_mode, '_released', False)
    for name in SWITCHES:
        monkeypatch.setenv(name, '')
        os.environ.pop(name)

    def run(app, expected):
        monkeypatch.setattr(entry, 'sys', SimpleNamespace(frozen=True, executable=str(app / '2ByteASR.exe')))
        entry.activate(expected=expected)
    return run


@pytest.mark.parametrize('folder', ['2ByteASR', '我的软件 (新)/兔白字幕', 'dist/2ByteASR'])
def test_it_starts_in_any_folder_and_takes_updates(tmp_path, start, folder):
    app = tmp_path / folder
    expected = installed(app)
    os.environ['TWOBYTE_UNIFIED_HOME'] = str(tmp_path / 'left over from another program')
    start(app, expected)
    assert studio_mode.daily() and studio_mode.released() and not studio_mode.isolated()
    assert studio_mode.title_mark() == ''
    assert Path(os.environ['TWOBYTE_DOCUMENT_EXE']) == app / 'native/twobyte-document.exe'
    assert os.environ['TUBAI_JOURNAL_MODE'] == 'native'
    assert 'TWOBYTEASR_DISABLE_UPDATE_CHECK' not in os.environ and 'TWOBYTE_UNIFIED_HOME' not in os.environ


@pytest.mark.skipif(os.name != 'nt', reason='folder links as Windows makes them')
def test_it_starts_behind_a_folder_link(tmp_path, start):
    import _winapi
    expected = installed(tmp_path / 'other disk/2ByteASR')
    _winapi.CreateJunction(str(tmp_path / 'other disk'), str(tmp_path / 'Programs'))
    start(tmp_path / 'Programs/2ByteASR', expected)
    assert studio_mode.released()


@pytest.mark.parametrize('broken', ['native/twobyte-document.exe', 'native/tubai_core.dll', '2byteasr_build.json',
                                    'twobyteasr/projects/project_fields.json'])
@pytest.mark.parametrize('how', ['missing', 'changed'])
def test_a_damaged_installation_says_what_is_wrong(tmp_path, start, broken, how):
    app = tmp_path / '2ByteASR'
    expected = installed(app)
    (app / broken).unlink() if how == 'missing' else (app / broken).write_bytes((app / broken).read_bytes() + b' ')
    with pytest.raises(SystemExit) as said:
        start(app, expected)
    assert broken in str(said.value) and '重新运行安装包' in str(said.value)
    assert not studio_mode.daily() and 'TWOBYTE_UNIFIED_STUDIO' not in os.environ


@pytest.mark.parametrize('channel, version', [('studio-2-daily-rc', '2.0.0'), ('release-2.0.0', '1.3.3'), ('release-', '')])
def test_only_a_release_build_is_free_of_the_daily_rules(tmp_path, start, channel, version):
    app = tmp_path / 'anywhere/2ByteASR'
    expected = installed(app, channel, version)
    with pytest.raises(RuntimeError):
        start(app, expected)
    assert not studio_mode.daily()


def test_the_daily_still_says_so_in_its_title(monkeypatch):
    monkeypatch.setattr(studio_mode, '_daily', True)
    monkeypatch.setattr(studio_mode, '_released', False)
    assert studio_mode.title_mark() == '【2.0.0-dev】'


def test_the_window_title_uses_the_mark():
    source = (ROOT / 'twobyteasr/app/ui.py').read_text('utf-8')
    assert source.count("tr('2ByteASR  兔白字幕') + _title_mark()") == 2 and '2.0.0-dev' not in source


@pytest.mark.skipif(os.name != 'nt', reason='folder links as Windows makes them')
def test_versions_are_kept_when_appdata_was_moved_to_another_disk(tmp_path, monkeypatch):
    import _winapi
    from twobyteasr.projects import version_vault
    (tmp_path / 'other disk').mkdir()
    _winapi.CreateJunction(str(tmp_path / 'other disk'), str(tmp_path / 'AppData'))
    monkeypatch.setattr(studio_mode, 'writer_home', lambda: tmp_path / 'AppData/2ByteASR/StudioWriter')
    assert version_vault.Vault().options()['minutes'] == version_vault.DEFAULTS['minutes']
    assert list((tmp_path / 'other disk').rglob('*.sqlite3'))


def test_the_release_takes_the_rust_source_along_and_no_private_task():
    from scripts import release_pipeline as pipeline, release_public_tree as public
    names = ['rust-document/src/session.rs', 'rust-subtitles/Cargo.toml', 'rust-render/Cargo.lock',
             'native/tb_tempo/src/lib.rs', 'native/subtitle_search/Cargo.toml', 'installer/2ByteASR-frozen.iss',
             'docs/PROJECT_STATE.md', 'twobyteasr/app/ui.py', 'outputs/x.json', 'CLAUDE_CORE_HANDOFF.md',
             *pipeline.PRIVATE_FIXTURES]
    assert pipeline.adopted_attachments(names, {'twobyteasr/app/ui.py'}) == sorted(names[:7])
    assert all(public.in_scope(name) for name in names[:6])
    assert not public.in_scope('rust-document/target/release/twobyte-document.exe')


def test_files_the_build_writes_are_not_source():
    from scripts import release_pipeline as pipeline
    written = (ROOT/'scripts/build_unified_candidate.py').read_text('utf8')
    for name in pipeline.WRITTEN_BY_BUILD:
        assert name in written and not (ROOT/name).exists()


def test_the_programs_own_field_list_may_ship():
    from scripts.check_release_payload import user_directory
    assert not user_directory(Path('twobyteasr/projects/project_fields.json'))
    assert user_directory(Path('twobyteasr/projects/other.json')) and user_directory(Path('projects/project_fields.json'))
    script = (ROOT / 'scripts/build_frozen_setup.ps1').read_text('utf-8-sig')
    rule = re.search(r"\$projectCode = \$relative -match '(.+)'", script)[1]
    assert re.search(rule, r'twobyteasr\projects\project_fields.json') and re.search(rule, r'twobyteasr\projects\a.py')
    assert not re.search(rule, r'twobyteasr\projects\mine.json') and not re.search(rule, r'projects\project_fields.json')


def test_a_candidate_is_named_after_its_release():
    from scripts import build_unified_candidate as builder
    source = Path(builder.__file__).read_text('utf-8')
    assert "info['build_channel'] = 'release-' + release_version" in source
    assert entry.release_channel(dict(build_channel='release-2.0.0', app_version='2.0.0'))


def test_a_new_version_number_does_not_change_the_renderer_dependencies(tmp_path):
    from scripts import build_unified_candidate as build
    lock = (ROOT/'renderer/package-lock.json').read_bytes()
    own = json.loads(lock)['version'].encode()
    for version in (b'1.3.3', b'2.0.0', b'2.4.11'):
        (tmp_path/'lock.json').write_bytes(lock.replace(b'"version": "' + own, b'"version": "' + version, 2))
        assert build._lock_digest(tmp_path/'lock.json') == build._lock_digest(ROOT/'renderer/package-lock.json')
    package = next(name for name in json.loads(lock)['packages'] if name)
    changed = json.loads(lock); changed['packages'][package]['version'] = '99.0.0'
    (tmp_path/'lock.json').write_text(json.dumps(changed, indent=2) + '\n', 'utf8')
    assert build._lock_digest(tmp_path/'lock.json') != build._lock_digest(ROOT/'renderer/package-lock.json')
