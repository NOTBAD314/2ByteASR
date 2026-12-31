"""The normal daily profile is distinct from the portable trial and cannot overwrite legacy input."""
import hashlib
import json
import os
from pathlib import Path

import pytest

from twobyteasr import runtime_paths
from twobyteasr.system import studio_mode
from twobyteasr.projects import studio_project as sp


@pytest.fixture
def daily(tmp_path, monkeypatch):
    from tests.writer_desk import needs_writer
    needs_writer()
    app = tmp_path/'dist/2ByteASR'
    source_worker = os.environ['TWOBYTE_DOCUMENT_EXE']
    from scripts import studio_daily_entry as hook
    files = {}
    for rel in ('native/twobyte-document.exe','native/twobyte-render-worker.exe',
                'native/twobyte_gpu.cp310-win_amd64.pyd','tools/mpv/mpv.exe',
                'twobyteasr/projects/project_fields.json','rust-render/snapshot.py'):
        file = app/rel
        file.parent.mkdir(parents=True,exist_ok=True)
        file.write_bytes(rel.encode())
        files[rel] = hashlib.sha256(file.read_bytes()).hexdigest()
    (app/'2byteasr_build.json').write_text(json.dumps(dict(build_channel='studio-2-daily-rc',
        git_dirty=False,studio_core=files)))
    (tmp_path/'sources').mkdir()
    (tmp_path/'sources/CURRENT.json').write_text('{}')
    user = tmp_path/'local/2ByteASR'
    user.mkdir(parents=True)
    monkeypatch.setattr(runtime_paths, 'user_data_root', lambda:user)
    monkeypatch.setattr(studio_mode, '_daily', False)
    monkeypatch.setattr(studio_mode, '_imported', {})
    for key in ('TWOBYTE_UNIFIED_HOME','TWOBYTEASR_RC1_AUDIT_ROOT','TWOBYTE_DOCUMENT_EXE','TWOBYTE_RENDER_WORKER',
                'TWOBYTEASR_GPU_ENGINE','TWOBYTEASR_MPV','TWOBYTE_UNIFIED_STUDIO','TUBAI_JOURNAL_MODE',
                'TWOBYTEASR_DISABLE_UPDATE_CHECK'):
        monkeypatch.setenv(key,'')
        os.environ.pop(key,None)
    with monkeypatch.context() as inner:
        inner.setattr(hook.sys, 'frozen', True, raising=False)
        inner.setattr(hook.sys, 'executable', str(app/'2ByteASR.exe'))
        hook.activate()
    assert studio_mode.daily() and not studio_mode.isolated()
    assert studio_mode.writer_home() == user/'StudioWriter'
    assert Path(os.environ['TWOBYTE_DOCUMENT_EXE']) == app/'native/twobyte-document.exe'
    monkeypatch.setenv('TWOBYTE_DOCUMENT_EXE',source_worker)
    return user


def test_legacy_opens_as_a_copy_and_only_that_copy_can_be_saved(tmp_path, monkeypatch, daily):
    from tests.writer_desk import Desk, spoken
    from twobyteasr.studio.unified_open import prepare_open
    from twobyteasr.projects.unified_document import check_destination
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    from twobyteasr.projects.project_cover import canonical_cover
    media = tmp_path/'clip.mp4'
    media.write_bytes(b'fixture')
    data = spoken(media, [('a', 0, 300, [])])
    before = tmp_path/'old.2byteproj'
    original = json.dumps(data).encode()
    before.write_bytes(original)
    library = tmp_path/'custom'
    library.mkdir()
    monkeypatch.setattr(sp,'project_library_root', lambda:library)
    assert canonical_cover(before).is_relative_to(daily)
    with pytest.raises(PermissionError):
        check_destination(before)
    with pytest.raises(PermissionError):
        sp.save_project(sp.SubtitleProject.from_dict(data),before)
    copy = Path(prepare_open(None,before))
    assert copy.is_relative_to(library)
    assert Path(prepare_open(None,copy)) == copy
    check_destination(copy)
    desk = Desk(data, copy, rust=True)
    try:
        desk.reopen()
        desk.push(lambda p: SetCueFieldsCommand(p,'a',{'text':'edited'},'edit'))
        desk.save()
        assert copy.read_bytes()[:8] == b'2BYTES01'
        desk.reopen()
        assert desk.project.cues[0].text == 'edited'
        assert Path(prepare_open(None,copy)) == copy
    finally:
        desk.close()
    assert before.read_bytes() == original
    assert media.read_bytes() == b'fixture'
    assert len(list(library.rglob('*.2byteproj'))) == 1


def test_opening_library_does_not_repair_legacy_files_in_place(daily, tmp_path, monkeypatch):
    old = tmp_path/'old.2byteproj'
    old.write_bytes(b'unchanged')
    sample = sp.SubtitleProject(sp.StudioMedia(path='missing.mp4'))
    monkeypatch.setattr(sp,'library_project_snapshot',lambda *args:(sample,{},True))
    _,_,changed = sp.repair_project_library_metadata(old)
    assert not changed and old.read_bytes() == b'unchanged'


def test_home_waits_for_proofread_on_original_path_before_making_copy(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from twobyteasr.app.ui import MainWindow
    events = []
    original = tmp_path/'legacy.2byteproj'
    original.write_bytes(b'pending')
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1')
    def finish(path):
        assert path == original
        events.append('settled')
        original.write_bytes(b'approved')
        return True

    def copy(window, path):
        assert path == original and path.read_bytes() == b'approved'
        events.append('copy')
        return None

    monkeypatch.setattr('twobyteasr.studio.unified_open.prepare_open', copy)
    from tests.test_studio_loading_edge_cases import SavingPage
    page = SavingPage()
    window = SimpleNamespace(built_page=lambda _:page, glossary_proofread_page=SimpleNamespace(settle_writes=finish),
                             _startup_document_ready=lambda:events.append('done'))
    MainWindow.open_studio_project(window,original)
    assert events == ['settled','copy','done']
