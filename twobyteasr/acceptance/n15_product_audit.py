"""Fixed, opt-in N15 window checks. The real launcher supplies the window.
No external code, endpoint, path list or command is accepted by this hook.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import faulthandler
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
import traceback

from twobyteasr.acceptance.studio_acceptance_audit import audit_directory, require

_FAULT = None
_STEPS = ('proof', 'speech', 'library', 'edit', 'reopen', 'batch', 'tools', 'clipboard', 'mix', 'ai', 'formats', 'search', 'queue', 'held', 'incremental')


def _scope(output):
    from twobyteasr.test_isolation import require_isolated_paths
    path = Path(output)
    require(os.environ.get('TWOBYTEASR_ACCEPTANCE_SCENARIO') == 'n15-production')
    require(os.environ.get('TWOBYTE_UNIFIED_STUDIO') == '1')
    require(path.is_absolute() and path == path.resolve() == audit_directory())
    require(path.parent.name == 'rust7' and path.parent.parent.name == 'tmp')
    require(path == Path(os.environ['TWOBYTE_UNIFIED_HOME']))
    require(path == Path(os.environ['TWOBYTEASR_RC1_AUDIT_ROOT']))
    require(os.environ.get('TWOBYTEASR_DISABLE_UPDATE_CHECK') == '1')
    require(os.environ.get('TWOBYTEASR_N15_PHASE') in _STEPS)
    require(re.fullmatch(r'n15[a-z0-9-]{1,40}', path.name), 'Unexpected audit profile')
    require(Path(os.environ['TWOBYTEASR_STARTUP_PROJECT']) == path / 'case.2byteproj')
    for name in ('.rc1-verification', 'case.2byteproj', 'pulse.mp4', '.synthetic-n15'):
        target = path / name
        require(target.is_file() and target.resolve() == target and target.stat().st_nlink == 1, name)
    require((path / '.rc1-verification').read_bytes() == b'isolated')
    require((path / '.synthetic-n15').read_bytes() == b'fixed synthetic Studio acceptance')
    require(hashlib.sha256((path / 'pulse.mp4').read_bytes()).hexdigest()
            == '1e2452d4d6ddc378241dbcb6d7acb51748dd15f13b19d755c1a4f679fc57863f')
    require(all(p.resolve().is_relative_to(path)
                for p in require_isolated_paths('N15', emit=lambda *_: None).values()))
    user = ctypes.windll.user32
    user.GetThreadDesktop.restype = wintypes.HANDLE
    user.GetUserObjectInformationW.argtypes = [
        wintypes.HANDLE, wintypes.INT, wintypes.LPVOID, wintypes.DWORD, wintypes.LPDWORD]
    current = ctypes.create_unicode_buffer(160)
    h = user.GetThreadDesktop(ctypes.windll.kernel32.GetCurrentThreadId())
    require(user.GetUserObjectInformationW(h, 2, current, ctypes.sizeof(current), None), 'desktop')
    require(current.value == os.environ['DESK_NAME'] and re.fullmatch('N15C-[0-9]+-[a-z0-9-]+', current.value))
    return path


def prepare(output):
    """Keep the actual isolated settings, recent files, backups and recovery state across launches."""
    global _FAULT
    path = _scope(output)
    if os.environ['TWOBYTEASR_N15_PHASE'] in ('ai','held'):
        from twobyteasr.acceptance.translation_requests_audit import install_guards
        install_guards()
    else:
        from twobyteasr.acceptance.blank_project_audit import install_offline_guards
        install_offline_guards()
    _FAULT = (path / ('fault-%d.log' % os.getpid())).open('xb')
    faulthandler.enable(file=_FAULT, all_threads=True)


class Session:
    def __init__(self, window, out):
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QApplication
        from PySide6.QtTest import QTest
        from PySide6.QtCore import Qt
        self.app, self.w = QApplication.instance(), window
        self.qt, self.test = Qt, QTest
        self.out = _scope(out)
        self.phase = os.environ['TWOBYTEASR_N15_PHASE']
        self.started = time.perf_counter()
        self.result = self.out / ('observed-%s-%d' % (self.phase, os.getpid()))
        self.result.mkdir()
        require(self.app.platformName() == 'windows' and window.isVisible(), 'real window required')
        require(Path(QSettings('2ByteASR', 'studio').fileName()).resolve().is_relative_to(self.out))
        self.log('launch', exe=sys.executable, pid=os.getpid(), title=window.windowTitle(),
                 frozen=bool(getattr(sys, 'frozen', False)), desktop=os.environ['DESK_NAME'],
                 qt=self.app.platformName(), dpi=window.devicePixelRatioF(),
                 to_home_ms=round((time.time() - float(os.environ['TWOBYTEASR_RC_START'])) * 1000, 2))

    def log(self, key, **data):
        item = dict(event=key, ms=round((time.perf_counter() - self.started) * 1000, 2), **data)
        with (self.result / 'events.jsonl').open('a', encoding='utf8') as f:
            f.write(json.dumps(item, default=str, ensure_ascii=False) + '\n')

    def shot(self, name, target=None):
        from twobyteasr.acceptance.blank_project_audit import _capture
        widget = target if target is not None else self.w
        require(widget.isVisible(), name)
        dest = self.result / (name + '.png')
        _capture(widget, dest)
        require(dest.stat().st_size > 1500, name)
        self.log('screen', file=dest.name, size=[widget.width(), widget.height()])

    def wait(self, fn, message, limit=15):
        until = time.perf_counter() + limit
        while not fn():
            if time.perf_counter() > until:
                raise TimeoutError(message)
            self.app.processEvents()
            time.sleep(.004)

    def settle(self, ms=140):
        self.test.qWait(ms)

    def click(self, button):
        require(button is not None and button.isVisible() and button.isEnabled(),
                'unavailable control ' + str(button))
        self.test.mouseClick(button, self.qt.LeftButton)

    def hub(self):
        begin = time.perf_counter()
        self.wait(lambda: self.w.subtitle_studio_button.isVisible()
                  and self.w.subtitle_studio_button.isEnabled(), 'Studio button')
        self.shot('01-home')
        stamp = time.perf_counter()
        self.click(self.w.subtitle_studio_button)
        self.wait(lambda: self.w.built_page('studio') is not None, 'studio page', 40)
        self.p = self.w.studio_page
        p = self.p
        self.preview_failures = []
        def observe(generation, message):
            self.log('preview_error', generation=generation, message=str(message)[:330])
            self.preview_failures.append(str(message))
        p.ass_failed_signal.connect(observe)
        self.wait(lambda: self.w.pages.currentWidget() is p and p.studio_empty.isVisible()
                  and p.project is None and p.project_new_button.isEnabled(), 'project library', 40)
        self.log('library', from_click_ms=round((time.perf_counter()-stamp)*1000, 2),
                 from_entry_ms=round((time.perf_counter()-begin)*1000, 2))
        self.settle(300)
        self.shot('02-library')

    def ready(self):
        p = self.p
        return (p.project is not None and p.timeline.isVisible() and p.project_path
                and p._project_view_state == 'open' and p._readiness.ready
                and not p._readiness.overlay.isVisible())

    def project(self):
        from twobyteasr.projects.unified_document import attached
        self.wait(self.ready, 'project readiness', 50)
        p = self.p
        p._set_volume(0)
        p.video.set_paused(True)
        path = Path(p.project_path).resolve()
        require(path.is_relative_to(self.out), 'project left private profile')
        core = attached(p.project)
        require(core is not None and not core.broken, 'Rust document not attached')
        self.log('project', status_label=p.save_state.text(), project=path, id=p.project.project_id, cues=p.cue_model.rowCount(),
                 worker=core.client.proc.pid, status=core.client.request('studio_status'),
                 stages=dict(p._readiness.profile))
        return path

    def select_file(self, trigger, path):
        from PySide6.QtWidgets import QFileDialog
        require(path.is_file() and path.resolve() == path and path.is_relative_to(self.out))
        # Supply only the OS picker selection. All data still go through the visible product action.
        original = QFileDialog.getOpenFileName
        chosen = []
        def choose(*_, **__):
            chosen.append(path)
            return str(path), ''
        QFileDialog.getOpenFileName = choose
        try:
            self.click(trigger)
            self.wait(lambda: chosen, 'file picker', 3)
        finally:
            QFileDialog.getOpenFileName = original
        require(chosen == [path], 'one picker action')
        self.log('picker', selected=path)

    def open_case(self, name='case.2byteproj'):
        path = self.out / name
        start = time.perf_counter()
        self.select_file(self.p.project_import_button, path)
        require(self.project() == path, 'opened the wrong project')
        require(self.p.cue_model.rowCount() == 5 or self.phase == 'reopen', 'caption contents')
        def availability():
            project = self.p.project
            assets = [dict(name=a.display_name, offline=a.offline, state=a.relink_state,
                           captured=a.fingerprint) for a in project.media_pool]
            statuses = getattr(project, '_media_availability', {})
            self.log('media_gate', assets=assets, status=self.p.save_state.text(), probes=[
                {k: v.get(k) for k in ('status', 'reason', 'verified_available', 'source_size', 'source_mtime_ns')}
                for v in statuses.values()], video_ready=getattr(self.p.video, '_startup_state', ''))
        availability()
        try:
            self.wait(lambda: self.p.video.controller and self.p.video.controller.running
                      and self.p.video.controller.observed_property('video-frame-info'), 'online player', 16)
        except Exception:
            availability()
            self.shot('online-check-failed')
            raise
        sources = self.p.project.media_pool
        require(sources and not any(a.offline for a in sources), 'offline recording')
        require(Path(self.p.project.media.path).resolve() == self.out / 'pulse.mp4'
                and Path(self.p.video.controller.observed_property('path')).resolve() == self.out / 'pulse.mp4',
                'source in the player must match the project')
        self.log('online_recording', source=self.p.project.media.path, fingerprints=[a.fingerprint for a in sources],
                 status=self.p.save_state.text(), cues=self.p.cue_model.rowCount())
        self.log('imported', ms_to_ready=round(1000*(time.perf_counter()-start), 2))
        self.settle(400)
        self.shot('03-workbench')
        self.log('workbench_status', label=self.p.save_state.text(),
                 qc=getattr(self.p, '_qc_failed', None))
        return path

    def save(self):
        from twobyteasr.projects.studio_project import load_project
        p = self.p
        path = Path(p.project_path).resolve()
        require(path.is_relative_to(self.out))
        previous = getattr(p, '_last_save_timeline', None)
        self.click(p.save_button)
        def committed():
            report = getattr(p, '_last_save_timeline', None)
            if report and report is not previous and report.get('error'):
                self.log('writer_error', label=p.save_state.text(), kind=report.get('save_kind'),
                         message=str(report['error'])[:650], revision=report.get('generation'))
                raise AssertionError('formal save was not accepted')
            return bool(p.undo_stack.isClean() and path.is_file()
                        and not getattr(getattr(p, '_persistence_queue', None), 'busy', False))
        self.wait(committed, 'save', 35)
        self.settle(200)
        data = load_project(path)
        require(data.project_id == p.project.project_id, 'project id')
        self.log('save', path=path, id=data.project_id, sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                 cues=len(data.cues), tracks=len(data.audio_tracks))
        return data

    def library(self):
        from twobyteasr.timeline.studio_edit_sequence import timeline_duration_ms
        p = self.p
        self.click(p.project_new_button)
        path = self.project()
        require(not p.project.media.path and not p.project.media_pool and not p.cue_model.rowCount())
        require(timeline_duration_ms(p.project) == 0)
        self.shot('03-empty')
        self.save()
        media = self.out / 'pulse.mp4'
        self.wait(lambda: p.video_empty_import.isVisible() and p.video_empty_import.isEnabled(), 'Import')
        self.select_file(p.video_empty_import, media)
        self.wait(lambda: self.ready() and Path(p.project.media.path).resolve() == media
                  and timeline_duration_ms(p.project) == 20000, 'import recording', 42)
        self.project()
        self.settle(350)
        self.shot('04-pool')
        self.log('media', assets=len(p.project.media_pool), length=timeline_duration_ms(p.project))
        saved = self.save()
        require(Path(saved.media.path).resolve() == media and timeline_duration_ms(saved) == 20000)
        require(any(Path(a.canonical_source).resolve() == media for a in saved.media_pool))
        self.log('new_project', path=path, after_import=p.project_path)

    def key(self, key, modifiers=None):
        t = self.p.timeline
        t.setFocus()
        self.test.keyClick(t, key, self.qt.NoModifier if modifiers is None else modifiers)

    def seek(self, ms):
        p, q = self.p, self.qt
        field = p.timecode_input
        require(field.isVisible() and field.isEnabled(), 'timecode input')
        field.setFocus()
        self.test.keyClick(field, q.Key_A, q.ControlModifier)
        self.test.keyClicks(field, '00:00:%02d.%03d' % divmod(ms, 1000))
        self.test.keyClick(field, q.Key_Return)
        self.wait(lambda: abs(p.timeline.playhead_ms-ms) <= 1, 'seek to %d' % ms, 6)
        self.settle(320)
        self.log('seek', target=ms, displayed=p.timeline.playhead_ms, field=field.text())

    def frame(self, name):
        ctrl = self.p.video.controller
        require(ctrl and ctrl.running, 'external player missing')
        from twobyteasr.playback.studio_mpv import MpvController
        require(isinstance(ctrl, MpvController), 'requires mpv')
        path = self.result / (name + '-mpv.png')
        ctrl.screenshot_to_file(path)
        self.wait(lambda: path.is_file() and path.stat().st_size > 1000, 'player capture', 7)
        self.log('frame', file=path.name, status=self.p.save_state.text(), playhead=self.p.timeline.playhead_ms,
                 player=type(ctrl).__name__, exe=ctrl.executable,
                 pid=ctrl._process.pid, visual=self.p.video.visual_position(),
                 properties=ctrl.observed_property('video-frame-info'))

    @staticmethod
    def signature(project):
        return {'video': [[t.id, t.locked, [[a.source_in_ms, a.source_out_ms,
                           a.timeline_in_ms, a.timeline_out_ms] for a in t.clips]]
                           for t in project.video_tracks],
                'audio': [[t.id, t.locked, t.muted, t.soloed, [[a.stream_index,
                           a.source_in_ms, a.source_out_ms, a.timeline_in_ms, a.timeline_out_ms]
                           for a in t.clips]] for t in project.audio_tracks],
                'cues': [[c.id, c.start_ms, c.end_ms, c.text] for c in project.cues]}

    def roundtrip(self, initial, changed, index, label, retain=False):
        p, q = self.p, self.qt
        require(initial != changed and p.undo_stack.index() == index + 1, 'one transaction ' + label)
        def step(key, target, offset):
            self.key(key, q.ControlModifier)
            self.wait(lambda: p.undo_stack.index() == index + offset, 'history ' + label, 4)
            self.settle(190)
            require(self.signature(p.project) == target, 'round trip ' + label)
        step(q.Key_Z, initial, 0)
        step(q.Key_Y, changed, 1)
        if not retain:
            step(q.Key_Z, initial, 0)
        self.log('roundtrip', operation=label, at=index, retain=retain, before=initial, after=changed)

    def select_video(self, at):
        from PySide6.QtCore import QPoint
        t = self.p.timeline
        t.set_visible_window(0, 20000)
        self.settle(135)
        track = self.p.project.video_tracks[0]
        pos = QPoint(round(t._time_to_x(at)), round(t._video_track_rect(track.id).center().y()))
        require(t.visibleRegion().contains(pos), 'video clip outside reachable timeline')
        self.test.mouseClick(t, self.qt.LeftButton, self.qt.NoModifier, pos)
        self.wait(lambda: t.selected_video_clip_id == track.clips[0].id, 'select video clip', 3)
        self.seek(at)
        require(t.selected_video_clip_id == track.clips[0].id and self.p.cue_controller._video_edit_mode())

    def trim(self, name, at):
        self.select_video(at)
        p = self.p
        before = self.signature(p.project)
        index = p.undo_stack.index()
        self.key(self.qt.Key_Q if name == 'Q' else self.qt.Key_W)
        self.shot('first-return-' + name)
        self.wait(lambda: p.undo_stack.index() == index + 1, name + ' trim', 4)
        self.settle(430)
        after = self.signature(p.project)
        only = after['video'][0][2]
        require(len(only) == 1, name + ' clip count')
        if name == 'Q':
            require(only[0] == [at, 20000, 0, 20000 - at], only)
        else:
            require(only[0] == [0, at, 0, at], only)
        self.frame('after-' + name)
        self.roundtrip(before, after, index, name)

    def lane(self, lane, action, retain=False):
        from twobyteasr.studio.studio_track_header import button_rect
        p = self.p
        t = p.timeline
        lanes = t._audio_track_rects()
        self.log('lanes', rows=lanes, height=t.height(), lane=lane, action=action)
        require(lane in lanes, 'audio lane not shown ' + lane)
        row = lanes[lane]
        pos = button_rect('audio', action, row).center().toPoint()
        require(t.visibleRegion().contains(pos) and t._audio_header_action_at(pos.x(), pos.y(), row) == action,
                'inaccessible ' + lane + ' ' + action)
        before = self.signature(p.project)
        index = p.undo_stack.index()
        field = 'soloed' if action == 'solo' else action
        value = lambda: getattr(next(a for a in p.project.audio_tracks if a.id == lane), field)
        old = value()
        self.test.mouseClick(t, self.qt.LeftButton, self.qt.NoModifier, pos)
        self.wait(lambda: old != value(), 'audio ' + action, 4)
        self.settle()
        after = self.signature(p.project)
        self.shot('track-' + lane + '-' + action)
        self.roundtrip(before, after, index, lane + ' ' + action, retain)

    def edit(self):
        p = self.p
        path = self.open_case()
        self.wait(lambda: p.video.controller.observed_property('video-frame-info'), 'first picture', 10)
        require(len(p.project.audio_tracks) == 2 and p.cue_model.rowCount() == 5, 'source tracks')
        self.frame('04-open')
        self.trim('Q', 2000)
        self.trim('W', 14000)
        self.lane('A1', 'solo')
        self.lane('A2', 'muted', True)
        actual = self.signature(p.project)
        saved = self.save()
        require(actual == self.signature(saved), 'edit persisted')
        (self.out / 'edit-saved.json').write_text(json.dumps({'project': str(path),
            'project_id': saved.project_id, 'signature': actual}, ensure_ascii=False), 'utf8')
        self.shot('08-saved')

    def reopen(self):
        proof = self.out / 'edit-saved.json'
        require(proof.is_file() and proof.resolve() == proof)
        last = json.loads(proof.read_bytes())
        path = self.open_case()
        require(str(path) == last['project'] and self.p.project.project_id == last['project_id'], 'reopen target')
        self.wait(lambda: self.p.video.controller.observed_property('video-frame-info'), 'reopened picture', 10)
        require(self.signature(self.p.project) == last['signature'], 'reopened data')
        if 'speakers' in last:
            require({c.id: c.speaker_id for c in self.p.project.cues} == last['speakers'],
                    'a copied caption moved on reopen')
        self.shot('04-reopened')
        self.frame('reopened')
        self.settle(1800)
        require(self.signature(self.p.project) == last['signature'], 'late change without user action')
        self.log('reopen', project=path, project_id=last['project_id'], matching=True)

    def confirm(self, trigger, accept, expected):
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QMessageBox
        result = []
        def handle():
            dialog = self.app.activeModalWidget()
            if not isinstance(dialog, QMessageBox):
                return
            try:
                require(expected in dialog.windowTitle() or expected in dialog.text(), dialog.windowTitle())
                role = QMessageBox.ButtonRole.AcceptRole if accept else QMessageBox.ButtonRole.RejectRole
                target = next(b for b in dialog.buttons() if dialog.buttonRole(b) == role)
                result.append((dialog.windowTitle(), dialog.text(), target.text()))
                self.click(target)
            except Exception:
                self.log('confirmation_error', detail=traceback.format_exc()[-660:])
                result.append(False)
                dialog.reject()
        self.expect_modal = (expected, time.perf_counter()+2.0)
        QTimer.singleShot(180, handle)
        try:
            self.click(trigger)
        finally:
            self.expect_modal = None
        require(len(result) == 1 and result[0], 'unexpected confirmation')
        self.log('confirmation', decision=accept, actual=result)

    def batch(self):
        import regex
        import regex._regex
        p = self.p
        self.open_case()
        self.wait(lambda: p.video.controller.observed_property('video-frame-info'), 'first picture', 10)
        base = self.signature(p.project)
        index = p.undo_stack.index()
        self.key(self.qt.Key_H, self.qt.ControlModifier)
        self.wait(lambda: getattr(p, '_find_dialog', None) and p._find_dialog.isVisible(), 'Ctrl+H', 4)
        find = p._find_dialog
        self.click(find.batch_button)
        self.wait(lambda: getattr(find, '_batch_edit', None) and find._batch_edit.isVisible(), 'multi-rule', 5)
        panel = find._batch_edit
        self.settle()
        def add(kind, src, dst):
            pos = panel.kind.findData(kind)
            require(pos >= 0, 'rule type ' + kind)
            panel.kind.setCurrentIndex(pos)
            panel.find.setText(src)
            panel.replace.setText(dst)
            self.click(panel.add)
        add('literal', '欢迎来到', '欢迎使用')
        add('regex', '检查(声音和画面)', r'核对\1')
        require(panel.rules.rowCount() == 2)
        self.click(panel.test_button)
        self.wait(lambda: not panel.timer.isActive(), 'sample')
        require(panel.run and panel.run.complete and not panel.run.can_apply)
        require(self.signature(p.project) == base and p.undo_stack.index() == index, 'sample wrote to project')
        self.click(panel.preview_button)
        self.wait(lambda: not panel.timer.isActive(), 'full comparison')
        run = panel.run
        require(run and run.complete and run.can_apply and run.accepted == 2, panel.notice.text())
        require(self.signature(p.project) == base and p.undo_stack.index() == index, 'preview wrote to project')
        self.shot('04-preview', panel)
        self.log('batch_preview', rules=panel.rules.rowCount(), accepted=run.accepted, scanned=run.scanned,
                 regex_version=regex.__version__, extension=regex._regex.__file__)
        self.confirm(panel.apply_button, False, '采用')
        require(self.signature(p.project) == base and p.undo_stack.index() == index, 'cancelled adoption')
        self.confirm(panel.apply_button, True, '采用')
        self.wait(lambda: p.undo_stack.index() == index + 1, 'one multi-rule transaction')
        if find.isVisible():
            find.reject()
        self.settle()
        after = self.signature(p.project)
        expected = json.loads(json.dumps(base))
        expected['cues'][0][-1] = '欢迎使用兔白字幕。'
        expected['cues'][1][-1] = '我们一起核对声音和画面。'
        require(after == expected, 'wrong scope or unexpected regex substitution')
        self.roundtrip(base, after, index, 'batch', retain=True)
        saved = self.save()
        require(self.signature(saved) == after, 'batch not durable')
        self.shot('05-adopted')

    def reveal(self, widget):
        from PySide6.QtWidgets import QScrollArea
        self.wait(widget.isVisible, 'activation of ' + type(widget).__name__, 3)
        self.settle(180)
        parent = widget.parentWidget()
        areas = []
        while parent:
            if isinstance(parent, QScrollArea):
                areas.append(parent)
            parent = parent.parentWidget()
        for area in areas:
            center = widget.mapTo(area.widget(), widget.rect().center())
            area.verticalScrollBar().setValue(max(0, center.y()-area.viewport().height()//2))
            area.ensureWidgetVisible(widget, 8, 8)
            self.settle(170)
        window = widget.window()
        point = widget.mapTo(window, widget.rect().center())
        hit = window.childAt(point)
        self.log('reach', control=type(widget).__name__, name=widget.objectName(),
                 x=point.x(), y=point.y(), hit=type(hit).__name__)
        require(widget.isVisible() and (hit is widget or (hit is not None and widget.isAncestorOf(hit))),
                'control not reachable ' + type(widget).__name__ + ' ' + widget.objectName())

    def change_speed(self):
        from twobyteasr.playback.native_tempo import library
        lib = library()
        require(lib is not None and lib.tb_tempo_abi() == 65537, 'tempo library unavailable')
        p = self.p
        self.select_video(2000)
        c = p.clip_speed_card
        self.wait(c.isVisible, 'clip inspector', 4)
        if not c.header.isChecked():
            self.click(c.header)
        self.wait(lambda: getattr(c, '_built', False) and c.rate.isVisible(), 'speed options', 4)
        self.settle(250)
        initial = self.signature(p.project)
        index = p.undo_stack.index()
        self.reveal(c.presets[2.])
        self.click(c.presets[2.])
        choice = c.pitch.findData('custom')
        require(choice >= 0, 'pitch edit')
        c.pitch.setCurrentIndex(choice)
        self.reveal(c.semitones)
        c.semitones.setValue(-2)
        c.cents.setValue(-25)
        require(self.signature(p.project) == initial and p.undo_stack.index() == index, 'draft changed data')
        self.reveal(c.apply_button)
        self.shot('04-speed-setup')
        self.log('speed_draft', preview=c.preview.text(), rate=c.rate.text(), follow=c.follow.isChecked(),
                 curves=[c.curve_mode.itemData(i) for i in range(c.curve_mode.count())],
                 tempo=lib._name, abi=lib.tb_tempo_abi())
        self.click(c.apply_button)
        self.wait(lambda: p.undo_stack.index() == index + 1, 'apply speed', 7)
        self.settle(420)
        actual = self.signature(p.project)
        require(actual['video'][0][2] == [[0, 20000, 0, 10000]], 'V1 not retimed')
        require(len(actual['audio']) == 2 and all(a[4][0][1:] == [0, 20000, 0, 10000]
                for a in actual['audio']), 'audio intervals not retimed')
        clip = p.project.video_tracks[0].clips[0]
        pitch = clip.effects.get('playbackPitchV1') or {}
        require(clip.playback_rate == 2 and pitch.get('cents') == -225, 'speed/pitch')
        self.log('retime', state=actual, pitch=pitch)
        self.shot('05-speed')
        self.roundtrip(initial, actual, index, '2x speed and custom pitch')
        require(not p.project.video_tracks[0].clips[0].effects.get('playbackPitchV1'), 'residual pitch')

    def layout(self):
        from PySide6.QtCore import QPoint
        from twobyteasr.studio.project_canvas import canvas_size
        p = self.p
        old = json.dumps(p.project.studio_state.get('portrait_canvas'), sort_keys=True)
        index = p.undo_stack.index()
        b = p.canvas_layout_button
        self.reveal(b)
        require(p.host_select_action in b.menu().actions() and p.host_select_action.isEnabled())
        self.seek(2000)
        def picker():
            p.host_select_action.trigger()
            self.wait(lambda: p.host_picker is not None and p.host_picker.isVisible(), 'host picker', 8)
            self.settle()
            return p.host_picker
        first = picker()
        self.test.keyClick(first, self.qt.Key_Escape)
        self.wait(lambda: not getattr(p, 'host_picker', None) or not p.host_picker.isVisible(), 'cancel picker', 5)
        require(index == p.undo_stack.index(), 'cancel changed layout')
        host = picker()
        area = host.area()
        def pt(x, y):
            return QPoint(round(area.left()+x*area.width()), round(area.top()+y*area.height()))
        start = pt(.736, .072)
        end = pt(.97, .373)
        self.test.mousePress(host, self.qt.LeftButton, self.qt.NoModifier, start)
        self.test.mouseMove(host, end, 60)
        self.test.mouseRelease(host, self.qt.LeftButton, self.qt.NoModifier, end)
        self.settle(160)
        require(host.box and host.confirm.isVisible(), 'no host selection')
        self.shot('06-host')
        self.click(host.confirm)
        self.wait(lambda: index + 1 == p.undo_stack.index(), 'apply portrait', 5)
        self.settle(580)
        state = p.project.studio_state.get('portrait_canvas')
        size = list(canvas_size(p.project))
        self.log('layout', canvas=state, size=size)
        require(state and size[0]*16 == size[1]*9 and 'dual' in json.dumps(state), 'portrait geometry')
        self.shot('07-dual')
        expected = json.dumps(state, sort_keys=True)
        self.key(self.qt.Key_Z, self.qt.ControlModifier)
        self.settle(300)
        require(p.undo_stack.index() == index and json.dumps(p.project.studio_state.get('portrait_canvas'),
                sort_keys=True) == old, 'undo portrait')
        self.key(self.qt.Key_Y, self.qt.ControlModifier)
        self.settle(300)
        require(p.undo_stack.index() == index + 1 and json.dumps(p.project.studio_state['portrait_canvas'],
                sort_keys=True) == expected, 'redo portrait')
        saved = self.save()
        require(json.dumps(saved.studio_state['portrait_canvas'], sort_keys=True) == expected, 'lost portrait')

    def check_captions(self):
        p = self.p
        state = self.signature(p.project)
        index = p.undo_stack.index()
        p.context_drawer.setCurrentIndex(1)
        self.settle(420)
        panel = p.caption_check
        self.reveal(panel.button)
        self.click(panel.button)
        self.wait(lambda: panel.report is not None, 'captions checked', 60)
        self.log('style', description=panel.summary.text(), total=panel.report.total, checked=panel.report.checked,
                 unseen=panel.report.unseen, problems=[[r.id, r.kinds] for r in panel.report.problems])
        require(panel.report.checked == panel.report.total == len(p.project.cues), 'incomplete check')
        self.shot('08-styles')
        require(p.undo_stack.index() == index and self.signature(p.project) == state, 'the check must not edit')
        self.key(self.qt.Key_0, self.qt.ControlModifier | self.qt.AltModifier)
        self.settle(420)

    def tools(self):
        self.open_case()
        self.wait(lambda: self.p.video.controller.observed_property('video-frame-info'), 'view', 10)
        self.change_speed()
        self.check_captions()
        self.layout()

    def speech(self):
        """Activate the built-in fast pairing, confirm the offline disclosure and process both streams' film."""
        from PySide6.QtCore import QMimeData, QPointF, QUrl
        from PySide6.QtGui import QDragEnterEvent, QDropEvent
        from PySide6.QtWidgets import QAbstractButton
        from twobyteasr.recognition.recognition_choices import run_disclosure
        from twobyteasr.runtime_paths import get_runtime_paths
        from twobyteasr.local_models.model_workshop import installed_model_keys
        from twobyteasr.subtitle_rules.listen_candidates import build
        from twobyteasr.projects.studio_project import load_project
        from twobyteasr.system.runtime_registry import resolve_runtime_python
        w, q = self.w, self.qt
        w._ensure_recognition_page()
        self.settle(1550)
        self.shot('01-recognition')
        app = Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False) else Path(__file__).parent
        root = get_runtime_paths()
        model = Path(root.model_root)
        python = Path(resolve_runtime_python('main'))
        self.log('runtime', model_root=model, main=python, detected=sorted(installed_model_keys(root.install_root)))
        require(model.resolve().is_relative_to(self.out), 'wrong offline model root')
        require(python.is_absolute() and python.is_file(), 'no Python runtime')
        if getattr(sys, 'frozen', False):
            require(python.resolve().is_relative_to(self.out), 'external interpreter')
        def visible(name):
            return next((v for v in self.app.allWidgets() if type(v).__name__ == name and v.isVisible()), None)
        def choose(title):
            return next(v for v in w.findChildren(QAbstractButton) if v.isVisible() and title in v.text())
        self.click(choose('搭配本'))
        self.wait(lambda: visible('PairingBook'), 'pairings')
        book = visible('PairingBook')
        self.click(book.guide_link)
        self.wait(lambda: visible('GuidePanel'), 'pairing guide')
        panel = visible('GuidePanel')
        self.click(panel.buttons['fast'])
        self.settle(430)
        self.shot('02-fast-pairing', book.window())
        if panel.apply.isEnabled():
            self.click(panel.apply)
            self.settle(400)
        self.click(book.close_button)
        self.settle(600)
        cfg = w.legacy.RUNTIME_SETTINGS
        disclosure = run_disclosure(cfg)
        self.log('chosen', backend=cfg['models']['primary_asr_backend'], disclosure=disclosure)
        require(cfg['models']['primary_asr_backend'] == 'paraformer' and not disclosure['uploads']
                and not disclosure['paid'] and not cfg['switches']['enable_ai_polish']
                and not cfg['switches']['use_ai_grouping'], 'requires offline speech')
        film = self.out / 'pulse.mp4'
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(film))])
        pos = w.media_frame.mapTo(w, w.media_frame.rect().center())
        self.app.sendEvent(w, QDragEnterEvent(pos, q.CopyAction, mime, q.LeftButton, q.NoModifier))
        self.app.sendEvent(w, QDropEvent(QPointF(pos), q.CopyAction, mime, q.LeftButton, q.NoModifier))
        self.settle(1900)
        self.shot('03-recognition-media')
        start = time.perf_counter()
        self.click(w.start_button)
        self.wait(lambda: visible('AudioTrackPicker'), 'choose two-track input', 16)
        picker = visible('AudioTrackPicker')
        require(len(picker.rows) == 2 and len(picker.chosen()) == 1 and
                picker.chosen()[0]['lane_id'] == picker.rows[0]['lane_id'], 'speech track only')
        self.shot('03-audio-choice')
        self.log('audio_choice', selected=picker.chosen()[0]['lane_id'], options=len(picker.rows))
        self.click(picker.start_button)
        self.wait(lambda: w._run_in_progress, 'recognition active', 20)
        self.settle(1400)
        self.shot('04-running')
        def finished():
            dialog = getattr(w, '_completion_dialog', None)
            return not w._run_in_progress and ((dialog and dialog.isVisible())
                                                or (w.open_studio_result_button.isVisible() and w.open_studio_result_button.isEnabled()))
        self.wait(finished, 'recognition completed', 218)
        elapsed = time.perf_counter()-start
        self.settle(1150)
        dlg = getattr(w, '_completion_dialog', None)
        if dlg and dlg.isVisible():
            self.shot('05-completion', dlg)
            self.click(dlg.confirm_button)
        self.wait(lambda: w.open_studio_result_button.isVisible() and w.open_studio_result_button.isEnabled(),
                  'Open in Studio', 18)
        self.shot('06-results')
        self.click(w.open_studio_result_button)
        self.wait(lambda: w.built_page('studio') is not None, 'studio', 40)
        self.p = p = w.studio_page
        self.wait(lambda: w.pages.currentWidget() is p and p.project is not None, 'speech to Studio', 50)
        path = self.project()
        self.settle(650)
        self.shot('07-transcript')
        rows = [[c.id, c.text, c.start_ms, c.end_ms, c.speaker_id] for c in p.project.cues]
        observed = ''.join(c[1] for c in rows)
        clean = lambda s: re.sub(r'[\W_]+', '', s)
        expected = ['欢迎来到兔白字幕', '我们一起检查声音和画面', '你把门带上干嘛吓死我了',
                    '哈哈原来是风', '现在开始剪辑记得保存工程']
        evidence = dict(p.project.asr_evidence)
        checks = list(build(p.project).items)
        self.log('speech_delivery', wall=elapsed, rows=rows, path=path, evidence_count=len(evidence),
                 listening_hints=len(checks), exact=clean(observed) == ''.join(expected))
        require(path.is_relative_to(self.out) and path.name != 'case.2byteproj', 'unrelated sample')
        require(clean(observed) == ''.join(expected) and len(rows) == 5, 'speech transcript mismatch')
        require(all(0 <= a < b <= 20000 and abs(a-(500+i*4000)) < 550
                    for i, (_, _, a, b, _) in enumerate(rows)), 'caption clock')
        require(evidence and all(z['caption_arbitration'].get('paraformer_pause') for z in evidence.values()))
        require(any(i['reason']['code'] == 'cif_recheck' for i in checks), 'missing review trace')
        saved = self.save()
        require(self.signature(saved) == self.signature(p.project) == self.signature(load_project(path)),
                'recognition round trip')

    def clipboard(self):
        """Exercise the visible editor with an isolated, deterministic MIME clipboard."""
        from PySide6.QtCore import QMimeData
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtWidgets import QApplication
        from unittest.mock import patch
        from twobyteasr.studio import caption_clipboard
        class Board:
            def __init__(self):
                self.busy = False
                self.value = QMimeData()
                self.sequence = 1
                self.refusals = 0
            def setMimeData(self, mime, *args):
                if self.busy:
                    self.refusals += 1
                    return
                self.value = mime
                self.sequence += 1
            def data(self):
                return self.value
            def mimeData(self, *args):
                return self.value
            def text(self, *args):
                return self.value.text()
            def setText(self, text, *args):
                mime = QMimeData()
                mime.setText(text)
                self.setMimeData(mime)
            def ownsClipboard(self):
                return False
            def GetClipboardSequenceNumber(self):
                return self.sequence
            def OpenClipboard(self, _owner):
                return not self.busy
            def CloseClipboard(self):
                return True
        board = Board()
        self.log('clipboard_source', mode='in-memory stand-in, real Qt timeline actions and key events',
                 system_clipboard_not_tested=True)
        # Stay private even if the window exits with an outstanding delayed offer.
        for guard in (patch.object(QGuiApplication, 'clipboard', return_value=board),
                      patch.object(QApplication, 'clipboard', return_value=board),
                      patch.object(caption_clipboard, '_user32', return_value=board)):
            guard.start()
        self._copy_checks(board)

    def _copy_checks(self, board):
        from PySide6.QtCore import QEvent, QPoint, QPointF
        from PySide6.QtGui import QMouseEvent
        from twobyteasr.studio.caption_clipboard import MIME
        p, t, q = self.p, self.p.timeline, self.qt
        self.open_case()
        self.frame('03-copied-project')
        t.set_visible_window(0, 16000)
        t.snap_enabled = False
        self.settle(260)
        index = p.undo_stack.index()
        before = self.signature(p.project)
        known = {c.id for c in p.project.cues}
        def fresh():
            return sorted((c for c in p.project.cues if c.id not in known), key=lambda c: c.start_ms)
        def spot(ms, track='narrator'):
            deck = t._track_layout()[0]
            require(track in deck, 'subtitle track not visible ' + track)
            pos = QPoint(round(t._time_to_x(ms)), round(deck[track].center().y()))
            require(t.visibleRegion().contains(pos), 'subtitle off screen')
            return pos
        def select():
            t.set_visible_window(0, 16000)
            self.settle(140)
            self.test.mouseClick(t, q.LeftButton, q.NoModifier, spot(1500))
            self.settle(120)
            require(set(p.selected_cue_ids()) == {'m0'}, 'wrong source cue')
        def press(k):
            widget = self.app.focusWidget() or p
            self.test.keyClick(widget, k, q.ControlModifier)
            self.app.processEvents()
        def verify_one(want, step):
            self.wait(lambda: len(fresh()) == 1, 'caption paste ' + step, 4)
            single, = fresh()
            require(single.text == '欢迎来到兔白字幕。' and single.speaker_id == 'narrator'
                    and abs(single.start_ms - want) <= 1, step)
            self.roundtrip(before, self.signature(p.project), index, step)
        def drag(start, end, release=True):
            self.test.mousePress(t, q.LeftButton, q.AltModifier, start)
            for fraction in (.3, .6, 1.):
                point = QPointF(start) + (QPointF(end)-QPointF(start))*fraction
                event = QMouseEvent(QEvent.MouseMove, point, QPointF(t.mapToGlobal(point.toPoint())),
                                    q.NoButton, q.LeftButton, q.AltModifier)
                self.app.sendEvent(t, event)
            if not release:
                press_key = self.app.focusWidget() or t
                self.test.keyClick(press_key, q.Key_Escape)
            self.test.mouseRelease(t, q.LeftButton, q.AltModifier, end)
            self.settle(180)
        select()
        press(q.Key_C)
        require(self.app.clipboard().mimeData().hasFormat(MIME), 'no caption object')
        self.test.mouseClick(t, q.LeftButton, q.NoModifier, QPoint(round(t._time_to_x(12000)), 8))
        self.settle(190)
        target = t.playhead_ms
        require(abs(12000 - target) < 90)
        press(q.Key_V)
        verify_one(target, 'ruler')
        select()
        from PySide6.QtCore import QMimeData
        board.setMimeData(QMimeData())
        board.busy = True
        try:
            press(q.Key_C)
            self.seek(12000)
            require(board.refusals > 0 and not board.mimeData().hasFormat(MIME), 'no clipboard refusal')
            press(q.Key_V)
            require(len(fresh()) == 1, 'busy clipboard lost the copied subtitle')
        finally:
            board.busy = False
        self.wait(lambda: board.mimeData().hasFormat(MIME), 'deferred publication', 6)
        self.log('deferred_offer', attempts=board.refusals, restored_mime=True)
        self.shot('04-clipboard')
        verify_one(12000, 'busy clip then typed time')
        select()
        press(q.Key_C)
        field = p.jump_spin
        field.setFocus()
        field.selectAll()
        self.test.keyClicks(field, '4')
        self.test.keyClick(field, q.Key_Return)
        self.settle(180)
        require(t.playhead_ms == 9000)
        press(q.Key_V)
        verify_one(9000, 'numbered jump')
        select()
        field = p.timecode_input
        field.setFocus()
        field.selectAll()
        self.test.keyClicks(field, 'abc')
        old = t.playhead_ms
        self.test.keyClick(field, q.Key_Return)
        require(self.app.focusWidget() is field and t.playhead_ms == old, 'invalid time moved cursor')
        self.test.keyClick(field, q.Key_Escape)
        select()
        drag(spot(1500), spot(11500, 'guest'), False)
        require(not fresh() and self.signature(p.project) == before and p.undo_stack.index() == index)
        from twobyteasr.studio.studio_track_header import button_rect
        target = t._track_layout()[0]['guest']
        lock_button = button_rect('subtitle', 'lock', target).center().toPoint()
        require(t.visibleRegion().contains(lock_button))
        self.test.mouseClick(t, q.LeftButton, q.NoModifier, lock_button)
        self.wait(lambda: 'guest' in t.locked_speakers, 'lock guest track', 3)
        locked = p.undo_stack.index()
        select()
        drag(spot(1500), spot(1500, 'guest'))
        require(not fresh() and p.undo_stack.index() == locked and self.signature(p.project) == before,
                'locked target took a copy')
        self.shot('05-locked')
        target = t._track_layout()[0]['guest']
        self.test.mouseClick(t, q.LeftButton, q.NoModifier, button_rect('subtitle', 'lock', target).center().toPoint())
        self.wait(lambda: 'guest' not in t.locked_speakers, 'unlock guest track', 3)
        index = p.undo_stack.index()
        select()
        drag(spot(1500), spot(1500, 'guest'))
        one, = fresh()
        require(one.speaker_id == 'guest' and one.start_ms == 1000 and one.end_ms == 2000, 'vertical copy')
        self.roundtrip(before, self.signature(p.project), index, 'vertical Alt')
        select()
        self.test.mouseClick(t, q.LeftButton, q.ControlModifier, spot(5400))
        self.settle()
        require(set(p.selected_cue_ids()) == {'m0', 'm2'})
        drag(spot(1500), spot(11500, 'guest'))
        copies = fresh()
        require([c.speaker_id for c in copies] == ['guest', 'guest'])
        require(copies[1].start_ms - copies[0].start_ms == 4000)
        self.shot('05-cross-track')
        after = self.signature(p.project)
        self.roundtrip(before, after, index, 'scattered Alt', True)
        self.seek(12000)
        self.settle(300)
        self.frame('06-before-save')
        saved = self.save()
        require(self.signature(saved) == after and {c.id: c.speaker_id for c in saved.cues}
                == {c.id: c.speaker_id for c in p.project.cues}, 'cross-track persistence')
        (self.out/'edit-saved.json').write_text(json.dumps(dict(project=str(Path(p.project_path).resolve()),
            project_id=saved.project_id, signature=after, speakers={c.id: c.speaker_id for c in saved.cues}),
            ensure_ascii=False), 'utf8')
        self.log('reloaded_captions', tracks=[c.speaker_id for c in saved.cues], clipboard='in-memory only')

    def mix(self):
        from twobyteasr.timeline.audio_keyframes import track_curve
        p = self.p
        self.open_case()
        require(len(p.project.audio_tracks) == 2)
        self.lane('A2', 'muted', retain=True)
        self.save()
        menu = p.audio_process_button.menu()
        menu.aboutToShow.emit()
        action = next(v for v in menu.actions() if 'BGM' in v.text())
        require(action.isEnabled())
        action.trigger()
        self.wait(lambda: getattr(p, '_vocal_mix_dialog', None) and p._vocal_mix_dialog.isVisible(), 'audio UI')
        dlg = p._vocal_mix_dialog
        if not dlg.quality_button.isChecked():
            self.click(dlg.quality_button)
        self.wait(lambda: dlg.quality.check.isVisible(), 'quality scan control')
        panel = dlg.quality
        for key, role in [('A1', 'voice'), ('A2', 'music')]:
            field = panel.setup.roles[key]
            value = field.findData(role)
            require(value >= 0)
            field.setCurrentIndex(value)
        panel.setup.values['lift'].setValue(3.)
        panel.region.setCurrentIndex(panel.region.findData('all'))
        self.settle(240)
        initial = self.signature(p.project)
        index = p.undo_stack.index()
        def points(project):
            return {t.id: repr(track_curve(project, t.id, 'duck')) for t in project.audio_tracks}
        old = points(p.project)
        self.shot('04-mix', dlg)
        self.click(panel.check)
        self.wait(lambda: dlg.job is None, 'audio scan', 54)
        self.settle(500)
        self.log('mix_report', text=dlg.status.text(), meter=panel.meter.text(),
                 lanes=panel.setup.selection(), risks=panel.model.rowCount(), title=panel.count.text())
        require(panel.report is not None and panel.report.measured.integrated is not None,
                'no local mix measurement ' + dlg.status.text())
        self.wait(lambda: panel.proposal is not None and panel.apply.isEnabled(), 'no manual plan', 6)
        self.shot('05-report', dlg)
        require(p.undo_stack.index() == index and self.signature(p.project) == initial
                and points(p.project) == old, 'analysis wrote changes')
        self.log('mix_plan', region=panel.proposal.region, roles=panel.setup.selection(),
                 lanes=list(panel.proposal.curves))
        require(panel.proposal.curves, 'no proposed mix')
        self.click(panel.apply)
        self.wait(lambda: index + 1 == p.undo_stack.index(), 'single mix command', 5)
        new = points(p.project)
        require(new != old, 'mix unchanged')
        self.settle()
        self.shot('06-applied', dlg)
        self.click(panel.revert)
        self.wait(lambda: p.undo_stack.index() == index and points(p.project) == old, 'undo mix', 4)
        self.settle()
        self.click(panel.revert)
        self.wait(lambda: p.undo_stack.index() == index + 1 and points(p.project) == new, 'redo mix', 4)
        dlg.reject()
        self.settle(250)
        stored = self.save()
        require(points(stored) == new, 'lost mix in persistent project')
        self.log('mix_committed', changed=[n for n in new if new[n] != old[n]])

    def grouping(self):
        import subtitle_core as core
        from types import SimpleNamespace
        from unittest.mock import patch
        from twobyteasr.acceptance.grouping_contract_audit import run_offline
        from twobyteasr.providers.asr_provider_snapshot import resolve_provider_snapshot
        from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
        from twobyteasr.subtitle_rules import grouping
        from twobyteasr.subtitle_rules.grouping_contract import validate_grouping_result
        seen = []
        delegate = grouping.call_grouping_api
        def observed(*args, **kwargs):
            from twobyteasr.subtitle_rules.segmentation_profiles import current_profile
            profile = current_profile()
            answer = delegate(*args, **kwargs)
            seen.append(dict(language=profile.code, strategy=profile.strategy, origin=answer.origin,
                             data=answer.data_validated, approved=answer.validated, text=[s.text for s in answer]))
            return answer
        from twobyteasr.subtitle_rules.language_rules import language_scope
        with language_scope('zh'), patch.object(grouping, 'call_grouping_api', observed):
            checks = run_offline()
        self.log('raw_check', calls=seen)
        self.log('offline_grouping', checks=checks['checks'], source=checks['provenance'])
        self.grouping_integrity = checks['passed']
        text = '先看左边，再看右边'
        rows = [core.SpeechSegment(1, 0, 2, text, .9,
                [core.WordUnit(i*.2, (i+1)*.2, char, .9)
                 for i, char in enumerate('先看左边再看右边')], speaker='S01')]
        snapshot = resolve_provider_snapshot({'models': {'ai_service': 'custom', 'provider_profiles': {
            'custom': {'base_url': 'http://127.0.0.1:1/v1', 'model': 'offline-fixture'}}}})
        calls = []
        def respond(*args, **kwargs):
            calls.append(kwargs.get('stage'))
            return json.dumps({'lines': ['先看左边，', '再看右边']}, ensure_ascii=False)
        with language_scope('zh'), activate_runtime_context(RuntimeContext(task_language='zh'), legacy=core), \
                patch.object(grouping, 'provider_for_stage', return_value=SimpleNamespace(complete=respond)), \
                patch.object(grouping, 'SECOND_PASS_GROUP_VALIDATION', False):
            result = grouping.call_grouping_api(rows, provider_snapshot=snapshot, _packed=True)
        pieces = [v.text for v in result]
        self.log('accepted_grouping', split=pieces, validated=result.validated, origin=result.origin,
                 calls=calls, external_requests=0, transport='fixed synthetic response')
        require(result.validated and len(calls) == 1 and validate_grouping_result(rows, result)
                and pieces == ['先看左边，', '再看右边'], 'valid boundaries not accepted')

    def translate(self):
        from unittest.mock import patch
        from twobyteasr.caption_design.studio_ai import GLOBAL_PROVIDER_REGISTRY
        from twobyteasr.providers import network_policy
        self.open_case()
        p = self.p
        old = self.signature(p.project)
        texts = ['Welcome to the subtitle editor.', 'Let us check the sound and image.',
                 'Why close the door? You scared me!', 'It was just the wind.',
                 'Start editing now and remember to save the project.']
        expected = {c.id: text for c, text in zip(p.project.cues, texts)}
        require(len(expected) == 5 and not p.project.generation_metadata.get('translations'))
        base = 'http://127.0.0.1:18000/v1'
        settings = {'models': {'polish_provider': 'custom', 'polish_base_url': base,
                               'polish_model': 'fixture', 'polish_api_key': 'fixture'}}
        calls, stage = [], ['error']
        class Response:
            def __init__(self, ids):
                self.ids = ids
                self.status_code = 400 if stage[0] == 'error' else 200
                self.headers = {'Content-Type': 'application/json'}
                self.text = json.dumps(self.json(), ensure_ascii=False)
                self.closed = False
            def close(self):
                self.closed = True
            def iter_content(self, chunk_size):
                raw = self.text.encode('utf8')
                for pos in range(0, len(raw), chunk_size):
                    if not self.closed:
                        yield raw[pos:pos+chunk_size]
            def raise_for_status(self):
                if self.status_code == 400:
                    raise RuntimeError(self.text)
            def json(self):
                if self.status_code == 400:
                    return {'error': {'code': 'bad_input', 'message': 'Invalid synthetic input'}}
                answer = {'items': [{'id': i, 'translation': expected[i]} for i in self.ids]}
                return {'choices': [{'message': {'content': json.dumps(answer)}, 'finish_reason': 'stop'}],
                        'usage': {'prompt_tokens': 55, 'completion_tokens': 42, 'total_tokens': 97}}
        def reply(url, **kwargs):
            require(url == base+'/chat/completions' and kwargs['json']['model'] == 'fixture', 'unexpected destination')
            body = json.loads(kwargs['json']['messages'][-1]['content'])
            ids = body.get('output_ids') or [a['id'] for a in body['lines'] if a['translate']]
            require(ids and set(ids).issubset(expected) and len(calls) < 14)
            calls.append((stage[0], list(ids)))
            time.sleep(.1)
            if stage[0] == 'uncertain':
                raise TimeoutError('synthetic lost transport response after dispatch')
            return Response(ids)
        with patch.object(GLOBAL_PROVIDER_REGISTRY, 'settings', return_value=settings), \
                patch.object(network_policy, 'post', reply):
            p._open_translation_dialog(scope='all', target='en')
            self.wait(lambda: p._translation_dialog and p._translation_dialog.isVisible(), 'translation')
            dialog = p._translation_dialog
            self.settle(450)
            self.log('translation_view', ready=dialog.start_button.isEnabled(), text=dialog.status.text(),
                     target=dialog._target(), engine=dialog.service.text())
            require(dialog._target() == 'en' and dialog.start_button.isEnabled(), 'translation gate')
            self.shot('04-translation', dialog)
            phases = ('uncertain','held') if self.phase == 'held' else ('error', 'valid')
            for mode in phases:
                stage[0] = mode
                count = len(calls)
                self.click(dialog.start_button)
                self.wait(lambda: dialog._thread is None and dialog._result is not None,
                          'complete translation batch ' + mode, 32)
                self.settle(320)
                result = dialog._result
                self.log('translation_response', phase=mode, sent=calls[count:], translated=len(result.translations),
                         failed=len(result.failed), message=dialog.status.text(), external_requests=0,
                         transport='synthetic HTTP response at the provider adapter')
                self.shot('05-translation-' + mode, dialog)
                require(self.signature(p.project) == old, 'source overwritten')
                if mode == 'held':
                    require(len(calls) == count and result.failed and not result.translations, 'unknown delivery sent again')
                    require('核对' in dialog.status.text(), 'missing actionable delivery explanation')
                else:
                    require(len(calls) > count, 'provider adapter never received expected request')
                if mode in ('error','uncertain','held'):
                    require(len(result.failed) == 5 and not result.translations, 'failure silently accepted')
                else:
                    require(len(result.translations) == 5 and not result.failed, 'retry incomplete')
            dialog.close()
            self.settle(480)
        saved = self.save()
        from twobyteasr.subtitle_rules.subtitle_translation import read_records
        records = read_records(saved)
        if self.phase == 'held':
            require(self.signature(saved) == old and not any(d.get('text') for d in records.values()), 'unconfirmed text persisted')
            require(len(calls) == 1, 'repeated provider attempt after a lost reply')
            self.log('uncertain_delivery_held', sent_once=len(calls), no_automatic_replay=True)
            return
        require(len(records) == 5 and all(records[cid]['text'] == text for cid, text in expected.items()),
                'translations not persisted')
        require(self.signature(saved) == old, 'originals after save')
        self.log('translation_saved', source_preserved=True, entries=len(records))

    def ai(self):
        self.grouping()
        self.translate()
        require(self.grouping_integrity, 'malformed response protection did not meet all original checks')

    def formats(self):
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QFileDialog
        from twobyteasr.exports.srt_codec import parse_srt
        from twobyteasr.exports.studio_subtitle_export import SUPPORTED_SUBTITLE_FORMATS
        self.open_case()
        p = self.p
        dst = self.result / 'subtitle-files'
        dst.mkdir()
        wanted = {'srt', 'ass', 'jianying', 'vtt', 'txt', 'json', 'bcc', 'fcpxml'}
        require(wanted.issubset(SUPPORTED_SUBTITLE_FORMATS))
        answer = []
        self.allowed_dialog = 'SubtitleExportDialog'
        timer = QTimer(self.w)
        until = time.perf_counter()+14
        def perform():
            dlg = self.app.activeModalWidget()
            if dlg is None or type(dlg).__name__ != self.allowed_dialog:
                return
            if not hasattr(dlg, 'export_button') and time.perf_counter() < until:
                return
            timer.stop()
            try:
                self.settle(180)
                for name, box in dlg.format_checks.items():
                    if (name in wanted) != box.isChecked():
                        self.reveal(box)
                        self.click(box)
                require(set(dlg._selected_formats()) == wanted, 'format selection incomplete')
                old = QFileDialog.getExistingDirectory
                QFileDialog.getExistingDirectory = lambda *a, **kw: str(dst)
                try:
                    self.click(dlg.destination_modes['custom'])
                finally:
                    QFileDialog.getExistingDirectory = old
                require(dlg.selected_destination()[0].resolve() == dst, 'export escaped')
                self.settle()
                self.shot('04-selected', dlg)
                self.click(dlg.export_button)
                self.wait(lambda: getattr(dlg, '_subtitle_task', None) is None, 'subtitle generator', 49)
                self.settle(380)
                self.log('artifacts', output=[(r.format, r.path, r.cue_count) for r in dlg.artifacts],
                         message=dlg.warning.text()[:480], done=dlg.done_title.text())
                require(dlg.done_button.isVisible() and {r.format for r in dlg.artifacts} == wanted,
                        'not all eight formats published')
                self.shot('05-delivery', dlg)
                files = {}
                for artifact in dlg.artifacts:
                    path = Path(artifact.path)
                    require(path.resolve() == path and path.is_relative_to(dst) and path.is_file(), 'artifact')
                    data = path.read_bytes()
                    require(len(data) and artifact.cue_count == 5, 'unexpected export size')
                    files[artifact.format] = [str(path), hashlib.sha256(data).hexdigest(), len(data)]
                    text = data.decode('utf-8-sig')
                    if artifact.format == 'srt':
                        rows, err = parse_srt(text)
                        require(not err and len(rows) == 5)
                        require([(r.start_ms, r.end_ms) for r in rows]
                                == [(r.start_ms, r.end_ms) for r in p.project.cues], 'SRT timing')
                    elif artifact.format == 'ass':
                        require(len([s for s in text.splitlines() if s.startswith('Dialogue:')]) == 5, 'ASS')
                    elif artifact.format == 'jianying':
                        require(len(json.loads(text).get('tracks', [])) >= 1, 'draft tracks')
                self.log('exports_decoded', files=files)
                answer.append(True)
                self.click(dlg.done_button)
            except Exception:
                answer.append(traceback.format_exc()[-1300:])
                self.shot('dialog-failure', dlg)
                dlg.reject()
        timer.timeout.connect(perform)
        timer.start(120)
        try:
            self.click(p.studio_export_button)
        finally:
            timer.stop()
            self.allowed_dialog = None
        require(answer == [True], str(answer))


    def proof(self):
        """Exercise the independent proofreader's own command lifetime and ordinary application shutdown."""
        import gc
        from twobyteasr.projects.studio_project import load_project
        w = self.w
        paths = [self.out / n for n in ('case.2byteproj', 'ruler-2x.2byteproj')]
        require(all(p.is_file() and p.resolve() == p for p in paths))
        ids = [load_project(p).project_id for p in paths]
        require(len(set(ids)) == 2, 'independent synthetic projects')
        def texts(value):
            return [c.text for c in value.cues]
        baseline = [texts(load_project(p)) for p in paths]
        untouched = hashlib.sha256(paths[1].read_bytes()).hexdigest()
        def open_at(i):
            project = load_project(paths[i])
            require(project.project_id == ids[i])
            w._show_glossary_proofread(str(paths[i]), project)
            page = w.glossary_proofread_page
            self.wait(lambda: page.isVisible() and not page.checks_running()
                      and page._live_project()[0] is project and bool(page._by_id), 'review ready', 20)
            require(page._standalone is not None, 'standalone review')
            return page
        page = open_at(0)
        self.shot('01-before-review')
        gc.collect(0)
        base_index = page._standalone.session.undo_stack.index()
        target = baseline[0].copy()
        for i in range(3):
            row = next(k for k, v in page._by_id.items() if v['target'].cue_id == 'm%d' % i
                       and v['target'].layer == 'original')
            page._edit(row)
            self.wait(lambda: page.list.editor.isVisible(), 'proofread editor', 4)
            page.list.editor.setText('听校样本 %d' % i)
            self.test.keyClick(page.list.editor, self.qt.Key_Return)
            self.settle(80)
            target[i] = '听校样本 %d' % i
            require(texts(page._live_project()[0]) == target, 'wrong proofread row')
        require(page._standalone.session.undo_stack.index() == base_index + 3)
        page._undo()
        target[2] = baseline[0][2]
        require(texts(page._live_project()[0]) == target)
        self.shot('02-undo')
        self.log('review_switch_begin', before=baseline[0], expected=target)
        page = open_at(1)
        freed = gc.collect()
        self.settle(300)
        require(texts(page._live_project()[0]) == baseline[1], 'edit crossed project')
        require(texts(load_project(paths[0])) == target, 'first document not saved')
        require(hashlib.sha256(paths[1].read_bytes()).hexdigest() == untouched, 'second file changed')
        self.shot('03-other-project')
        self.log('review_reclaimed', collected=freed, separate=True, second_sha256=untouched)
        page = open_at(0)
        gc.collect()
        self.settle(370)
        require(texts(page._live_project()[0]) == target, 'reopen lost edit')
        require(texts(load_project(paths[1])) == baseline[1])
        self.shot('04-reviewed')
        self.log('review_edit_reopened', data=target, correct_project=ids[0])

    def search(self):
        from twobyteasr.studio.tool_panel_pages import show_tool_panel
        from twobyteasr.timeline.studio_edit_sequence import sequence_of
        self.open_case()
        page = self.p
        self.seek(2000)
        show_tool_panel(page, 'media')
        self.settle(360)
        assets = page.media_pool_panel
        self.reveal(assets.find_recordings)
        self.click(assets.find_recordings)
        self.wait(lambda: getattr(page, '_recording_search', None) and page._recording_search.isVisible(),
                  'recording search')
        dialog = page._recording_search
        panel = dialog.panel
        self.settle()
        selected = [Path(dialog.scope.item(i).data(self.qt.UserRole)).resolve() for i in range(dialog.scope.count())
                    if dialog.scope.item(i).checkState() == self.qt.Checked]
        require(selected == [self.out / 'case.2byteproj'], 'unowned source selected')
        self.click(dialog.use)
        self.wait(lambda: panel.future is None and panel.ready, 'index', 25)
        panel.query.setText('吓死我了')
        self.click(panel.go)
        self.wait(lambda: panel.future is None, 'search')
        self.settle(270)
        self.log('search', query=panel.query.text(), count=len(panel.hits),
                 status=panel.status.text(), sources=selected)
        require(panel.hits, 'no recording found')
        first = panel.hits[0]
        require(Path(first.recording.path).resolve() == self.out/'pulse.mp4' and first.start <= 8500
                and first.end >= 11550 and any('吓死我了' in x.text for x in first.evidence), first.reason)
        self.shot('04-search', dialog)
        index = page.undo_stack.index()
        self.click(panel.add)
        self.wait(lambda: bool(sequence_of(page.project).clip_candidates), 'candidate transfer')
        dialog.close()
        self.settle(280)
        candidates = sequence_of(page.project).clip_candidates
        require(len(candidates) == 1 and candidates[0].status == 'accepted'
                and candidates[0].clip_range == (first.start, first.end))
        self.key(self.qt.Key_Z, self.qt.ControlModifier)
        self.settle(250)
        require(page.undo_stack.index() == index and not sequence_of(page.project).clip_candidates)
        self.key(self.qt.Key_Y, self.qt.ControlModifier)
        self.settle(250)
        require(page.undo_stack.index() == index+1 and len(sequence_of(page.project).clip_candidates) == 1)
        self.log('source_hit', start=first.start, end=first.end, evidence=first.reason)
        self.shot('05-search-adopted')
        fresh = self.save()
        require(sequence_of(fresh).clip_candidates[0].clip_range == (first.start, first.end))

    def highlight(self):
        from PySide6.QtWidgets import QToolButton
        from twobyteasr.timeline.studio_edit_sequence import sequence_of
        p = self.p
        p._open_clip_assistant()
        self.wait(lambda: getattr(p, 'highlight_panel', None) and p.highlight_panel.isVisible(), 'assistant')
        h = p.highlight_panel
        self.settle(460)
        self.click(h.clips_tab_button)
        self.settle(360)
        ix = h.mode.findData('local')
        require(ix >= 0, 'no local analysis')
        h.mode.setCurrentIndex(ix)
        h.min_box.setValue(8)
        h.max_box.setValue(17)
        h.count_box.setValue(2)
        self.settle(180)
        require(h.mode.currentData() == 'local')
        self.shot('04-local-highlight')
        def analyze(limit):
            h.max_box.setValue(limit)
            request = []
            on_request = request.append
            h.analyze_requested.connect(on_request)
            try:
                self.click(h.analyze_button)
                self.wait(lambda: request and not h._analyzing, 'local analysis', 50)
            finally:
                h.analyze_requested.disconnect(on_request)
            self.settle(650)
            meta = p.project.studio_state.get('highlight_analysis', {})
            self.log('recommendations', count=h.results.count(), status=h.status.text(),
                     mode=h.mode.currentData(), limit=h.max_box.value(), candidate_count=meta.get('candidates'),
                     local_count=meta.get('local_count'), signals=meta.get('signal_summary'), 
                     feedback=meta.get('llm_error'))
            require(len(request) == 1 and request[0]['mode'] == 'local' and request[0]['max_seconds']==limit)
        analyze(17)
        if not h.results.count():
            self.shot('04-short-limit')
            analyze(30)
        require(h.results.count(), h.status.text() or 'no publishable short film')
        candidates = sequence_of(p.project).clip_candidates
        c = next(c for c in candidates if c.clip_range)
        require(c.clip_reason and 0 <= c.clip_range[0] < c.clip_range[1] <= 20000)
        self.log('local_highlight', reason=c.clip_reason, span=c.clip_range, width=h.width())
        self.shot('05-analysis')
        card = h.results.itemWidget(h.results.item(0))
        index = p.undo_stack.index()
        self.click(card.accept_button)
        self.wait(lambda: h.output_bin_ranges, 'candidate acceptance')
        before = list(h.output_bin_ranges)
        self.shot('06-candidates')
        require(p.undo_stack.index() == index+1)
        self.key(self.qt.Key_Z, self.qt.ControlModifier)
        self.wait(lambda: not h.output_bin_ranges, 'undo selection')
        self.key(self.qt.Key_Y, self.qt.ControlModifier)
        self.wait(lambda: h.output_bin_ranges == before, 'redo selection')
        self.save()
        self.settle(330)
        create = next(b for b in h.findChildren(QToolButton) if b.text() == '成片＋' and b.isVisible())
        self.reveal(create)
        self.click(create)
        self.wait(lambda: p.export_workspace and p.export_workspace.isVisible()
                  and getattr(p.export_workspace, 'outputs_panel', None), 'multi-output panel', 22)
        panel = p.export_workspace.outputs_panel
        self.settle(500)
        require(panel.isVisible() and len(panel.book.ids) == 1)
        settings = panel.book.settings(panel.book.active)
        require((settings['start'], settings['end']) == tuple(before[0][1]), 'wrong selection')
        self.log('film_start', intervals=before, parameters=settings)
        self.shot('07-output')
        return panel

    def queue(self):
        import av
        self.open_case()
        panel = self.highlight()
        book = panel.book
        self.allowed_dialog = 'FilmChapters'
        self.click(panel.buttons['章节与封面'])
        self.wait(lambda: getattr(panel, 'chapter_dialog', None) and panel.chapter_dialog.isVisible(),
                  'chapters')
        organizer = panel.chapter_dialog
        self.settle(260)
        text = organizer.text.toPlainText()
        self.log('chapters', text=text[:260])
        require(text and '00:00' in text, 'Bilibili timecodes')
        self.shot('08-chapters', organizer)
        self.click(organizer.close_button)
        self.allowed_dialog = None
        for i in range(2):
            self.click(panel.buttons['複製'])
            self.settle(240)
        keys = list(book.ids)
        require(len(keys) == 3 and len(set(keys)) == 3, 'three distinct outputs')
        destination = Path(panel.options[1])
        require(destination.is_absolute() and destination.resolve().is_relative_to(self.out), 'private renders')
        self.shot('09-three')
        def statuses():
            return [book.receipt(k)['status'] for k in keys]
        started = time.perf_counter()
        self.click(panel.buttons['批次交付'])
        self.wait(lambda: panel.worker is not None, 'batch did not start')
        cancelled = False
        last = []
        pending = []
        while panel.worker is not None:
            state = statuses()
            if state != last:
                self.log('delivery_state', states=state, message=panel.note.text())
                last = state
            job = panel.options[2].current_job
            if not cancelled and state[0] == 'done' and state[1] == 'running' and job:
                signal = book.receipt(keys[1])['job_id']
                if signal != job:
                    if not pending:
                        self.log('awaiting_job_receipt', assigned=bool(signal), current=bool(job))
                    pending.append(True)
                else:
                    row = next((r for r in panel.options[2].queue.summaries()
                                if r['id'] == job and r['status'] == 'Rendering'), None)
                    if row and panel.options[2].current_job == job:
                        require(signal != book.receipt(keys[0])['job_id'] and keys[1] in
                                Path(row['output_path']).parent.name, 'wrong target')
                        self.click(panel.cancel_one)
                        self.log('cancel_second', job=job, target=keys[1], receipt=signal,
                                 prior_waits=len(pending), state=row['status'])
                        cancelled = True
            if time.perf_counter()-started > 190:
                self.click(panel.cancel)
                self.wait(lambda: panel.worker is None, 'batch stop', 21)
                raise TimeoutError('batch')
            self.settle(18 if state[1] == 'running' and not cancelled else 55)
        prior = [book.receipt(k) for k in keys]
        self.log('after_cancel', states=statuses(), receipts=prior, message=panel.note.text())
        self.shot('10-second-cancelled')
        require(cancelled and statuses() == ['done', 'cancelled', 'done'], panel.note.text())
        def fileid(r):
            path = Path(r['output'])
            require(path.resolve() == path and path.is_relative_to(self.out))
            return (str(path), path.stat().st_mtime_ns, hashlib.sha256(path.read_bytes()).hexdigest())
        keep = {i: fileid(prior[i]) for i in (0,2)}
        panel.films.setCurrentRow(1)
        self.settle(220)
        require(book.active == keys[1], 'selected retry')
        self.click(panel.buttons['重试此片'])
        self.wait(lambda: panel.worker is None, 'individual retry', 84)
        self.settle(350)
        records = [book.receipt(k) for k in keys]
        self.log('retried', receipts=records, seconds=time.perf_counter()-started)
        require(statuses() == ['done']*3 and len({r['output'] for r in records}) == 3, 'delivery failed')
        require({i:fileid(records[i]) for i in (0,2)} == keep and
                all(records[i]['attempts'] == prior[i]['attempts'] for i in (0,2)), 'repeated completed jobs')
        require(records[1]['attempts'] == prior[1]['attempts']+1)
        for i, receipt in enumerate(records):
            path, _, digest = fileid(receipt)
            with av.open(path) as video:
                require(video.streams.audio and video.streams.video)
                pts = [f.pts for f in video.decode(video=0)]
                require(len(pts) > 20 and all(b > a for a,b in zip(pts, pts[1:])), 'frame order')
            with av.open(path) as audio:
                count = sum(f.samples for f in audio.decode(audio=0))
                require(count > 8000, 'empty deliverable')
            self.log('output', output_id=keys[i], path=path, sha256=digest, frames=len(pts), samples=count)
        self.shot('11-retried')
        self.click(panel.return_button)
        self.p.export_workspace._back()
        self.settle(360)
        self.save()

    def held(self):
        self.translate()

    def movie(self, label, incremental=True):
        p = self.p
        self.click(p.studio_render_button)
        self.wait(lambda: p.export_workspace is not None and p.export_workspace.isVisible(),
                  'export workspace', 22)
        w = p.export_workspace
        self.wait(lambda: w._preflight is None or w._preflight.ready or w._preflight.error,
                  'renderer preflight', 40)
        require(w._preflight is None or w._preflight.ready, 'renderer rejected')
        def select(field, value):
            ix = field.findData(value)
            require(ix >= 0, 'missing export option: ' + value)
            field.setCurrentIndex(ix)
        output = self.result / 'renders'
        output.mkdir(exist_ok=True)
        select(w.delivery_mode, 'full')
        select(w.extension, 'mp4')
        select(w.audio, 'aac')
        target_rate = next(i for i in range(w.fps.count()) if float(w.fps.itemData(i) or 0) == 30.)
        w.fps.setCurrentIndex(target_rate)
        self.wait(lambda: w.encoder.findData('libx264') >= 0, 'x264 encoder', 18)
        select(w.encoder, 'libx264')
        select(w.encoder_preset, 'balanced')
        w.burn_captions.setChecked(True)
        w.incremental.setChecked(incremental)
        w.gop.setValue(60)
        w.directory.setText(str(output))
        w.filename.setText(label)
        for field in (w.filename_prefix, w.filename_suffix):
            field.lineEdit().clear()
        self.settle(550)
        self.wait(lambda: w.export_button.isEnabled(), 'authorize export', 18)
        target = Path(w.export_target().full_path)
        require(target == output / (label+'.mp4') and not target.exists(), 'unexpected output')
        settings = w._render_settings(commit=False)
        require(settings.incremental == incremental and settings.encoder == 'libx264' and
                settings.codec == 'h264' and w.burn_captions.isChecked())
        done, errors = [], []
        w.render_succeeded.connect(lambda dest: done.append(str(dest)))
        w.render_failed.connect(lambda message: errors.append(str(message)))
        self.log('export_config', name=label, mode=w.delivery_mode.currentData(),
                 encoder=settings.encoder, preset=settings.preset, gop=settings.gop,
                 quality=settings.quality, fps=settings.fps, path=target, incremental=incremental)
        self.shot(label+'-settings')
        start = time.perf_counter()
        frames = []
        def delivered():
            view = w.render_preview
            if view.isVisible() and not view.pixmap().isNull():
                key = int(view.pixmap().cacheKey())
                if not frames or frames[-1][0] != key:
                    frame = view.pixmap()
                    frames.append((key, w.render_preview_time.text(), frame.width(), frame.height()))
                    if len(frames) == 1:
                        require(frame.save(str(self.result / (label+'-processed.png'))))
                        self.shot(label+'-progress')
            return done or errors
        self.click(w.export_button)
        self.wait(delivered, 'export ' + label, 135)
        elapsed = time.perf_counter()-start
        require(not errors and done == [str(target)] and target.is_file(), 'export failed: '+str(errors)[:433])
        self.settle(380)
        self.shot(label+'-complete')
        job = w._last_job
        require(job is not None)
        metadata = job.completion_metadata or {}
        report = metadata.get('delta') or {}
        self.log('export_finished', output=target, wall_s=elapsed, bytes=target.stat().st_size,
                 sha256=hashlib.sha256(target.read_bytes()).hexdigest(), label=label, delta=report,
                 meta_keys=sorted(metadata.keys()), result=settings.encoder, received=frames,
                 warnings=metadata.get('completion_warnings', ()))
        if incremental and label != '02-delta':
            require(frames and min(frames[0][2:]) > 0, 'no visible processed frame')
            require(not any('export_preview' in str(t) for t in metadata.get('completion_warnings', ())),
                    'preview processing failed')
        require(Path(metadata.get('output_path', '')).resolve() == target, 'wrong completion receipt')
        if incremental:
            from twobyteasr.exports.export_checkpoints import segment_root
            self.segment_path = segment_root(job)
        p._close_export_workspace()
        self.wait(lambda: p.export_workspace is None or not p.export_workspace.isVisible(), 'return to timeline')
        self.settle(420)
        return target, report

    def incremental(self):
        p = self.p
        self.open_case()
        first, a = self.movie('01-baseline')
        require(a.get('encoded') and not a.get('reused'), 'first export not incremental')
        old = self.signature(p.project)
        cue = p.project.cues[2]
        p.select_cue(cue.id)
        p.cue_controller.set_text(cue.id, '門後是誰？')
        self.wait(lambda: p.project.cues[2].text == '門後是誰？', 'single cue edit')
        changed = self.signature(p.project)
        require([i for i,(x,y) in enumerate(zip(old['cues'],changed['cues'])) if x != y] == [2])
        self.save()
        second, b = self.movie('02-delta')
        require(b.get('encoded') and b.get('reused'), 'missing selective reuse')
        require(sorted(a['encoded']) == sorted(b['encoded'] + b['reused']), 'changed output partition')
        require(b['audio'] == '复用音轨', 'unchanged audio should be reused')
        cache = self.segment_path
        # Retain the isolated fixture cache as evidence. Never move a general cache or an existing user asset.
        retained = self.result / 'preserved-02-cache'
        require(cache.is_absolute() and cache.resolve() == cache and cache.is_relative_to(self.out)
                and cache.parent.name == 'export-segments-v1' and cache.parent.parent.name == 'cache'
                and re.fullmatch(r'[a-f0-9]{64}', cache.name) and (cache / 'index.json').is_file())
        require(retained.resolve() == retained and retained.is_relative_to(self.out) and not retained.exists())
        entries = list(cache.rglob('*'))
        require(entries and all(x.resolve() == x and (x.is_dir() or (x.is_file() and x.stat().st_nlink == 1))
                                for x in entries), 'refuse links or nonregular media')
        manifest = {str(x.relative_to(cache)):hashlib.sha256(x.read_bytes()).hexdigest()
                    for x in entries if x.is_file()}
        cache.rename(retained)
        require(not cache.exists() and all(hashlib.sha256((retained / name).read_bytes()).hexdigest() == h
                                           for name, h in manifest.items()), 'retention')
        self.log('independent_rebuild', preserved=retained, digests=manifest)
        full, c = self.movie('03-check')
        require(c.get('encoded') and not c.get('reused') and sorted(c['encoded']) == sorted(a['encoded'])
                and c['audio'] == a['audio'], 'reference relied on cached segments')
        self.log('localized_export', changed_id=cue.id, outputs=[first, second, full], cold=a, partial=b, full=c)

    def work(self):
        self.preview_failures = []
        if self.phase == 'proof':
            self.proof()
            return
        if self.phase == 'speech':
            self.speech()
            return
        self.hub()
        self.p._set_volume(0)
        self.p.audio_engine.set_output_suppressed(True)
        if self.phase == 'library':
            self.library()
        elif self.phase == 'edit':
            self.edit()
        elif self.phase == 'reopen':
            self.reopen()
        elif self.phase == 'batch':
            self.batch()
        elif self.phase == 'tools':
            self.tools()
        elif self.phase == 'clipboard':
            self.clipboard()
        elif self.phase == 'mix':
            self.mix()
        elif self.phase == 'ai':
            self.ai()
        elif self.phase == 'formats':
            self.formats()
        elif self.phase == 'search':
            self.search()
        elif self.phase == 'queue':
            self.queue()
        elif self.phase == 'held':
            self.held()
        elif self.phase == 'incremental':
            self.incremental()
        else:
            raise ValueError('No fixed scenario for ' + self.phase)


def start(window, output):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QDialog, QMessageBox
    session = Session(window, output)
    dialogs = []
    def monitor():
        widget = QApplication.activeModalWidget()
        if not isinstance(widget, QDialog) or not widget.isVisible() or widget in dialogs:
            return
        if type(widget).__name__ == getattr(session, 'allowed_dialog', None):
            return
        if session.phase == 'speech' and type(widget).__name__ in ('PairingBook', 'GuidePanel', 'CompletionDialog'):
            return
        expected = getattr(session, 'expect_modal', None)
        if expected and time.perf_counter() < expected[1] and expected[0] in widget.windowTitle():
            return
        dialogs.append(widget)
        session.log('unexpected_modal', title=widget.windowTitle(), kind=type(widget).__name__,
                    text=widget.text()[:380] if isinstance(widget, QMessageBox) else '')
        widget.grab().save(str(session.result / ('modal-%d.png' % len(dialogs))))
        widget.reject()
    timer = QTimer(window)
    timer.timeout.connect(monitor)
    timer.start(400)
    ok = False
    try:
        session.work()
        require(not dialogs, 'unexpected modal during operation')
        require(not session.preview_failures, 'ASS update failed: ' + str(session.preview_failures))
        session.log('preview_checked', errors=0)
        ok = True
    except Exception:
        session.log('failure', detail=traceback.format_exc()[-2500:])
        if session.phase in ('held','ai'):
            dialog = getattr(getattr(session, 'p', None), '_translation_dialog', None)
            if dialog is not None and getattr(dialog, '_thread', None) is None:
                dialog.close()
                session.settle(150)
                if session.p.project and not session.p.undo_stack.isClean():
                    try:
                        session.save()
                    except Exception:
                        session.log('failed_fixture_cleanup', error=traceback.format_exc()[-500:])
        if window.isVisible():
            try:
                session.shot('failed')
            except Exception:
                session.log('capture_failed', detail=traceback.format_exc()[-550:])
    finally:
        if not ok and session.phase == 'queue':
            workspace = getattr(session.p, 'export_workspace', None)
            panel = getattr(workspace, 'outputs_panel', None)
            if panel is not None:
                try:
                    if panel.worker is not None:
                        session.log('failed_session_drain', pending=True)
                        session.wait(lambda: panel.worker is None, 'drain failed batch', 82)
                    panel.return_button.click()
                    workspace._back()
                    session.settle(450)
                except Exception:
                    session.log('failed_session_drain_error', detail=traceback.format_exc()[-550:])
        timer.stop()
        session.log('close_requested', passed=ok)
        window.result_exit_code = 0 if ok else 2
        window.close()

