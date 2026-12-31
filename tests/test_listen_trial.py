"""智能听校的隔离试用入口：没给参数时什么都不做；资料没隔离就不启动；录音跟着文件夹走；第一次的设置。"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.test_listen_labels import make
from twobyteasr.app import listen_trial as trial
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.subtitle_rules import listen_label_set as ls

ROOT = Path(__file__).resolve().parents[1]
BAT = ROOT / 'packaging' / 'listen_trial' / 'start.bat'


def folder(root, *, sound=b'RIFF practice sound'*1000):
    """A trial folder with a small practice label set, as the builder leaves it."""
    import hashlib
    place = root / trial.PROJECT_FOLDER
    place.mkdir(parents=True)
    media = place / 'a.mkv'
    media.write_bytes(sound)
    p, _items = make(digest=hashlib.sha256(sound).hexdigest())
    stat = media.stat()
    p.media.path = str(media)
    p.validate()
    p.generation_metadata['media_identity'].update(path=str(media), size=stat.st_size, mtime_ns=stat.st_mtime_ns)
    save_project(p, place / 'set.2byteproj')
    return place / 'set.2byteproj'


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    root = tmp_path / '試用 資料夾'
    for name in ('TWOBYTEASR_TEST_ROOT', trial.ENV):
        monkeypatch.delenv(name, raising=False)
    data = root / 'data'
    for name, sub in (('2BYTEASR_USER_DATA_ROOT', 'local'), ('LOCALAPPDATA', 'local'), ('APPDATA', 'roaming'),
                      ('TEMP', 'temp'), ('TMP', 'temp')):
        (data / sub).mkdir(parents=True, exist_ok=True)
        monkeypatch.setenv(name, str(data / sub))
    yield root
    os.environ.pop(trial.ENV, None)


def test_without_the_argument_nothing_of_it_exists(monkeypatch):
    monkeypatch.delenv(trial.ENV, raising=False)
    assert trial.folder() is None and trial.labels_path() is None and trial.start(object()) is None


def test_it_refuses_to_start_on_the_everyday_data(isolated, monkeypatch, tmp_path):
    folder(isolated)
    for name in ('2BYTEASR_USER_DATA_ROOT', 'LOCALAPPDATA', 'APPDATA', 'TEMP'):
        with monkeypatch.context() as other:
            elsewhere = tmp_path / 'everyday'
            elsewhere.mkdir(exist_ok=True)
            other.setenv(name, str(elsewhere))
            with pytest.raises(trial.TrialError):
                trial.prepare(isolated)
            assert list(elsewhere.iterdir()) == []
    assert trial.folder() is None and not list((isolated / 'data').rglob('*.json'))


def test_it_opens_the_label_set_with_first_settings_once(isolated):
    project = folder(isolated)
    before = project.read_bytes()
    assert trial.prepare(str(isolated)) == project and trial.folder() == isolated
    assert trial.labels_path() == isolated / 'labels' / 'listen-labels.json'
    assert project.read_bytes() == before                              # an unmoved folder is left alone
    settings = isolated / 'data' / 'local' / '2ByteASR' / '2byteasr_settings.json'
    assert json.loads(settings.read_text('utf-8'))['ui']['language'] == 'zh-Hant'
    settings.write_text('{"ui": {"language": "ja"}}', 'utf-8')
    trial.prepare(isolated)
    assert json.loads(settings.read_text('utf-8'))['ui']['language'] == 'ja'


def test_the_recording_follows_the_folder_and_only_the_same_file_counts(isolated, tmp_path):
    first = folder(tmp_path / 'made here')
    place = isolated / trial.PROJECT_FOLDER
    shutil.copytree(first.parent, place)
    project = trial.prepare(isolated)
    p = load_project(project)
    media = str(place / 'a.mkv')
    identity = p.generation_metadata['media_identity']
    assert p.media.path == identity['path'] == media and identity['mtime_ns'] == Path(media).stat().st_mtime_ns
    assert not any('made here' in str(asset.canonical_source) for asset in p.media_pool)
    assert 'made here' not in project.read_text('utf-8')                # every mention moved, the clips' own too
    assert all(item['text'] for item in ls.build(p).items) and trial.settle_media(project) is False
    from twobyteasr.playback import listen_clip
    assert listen_clip.identity_status(p, ls.build(p).items[0])['state'] == 'same'
    size = Path(media).stat().st_size
    Path(media).write_bytes(b'x'*size)                                 # as long, another sound
    with pytest.raises(trial.TrialError):
        trial.settle_media(project)
    Path(media).unlink()
    with pytest.raises(trial.TrialError):
        trial.settle_media(project)


def test_the_batch_file_is_plain_and_sends_every_place_into_the_folder():
    raw = BAT.read_bytes()
    assert raw.isascii() and raw.count(b'\n') == raw.count(b'\r\n')
    text = raw.decode('ascii')
    for name in ('2BYTEASR_USER_DATA_ROOT', 'LOCALAPPDATA', 'APPDATA', 'TEMP', 'TMP', '2BYTEASR_MODEL_ROOT', 'HF_HOME',
                 'MODELSCOPE_CACHE', 'TORCH_HOME'):
        assert f'set "{name}=%DATA%\\' in text, name
    for name in ('TWOBYTEASR_DISABLE_UPDATE_CHECK', 'TWOBYTEASR_SKIP_FIRST_RUN_WIZARD', 'TWOBYTEASR_SKIP_COMMUNITY_POPUP'):
        assert f'set "{name}=1"' in text


@pytest.mark.skipif(os.name != 'nt', reason='a Windows batch file')
def test_the_batch_file_starts_the_program_beside_it_with_only_isolated_places(tmp_path):
    root = tmp_path / '試用 (1) & 資料'
    (root / 'program').mkdir(parents=True)
    shutil.copyfile(BAT, root / '開始.bat')
    # Stands in for the program: ``start`` runs it with what the batch file set.
    probe = root / 'program' / 'probe.py'
    probe.write_text("import json, os, sys\njson.dump(dict(argv=sys.argv[1:], env=dict(os.environ), cwd=os.getcwd()),"
                     "open(os.path.join(os.path.dirname(__file__), 'seen.tmp'), 'w'))\n"
                     "os.replace(os.path.join(os.path.dirname(__file__), 'seen.tmp'), os.path.join(os.path.dirname(__file__), 'seen.json'))\n", 'utf-8')
    text = (root / '開始.bat').read_text('ascii').replace(
        '"%TRIAL%\\program\\2ByteASR.exe" --listen', f'/B "{sys.executable}" "%TRIAL%\\program\\probe.py" --listen')
    (root / '開始.bat').write_text(text, 'ascii', newline='\r\n')
    (root / 'program' / '2ByteASR.exe').write_bytes(b'')
    env = dict(os.environ, TWOBYTEASR_TEST_ROOT='C:\\everyday', DEEPSEEK_API_KEY='practice-value', TWOBYTEASR_ACCEPTANCE_DIR='x')
    # quoted the way Explorer does it for a double click
    subprocess.run(f'cmd /d /c ""{root / "開始.bat"}""', env=env, timeout=60, check=True, cwd=str(tmp_path),
                   creationflags=subprocess.CREATE_NO_WINDOW)
    import time
    for _ in range(100):
        if (root / 'program' / 'seen.json').exists():
            break
        time.sleep(.1)
    seen = json.loads((root / 'program' / 'seen.json').read_text('utf-8'))
    assert seen['argv'] == ['--listen-trial', str(root)]
    for name in ('2BYTEASR_USER_DATA_ROOT', 'LOCALAPPDATA', 'APPDATA', 'TEMP', 'TMP', '2BYTEASR_MODEL_ROOT', 'HF_HOME'):
        assert seen['env'][name].startswith(str(root / 'data')), name
    assert not {'TWOBYTEASR_TEST_ROOT', 'DEEPSEEK_API_KEY', 'TWOBYTEASR_ACCEPTANCE_DIR'} & set(seen['env'])
    assert (root / 'labels').is_dir()


def test_the_starter_template_names_no_folder_of_one_machine():
    text = BAT.read_text(encoding="ascii")
    assert text.count("@SOURCE_TREE@") == 1 and text.count("@PYTHONW@") == 1
    assert "Users" not in text and ":\\" not in text      # the builder fills in the tree it runs from
