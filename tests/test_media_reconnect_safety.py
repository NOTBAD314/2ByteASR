"""A remounted path and a reply are not proof that this project's footage returned."""
import io
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox, QVBoxLayout, QWidget

from twobyteasr.media import media_availability as health
from twobyteasr.media.relocation_identity import FINGERPRINT_FIELDS, fingerprint_at_source
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.studio import studio_media_availability as studio
from twobyteasr.timeline.studio_media_commands import media_graph_command
from twobyteasr.timeline.studio_media_pool import relink_media_asset


def row(path, start=1000):
    info = dict.fromkeys(FINGERPRINT_FIELDS, 0)
    info.update(size=48, mtime_ns=1700000000000000000, source_path=str(path), duration_ms=4000,
                has_video=True, has_audio=True, width=96, height=64, fps=10., video_codec='h264',
                audio_codec='pcm_s16le', video_start_ms=start, video_first_pts_ms=start,
                audio_start_ms=start, audio_first_pts_ms=start, sample_timeline_origin_ms=start)
    info['fingerprint'] = fingerprint_at_source(info, str(path))
    return dict(path=str(path), status='available', reason='', identity=info, signature=[48, info['mtime_ns']])


def project(path):
    media = StudioMedia(str(path), duration_ms=4000, width=96, height=64,
                        fingerprint=row(path)['identity']['fingerprint'])
    p = SubtitleProject(media, cues=[StudioCue('line', 80, 590, '人工確認的剪輯')])
    p.validate()
    return p


def probe_once(path, decode=False, previous=None):
    received = []
    requests = iter([(str(path), decode, previous or {}), None])
    health._probe_worker(SimpleNamespace(send=received.append, recv=lambda: next(requests), close=lambda: None))
    assert received[0] == health._READY
    return received[1]


@pytest.mark.parametrize('kind', ['short', 'denied', 'missing'])
def test_a_failed_first_byte_never_means_online(tmp_path, monkeypatch, kind):
    path = tmp_path/'synthetic.mov'
    path.write_bytes(b'0'*48)

    def read(*_args):
        if kind == 'short':
            return io.BytesIO(b'')
        if kind == 'denied':
            raise PermissionError
        raise FileNotFoundError

    monkeypatch.setattr(health, 'open', read, raising=False)
    result = probe_once(path)
    print(kind, result['status'])
    assert result['status'] != 'available'
    assert not result.get('verified_available') and result['reason']


def test_wrong_timecode_after_loss_does_not_reconnect_or_become_the_new_reference(tmp_path):
    path = str(tmp_path/'same.mov')
    p = project(path)
    expected = row(path)
    other = row(path, 3000)
    assert expected['signature'] == other['signature']
    assert expected['identity']['fingerprint'] != other['identity']['fingerprint']

    def apply(answer):
        previous = getattr(p, '_media_availability', {}).get(path, {})
        health.apply_availability(p, {path: health.record_probe(answer, previous, started=0, now=2)})
        print('observed,accepted,offline', answer['status'], p._media_availability[path]['status'], p.media_pool[0].offline)

    apply(expected)
    apply(dict(path=path, status='offline', reason='removed'))
    for answer in (other, other):
        apply(answer)
        assert not health.media_available(p, path)
        assert p.media_pool[0].offline
        with pytest.raises(ValueError, match='重新链接'):
            health.require_available(p._media_availability)
    apply(expected)
    assert health.media_available(p, path) and not p.media_pool[0].offline
    assert p.media_pool[0].fingerprint == expected['identity']['fingerprint']


def test_reopening_saved_offline_edit_needs_more_than_a_stat(tmp_path):
    path = str(tmp_path/'same.mov')
    p = project(path)
    p.media_pool[0].offline = True
    p.media_pool[0].relink_state = 'offline'
    bare = dict(path=path, status='available', reason='', signature=row(path)['signature'], next_probe_monotonic=1e30)
    health.apply_availability(p, {path: bare})
    assert not health.media_available(p, path) and p.media_pool[0].offline
    assert health.probe_due(p._media_availability[path])
    health.apply_availability(p, {path: row(path)})
    assert health.media_available(p, path) and not p.media_pool[0].offline


@pytest.fixture
def editor(tmp_path):
    app = QApplication.instance() or QApplication([])
    page = QWidget()
    page.project = project(tmp_path/'same.mov')
    page.timeline = SimpleNamespace(playhead_ms=888, update=lambda: None)
    page.undo_stack = QUndoStack(page)
    page.media_pool_panel = SimpleNamespace(relink_button=QLabel(), refresh=lambda: None)
    page.relink_button = QLabel()
    page.save_state = QLabel()
    page.isVisible = lambda: True
    page._sync_multitrack_preview_at = lambda _pos: None
    page.ensure_active_subtitle_renderer = lambda **_kw: None
    page._studio_trace = lambda *_a, **_kw: None
    panel = studio.StudioMediaAvailability(page, QVBoxLayout(page))
    page.media_availability = panel
    panel.timer.stop()
    panel.refresh = lambda **_kw: None
    try:
        yield page, panel, app
    finally:
        panel.cancelled.set()
        panel.relink_cancel.set()
        page.close()
        page.deleteLater()
        app.processEvents()


def spin(app, predicate):
    end = time.monotonic() + 3
    while time.monotonic() < end:
        app.processEvents()
        if predicate():
            return
        time.sleep(.003)
    assert predicate()


@pytest.mark.parametrize('action', ['same_path', 'undo'])
def test_background_reply_from_before_a_relink_is_discarded(editor, tmp_path, monkeypatch, action):
    page, panel, app = editor
    old = page.project.media.path
    uid = page.project.media_pool[0].asset_id
    entered, release, finished = threading.Event(), threading.Event(), threading.Event()
    seen = []

    def slow(paths, **kwargs):
        assert tuple(paths) == (old,)
        entered.set()
        release.wait(2)
        finished.set()
        return {old: dict(path=old, status='missing', reason='stale')}

    monkeypatch.setattr(studio, 'probe_sources', slow)
    panel.apply = lambda *args: seen.append(args)
    panel.check()
    assert entered.wait(1) and not finished.is_set()
    new = old if action == 'same_path' else str(tmp_path/'moved.mov')
    replacement = row(new, 3000)
    cmd = media_graph_command(page.project, '重新链接素材', lambda w: relink_media_asset(
        w, uid, new, identity=replacement['identity']))
    page.undo_stack.push(cmd)
    if action == 'undo':
        page.undo_stack.undo()
    assert page.project.media.path == old
    release.set()
    spin(app, lambda: finished.is_set() and not panel.pending)
    app.processEvents()
    assert not seen, 'old offline report reached a new binding at the same path'


def test_device_change_during_single_relink_cannot_commit_a_stale_candidate(editor, monkeypatch, tmp_path):
    page, panel, app = editor
    candidate = tmp_path/'mapped.mov'
    ready = threading.Event()
    released = threading.Event()
    returned = threading.Event()
    from twobyteasr.projects import version_service
    monkeypatch.setattr(version_service, 'snapshot', lambda *_a: None)
    monkeypatch.setattr(QMessageBox, 'question', lambda *_a: QMessageBox.Yes)

    def probe(*_args, **_kwargs):
        ready.set()
        released.wait(2)
        returned.set()
        return {str(candidate): row(candidate)}

    monkeypatch.setattr(studio, 'probe_sources', probe)
    old = page.project.media.path
    panel.begin_relink(page.project.media_pool[0].asset_id, str(candidate))
    assert ready.wait(1) and not returned.is_set()
    panel.device_changed()
    panel._device_probe_timer.stop()
    released.set()
    spin(app, returned.is_set)
    for t in threading.enumerate():
        if t.name == 'studio-media-relink':
            t.join(timeout=1)
    app.processEvents()
    assert page.undo_stack.count() == 0 and page.project.media.path == old


def test_same_path_undo_cannot_reuse_the_other_file_health(editor):
    page, _, _ = editor
    p = page.project
    source = p.media.path
    uid = p.media_pool[0].asset_id
    health.apply_availability(p, {source: dict(path=source, status='missing', reason='offline')})
    result = row(source, 3000)
    cmd = media_graph_command(p, '重新链接素材', lambda w: relink_media_asset(
        w, uid, source, identity=result['identity']))
    p._media_availability = {source: result}
    page.undo_stack.push(cmd)
    assert health.media_available(p, source)
    page.undo_stack.undo()
    assert p.media_pool[0].offline and not health.media_available(p, source)
    page.undo_stack.redo()
    assert not p.media_pool[0].offline and health.media_available(p, source)


@pytest.mark.parametrize('during', ['project', 'device', 'another_choice'])
def test_modal_confirmation_rechecks_ownership(editor, tmp_path, monkeypatch, during):
    from twobyteasr.projects import version_service
    page, panel, app = editor
    previous = page.project
    old_path = previous.media.path
    uid = previous.media_pool[0].asset_id
    other = project(tmp_path/'different-project.mov')
    choices = []

    def while_confirming(*args):
        choices.append(args[2])
        if during == 'project':
            page.project = other
        elif during == 'device':
            panel.device_changed()
            panel._device_probe_timer.stop()
        else:
            panel.cancel_relink()
        return QMessageBox.Yes

    monkeypatch.setattr(version_service, 'snapshot', lambda *_args: None)
    monkeypatch.setattr(QMessageBox, 'question', while_confirming)
    panel.apply_relink(previous, uid, old_path, panel.relink_generation, row(tmp_path/'other.mov', 3000))
    app.processEvents()
    assert choices and '身份' in choices[0]
    assert previous.media.path == old_path and page.undo_stack.count() == 0


def test_device_refresh_expires_shared_export_health_without_reading_a_drive(editor, monkeypatch):
    page, panel, _app = editor
    path = page.project.media.path
    prior = health.record_probe(row(path), {}, started=0)
    health.apply_availability(page.project, {path: prior})
    health._remember(prior)
    try:
        real = os.stat

        def no_volume(name, *args, **kwargs):
            if str(name) == path:
                raise AssertionError('path checked on device event')
            return real(name, *args, **kwargs)

        monkeypatch.setattr(os, 'stat', no_volume)
        panel.device_changed()
        panel._device_probe_timer.stop()
        assert health.probe_due(page.project._media_availability[path])
        assert path not in health.recent_results([path], decode=True)
    finally:
        health._remember(dict(path=path, status='missing'))


def test_wrong_binding_cannot_be_adopted_as_last_known_after_a_second_loss(tmp_path):
    source = str(tmp_path/'same.mov')
    p = project(source)
    # Legacy projects may lack saved fingerprints. Preserve actual evidence from this session.
    p.media.fingerprint = p.media_pool[0].fingerprint = ''
    expected = row(source)
    other = row(source, 3000)
    for answer in (expected, dict(path=source, status='missing', reason='gone'), other,
                   dict(path=source, status='unreadable', reason='denied'), other):
        prev = getattr(p, '_media_availability', {}).get(source, {})
        health.apply_availability(p, {source: health.record_probe(answer, prev, started=0)})
    assert not health.media_available(p, source)
    assert p._media_availability[source]['last_verified_identity'] == expected['identity']
    health.apply_availability(p, {source: expected})
    assert health.media_available(p, source)


def test_conflicting_metadata_without_a_file_change_does_not_trigger_auto_replacement(tmp_path):
    path = str(tmp_path/'known.mov')
    p = project(path)
    wrong = row(path, 3000)
    health.apply_availability(p, {path: wrong})
    assert not health.media_available(p, path) and p.media_pool[0].offline
    assert p.media_pool[0].fingerprint == row(path)['identity']['fingerprint']
    assert wrong['status'] == 'available', 'per-project rejection must not poison a shared probe receipt'


def test_relink_to_the_same_recovered_file_still_triggers_reload(editor):
    page, _, _app = editor
    p = page.project
    source = p.media.path
    health.apply_availability(p, {source: dict(path=source, status='offline', reason='removed')})
    uid = p.media_pool[0].asset_id
    info = row(source)['identity']
    cmd = media_graph_command(p, '重新链接素材', lambda w: relink_media_asset(w, uid, source, identity=info))
    page.undo_stack.push(cmd)
    assert cmd.relink is not None, 'Studio reloads the waveform and transport only for media_relink'
    assert not p.media_pool[0].offline
    page.undo_stack.undo()
    assert p.media_pool[0].offline


def test_incomplete_stat_for_legacy_project_preserves_unverified_semantics(tmp_path):
    source = str(tmp_path/'legacy.mov')
    p = project(source)
    p.media.fingerprint = p.media_pool[0].fingerprint = ''
    record = dict(path=source, status='available', signature=[56, 13], reason='')
    assert health.apply_availability(p, {source: record})
    assert health.media_available(p, source) and not p.media_pool[0].offline


def test_changed_drive_letter_only_resolves_against_verified_metadata(monkeypatch, tmp_path):
    """Do not pass the simulated drive names to a native filesystem call."""
    import ntpath
    from twobyteasr.media.relocation_identity import verified_relocation
    from twobyteasr.studio import studio_helpers
    old = r'N:\offline\攝影\same.mov'
    new = r'R:\moved\攝影\same.mov'
    sample = tmp_path/'only-local.mov'
    sample.write_bytes(b'A'*48)
    os.utime(sample, ns=(1700000000000000000,)*2)
    actual = sample.stat()
    original = row(old)
    asset = SimpleNamespace(canonical_source=old, fingerprint=original['identity']['fingerprint'])
    calls = []

    def stat(path):
        calls.append(path)
        if path == old:
            raise FileNotFoundError(path)
        assert path == new
        return actual

    def read(path, mode):
        assert (path, mode) == (new, 'rb')
        return io.BytesIO(b'A'*48)

    def directory(path):
        assert path == 'N:\\'
        return False

    fake = SimpleNamespace(environ={}, sep='\\', stat=stat, path=SimpleNamespace(
        splitdrive=ntpath.splitdrive, isdir=directory))
    import sys
    # The optional P10 worker will also ask for the simulated file revision.
    monkeypatch.setitem(sys.modules, 'twobyteasr.system.cache_identity',
                        SimpleNamespace(file_revision=lambda _name: 'simulated-volume'))
    monkeypatch.setattr(health, 'os', fake)
    monkeypatch.setattr(health, 'open', read, raising=False)
    answer = row(new, 3000)
    monkeypatch.setattr(studio_helpers, 'probe_media_identity', lambda path: answer['identity'])
    assert probe_once(old)['status'] == 'offline'
    assert not verified_relocation(asset, probe_once(new, True), original['identity'])
    answer = row(new)
    assert verified_relocation(asset, probe_once(new, True), original['identity'])
    assert set(calls) == {old, new} and asset.canonical_source == old


@pytest.mark.parametrize('reply', ['lost', 'changed', 'cancel', 'unchanged'])
def test_recheck_after_a_manual_identity_warning_is_cancellable_and_all_or_nothing(
        editor, tmp_path, monkeypatch, reply):
    from twobyteasr.projects import version_service
    page, panel, app = editor
    p, source = page.project, page.project.media.path
    destination = str(tmp_path/'moved'/'same.mov')
    selected = row(destination, 3000)
    entered, release = threading.Event(), threading.Event()
    calls, prompts, errors, backups = [], [], [], []

    def probe(paths, **kw):
        calls.append(threading.get_ident())
        assert paths == [destination]
        if len(calls) == 1:
            return {destination: selected}
        entered.set()
        release.wait(2)
        if reply == 'lost':
            return {destination: dict(status='missing', path=destination)}
        if reply == 'changed':
            return {destination: row(destination, 2000)}
        return {destination: selected}

    monkeypatch.setattr(studio, 'probe_sources', probe)
    monkeypatch.setattr(version_service, 'snapshot', lambda *args: backups.append(args))
    monkeypatch.setattr(QMessageBox, 'question', lambda *_: prompts.append('yes') or QMessageBox.Yes)
    monkeypatch.setattr(QMessageBox, 'warning', lambda *args: errors.append(args[-1]))
    panel.begin_relink(p.media_pool[0].asset_id, destination)
    try:
        spin(app, lambda: entered.is_set() or page.undo_stack.count() > 0)
        assert entered.is_set() and not page.undo_stack.count() and not backups
        if reply == 'cancel':
            panel.cancel_relink()
    finally:
        release.set()
    for t in threading.enumerate():
        if t.name == 'studio-media-recheck':
            t.join(timeout=1)
    spin(app, lambda: not getattr(panel, '_checking_relink', False))
    app.processEvents()
    assert len(calls) == 2 and threading.get_ident() not in calls and prompts == ['yes']
    assert bool(errors) == (reply in ('lost', 'changed'))
    if reply == 'unchanged':
        assert len(backups) == 1 and page.undo_stack.count() == 1
        assert p.media.path == destination and p.media.fingerprint == selected['identity']['fingerprint']
        page.undo_stack.undo()
        assert p.media.path == source
    else:
        assert not backups and page.undo_stack.count() == 0 and p.media.path == source


def test_undo_to_a_previously_online_take_does_not_authorize_the_current_file(tmp_path):
    app = QApplication.instance() or QApplication([])
    source = tmp_path/'same.mov'
    source.write_bytes(b'A'*48)
    p = project(source)
    a, b = row(source), row(source, 3000)
    uid = p.media_pool[0].asset_id
    health.apply_availability(p, {str(source): a})
    assert not p.media_pool[0].offline
    source.write_bytes(b'B'*48)
    command = media_graph_command(p, '重新链接素材', lambda w: relink_media_asset(
        w, uid, str(source), identity=b['identity']))
    # Explicit user-approved second take. Same operation as the Studio owner.
    p._media_availability = {str(source): b}
    history = QUndoStack()
    history.push(command)
    assert p.media.fingerprint == b['identity']['fingerprint'] and health.media_available(p, str(source))
    history.undo()
    assert source.read_bytes() == b'B'*48 and p.media.fingerprint == a['identity']['fingerprint']
    print('after undo', p.media_pool[0].offline, health.media_available(p, str(source)),
          p._media_availability.get(str(source), {}).get('status'))
    assert p.media_pool[0].offline and not health.media_available(p, str(source))
    with pytest.raises(ValueError, match='重新链接'):
        health.require_available(p._media_availability)
    history.redo()
    assert p.media.fingerprint == b['identity']['fingerprint'] and health.media_available(p, str(source))
    health.apply_availability(p, {str(source): b})
    assert not p.media_pool[0].offline


@pytest.mark.parametrize('invalidator', ['device', 'probe'])
def test_redo_cannot_revive_a_file_after_a_new_device_event_or_negative_reply(editor, invalidator):
    page, panel, app = editor
    p = page.project
    src = p.media.path
    a, b = row(src), row(src, 3000)
    uid = p.media_pool[0].asset_id
    health.apply_availability(p, {src: a})
    cmd = media_graph_command(p, '重新链接素材', lambda w: relink_media_asset(
        w, uid, src, identity=b['identity']))
    p._media_availability[src] = b
    page.undo_stack.push(cmd)
    page.undo_stack.undo()
    assert p.media_pool[0].offline
    if invalidator == 'device':
        panel.device_changed()
        panel._device_probe_timer.stop()
    else:
        health.apply_availability(p, {src: dict(path=src, status='missing', reason='gone')})
    page.undo_stack.redo()
    assert p.media.fingerprint == b['identity']['fingerprint']
    assert p.media_pool[0].offline and not health.media_available(p, src)
    health.apply_availability(p, {src: b})
    assert health.media_available(p, src) and not p.media_pool[0].offline


def test_later_denial_cannot_be_discarded_as_the_original_offline_probe(editor):
    page, _, _app = editor
    p, src = page.project, page.project.media.path
    uid = p.media_pool[0].asset_id
    missing = dict(path=src, status='missing', reason='file missing')
    health.apply_availability(p, {src: missing})
    cmd = media_graph_command(p, '重新链接素材', lambda w: relink_media_asset(
        w, uid, src, identity=row(src)['identity']))
    # Same shape and same path, but a later reader failed after the selection.
    health.apply_availability(p, {src: dict(missing)})
    page.undo_stack.push(cmd)
    assert p.media_pool[0].offline and not health.media_available(p, src)
    with pytest.raises(ValueError, match='重新链接'):
        health.require_available(p._media_availability)


@pytest.mark.parametrize('loss', ['missing', 'unreadable', 'other'])
def test_reopening_a_previous_online_checkpoint_needs_confirmation_after_an_observed_loss(tmp_path, loss):
    path = str(tmp_path/'studio.mov')
    Path(path).write_bytes(b'A'*48)
    p = project(path)
    assert not p.media_pool[0].offline
    good = row(path)
    health.apply_availability(p, {path: good})
    failed = row(path, 3000) if loss == 'other' else dict(path=path, status=loss, reason='not ready')
    health.apply_availability(p, {path: failed})
    assert p.media_pool[0].offline
    checkpoint = project(path)
    assert not checkpoint.media_pool[0].offline
    bare = dict(path=path, status='available', signature=good['signature'], next_probe_monotonic=1e24)
    health.apply_availability(checkpoint, {path: bare})
    state = checkpoint._media_availability[path]
    assert bare['status'] == 'available' and 'identity' not in bare
    assert checkpoint.media_pool[0].offline and not health.media_available(checkpoint, path)
    assert health.probe_due(state)
    with pytest.raises(ValueError, match='重新链接'):
        health.require_available({path: state})
    # An unrelated project with the same basename keeps the normal reader fast path.
    other = str(tmp_path/'neighbour'/'studio.mov')
    Path(other).parent.mkdir()
    Path(other).write_bytes(b'A'*48)
    neighbour = project(other)
    assert not neighbour.media_pool[0].offline
    health.apply_availability(neighbour, {other: dict(bare, path=other)})
    assert health.media_available(neighbour, other)
    health.apply_availability(checkpoint, {path: row(path, 3000)})
    assert checkpoint.media_pool[0].offline
    health.apply_availability(checkpoint, {path: good})
    assert not checkpoint.media_pool[0].offline and health.media_available(checkpoint, path)
    again = project(path)
    health.apply_availability(again, {path: bare})
    assert health.media_available(again, path) and not again.media_pool[0].offline


@pytest.mark.parametrize('next_version', ['first', 'different'])
def test_readable_without_probe_is_not_a_replacement_permit(tmp_path, next_version):
    path = str(tmp_path/'fallback.mov')
    p = project(path)
    first = dict(row(path), file_revision='first')
    health.apply_availability(p, {path: first})
    no_tool = dict(status='probe_unavailable', path=path, signature=first['signature'],
                   file_revision=next_version, verified_available=True, reason='tool unavailable')
    health.apply_availability(p, {path: no_tool})
    assert no_tool['verified_available']
    assert health.media_available(p, path) == (next_version == 'first')
    assert p.media_pool[0].offline == (next_version != 'first')
    health.apply_availability(p, {path: first})
    assert health.media_available(p, path) and not p.media_pool[0].offline


@pytest.mark.parametrize('prior', ['素材离线', '素材离线 · 自动保存已恢复', '未保存', '保存失败', '正在保存'])
def test_reconnect_notice_does_not_overwrite_save_state(editor, prior):
    page, panel, _ = editor
    p = page.project
    key = p.media.path
    state = page.save_state
    state.setText(studio.tr(prior))
    page.relink_button.setVisible(True)
    related = prior.startswith('素材离线')
    if related:
        state.setToolTip(studio.tr('使用链条按钮重新定位源媒体，工程字幕仍可编辑。'))
    else:
        state.setToolTip('manual save status')
    def publish(observation):
        health.apply_availability(p, {key: observation})
        studio.StudioMediaAvailability.refresh(panel)
        print('media notice', prior, state.text(), panel.label.text())
    publish(dict(status='reconnect_pending', path=key, reason='checking'))
    assert str(studio.tr('正在核对素材')) in panel.label.text()
    assert '脱机' not in panel.label.text()
    publish(row(key, 3000))
    assert '不符' in panel.label.text() and p.media_pool[0].offline
    publish(row(key))
    assert panel.banner.isHidden()
    if related:
        assert '离线' not in state.text()
        assert str(studio.tr('已恢复')) in state.text()
        if '自动保存' in prior:
            assert '自动保存' in state.text()
        assert not state.toolTip() and page.relink_button.isHidden()
    else:
        assert state.text() == studio.tr(prior) and state.toolTip() == 'manual save status'
