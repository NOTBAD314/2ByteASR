"""The 代码片段 card of the 视频 page: the words, numbers and colours of a clip that was drawn from code (2026-12-23).

A changed value waits until the person stops typing, is drawn on a worker thread (seconds), and then becomes one undo
step. Until then, and when the drawing fails, the project and the old picture stay as they are; the reason stands in
the card. A page that came with somebody's project is shown and not run: its values are grey until 「允许在这台电脑上修改」
(``code_trust``). 「改源代码」 opens the page in the person's own editor; every save there is drawn like a changed value.
A page that could not be drawn stays in its file until the person gives it up: the program never writes over it.
"""
from __future__ import annotations

import hashlib
import logging
import os
import sys
import threading
from fractions import Fraction
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QComboBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from ..i18n import bind_text, tr
from ..playback import code_store
from ..timeline import code_clips as cc
from ..timeline.studio_clip_edit import video_track_locked
from . import code_trust
from .studio_widgets import ScrubDoubleSpinBox

WAIT_MS = 600                    # after the last key
CHANGED, SOURCE_CHANGED = '改代码片段', '改代码片段的源代码'
HELD = '画好了，还没有放上去：放上去以后，刚才撤销的步骤就不能再重做。'
_log = logging.getLogger(__name__)


class _Job:
    """One drawing for one clip. ``asset_id``: what the clip showed when it began; ``step``: where the undo list stood."""

    def __init__(self, project, clip, record, params, source, step, *, new_page=False):
        self.project, self.clip_id, self.asset_id = project, clip.id, clip.asset_id
        self.record, self.params, self.source, self.step, self.new_page = record, params, source, step, new_page
        self.stop, self.percent = threading.Event(), 0


def open_in_editor(path) -> None:
    """A page as text, never as a page: a browser would run it."""
    from ..system.processes import popen_hidden_subprocess
    command = ['notepad.exe', str(path)] if sys.platform == 'win32' else ['open', '-t', str(path)] if sys.platform == 'darwin' else ['xdg-open', str(path)]
    popen_hidden_subprocess(command, purpose='page editor', visible_console=False)


class _Number(ScrubDoubleSpinBox):
    """A number as somebody writes it: 36, 1.25. Its decimals never change while a person is typing."""

    def __init__(self, low, high, value):
        super().__init__()
        whole = all(float(item) == int(item) for item in (low, high, value))
        self.setDecimals(3)
        self.setRange(low, high)
        self.setSingleStep(1 if high - low > (1 if whole else 5) else .1)

    def textFromValue(self, value):
        text = super().textFromValue(value)
        point = self.locale().decimalPoint()
        return text.rstrip('0').rstrip(point) if point in text else text


class CodeClipCard(QObject):
    told = Signal(object, str, object)              # job, 'progress' | 'done' | 'failed', what

    def __init__(self, page, layout):
        super().__init__(page)
        from ..design.soft_widgets import FoldCard, soft_label
        self.page, self._filling = page, False
        self._jobs, self._typed, self._wrong = {}, {}, {}        # clip id -> its drawing, values not in the project yet, reason
        self._pages = {}                                         # clip id -> the page the person wrote that is not drawn yet
        self._base = {}                                          # clip id -> the values in its file when the card last had them
        self._project = None                                     # what all these belong to
        self._shown = None                                       # (clip id, fields): what the rows were made for
        self._may = (None, False, False)                         # page, known here, allowed here
        self._editing = {}                                       # file open in the person's editor -> (clip id, its text)
        self.rows = {}
        self.card = FoldCard('代码片段', expanded=True)
        self.card.setObjectName('videoCodeCard')
        self.card.summary.setTextFormat(Qt.TextFormat.PlainText)
        body = self.card.body_layout
        self.fields = QVBoxLayout()
        self.fields.setContentsMargins(0, 0, 0, 0)
        self.fields.setSpacing(8)
        body.addLayout(self.fields)
        self.note = soft_label('')
        self.note.setObjectName('softMeta')
        self.note.setTextFormat(Qt.TextFormat.PlainText)         # a page's own error stands in it
        body.addWidget(self.note)
        self.allow = self._button('允许在这台电脑上修改', '这段动画是别人写的代码。允许以后，改字时会在一个不能联网、读不到文件的浏览器里运行它',
                                  self._allow, 'primary')
        self.again = self._button('重新画', '按现在的字和数字再画一次', self._draw_again, 'primary')
        self.back = self._button('放弃这次修改', '回到片段现在显示的字和数字', self._forget_typed)
        body.addWidget(self.allow)
        tools = QHBoxLayout()
        tools.setContentsMargins(0, 0, 0, 0)
        tools.setSpacing(8)
        self.source = self._button('改源代码', '用记事本打开这段动画的代码，存盘就重画', self._edit_source)
        self.plain = self._button('变成普通视频', '以后当成一般视频，不能再在这里改字（可以撤销）', self._flatten)
        for button in (self.again, self.back, self.source, self.plain):
            tools.addWidget(button, 1)
        body.addLayout(tools)
        layout.insertWidget(0, self.card)
        self.card.hide()
        self._timer = QTimer(self, singleShot=True, interval=WAIT_MS)
        self._timer.timeout.connect(self._draw)
        self._watcher = QFileSystemWatcher(self)
        self._watch_epoch = 0
        self._watcher.fileChanged.connect(self._queue_saved)
        self.told.connect(self._arrived)
        getattr(page.undo_stack, 'inspectorIndexChanged', page.undo_stack.indexChanged).connect(self.refresh)
        self.destroyed.connect(lambda _o=None, jobs=self._jobs: [job.stop.set() for job in jobs.values()])

    @staticmethod
    def _button(text, tip, action, role='ghost'):
        button = QPushButton()
        button.setObjectName('studioButton')
        button.setProperty('softRole', role)
        button.setProperty('softSize', 'sm')
        button.setProperty('flexibleWidth', True)
        bind_text(button, text)
        bind_text(button, tip, property='toolTip')
        button.clicked.connect(lambda _c=False: action())
        return button

    # ---- what is selected
    def _target(self):
        """(clip, record, locked) of the selected clip, or (None, None, True)."""
        project = self.page.project
        track, clip = self.page._selected_video_clip() if project is not None else (None, None)
        record = cc.record_of(project, clip.asset_id) if clip is not None else None
        return (None, None, True) if record is None else (clip, record, video_track_locked(project, track))

    def _permission(self, sha):
        if self._may[0] != sha:
            self._may = sha, code_store.read_source(sha) is not None, code_trust.allowed(sha)
        return self._may[1:]

    def _queue_saved(self, path):
        epoch = self._watch_epoch
        # Reopening a copy can reuse both the clip id and the editor path.
        QTimer.singleShot(300, self, lambda: self._saved(path) if epoch == self._watch_epoch else None)

    def retire_project(self):
        """End only this inspector's bindings, without touching editor files."""
        self._watch_epoch += 1
        self._timer.stop()
        for clip_id in tuple(self._jobs):
            self._stop(clip_id)
        paths = self._watcher.files()
        if paths:
            self._watcher.removePaths(paths)
        self._project = self._shown = None
        for held in (self._typed, self._wrong, self._pages, self._editing, self._base):
            held.clear()

    def refresh(self, *_args):
        if getattr(self.page, "_close_requested", False):
            return
        project = self.page.project
        if self._project is not project:
            if self._project is not None:
                self.retire_project()
            self._project = project
        clip, record, locked = self._target()
        self.card.setVisible(record is not None)
        if record is None:
            self._shown = None
            return
        if self._shown != (clip.id, record['fields']):           # not for another value: somebody may be typing in a row
            self._shown = clip.id, record['fields']
            self._build(record)
        known, allowed = self._permission(record['source'])
        usable = known and allowed and not locked
        self._fill({**record['params'], **self._typed.get(clip.id, {})}, usable)
        job, wrong = self._jobs.get(clip.id), self._wrong.get(clip.id)
        missing = not Path(self._asset(clip).canonical_source).is_file()
        text = (tr('正在画… {percent}%', percent=job.percent) if job is not None else wrong if wrong else
                tr('这段动画的源代码不在这台电脑上，只能看，不能改。') if not known else
                tr('这段动画来自别人的工程。画面照常显示；要改字，得先让这台电脑运行它的代码。') if not allowed else
                tr('轨道已锁定，请先解锁') if locked else tr('画面文件不在了，可以重新画。') if missing else
                '' if record['fields'] else tr('这段动画没有可以直接改的字。'))
        self.note.setText(text)
        self.note.setVisible(bool(text))
        self.allow.setVisible(known and not allowed)
        bind_text(self.again, '放上去' if wrong == tr(HELD) else '重新画')
        self.again.setVisible(usable and job is None and (missing or bool(wrong)))
        self.back.setVisible(usable and job is None and bool(wrong))
        self.source.setVisible(usable and (not wrong or clip.id in self._pages))
        self.plain.setVisible(not wrong)
        self.plain.setEnabled(not locked and job is None)
        self.card.set_summary('{name}', name=record['name'])

    def _asset(self, clip):
        return next(asset for asset in self.page.project.media_pool if asset.asset_id == clip.asset_id)

    # ---- the rows
    def _build(self, record):
        while self.fields.count():
            widget = self.fields.takeAt(0).widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
        self.rows = {}
        for field in record['fields']:
            holder = QWidget()
            row = QHBoxLayout(holder)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(8)
            label = QLabel()
            label.setTextFormat(Qt.TextFormat.PlainText)         # the page's own words, not translated, never markup
            label.setText(field['label'])
            label.setObjectName('softLabel')
            label.setMinimumWidth(72)
            row.addWidget(label)
            control = getattr(self, '_' + field['type'])(field, record['params'][field['key']])
            control.setAccessibleName(field['label'])
            control.setProperty('codeField', field['key'])
            row.addWidget(control, 0 if field['type'] == 'colour' else 1)
            if field['type'] == 'colour':
                row.addStretch(1)
            self.fields.addWidget(holder)
            self.rows[field['key']] = field, control

    def _text(self, field, _value):
        edit = QLineEdit()
        edit.setMaxLength(min(cc.MAX_TEXT, int(field.get('max', cc.MAX_TEXT))))
        edit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        edit.textEdited.connect(lambda text: self._change(field['key'], text))
        return edit

    def _number(self, field, value):
        spin = _Number(field.get('min', -1e9), field.get('max', 1e9), value)
        spin.valueChanged.connect(lambda value: self._change(field['key'], int(value) if value == int(value) else value))
        return spin

    def _colour(self, field, _value):
        from .shape_card_widgets import SwatchButton
        swatch = SwatchButton(None, '点开换一种颜色')
        swatch.clicked.connect(lambda _c=False: self._pick(field, swatch))
        return swatch

    def _choice(self, field, _value):
        from ..design.soft_widgets import flexible_combo
        combo = flexible_combo(QComboBox())
        for item in field['choices']:
            combo.addItem(item, item)
        combo.activated.connect(lambda _i: self._change(field['key'], combo.currentData()))
        return combo

    def _pick(self, field, swatch):
        from ..caption_style.studio_fill_editors import pick_colour
        shown = self._shown
        chosen = pick_colour(self.page, QColor(swatch.colour), field['label'])
        if chosen is not None and self._shown == shown:          # the same clip is still selected
            swatch.set_colour(chosen.name(), True)
            self._change(field['key'], chosen.name())

    def _fill(self, values, usable):
        self._filling = True
        try:
            for key, (field, control) in self.rows.items():
                value = values.get(key)
                control.setEnabled(usable)
                if field['type'] == 'text' and control.text() != value:
                    control.setText(str(value))
                elif field['type'] == 'number' and control.value() != round(value, control.decimals()):
                    control.setValue(value)
                elif field['type'] == 'colour':
                    control.set_colour(value, True)
                elif field['type'] == 'choice':
                    control.setCurrentIndex(control.findData(value))
        finally:
            self._filling = False

    # ---- a changed value
    def _change(self, key, value):
        clip, _record, _locked = self._target()
        if self._filling or clip is None:
            return
        self._typed.setdefault(clip.id, {})[key] = value
        self._timer.start()

    def _forget_typed(self):
        clip, _record, _locked = self._target()
        if clip is not None:
            for held in (self._typed, self._wrong, self._pages):
                held.pop(clip.id, None)
            self.refresh()

    def _draw(self):
        """Every clip with typed values: the person may have gone on to the next one while the timer ran."""
        for clip_id in list(self._typed):
            clip = next((clip for track in self.page.project.video_tracks for clip in track.clips if clip.id == clip_id), None) \
                if self.page.project is not None else None
            record = cc.record_of(self.page.project, clip.asset_id) if clip is not None else None
            if record is None:
                self._typed.pop(clip_id)
                continue
            running = self._jobs.get(clip_id)
            params = {**record['params'], **self._typed[clip_id]}
            if running is not None and running.params == params:
                continue
            if params == record['params'] and Path(self._asset(clip).canonical_source).is_file():
                self._stop(clip_id)                              # typed back to what it was
                self._typed.pop(clip_id)
                self._wrong.pop(clip_id, None)
                continue
            self._start(clip, record, params)
        self.refresh()

    def _draw_again(self):
        clip, record, _locked = self._target()
        if clip is not None:
            if clip.id in self._pages:
                self._start_page(clip, record, self._pages[clip.id])
            else:
                self._start(clip, record, {**record['params'], **self._typed.get(clip.id, {})})
            self.refresh()

    def _stop(self, clip_id):
        job = self._jobs.pop(clip_id, None)
        if job is not None:
            job.stop.set()

    def _start(self, clip, record, params, source=None):
        """``source``: a page the person wrote just now; else the record's own, if this computer may run it."""
        self._stop(clip.id)
        self._wrong.pop(clip.id, None)
        text = source if source is not None else code_store.read_source(record['source']) if code_trust.allowed(record['source']) else None
        if text is None:
            return
        try:
            params = cc.check_params(record['fields'], params)
        except ValueError as error:
            self._wrong[clip.id] = str(error)
            return
        job = self._jobs[clip.id] = _Job(self.page.project, clip, record, params, text, self._step(), new_page=source is not None)
        threading.Thread(target=self._work, args=(job,), name='code-clip', daemon=True).start()

    def _step(self):
        """Where the undo list stands. After steps back, a new one would end what can be done again."""
        stack = self.page.undo_stack
        return stack.index(), stack.canRedo()

    def _work(self, job):
        """On the worker thread."""
        from ..exports import code_render
        from ..rendering.page_browser import BrowserMissing

        def progress(done, count):
            percent = done * 100 // count
            if percent >= job.percent + 5:
                job.percent = percent
                self.told.emit(job, 'progress', percent)
        record = job.record
        try:
            made = code_render.render(job.source, job.params, width=record['width'], height=record['height'], fps=Fraction(record['fps']),
                                      duration_ms=record['duration_ms'], folder=code_store.library(), cancelled=job.stop.is_set, progress=progress)
            sha = code_store.keep_source(job.source)
            if job.new_page:
                code_trust.allow(sha, 'made here')
            made['scaled'] = (record['render'] or {}).get('scaled')
            answer = 'done', (cc.record_for(record['name'], sha, job.params, record['fields'], made), made)
        except code_render.Cancelled:
            return
        except (code_render.PageFailed, BrowserMissing) as error:
            answer = 'failed', str(error)
        except RuntimeError:                                     # the window closed under it
            return
        except Exception as error:  # noqa: BLE001 - told in the card
            _log.exception('代码片段没有画出来')
            answer = 'failed', tr('没有画出来：{reason}', reason=f'{type(error).__name__}: {error}'[:200])
        try:
            self.told.emit(job, *answer)
        except RuntimeError:
            pass

    def _arrived(self, job, kind, what):
        if self._jobs.get(job.clip_id) is not job or job.stop.is_set() or self.page.project is not job.project:
            return                                               # typed again, or another project
        if kind == 'done' and QApplication.mouseButtons() != Qt.MouseButton.NoButton:
            QTimer.singleShot(200, self, lambda: self._arrived(job, kind, what))       # not under a drag on the timeline
            return
        if kind != 'progress':
            self._jobs.pop(job.clip_id)
        if kind == 'failed':
            self._wrong[job.clip_id] = what
        elif kind == 'done':
            from ..rendering.page_frames import values_in
            why = self._not_now(job)
            if why:
                self._wrong[job.clip_id] = why                   # the film is drawn: putting it in is a click
            else:
                typed = self._typed.get(job.clip_id, {})
                if all(job.params.get(key) == value for key, value in typed.items()):
                    self._typed.pop(job.clip_id, None)
                if self._pages.get(job.clip_id) == job.source:
                    self._pages.pop(job.clip_id)
                    self._base[job.clip_id] = values_in(job.source)
                self._take(job, *what)
        self.refresh()

    def _not_now(self, job) -> str:
        """Why a finished drawing waits for the person: they locked the track, or went back some steps meanwhile."""
        track = next((track for track in job.project.video_tracks if any(clip.id == job.clip_id for clip in track.clips)), None)
        if track is not None and video_track_locked(job.project, track):
            return tr('轨道已锁定，请先解锁')
        return tr(HELD) if self._step()[1] and self._step() != job.step else ''

    def _take(self, job, record, made):
        from ..timeline.studio_media_commands import media_graph_command
        project = self.page.project
        clip = next((clip for track in project.video_tracks for clip in track.clips if clip.id == job.clip_id), None)
        if clip is None or clip.asset_id != job.asset_id:
            return                                               # deleted, undone or changed by the AI meanwhile
        self.page.undo_stack.push(media_graph_command(project, SOURCE_CHANGED if job.new_page else CHANGED,
                                                      lambda working: cc.replace(working, job.clip_id, record, made['path'])))

    # ---- the buttons
    def _allow(self):
        _clip, record, _locked = self._target()
        if record is not None:
            code_trust.allow(record['source'], 'person')
            self._may = (None, False, False)
            self.refresh()

    def _flatten(self):
        from ..timeline.studio_media_commands import media_graph_command
        clip, record, locked = self._target()
        if record is not None and not locked:
            self._stop(clip.id)
            self._typed.pop(clip.id, None)
            self._pages.pop(clip.id, None)
            self.page.undo_stack.push(media_graph_command(self.page.project, '变成普通视频', lambda working: cc.flatten(working, clip.id)))

    def _edit_source(self):
        from ..rendering.page_frames import values_in, with_values
        clip, record, _locked = self._target()
        if record is None or not code_trust.allowed(record['source']):
            return
        folder = code_store.library() / 'edit'
        folder.mkdir(parents=True, exist_ok=True)
        # The id comes from the project file, which can come from anybody: it never becomes a path.
        path = folder / (hashlib.sha256(clip.id.encode('utf-8', 'replace')).hexdigest()[:16] + '.html')
        text = self._pages.get(clip.id)
        if text is None or not path.is_file():
            if text is None:
                text = with_values(code_store.read_source(record['source']), record['params'], indent=1)
                self._base[clip.id] = values_in(text)
            if path.is_file() and path.read_text('utf-8', 'replace') != text:
                os.replace(path, path.with_suffix('.last.html'))          # what stood there last, if it is missed
            path.write_text(text, encoding='utf-8', newline='\n')
            self._editing[str(path)] = clip.id, text
        self._watcher.addPath(str(path))
        open_in_editor(path)

    def _saved(self, path):
        """The person's editor wrote the page."""
        clip_id, before = self._editing.get(path, (None, None))
        if clip_id is None or self.page.project is None:
            return
        self._watcher.addPath(path)                              # an editor that writes a new file ends the watch
        try:
            text = Path(path).read_text(encoding='utf-8-sig').replace('\r\n', '\n')
        except (OSError, UnicodeDecodeError):
            return
        clip = next((clip for track in self.page.project.video_tracks for clip in track.clips if clip.id == clip_id), None)
        record = cc.record_of(self.page.project, clip.asset_id) if clip is not None else None
        if record is None or text == before:
            return
        self._editing[path] = clip_id, text
        self._pages[clip_id] = text
        self._start_page(clip, record, text)
        self.refresh()

    def _start_page(self, clip, record, text):
        """Draw the page the person wrote. A value they did not touch there is the one the card has now."""
        from ..exports import code_render
        from ..rendering.page_frames import PageFailed, values_in
        typed = self._typed.get(clip.id, {})
        try:
            params = cc.carried(self._base.get(clip.id, {}), {**record['params'], **typed}, values_in(text))
        except PageFailed as error:
            self._stop(clip.id)
            self._wrong[clip.id] = str(error)
            return
        left = {key: value for key, value in typed.items() if params.get(key) == value}
        if left:
            self._typed[clip.id] = left
        else:
            self._typed.pop(clip.id, None)
        if code_render.sha_of(text) == record['source'] and params == record['params']:       # back to what is there
            self._stop(clip.id)
            self._wrong.pop(clip.id, None)
            self._pages.pop(clip.id, None)
            return
        self._start(clip, dict(record, fields=[field for field in record['fields'] if field['key'] in params]), params, source=text)
