"""「持续时间」 in the right-click menu of a picture on the timeline (2026-12-23, user: a cut-out one frame long
could not be made longer).

Only for what is held for as long as its clip is (``held_pictures``: photos, stickers, GIFs, freeze frames,
cut-outs and the layers the program draws). Each entry is one trim of the clip, one undo step.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout

from ..design.studio_theme import _active_theme
from ..i18n import tr
from ..projects.project_range import clock_text, parse_clock
from ..timeline.still_length import LONGEST_STILL_MS, default_still_ms, next_stop, reaching, room

SHORTEST_MS = 34                      # one frame at 30 a second
QUICK_SECONDS = (3, 5, 10, 30, 60)


def seconds_text(ms) -> str:
    return f'{int(ms) / 1000:.3f}'.rstrip('0').rstrip('.')


def _located(project, track_id, clip_id):
    track = next((track for track in project.video_tracks if track.id == track_id), None)
    return track, next((clip for clip in track.clips if clip.id == clip_id), None) if track else None


def placed_text(project, track_id, clip_id) -> str:
    """What the user is told once a still has been laid down."""
    track, clip = _located(project, track_id, clip_id)
    return str(tr('已抠为透明静态图片，放在 {track}，长 {seconds} 秒。拖左右边缘可以改长短，右键「持续时间」可以填准确的秒数。',
                  track=track.id, seconds=seconds_text(clip.timeline_out_ms - clip.timeline_in_ms)))


class TimeDialog(QDialog):
    """One time to type: a length (``5``, ``1:30``) or a place on the timeline (``00:01:30.500``).

    ``check(ms)`` is '' when the time can be used, else the reason, which is shown while typing."""

    def __init__(self, parent, title, text, check, *, note='', quick=()):
        super().__init__(parent)
        self.setObjectName('clipTimeDialog')
        self.setWindowTitle(title)
        self.check, self.note, self.value = check, note, None
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        self.field = QLineEdit(text)
        self.field.setObjectName('clipTimeField')
        self.field.setAccessibleName(title)
        self.field.selectAll()
        layout.addWidget(self.field)
        self.quick = []
        if quick:
            row = QHBoxLayout()
            row.setSpacing(6)
            for seconds in quick:
                button = QPushButton(str(tr('{seconds} 秒', seconds=seconds)))
                button.setAutoDefault(False)
                button.clicked.connect(lambda _=False, seconds=seconds: self._choose(seconds))
                row.addWidget(button)
                self.quick.append(button)
            layout.addLayout(row)
        self.hint = QLabel()
        self.hint.setObjectName('clipTimeHint')
        self.hint.setWordWrap(True)
        self.hint.setTextFormat(Qt.TextFormat.PlainText)
        self.hint.setStyleSheet(f'color: {_active_theme(None).text_secondary}; background: transparent;')
        layout.addWidget(self.hint)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText(str(tr('确定')))
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(str(tr('取消')))
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.field.textChanged.connect(self._read)
        self.setMinimumWidth(380)
        self._read()

    def _choose(self, seconds):
        self.field.setText(str(seconds))
        self.field.setFocus()
        self.field.selectAll()

    def _read(self, *_):
        try:
            value = parse_clock(self.field.text())
            reason = self.check(value)
        except ValueError:
            value, reason = None, str(tr('填秒数，或 分:秒、时:分:秒，例如 5、1:30、0:01:30.5'))
        self.value = None if reason else value
        self.hint.setText(reason or self.note)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(self.value is not None)

    def accept(self):
        self._read()
        if self.value is not None:
            super().accept()


def set_span(page, track_id, clip_id, start, end) -> bool:
    """Trim the clip to ``start``–``end`` as one undo step; what stands in the way is said on the picture."""
    if page._commit_clip_edit(track_id, 'trim', clip_id=clip_id, start=int(start), end=int(end)):
        page._show_studio_hint(str(tr('持续时间已改为 {seconds} 秒', seconds=seconds_text(end - start))))
        return True
    page._show_studio_hint(page.save_state.text())
    return False


def _longest(track, clip):
    after = room(track, clip)[1]
    return LONGEST_STILL_MS if after is None else min(LONGEST_STILL_MS, after - clip.timeline_in_ms)


def length_dialog(page, track, clip) -> TimeDialog:
    longest = _longest(track, clip)
    limited = longest < LONGEST_STILL_MS

    def check(ms):
        if ms < SHORTEST_MS:
            return str(tr('最短 {seconds} 秒', seconds=seconds_text(SHORTEST_MS)))
        if ms > longest:
            return str(tr('后面还有片段，最长 {seconds} 秒', seconds=seconds_text(longest)) if limited
                       else tr('最长 1 小时'))
        return ''
    note = str(tr('从片段开头算起。后面还有片段，最长 {seconds} 秒', seconds=seconds_text(longest)) if limited
               else tr('从片段开头算起，可以写 5、1:30 或 0:01:30.5'))
    return TimeDialog(page, str(tr('设置持续时间')), seconds_text(clip.timeline_out_ms - clip.timeline_in_ms), check,
                      note=note, quick=[s for s in QUICK_SECONDS if s * 1000 <= longest])


def _in_the_way(track, clip, span) -> str:
    """Why the clip cannot take ``span`` on its lane, or ''."""
    before, after = room(track, clip)
    if span[0] < before or after is not None and span[1] > after:
        return str(tr('那里已经有别的片段'))
    if span[1] - span[0] > LONGEST_STILL_MS:
        return str(tr('最长 1 小时'))
    return ''


def place_dialog(page, track, clip) -> TimeDialog:
    def check(ms):
        span = reaching(clip, ms)
        if span is None:
            return str(tr('这个时间已经在片段里面'))
        return _in_the_way(track, clip, span)
    note = str(tr('片段现在是 {start} 到 {end}。写它后面的时间，结尾拉到那里；写前面的时间，开头拉到那里。',
                  start=clock_text(clip.timeline_in_ms), end=clock_text(clip.timeline_out_ms)))
    head = int(page.timeline.playhead_ms)
    default = head if reaching(clip, head) else clip.timeline_out_ms + 1000
    return TimeDialog(page, str(tr('延长到指定位置')), clock_text(default), check, note=note)


def run(page, kind, track_id, clip_id) -> bool:
    """``kind``: 'set', 'playhead', 'place', 'next' or 'default'."""
    track, clip = _located(page.project, track_id, clip_id) if page.project is not None else (None, None)
    if clip is None:
        return False
    if kind in ('set', 'place'):
        dialog = length_dialog(page, track, clip) if kind == 'set' else place_dialog(page, track, clip)
        project = page.project
        accepted, value = dialog.exec() == QDialog.DialogCode.Accepted, dialog.value
        dialog.deleteLater()
        if not accepted or value is None or page.project is not project:
            return False
        track, clip = _located(project, track_id, clip_id)
        if clip is None:
            return False
        span = (clip.timeline_in_ms, clip.timeline_in_ms + value) if kind == 'set' else reaching(clip, value)
    elif kind == 'playhead':
        span = reaching(clip, int(page.timeline.playhead_ms))
    elif kind == 'next':
        stop = next_stop(page.project, track, clip)
        span = None if stop is None else (clip.timeline_in_ms, stop)
    else:
        span = clip.timeline_in_ms, clip.timeline_in_ms + default_still_ms()
    if span is None or span == (clip.timeline_in_ms, clip.timeline_out_ms):
        return False
    return set_span(page, track_id, clip_id, *span)


def add_menu(page, menu, track, clip):
    """The submenu, for a picture that is held; nothing for a film clip, whose length is its film's."""
    from ..timeline.held_pictures import held
    from ..timeline.studio_clip_edit import video_track_locked
    asset = next((asset for asset in page.project.media_pool if asset.asset_id == clip.asset_id), None)
    if asset is None or not held(asset):
        return None
    sub = menu.addMenu(str(tr('持续时间（{seconds} 秒）', seconds=seconds_text(clip.timeline_out_ms - clip.timeline_in_ms))))
    free = not video_track_locked(page.project, track)
    stop = next_stop(page.project, track, clip)
    after = room(track, clip)[1]
    towards = tr('延长到下一个片段') if after is not None or stop is None else tr('延长到下面画面的下一个切点')
    if stop is not None:
        towards = f'{towards}    {clock_text(stop)}'
    head = reaching(clip, int(page.timeline.playhead_ms))
    usual = clip.timeline_in_ms, clip.timeline_in_ms + default_still_ms()
    blocked = {'playhead': _in_the_way(track, clip, head) if head else '', 'default': _in_the_way(track, clip, usual)}
    for kind, text, usable in (
            ('set', tr('设置持续时间…'), True),
            ('playhead', tr('延长到播放头'), head is not None),
            ('place', tr('延长到指定位置…'), True),
            ('next', towards, stop is not None),
            ('default', tr('恢复默认时长（{seconds} 秒）', seconds=seconds_text(default_still_ms())),
             clip.timeline_out_ms != usual[1])):
        if kind == 'default':
            sub.addSeparator()
        action = sub.addAction(str(text))
        action.setData(kind)
        reason = blocked.get(kind, '') if usable else ''
        action.setToolTip(reason)
        action.setEnabled(free and usable and not reason)
        action.triggered.connect(lambda _=False, kind=kind: run(page, kind, track.id, clip.id))
    sub.setToolTipsVisible(True)
    return sub
