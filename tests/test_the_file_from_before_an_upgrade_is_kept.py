"""The first save after an upgrade leaves the older version's file beside the project, and later saves leave it alone.

2026-12-27: only one previous copy was kept, so the second save after an upgrade replaced the last file an older
version could still open.
"""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from pathlib import Path
import shutil

import pytest

from twobyteasr.projects import before_upgrade, damaged_project
from twobyteasr.projects.studio_project import (StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, load_project,
                                                project_backup_path, save_autosave, save_project, save_project_revision)
from twobyteasr.projects.studio_revisions import StudioRevisionStore


@pytest.fixture
def use(tmp_path, monkeypatch):
    """``use('1.4.0')``: from here on this is version 1.4.0, freshly started."""
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'local'))
    monkeypatch.setenv('2BYTEASR_USER_DATA_ROOT', str(tmp_path / 'local' / '2ByteASR'))

    def start(version):
        monkeypatch.setattr(before_upgrade, 'version', lambda: version)
        before_upgrade._known.clear()
    start('1.3.0')
    return start


def _project(text='旧版写的', evidence=0):
    p = SubtitleProject(StudioMedia('clip.wav', duration_ms=60000), speakers=[StudioSpeaker('s')],
                        cues=[StudioCue('c0', 0, 1500, text, speaker_id='s'), StudioCue('c1', 2000, 3500, '第二句', speaker_id='s')])
    for n in range(evidence):
        p.asr_evidence[f'segment:{n}'] = dict(start_ms=0, end_ms=1500, text=f'识别证据 {n} ' * 12)
    return p


def _by_an_older_version(path, text='旧版写的', evidence=0, project=None):
    """An older version keeps no copy and no list, so its file is written elsewhere and put there."""
    path.parent.mkdir(parents=True, exist_ok=True)
    aside = path.parent.parent / 'older version'
    project = project or _project(text, evidence)
    project.cues[0].text = text
    save_project(project, aside / path.name)
    for file in aside.iterdir():
        os.replace(file, path.parent / file.name)
    aside.rmdir()
    before_upgrade._own_files().unlink()
    before_upgrade._known.clear()
    os.utime(path, (1_700_000_000, 1_700_000_000))
    return path.read_bytes()


def _edit(path, text):
    project = load_project(path)
    project.cues[0].text = text
    save_project(project, path)


def _kept(path):
    return sorted(before_upgrade.copies(path))


def test_the_older_file_survives_every_later_save(use, tmp_path):
    path = tmp_path / '工程' / '片子.2byteproj'
    original = _by_an_older_version(path)
    use('1.4.0')
    for n in range(4):
        _edit(path, f'新版第 {n} 次')
        kept, = _kept(path)
        assert kept.name == '片子.1.4.0之前.backup.2byteproj' and kept.read_bytes() == original
    use('1.4.0')                                                # closed and started again
    _edit(path, '再开一次')
    assert _kept(path) == [kept] and kept.read_bytes() == original
    assert load_project(kept).cues[0].text == '旧版写的' and load_project(path).cues[0].text == '再开一次'
    assert load_project(project_backup_path(path)).cues[0].text == '新版第 3 次'       # the previous save is still kept too


def test_the_studio_save_keeps_it_as_well(use, tmp_path):
    path = tmp_path / '工程' / '片子.2byteproj'
    original = _by_an_older_version(path)
    use('1.4.0')
    for n in range(2):
        project = load_project(path)
        project.cues[0].text = f'新版第 {n} 次'
        save_project_revision(StudioRevisionStore(project).refresh_persistence(n + 1), path)
    kept, = _kept(path)
    assert kept.read_bytes() == original


def test_a_project_of_this_version_gets_no_copy(use, tmp_path):
    path = tmp_path / '工程' / '片子.2byteproj'
    path.parent.mkdir()
    use('1.4.0')
    save_project(_project(), path)
    for n in range(3):
        use('1.4.0')
        _edit(path, str(n))
    assert sorted(file.name for file in path.parent.iterdir()) == ['片子.2byteproj', '片子.2byteproj.bak']


@pytest.mark.parametrize('how', ['moved', 'renamed', 'copied'])
def test_a_project_of_this_version_gets_none_in_another_place_either(use, tmp_path, how):
    path = tmp_path / '工程' / '片子.2byteproj'
    path.parent.mkdir()
    use('1.4.0')
    save_project(_project(), path)
    if how == 'moved':
        path = Path(shutil.move(path.parent, tmp_path / '别处')) / path.name
    elif how == 'renamed':
        path = path.rename(path.with_name('新名字.2byteproj'))
    else:
        path = Path(shutil.copy2(path, tmp_path / path.name))
    use('1.4.0')
    _edit(path, '改')
    assert not _kept(path)


def test_the_next_upgrade_replaces_it(use, tmp_path):
    path = tmp_path / '工程' / '片子.2byteproj'
    _by_an_older_version(path)
    use('1.4.0')
    _edit(path, '1.4.0 写的')
    _edit(path, '1.4.0 最后一次')
    last = path.read_bytes()
    use('1.5.0-rc.1')
    _edit(path, '1.5.0 写的')
    _edit(path, '1.5.0 又写')
    kept, = _kept(path)
    assert kept.name == '片子.1.5.0-rc.1之前.backup.2byteproj' and kept.read_bytes() == last


def test_the_copy_stays_when_an_older_version_saves_in_between(use, tmp_path):
    path = tmp_path / '工程' / '片子.2byteproj'
    original = _by_an_older_version(path)
    use('1.4.0')
    _edit(path, '新版')
    use('1.3.0')
    _by_an_older_version(path, '旧版又写', project=load_project(path))
    use('1.4.0')
    _edit(path, '新版又写')
    kept, = _kept(path)
    assert kept.read_bytes() == original


def test_a_file_an_older_version_wrote_after_the_upgrade_is_kept(use, tmp_path):
    use('1.4.0')
    save_project(_project(), tmp_path / '自己的.2byteproj')
    use('1.3.0')
    path = tmp_path / '同事传来' / '片子.2byteproj'
    original = _by_an_older_version(path)
    os.utime(path)                                              # downloaded just now
    use('1.4.0')
    _edit(path, '改')
    _edit(path, '又改')
    kept, = _kept(path)
    assert kept.read_bytes() == original


def test_it_opens_with_the_recognition_record_it_had(use, tmp_path):
    path = tmp_path / '工程' / '片子.2byteproj'
    _by_an_older_version(path, evidence=600)
    use('1.4.0')
    for n in range(3):
        project = load_project(path)
        project.asr_evidence['segment:0'] = dict(start_ms=0, end_ms=1500, text=f'重新识别 {n}')
        save_project(project, path)
    kept, = _kept(path)
    assert load_project(kept).asr_evidence['segment:0']['text'].startswith('识别证据 0')
    assert load_project(path).asr_evidence['segment:0']['text'] == '重新识别 2'


@pytest.mark.parametrize('second_name', [True, False], ids=['hard link', 'copy'])
def test_the_copy_keeps_its_date_and_leaves_nothing_else_behind(use, tmp_path, monkeypatch, second_name):
    path = tmp_path / '工程' / '片子.2byteproj'
    original = _by_an_older_version(path)
    if not second_name:                                         # exFAT and some network drives
        monkeypatch.setattr(os, 'link', lambda *a, **k: (_ for _ in ()).throw(OSError(1, 'not supported')))
    use('1.4.0')
    _edit(path, '改')
    _edit(path, '又改')
    kept, = _kept(path)
    assert kept.read_bytes() == original and int(kept.stat().st_mtime) == 1_700_000_000
    assert sorted(file.name for file in path.parent.iterdir()) == sorted([kept.name, path.name, path.name + '.bak'])


def test_a_save_goes_on_when_the_copy_cannot_be_made(use, tmp_path, monkeypatch):
    path = tmp_path / '工程' / '片子.2byteproj'
    _by_an_older_version(path)
    use('1.4.0')
    monkeypatch.setattr(before_upgrade, '_same_file', lambda *a: (_ for _ in ()).throw(OSError(28, 'No space left on device')))
    _edit(path, '改')
    assert load_project(path).cues[0].text == '改' and not _kept(path)


def test_a_save_goes_on_when_the_list_cannot_be_written(use, tmp_path):
    use('1.4.0')
    own = before_upgrade._own_files()
    own.parent.parent.mkdir(parents=True, exist_ok=True)
    own.parent.write_text('a file where the folder should be')
    path = tmp_path / '工程' / '片子.2byteproj'
    path.parent.mkdir()
    save_project(_project(), path)
    _edit(path, '改')
    assert load_project(path).cues[0].text == '改' and not _kept(path)


def test_a_save_that_stops_before_the_file_is_replaced_does_not_spoil_the_copy(use, tmp_path, monkeypatch):
    from twobyteasr.projects import studio_project
    path = tmp_path / '工程' / '片子.2byteproj'
    original = _by_an_older_version(path)
    use('1.4.0')
    real = studio_project.replace_atomic
    monkeypatch.setattr(studio_project, 'replace_atomic', lambda source, target: (_ for _ in ()).throw(PermissionError(13, 'held'))
                        if Path(target) == path else real(source, target))
    with pytest.raises(PermissionError):
        _edit(path, '没写成')
    monkeypatch.setattr(studio_project, 'replace_atomic', real)
    assert path.read_bytes() == original
    _edit(path, '写成了')
    _edit(path, '又一次')
    kept, = _kept(path)
    assert kept.read_bytes() == original


def test_an_autosave_makes_no_copy(use, tmp_path):
    path = tmp_path / '工程' / '片子.2byteproj'
    original = _by_an_older_version(path)
    use('1.4.0')
    project = load_project(path)
    for n in range(2):
        project.cues[0].text = f'没存 {n}'
        autosave = save_autosave(project, path)
    assert path.read_bytes() == original and not _kept(path) and not _kept(autosave)


def test_another_projects_copy_is_not_removed(use, tmp_path):
    folder = tmp_path / '工程'
    names = ['片子', '片子.2', '片子.1.3.9']
    originals = {}
    for name in names:
        originals[name] = _by_an_older_version(folder / f'{name}.2byteproj', name)
    use('1.4.0')
    for name in names:
        _edit(folder / f'{name}.2byteproj', '改')
        _edit(folder / f'{name}.2byteproj', '又改')
    assert {name: [file.read_bytes() for file in _kept(folder / f'{name}.2byteproj')] for name in names} == \
        {name: [raw] for name, raw in originals.items()}
    use('1.3.0')
    other = _by_an_older_version(folder / '片子.2byteproj', '同名的另一个工程')  # put there instead of the first one
    for version in ('1.4.0', '1.5.0'):
        use(version)
        _edit(folder / '片子.2byteproj', '改')
        _edit(folder / '片子.2byteproj', '又改')
        kept = [file.read_bytes() for file in _kept(folder / '片子.2byteproj')]
        assert len(kept) == 2 and originals['片子'] in kept
        assert (other in kept) == (version == '1.4.0')             # its own copy follows the next upgrade


def test_it_is_offered_when_nothing_newer_opens(use, tmp_path):
    path = tmp_path / '工程' / '片子.2byteproj'
    _by_an_older_version(path)
    use('1.4.0')
    _edit(path, '改')
    _edit(path, '又改')
    path.write_bytes(path.read_bytes()[:-40])
    assert damaged_project.newest_readable(path).kind == '上一次保存'
    project_backup_path(path).write_bytes(b'')
    found = damaged_project.newest_readable(path)
    assert found.kind == '升级之前' and found.project.cues[0].text == '旧版写的'


def test_tubai_as_the_first_save_after_the_upgrade_keeps_it(use, tmp_path):
    from twobyteasr.app import completion_ai_repair as repair
    path = tmp_path / '工程' / '片子.2byteproj'
    original = _by_an_older_version(path)
    use('1.4.0')
    plan = repair.plan_repair(load_project(path), dict(job_id='job', status='success', review_items=[]), path, settings={'models': {}})
    repair.commit_repair(plan, repair.run_repair(plan, set()))
    kept, = _kept(path)
    assert kept.read_bytes() == original and path.read_bytes() != original
    _edit(path, '改')
    _edit(path, '又改')
    assert _kept(path) == [kept] and kept.read_bytes() == original


def test_the_library_does_not_list_it(use, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects import studio_project
    from twobyteasr.studio import studio_hub, studio_ui
    app = QApplication.instance() or QApplication([])                     # noqa: F841
    library = tmp_path / '工程库'
    monkeypatch.setattr(studio_hub, 'project_library_root', lambda *a: library)
    for module in (studio_hub, studio_project, studio_ui):
        monkeypatch.setattr(module, 'studio_settings_path', lambda *a: tmp_path / 'settings.json')
    path = library / '片子' / '片子.2byteproj'
    _by_an_older_version(path)
    use('1.4.0')
    _edit(path, '改')
    assert _kept(path)
    page, first = studio_ui.SubtitleStudioPage(), []
    page.library_records_ready_signal.connect(lambda rows, _generation: first.append(rows))
    rows = page._project_library_records()
    page.close_page()
    assert [row['name'] for listed in first for row in listed['partial']] == ['片子']      # names, before the files are read
    assert [Path(row['path']).name for row in rows] == ['片子.2byteproj']


def test_nothing_is_kept_when_the_version_is_not_known(use, tmp_path):
    path = tmp_path / '工程' / '片子.2byteproj'
    _by_an_older_version(path)
    use('0.0.0')                                                # what the program says without its version file
    _edit(path, '改')
    assert not _kept(path)


def test_files_that_name_no_project_are_all_kept(use, tmp_path):
    path = tmp_path / '工程' / '片子.2byteproj'
    path.parent.mkdir()
    for version, unreadable in (('1.4.0', b'{"cues": ['), ('1.5.0', b'also cut off')):
        path.write_bytes(unreadable)
        use(version)
        save_project(_project(), path)
        save_project(_project(), path)
    assert {file.read_bytes() for file in _kept(path)} == {b'{"cues": [', b'also cut off'}
