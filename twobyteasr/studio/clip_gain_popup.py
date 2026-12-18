"""G: the volume of the chosen clip, beside that clip (2026-12-16, user: 「单独调整选中的 dB，而不是整条音轨」).

It is heard and drawn while the fader moves. Enter, G again or a click elsewhere keeps the value as one
undo step, Esc puts the sound back. Several clips with different volumes are moved together by the same
number of dB. Without a chosen clip G opens the track mixer, as before.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from ..i18n import bind_text, tr
from ..timeline.clip_gain import chosen_sounds, clamped, clip_gains_command
from ..timeline.studio_track_gain import MAX_GAIN_DB, MIN_GAIN_DB, audio_track_locked
from .gain_control import SignedDbSpin
from .gain_fader import GainFader

WIDTH = 392


def chosen(page):
    """The sounds G works on now: the selection on the timeline."""
    timeline = page.timeline
    selection = timeline.clip_selection()
    videos = set(selection.video_ids)
    if not videos and not selection.audio_ids and getattr(timeline, 'selected_video_clip_id', ''):
        videos = {timeline.selected_video_clip_id}
    return chosen_sounds(page.project, videos, selection.audio_ids, getattr(timeline, 'selected_audio_track_id', ''))


def show_preview(page, deltas):
    """``deltas``: dB on top of what is stored, by audio clip id; empty ends the preview."""
    if deltas == (getattr(page, '_clip_gain_preview', None) or {}):
        return
    page._clip_gain_preview = dict(deltas)
    page.timeline._clip_gain_previews = dict(deltas)
    page._refresh_audio_mix_only()
    page.timeline.update()


class ClipGainPopup(QWidget):
    def __init__(self, page, sounds):
        super().__init__(page, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint)
        from ..design.studio_theme import _active_theme
        self.page, self.project, self.sounds = page, page.project, sounds
        levels = {sound.gain_db for sound in sounds}
        self.together = len(levels) > 1             # they differ: the fader says how much to add to each
        self.start = 0. if self.together else levels.pop()
        self.kept = False
        self.setObjectName('clipGainPopup')
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setFixedWidth(WIDTH)
        t = _active_theme(None)
        self.setStyleSheet(f"""
            QWidget#clipGainPopup {{ background: {t.surface_elevated}; border: 1px solid {t.border}; border-radius: 14px; }}
            QLabel {{ background: transparent; color: {t.text}; }}
            QLabel#clipGainNote {{ color: {t.text_secondary}; }}
            QPushButton {{ background: {t.surface}; color: {t.text}; border: 1px solid {t.border}; border-radius: 12px; padding: 4px 12px; }}
            QPushButton:hover {{ border-color: {t.accent}; }}
            QPushButton:focus {{ border-color: {t.focus}; }}
            QDoubleSpinBox {{ background: {t.surface}; color: {t.text}; border: 1px solid {t.border}; border-radius: 12px; padding: 4px 6px; }}
            QDoubleSpinBox:focus {{ border-color: {t.accent}; }}
            QDoubleSpinBox QLineEdit {{ padding: 0; border: none; background: transparent; color: {t.text}; }}
        """)
        body = QVBoxLayout(self)
        body.setContentsMargins(16, 12, 16, 12)
        body.setSpacing(8)
        top = QHBoxLayout()
        self.title = QLabel()
        font = self.title.font()
        font.setBold(True)
        self.title.setFont(font)
        self.note = QLabel()
        self.note.setObjectName('clipGainNote')
        top.addWidget(self.title)
        top.addWidget(self.note, 1)
        body.addLayout(top)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.fader = GainFader(self, vertical=False)
        self.fader.setObjectName('clipGainFader')
        self.spin = SignedDbSpin(self)
        self.spin.setObjectName('clipGainDb')
        self.spin.setRange(MIN_GAIN_DB, MAX_GAIN_DB)
        self.spin.setDecimals(1)
        self.spin.setSingleStep(1.)
        self.spin.setSuffix(' dB')
        self.spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.spin.setButtonSymbols(SignedDbSpin.ButtonSymbols.NoButtons)
        self.spin.setFixedWidth(92)
        row.addWidget(self.fader, 1)
        row.addWidget(self.spin)
        body.addLayout(row)
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.reset = QPushButton()
        bind_text(self.reset, '不加也不减' if self.together else '回到 0 dB')
        self.mixer = QPushButton()
        bind_text(self.mixer, '整条音轨…')
        hint = QLabel()
        hint.setObjectName('clipGainNote')
        bind_text(hint, 'Enter 确定 · Esc 取消')
        foot.addWidget(self.reset)
        foot.addWidget(self.mixer)
        foot.addStretch(1)
        foot.addWidget(hint)
        body.addLayout(foot)
        bind_text(self.title, '片段音量')
        if len(sounds) > 1:
            self.note.setText(str(tr('{count} 个片段一起加减' if self.together else '{count} 个片段', count=len(sounds))))
        else:
            self.note.setText(self.fontMetrics().elidedText(self._name(), Qt.TextElideMode.ElideMiddle, WIDTH - 130))
        for control in (self.fader, self.spin):
            control.blockSignals(True)
            control.setValue(self.start)
            control.blockSignals(False)
        self.fader.valueChanged.connect(lambda value: self._set(value, self.spin))
        self.spin.valueChanged.connect(lambda value: self._set(value, self.fader))
        self.reset.clicked.connect(lambda: self.spin.setValue(0.))
        self.mixer.clicked.connect(self._track)
        for control in (self.fader, self.spin, self.reset, self.mixer):
            control.installEventFilter(self)

    def _name(self):
        sound = self.sounds[0]
        clip = next((clip for track in self.project.audio_tracks if track.id == sound.track_id
                     for clip in track.clips if clip.id == sound.clip_id), None)
        asset = next((asset for asset in self.project.media_pool if clip is not None and asset.asset_id == clip.asset_id), None)
        return f'{sound.track_id} · {asset.display_name}' if asset is not None else sound.track_id

    def wanted(self):
        """(track, clip) → dB as the fader stands."""
        value = self.spin.value()
        return {(sound.track_id, sound.clip_id): clamped(sound.gain_db + value if self.together else value)
                for sound in self.sounds}

    def _set(self, value, other):
        other.blockSignals(True)
        other.setValue(value)
        other.blockSignals(False)
        wanted = self.wanted()
        show_preview(self.page, {sound.clip_id: wanted[sound.track_id, sound.clip_id] - sound.gain_db for sound in self.sounds
                                 if wanted[sound.track_id, sound.clip_id] != sound.gain_db})

    def _track(self):
        lane = self.sounds[0].track_id
        page = self.page
        self.close()
        page._show_track_gain(lane)

    def _ends(self, watched, event):
        """Enter, G and Esc end it from any of its controls; on a button Enter is that button."""
        key = event.key()
        if key not in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Escape, Qt.Key.Key_G):
            return False
        if event.type() == QEvent.Type.KeyPress and not event.isAutoRepeat():
            if key == Qt.Key.Key_Escape:
                self.cancel()
            elif key != Qt.Key.Key_G and watched in (self.reset, self.mixer):
                watched.click()
            else:
                self.spin.interpretText()
                self.close()
        event.accept()
        return True

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.KeyPress, QEvent.Type.ShortcutOverride) and self._ends(watched, event):
            return True
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event):  # noqa: N802 - Qt override
        if not self._ends(self, event):
            super().keyPressEvent(event)

    def cancel(self):
        self.kept = True
        self.spin._cancel_scrub()
        self.close()

    def closeEvent(self, event):
        wanted, page = self.wanted(), self.page
        changed = {(sound.track_id, sound.clip_id): wanted[sound.track_id, sound.clip_id] for sound in self.sounds
                   if wanted[sound.track_id, sound.clip_id] != sound.gain_db}
        keep, self.kept = not self.kept and page.project is self.project and changed, True
        # The stored value replaces the preview without a moment at the old volume.
        page._clip_gain_preview = {}
        page.timeline._clip_gain_previews = {}
        if keep:
            try:
                page.undo_stack.push(clip_gains_command(self.project, changed))
            except ValueError as error:
                page._show_studio_hint(str(error))
                keep = False
        if not keep:
            page._refresh_audio_mix_only()
            page.timeline.update()
        if getattr(page, '_clip_gain_popup', None) is self:
            page._clip_gain_popup = None
        super().closeEvent(event)

    def show_beside(self, place):
        """``place``: the clip's rectangle on the screen. Above it when there is room, always on that screen."""
        self.adjustSize()
        screen = QApplication.screenAt(place.center()) or self.page.screen()
        room = screen.availableGeometry()
        x = place.center().x() - self.width() // 2
        y = place.top() - self.height() - 8
        if y < room.top():
            y = place.bottom() + 8
        self.move(QPoint(max(room.left() + 8, min(x, room.right() - self.width() - 8)),
                         max(room.top() + 8, min(y, room.bottom() - self.height() - 8))))
        self.show()
        self.fader.setFocus(Qt.FocusReason.PopupFocusReason)


def clip_place(page, sound):
    """Where the sound is drawn, in screen coordinates; the timeline's middle when it is scrolled away."""
    timeline = page.timeline
    rect = timeline._media_clip_rect('audio', sound.track_id, sound.clip_id)
    if rect is None or rect.width() < 1 or not rect.intersects(timeline.rect().toRectF()):
        rect = timeline.rect().toRectF()
    rect = rect.intersected(timeline.rect().toRectF()).toRect()
    return rect.translated(timeline.mapToGlobal(QPoint(0, 0)))


def open_clip_gain(page):
    """True when the popup opened (or said why not); False when no clip with sound is chosen."""
    if page.project is None:
        return False
    sounds = chosen(page)
    if not sounds:
        return False
    sounds = [sound for sound in sounds if not audio_track_locked(page.project, sound.track_id)]
    if not sounds:
        page._show_studio_hint(str(tr('音轨或关联视频轨已锁定，请先解锁')))
        return True
    popup = page._clip_gain_popup = ClipGainPopup(page, sounds)
    popup.show_beside(clip_place(page, sounds[0]))
    return True
