"""Cross-version preservation on synthetic data, including the actual Studio save boundary."""
from __future__ import annotations

import json
import os
import time
from contextlib import contextmanager
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from scripts.verify_document_matched import fixture
from twobyteasr.projects import damaged_project, studio_project as disk
from twobyteasr.projects.project_disk import SaveConflictError
from twobyteasr.storage import studio_checkpoint as sealed

HISTORY = 'editor_branch_journal_v1'
needs_studio = pytest.mark.skipif(
    not os.environ.get('TWOBYTE_DOCUMENT_EXE') or not os.environ.get('TWOBYTE_UNIFIED_HOME'),
    reason='Requires the isolated Studio and its matching Document writer',
)


def seed(folder, change=None):
    data = fixture(folder/'missing.mp4', 3, 3)
    data['edit_sequence'].update(markers=[dict(id='mark', time_ms=200, label='保留')], in_point_ms=120)
    if change:
        change(data)
    path = folder/'original.2byteproj'
    path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf8')
    return path


def wait_for(predicate):
    end = time.monotonic() + 15
    while time.monotonic() < end:
        QApplication.processEvents()
        if predicate():
            return
        time.sleep(.005)
    raise AssertionError('No Studio completion')


@contextmanager
def opened(path):
    from twobyteasr.projects.unified_document import attached, wait_for_closed_writers
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    app = QApplication.instance() or QApplication([])
    page = SubtitleStudioPage()
    try:
        ready = []
        page.open_project(path, on_ready=lambda: ready.append(True))
        wait_for(lambda: ready)
        assert attached(page.project) is not None
        yield page
    finally:
        page.close_page()
        page.close()
        page.deleteLater()
        app.processEvents()
        wait_for_closed_writers()


def save(page):
    outcomes = []
    page.save(on_finished=lambda path, error: outcomes.append((path, error)))
    wait_for(lambda: outcomes)
    (path, error), = outcomes
    if error:
        raise error
    assert page.undo_stack.isClean() and Path(path).read_bytes().startswith(sealed.MAGIC)
    return Path(path)


@pytest.mark.parametrize('edit', [
    lambda data: data['edit_sequence'].update(version=2),
    lambda data: data['edit_sequence']['segments'][0].update(new_warp={'samples': [1, 2]}),
    lambda data: data['edit_sequence']['markers'][0].update(thumbnail='key'),
    lambda data: data.update(generation_metadata={'translation_records': {'version': 2, 'records': {}}}),
    lambda data: data.update(recognition_evidence_files={'version': 2, 'fields': {}}),
])
def test_do_not_migrate_unrepresentable_input(tmp_path, edit):
    path = seed(tmp_path, edit)
    before = path.read_bytes()
    assert damaged_project.state(path) == 'newer'
    with pytest.raises(disk.ProjectValidationError):
        disk.load_project(path)
    assert path.read_bytes() == before


def test_legacy_marker_does_not_depend_on_a_segments_key(tmp_path):
    path = seed(tmp_path, lambda data: data['edit_sequence'].pop('segments'))
    seq = disk.load_project(path).edit_sequence
    assert seq['in_point_ms'] == 120 and seq['markers'][0]['label'] == '保留'
    assert len(seq['segments']) == 3


def test_projected_translation_record_is_not_a_missing_legacy_translation(tmp_path):
    from twobyteasr.projects.project_open_preparation import prepare
    def projected(data):
        cue = data['cues'][0]
        source = cue['id']
        child = source + '#v0'
        cue['id'] = child
        data['studio_state']['caption_timeline'] = {
            'version': 1, 'instances': {child: dict(source_cue_id=source, text=cue['text'])}}
        data['generation_metadata'] = {
            'translations': {source: 'source only'},
            'translation_records': {'version': 1, 'records': {child: {
                'origin': 'manual', 'text': '', 'cleared': True, 'previous': [{'text': 'earlier'}]}}}}
    path = seed(tmp_path, projected)
    project = disk.load_project(path)
    prepare(project)
    meta = project.generation_metadata
    row = meta['translation_records']['records']['c0#v0']
    assert (row['text'], row['cleared'], row['previous']) == ('', True, [{'text': 'earlier'}])
    assert 'c0#v0' not in meta['translations']


@needs_studio
def test_a_bound_document_can_only_be_saved_on_its_page(tmp_path, monkeypatch):
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1')
    path = seed(tmp_path)
    old = path.read_bytes()
    with opened(path) as page:
        assert page.cue_controller.set_text('c0', '手動改字')
        with pytest.raises(RuntimeError, match='工作台'):
            disk.save_project(page.project, path)
        assert path.read_bytes() == old and not page.undo_stack.isClean()
        assert save(page) == path
    assert disk.load_project(path).cues[0].text == '手動改字'
    assert disk.project_backup_path(path).read_bytes() == old


@needs_studio
def test_first_checkpoint_keeps_an_independent_legacy_backup(tmp_path, monkeypatch):
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1')
    path = seed(tmp_path)
    original = path.read_bytes()
    backup = disk.project_backup_path(path)
    rival = original.replace(b'Line 0', b'Only remaining edit')
    assert original != rival
    with opened(path) as page:
        backup.write_bytes(rival)
        assert save(page) == path
    assert backup.read_bytes() == original
    assert any(f.read_bytes() == rival for f in tmp_path.glob('preserved-*.2byteproj'))


@needs_studio
@pytest.mark.parametrize('extra', ['fields', 'other'])
def test_no_lossy_compatible_export(tmp_path, monkeypatch, extra):
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1')
    # Simulate the next version appending opaque values to a Studio-written file.
    from twobyteasr.projects.unified_storage import _Encoder

    def seal(raw, **groups):
        index, blocks, chain, _ = sealed._scan(raw)
        encoder = _Encoder(blocks)
        index.pop('blocks')
        for name, entries in groups.items():
            index.setdefault(name, {}).update({key: encoder.put(value) for key, value in entries.items()})
        return raw + encoder.frame(index, chain)
    path = seed(tmp_path)
    with opened(path) as page:
        save(page)
    known = {'label': 'future', 'curve': [None, True, 1, 2.4]}
    path.write_bytes(seal(path.read_bytes(), **{extra: {'future': known}}))
    dest = tmp_path/'legacy.2byteproj'
    notices = []
    with opened(path) as page:
        assert page.cue_controller.set_text('c0', '新字')
        monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *a: (str(dest), ''))
        monkeypatch.setattr('twobyteasr.design.studio_theme.studio_message_box', lambda *a: notices.append(a))
        action = next(a for a in page.save_button.actions() if a.objectName() == 'studioCompatibleCopy')
        action.trigger()
        wait_for(lambda: notices)
        assert notices[0][1] == QMessageBox.Icon.Warning and not dest.exists()
    extensions = {}
    saved = sealed.decode(path.read_bytes(), extensions=extensions)
    assert saved['cues'][0]['text'] == '新字'
    assert (saved if extra == 'fields' else extensions[extra])['future'] == known


@needs_studio
def test_same_size_same_timestamp_sync_does_not_replace_external_edit(tmp_path, monkeypatch):
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1')
    path = seed(tmp_path)
    original = path.read_bytes()
    incoming = original.replace(b'Line 0', b'Line X')
    assert original != incoming and len(original) == len(incoming)
    with opened(path) as page:
        assert page.cue_controller.set_text('c0', '窗口人工稿')
        stamp = path.stat()
        path.write_bytes(incoming)
        os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        assert disk.load_project(path).cues[0].text == 'Line X'
        with pytest.raises(SaveConflictError):
            save(page)
        assert path.read_bytes() == incoming and not page.undo_stack.isClean()


@needs_studio
@pytest.mark.parametrize('modify', ['source', 'staging'])
def test_first_import_rejects_same_size_change_before_publish(tmp_path, monkeypatch, modify):
    from twobyteasr.studio import unified_open
    path = seed(tmp_path)
    original = path.read_bytes()
    changed = original.replace('保留'.encode(), '手動'.encode())
    assert changed != original and len(changed) == len(original)
    lib = disk.project_library_root()
    before = set(lib.glob('*'))
    copyfile = unified_open.shutil.copyfile
    seen = []

    def during_copy(source, dest, *args, **kwargs):
        result = copyfile(source, dest, *args, **kwargs)
        if Path(source) == path:
            where = path if modify == 'source' else Path(dest)
            info = where.stat()
            where.write_bytes(changed)
            os.utime(where, ns=(info.st_atime_ns, info.st_mtime_ns))
            seen.append(where)
        return result

    monkeypatch.setattr(unified_open.shutil, 'copyfile', during_copy)
    with pytest.raises(OSError, match='复制'):
        unified_open.editable_copy(path)
    assert len(seen) == 1 and set(lib.glob('*')) == before
    assert path.read_bytes() == (changed if modify == 'source' else original)
    assert not disk.project_backup_path(path).exists()
