"""The full Studio controller and the isolated checkpoint writer."""
from __future__ import annotations
import json
import os
import time

import pytest

from tests.test_unified_background import studio, drain
from twobyteasr.projects import unified_storage as store
from twobyteasr.projects.project_summary import read_project_summary
from twobyteasr.projects.studio_project import load_project, project_backup_path
from twobyteasr.projects.unified_document import bind, release
from twobyteasr.storage.storage_media_preservation import _read_json


def write(page):
    page.save()
    drain(page)
    assert not page.errors and page.undo_stack.isClean()
    return page.session.project_path


def test_complete_checkpoints_mirror_previous_and_reuse_redo(studio, tmp_path):
    page, project, core = studio
    target = page.session.project_path
    first = target.read_bytes()
    backup = project_backup_path(target)
    write(page)
    after = target.read_bytes()
    assert backup.read_bytes() == first and after.startswith(store.MAGIC)
    first_head = core.head
    assert read_project_summary(target)['cue_count'] == 50
    page.undo_stack.undo()
    write(page)
    undone = target.read_bytes()
    assert undone.startswith(after) and backup.read_bytes() == after
    assert read_project_summary(target)['cue_count'] == 50
    page.undo_stack.redo()
    write(page)
    assert target.read_bytes().startswith(undone) and backup.read_bytes() == undone
    phases = page._last_save_timeline['phases']
    assert phases['pieces_reused'] > phases['pieces_encoded'] and not phases['checkpoint']
    assert phases['saved_revision'] == core.client.revision
    loaded = load_project(target)
    try:
        assert bind(loaded).head == first_head
        assert loaded.asr_evidence == project.asr_evidence
        assert loaded.edit_sequence['segments'][1]['timeline_in_ms'] == 2000
    finally:
        release(loaded)
    assert load_project(backup).cues[0].start_ms == 60000
    portable = store.save_compatible_copy(target, tmp_path / 'portable.2byteproj')
    raw = json.loads(portable.read_bytes())
    assert raw['cues'][0]['start_ms'] == 58000
    assert raw['asr_evidence'] == project.asr_evidence
    assert _read_json(target, None, time.monotonic() + 2)[0] == raw
    with pytest.raises(FileExistsError):
        store.save_compatible_copy(target, portable)
    assert load_project(portable).project_id == project.project_id


def test_torn_tail_and_corruption_refuse_normal_open(studio, tmp_path):
    page, _, _ = studio
    target = write(page)
    first = target.read_bytes()
    page.undo_stack.undo()
    write(page)
    both = target.read_bytes()
    for idx, data in enumerate((both[:-1], both[:len(first) + 3], both[:-32] + bytes(32))):
        torn = tmp_path / f'torn-{idx}.2byteproj'
        torn.write_bytes(data)
        with pytest.raises(ValueError):
            load_project(torn)
        copy = store.recover_copy(torn, tmp_path / f'checked-{idx}.2byteproj')
        assert torn.read_bytes() == data and copy.read_bytes() == first
        assert load_project(copy).cues[0].start_ms == 58000
    damaged = tmp_path / 'damaged.2byteproj'
    damaged.write_bytes(both[:150] + bytes(60) + both[210:])
    with pytest.raises(ValueError):
        store.recover_copy(damaged, tmp_path / 'invalid.2byteproj')


def test_sync_failure_rolls_back_and_keeps_edited_head_dirty(studio, monkeypatch):
    page, _, _ = studio
    target = write(page)
    previous = target.read_bytes()
    page.undo_stack.undo()
    real = os.fsync
    failed = False
    def lose_sync(fd):
        nonlocal failed
        if not failed and os.path.samestat(os.fstat(fd), target.stat()):
            failed = True
            raise OSError('checkpoint fsync failed')
        real(fd)
    with monkeypatch.context() as patch:
        patch.setattr(os, 'fsync', lose_sync)
        page.save()
        drain(page)
    assert failed and page.errors == ['checkpoint fsync failed']
    assert not page.undo_stack.isClean() and target.read_bytes() == previous
    page.errors.clear()
    write(page)
    assert load_project(target).cues[0].start_ms == 60000


def test_other_writer_wins_no_implicit_rebase(studio):
    page, _, _ = studio
    target = write(page)
    page.undo_stack.undo()
    changed = target.read_bytes() + b'external'
    target.write_bytes(changed)
    page.save()
    drain(page)
    assert page.errors and not page.undo_stack.isClean()
    assert target.read_bytes() == changed


def test_standard_damage_dialog_finds_previous_and_retains_damaged_bytes(studio):
    from twobyteasr.projects import damaged_project
    page, _, _ = studio
    target = write(page)
    page.undo_stack.undo()
    write(page)
    torn = target.read_bytes()[:-37]
    target.write_bytes(torn)
    found = damaged_project.newest_readable(target)
    assert found and found.path == project_backup_path(target)
    aside = damaged_project.put_back(target, found)
    assert aside.read_bytes() == torn
    assert load_project(target).cues[0].start_ms == 58000


def test_context_action_saves_before_export(studio, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication, QFileDialog, QToolButton, QMessageBox
    from twobyteasr.projects.studio_save import install_compatible_copy
    page, _, _ = studio
    page.save_button = QToolButton(page)
    page.save = page.project_controller.save
    target = tmp_path / 'compatible.2byteproj'
    messages = []
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *a: (str(target), ''))
    monkeypatch.setattr('twobyteasr.design.studio_theme.studio_message_box', lambda *a: messages.append(a))
    install_compatible_copy(page)
    action = page.save_button.actions()[0]
    action.trigger()
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline and not messages:
        QApplication.processEvents()
        time.sleep(.002)
    assert messages and messages[0][1] == QMessageBox.Icon.Information, messages
    assert page.session.project_path != target and action.isEnabled()
    assert json.loads(target.read_bytes())['cues'][0]['start_ms'] == 58000
    assert page.session.project_path.read_bytes().startswith(store.MAGIC)


def test_shutdown_recovery_advances_same_checkpoint_and_rejects_older(studio):
    from twobyteasr.projects.unified_background import capture_background
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    import threading
    page, project, _ = studio
    page.project_path = page.session.project_path
    page._autosave_session_id = 'flush'
    page._autosave_generation = 5
    page._autosave_write_lock = threading.Lock()
    original = capture_background(page, project, 3)
    target = SubtitleStudioPage.flush_autosave(page)
    first = target.read_bytes()
    assert first.startswith(store.MAGIC)
    page.undo_stack.undo()
    newer = capture_background(page, project, 9)
    store.save_shutdown_recovery(newer, page.project_path, 'flush')
    assert target.read_bytes().startswith(first)
    assert load_project(target).cues[0].start_ms == 60000
    _, phases = store.save_shutdown_recovery(original, page.project_path, 'flush')
    assert phases['persist_ms'] == 0 and load_project(target).cues[0].start_ms == 60000


@pytest.mark.parametrize('field, mutate', [
    ('素材來源', lambda p: setattr(p.media, 'path', 'unpublished.mp4')),
    ('video_tracks', lambda p: setattr(p.video_tracks[0].clips[0].transform, 'scale_x', 1.17)),
    ('video_tracks', lambda p: setattr(p.video_tracks[0].clips[0], 'enabled', 1)),
    ('video_tracks', lambda p: p.video_tracks[0].clips[0].effects['chromaKey'].update(enabled=True)),
    ('audio_tracks', lambda p: setattr(p.audio_tracks[0].clips[1], 'gain_db', -4.25)),
    ('audio_tracks', lambda p: p.audio_tracks[0].clips.pop()),
    ('av_track_groups', lambda p: setattr(p.av_track_groups[0], 'linked', False)),
    ('media_pool', lambda p: setattr(p.media_pool[0], 'display_name', 'unpublished')),
    ('edit_sequence', lambda p: setattr(p._edit_sequence_runtime.sequence.segments[1], 'source_in_ms', 111)),
    ('edit_sequence', lambda p: p.edit_sequence['segments'][1].update(source_in_ms=111)),
])
def test_uncommitted_media_alias_never_publishes(studio, field, mutate):
    from twobyteasr.projects.unified_background import capture_background
    page, project, _ = studio
    path = write(page)
    before = path.read_bytes()
    mutate(project)
    with pytest.raises(RuntimeError, match=field):
        capture_background(page, project, 7).resolve()
    page.save()
    drain(page)
    assert page.errors and field in page.errors[-1]
    assert not page.undo_stack.isClean()
    assert path.read_bytes() == before


def test_late_media_write_does_not_mark_clean(studio):
    page, project, _ = studio
    clip = project.video_tracks[0].clips[0]
    page.save()
    clip.transform.scale_x = 1.17
    drain(page)
    assert not page.errors and not page.undo_stack.isClean()
    assert load_project(page.session.project_path).video_tracks[0].clips[0].transform.scale_x == 1.0
    page.save()
    drain(page)
    assert page.errors and 'video_tracks' in page.errors[-1]


def test_unmanaged_relink_persists_in_the_same_checkpoint_stream(studio):
    from twobyteasr.timeline.studio_media_commands import media_graph_command
    from twobyteasr.timeline.studio_media_pool import relink_media_asset
    from twobyteasr.projects.unified_document import verify_export
    page, project, core = studio
    path = write(page)
    prefix = path.read_bytes()
    target = str(path.parent / 'movie.mp4.new')
    command = media_graph_command(project, 'relink', lambda w: relink_media_asset(w, 'src', target))
    page.undo_stack.push(command)
    project._formal_owner.retire()
    write(page)
    assert path.read_bytes().startswith(prefix)
    reopened = load_project(path)
    try:
        assert bind(reopened).head == core.head
        verify_export(reopened)
        assert reopened.media.path == target
    finally:
        release(reopened)


def test_bad_compression_cannot_be_committed(studio, monkeypatch):
    page, _, _ = studio
    path = page.session.project_path
    before = path.read_bytes()
    monkeypatch.setattr(store.zlib, 'compress', lambda *a: b'bad')
    page.save()
    drain(page)
    assert page.errors and not page.undo_stack.isClean()
    assert path.read_bytes() == before
