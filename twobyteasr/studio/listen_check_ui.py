"""智能听校: hear the doubtful spots one after another and settle each with one key.

It is a mode of the workbench's review side, not a window: the caption list's place shows the
ranked items (``listen_candidates``), the strip under the picture holds the sound controls and
the decisions, the original sound comes from ``playback.listen_clip`` and every decision goes
through ``timeline.listen_commands.apply`` — one undo step, lock-aware, refused when stale.

The keys are the ``studio.listen`` bindings. They belong to the item list and work only while
it has the focus, so nothing happens while the user types in a text box, composes with an IME
or searches.
"""
from __future__ import annotations

import os
import time

from PySide6.QtCore import QObject, QPoint, QTimer, Qt
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QDialog, QDialogButtonBox, QFrame, QLabel, QLineEdit,
                               QPushButton, QSizePolicy, QVBoxLayout, QWidget)

from ..i18n import bind_text, tr
from ..subtitle_rules import listen_candidates as candidates, listen_label_set as label_set
from ..timeline import listen_commands as commands
from . import listen_check_widgets as parts

DEFAULTS = dict(auto_next=True, auto_play=True, loop=False, repeat_pause_ms=600, before=0.8, after=0.6, rate=1.0,
                scope='suspect', vocals=False)
ACTIONS = ('confirm_extra', 'keep_spoken', 'correct', 'move_prev', 'move_next', 'editing_choice', 'unsure', 'skip',
           'play', 'next', 'previous', 'undo', 'exit')
_PREFERENCE = 'listen_check'


def load_options(page):
    stored = {}
    try:
        stored = dict(page._studio_preferences().get(_PREFERENCE) or {})
    except Exception:
        pass
    options = dict(DEFAULTS)
    for key, default in DEFAULTS.items():
        value = stored.get(key)
        if isinstance(default, bool):
            if isinstance(value, bool):
                options[key] = value
        elif isinstance(default, (int, float)):
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                options[key] = type(default)(value)
        elif isinstance(value, str) and value:
            options[key] = value
    if options['scope'] not in ('suspect', 'line', 'neighbours'):
        options['scope'] = 'suspect'
    if options['rate'] not in (1.0, 0.75, 0.5):
        options['rate'] = 1.0
    options['repeat_pause_ms'] = max(0, min(5000, options['repeat_pause_ms']))
    options['before'] = max(0.0, min(5.0, options['before']))
    options['after'] = max(0.0, min(5.0, options['after']))
    return options


def save_options(options):
    """Into the workbench's own settings file, beside its other preferences. A failure costs nothing."""
    try:
        from ..projects.studio_project import studio_settings_path
        from ..storage.studio_settings import update_settings

        def mutate(payload):
            preferences = dict(payload.get('studio_preferences') or {})
            preferences[_PREFERENCE] = {key: options[key] for key in DEFAULTS}
            payload['studio_preferences'] = preferences
        update_settings(studio_settings_path(), mutate, required=False)
    except Exception:
        pass


def _cue_of(page, cue_id):
    if cue_id is None or page.project is None:
        return None
    return commands.cue_of(page.project, cue_id)


def make_player(parent):
    """The original-sound player of the mode (one place, so a check can stand in for the sound device)."""
    from ..playback.listen_clip import ListenPlayer
    return ListenPlayer(parent)


class ListenCheck(QObject):
    """The mode's state and wiring for one workbench page. Built on first use."""

    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.items = candidates.ListenItems()
        self.options = load_options(page)
        self.panel = self.strip = self.frame = self.player = None
        from .listen_labels_ui import ListenLabels
        self.labels = ListenLabels(self)    # the person's answers as a file: export, reload, the label set's progress
        self.active = False
        self.decisions_made = 0
        self._personal_reader = None
        self._pending_apply = None
        self._after_play = QTimer(self)
        self._after_play.setSingleShot(True)
        self._after_play.timeout.connect(self._apply_heard)
        self._heard = {}                  # item id -> its doubtful part was played, audibly, from the recognised file
        self._heard_early = {}            # item id -> file it was played from while that file was still being compared
        self.timings = {}
        self._applying = False
        self._quiet = False
        self._undo_select = False
        self._cue_count = -1
        self._wave = None
        self._terms = None
        self._keys_cache = (None, {})
        self._follow = QTimer(self)
        self._follow.setSingleShot(True)
        self._follow.setInterval(160)
        self._follow.timeout.connect(self._follow_now)
        self._external = QTimer(self)
        self._external.setSingleShot(True)
        self._external.setInterval(0)
        self._external.timeout.connect(self._refresh_all)
        self._stats_timer = QTimer(self)
        self._stats_timer.setSingleShot(True)
        self._stats_timer.setInterval(400)
        self._stats_timer.timeout.connect(self.show_stats)

    # ------------------------------------------------------------------ keys
    def key_values(self):
        values = getattr(self.page, '_shortcut_values', None) or {}
        return {name: str(values.get('listen.'+name) or '') for name in ACTIONS}

    def bindings(self):
        """{portable key: action id} of the user's current ``studio.listen`` bindings."""
        values = self.key_values()
        stamp = tuple(values.items())
        if self._keys_cache[0] != stamp:
            from .shortcut_registry import normalize
            found = {}
            for name, key in values.items():
                if key:
                    found.setdefault(normalize(key), 'listen.'+name)
            self._keys_cache = (stamp, found)
        return self._keys_cache[1]

    def key_caps(self):
        from .shortcut_registry import display
        return {'listen.'+name: (display(key) if key else '') for name, key in self.key_values().items()}

    def _keys_blocked(self):
        return bool(not self.active or self.strip.editor.isVisible() or getattr(self.page, '_studio_ime_composing', False))

    # ------------------------------------------------------------------ building
    def _build(self):
        page = self.page
        self.panel = parts.ListenPanel(page.cue_list_stack)
        if os.environ.get("TWOBYTEASR_EVIDENCE_PROOFREAD") == "1":
            self.panel.evidence = parts.chip("证据听校")
            self.panel.evidence.setCheckable(False)
            self.panel.evidence.clicked.connect(self._evidence)
            self.panel.more.parentWidget().layout().addWidget(self.panel.evidence)
        page.cue_list_stack.addWidget(self.panel)
        view = self.panel.view
        view.binding_source = self.bindings
        view.blocked = self._keys_blocked
        view.key_action.connect(self.run)
        view.selectionModel().currentChanged.connect(self._current_changed)
        self.panel.filter_chosen.connect(self.set_filter)
        self.panel.back_requested.connect(lambda: page._set_listen_mode(False))
        page.cue_list_stack.currentChanged.connect(self._stack_changed)
        self.frame = QFrame()
        self.frame.setObjectName('reviewSummaryStrip')      # the review strip's looks: pills, keycaps, fonts
        self.frame.setProperty('listenStrip', True)
        box = QVBoxLayout(self.frame)
        box.setContentsMargins(14, 9, 14, 8)
        box.setSpacing(0)
        self.strip = parts.ListenStrip(self.key_caps())
        box.addWidget(self.strip)
        host = page.review_summary_strip.parentWidget().layout()
        host.insertWidget(host.indexOf(page.review_summary_strip)+1, self.frame)
        self.frame.hide()
        strip = self.strip
        from ..glossary.listen_learning_ui import personal_changes
        personal_changes.changed.connect(self._personal_changed)
        strip.apply_after_play.clicked.connect(self._hear_to_apply)
        strip.decided.connect(self.decide)
        strip.play_requested.connect(self.toggle_play)
        strip.exit_requested.connect(lambda: page._set_listen_mode(False))
        strip.scope_chosen.connect(self._scope_chosen)
        strip.rate_chosen.connect(self._rate_chosen)
        strip.loop_toggled.connect(self._loop_toggled)
        strip.trace_button.clicked.connect(self._trace)
        strip.options_requested.connect(self.show_options)
        strip.details_toggled.connect(self._details_toggled)
        strip.language_changed.connect(self._language_changed)
        strip.editor.saved.connect(self._editor_saved)
        strip.editor.cancelled.connect(self.close_editor)
        self.player = make_player(self)
        self.player.state_changed.connect(self._player_state)
        self.player.failed.connect(self._play_failed)
        self.player.position.connect(self._player_position)
        passed = getattr(self.player, 'passed', None)
        if passed is not None:
            passed.connect(self._player_passed)
        self.player.identity_checked.connect(self._identity_checked)
        compared = getattr(self.player, 'content_checked', None)
        if compared is not None:
            compared.connect(self._content_checked)
        self.labels.install()

    def _evidence(self):
        from .evidence_proofread_ui import show_evidence
        item = self.current_item() or {}
        if self.active and not item.get("label_case") and not item.get("gone"):
            show_evidence(self.page, item.get("cue_id"), item.get("span"))

    def _trace(self):
        from .caption_trace_ui import show_trace
        item = self.current_item()
        if self.active and item and not item.get('gone') and item.get('cue_id'):
            self.player.stop()
            show_trace(self.page, item['cue_id'])
        else:
            self.page.save_state.setText('此听校项没有对应的字幕记录。')

    def _apply_options(self):
        options, player, strip = self.options, self.player, self.strip
        player.loop, player.repeat_pause_ms = bool(options['loop']), int(options['repeat_pause_ms'])
        player.rate, player.scope, player.vocals = float(options['rate']), options['scope'], bool(options['vocals'])
        player.before, player.after = float(options['before']), float(options['after'])
        strip.scope_group.buttons[options['scope']].setChecked(True)
        strip.rate_group.buttons[options['rate']].setChecked(True)
        strip.loop_button.setChecked(bool(options['loop']))

    def set_option(self, key, value):
        self.options[key] = value
        self._apply_options()
        save_options(self.options)

    # ------------------------------------------------------------------ entering and leaving
    def enter(self):
        page = self.page
        project = page.project
        if project is None:
            return False
        started = time.perf_counter()
        # A queued review can otherwise reclaim the list when QC finishes.
        if getattr(page, '_review_mode', False) or getattr(page, '_pending_review_start', None):
            page._set_review_mode(False)
        if self.panel is None:
            self._build()
        if not page.cue_list_panel.isVisible():
            page._set_major_panel_visible('cue_list', True)
        self._terms = None
        self._show_listener_notice()
        self.rebuild()
        self.active = True
        # The first-run hint describes the editor's shortcuts. While listening
        # the strip has its own keycaps and the list needs room for two rows.
        self._restore_teach_banner = not page.teach_banner.isHidden()
        if self._restore_teach_banner:
            page.teach_banner.hide()
        page.cue_list_stack.setCurrentWidget(self.panel)
        self.frame.show()
        self.strip.set_keys(self.key_caps())
        self.strip.restyle()
        self.panel.restyle()
        self._apply_options()
        page.undo_stack.indexChanged.connect(self._history_moved)
        changed = getattr(page.video, 'playback_state_changed', None)
        if changed is not None:
            changed.connect(self._main_playback)
        self._quiet = True
        try:
            self.select_row(0)
        finally:
            self._quiet = False
        self.show_item()
        self.show_stats()
        self.panel.view.setFocus(Qt.FocusReason.OtherFocusReason)
        self._prefetch(self.current_item())
        self.timings['open_ms'] = (time.perf_counter()-started)*1000
        self.timings['build_ms'] = float(getattr(self.items, 'build_ms', 0.0) or 0.0)
        return True

    def leave(self):
        page = self.page
        if not self.active:
            return
        self.active = False
        self._pending_apply = self._personal_reader = None
        self._after_play.stop()
        self._follow.stop()
        self._external.stop()
        self.strip.show_editor(False)
        self.player.stop()
        for signal, slot in ((page.undo_stack.indexChanged, self._history_moved),
                             (getattr(page.video, 'playback_state_changed', None), self._main_playback)):
            try:
                if signal is not None:
                    signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        self.frame.hide()
        if self._restore_teach_banner and page.project is not None:
            page.teach_banner.show()
        if page.cue_list_stack.currentWidget() is self.panel:
            page.cue_list_stack.setCurrentIndex(0)
        show_entry_count(page, self.items.counts().get('open', 0) if page.project is not None else None)
        if page.project is not None and page.cue_table.isVisible():
            page.cue_table.setFocus(Qt.FocusReason.OtherFocusReason)

    def drop(self):
        """The project is going away: forget its items."""
        self.items = candidates.ListenItems()
        self._pending_apply = self._personal_reader = None
        self._after_play.stop()
        self._heard.clear()
        self._heard_early.clear()
        self._terms = None
        if self.panel is not None:
            self.panel.model.set_items(self.items, 'top')
        if self.player is not None:
            self.player.stop()

    def shutdown(self):
        if self.player is not None:
            self.player.shutdown()

    def _stack_changed(self, _index):
        # Something else took the list's place (a media-pool preview): the mode ends with it.
        if self.active and self.page.cue_list_stack.currentWidget() is not self.panel:
            self.page._set_listen_mode(False)

    def rebuild(self, keep=None):
        project = self.page.project
        started = time.perf_counter()
        self.items = label_set.build(project, advise=commands.learning_advise())
        self._sync_learning()
        self._personal_reader = self._reader()
        self._cue_count = len(project.cues) if project is not None else -1
        model = self.panel.model
        key = model.filter_key if keep else ('top' if self.items.counts().get('top') else 'open')
        model.set_items(self.items, key)
        self.panel.show_counts(self.items.counts())
        self.panel.show_filter(key)
        self.labels.refresh()
        self.timings['rebuild_ms'] = (time.perf_counter()-started)*1000
        if keep:
            row = model.row_of(keep)
            self._quiet = True
            try:
                self.select_row(max(0, row))
            finally:
                self._quiet = False

    def _show_listener_notice(self):
        from ..recognition import tail_evidence
        try:
            available = tail_evidence.second_listener() is not None
        except (ImportError, OSError, RuntimeError):
            available = False
        label = self.panel.listener_notice
        bind_text(label, tail_evidence.MISSING_SECOND_LISTENER)
        label.setVisible(not available)

    def _sync_learning(self, changed=None):
        return self.items.sync_learning(getattr(commands._learning(), 'active_samples', None), changed)

    def _reader(self):
        reader = getattr(commands._learning(), 'reader', None)
        return reader(commands.learning_context(self.page.project)) if reader else None

    def _personal_changed(self, store):
        from ..glossary import listen_learning
        if not self.active or self.page.project is None or store != listen_learning._key(None):
            return
        self._pending_apply = None
        current = self.current_item()
        if self.strip.editor.isVisible():
            # Changing the library should never dismiss a correction being typed.
            self._personal_reader = self._reader()
            self.panel.model.items_changed(self._sync_learning())
            self.panel.show_counts(self.items.counts())
        else:
            self._quiet = True
            try:
                self.rebuild(keep=current['id'] if current else None)
            finally:
                self._quiet = False
            self.show_item()
        self.show_stats()

    # ------------------------------------------------------------------ the current item
    def current_item(self):
        if self.panel is None:
            return None
        return self.panel.model.item(self.panel.view.currentIndex().row())

    def select_row(self, row):
        view, model = self.panel.view, self.panel.model
        if not 0 <= row < model.rowCount():
            return False
        index = model.index(row)
        view.setCurrentIndex(index)
        view.scrollTo(index, QAbstractItemView.ScrollHint.EnsureVisible)
        return True

    def select_item(self, item_id):
        return self.select_row(self.panel.model.row_of(item_id))

    def step(self, delta):
        row = self.panel.view.currentIndex().row()
        self.select_row(max(0, min(self.panel.model.rowCount()-1, row+delta)))

    def set_filter(self, key):
        self.close_editor()
        self.panel.model.set_filter(key)
        self.panel.show_filter(key)
        self._quiet = True
        try:
            self.select_row(0)
        finally:
            self._quiet = False
        self.show_item()
        self.panel.view.setFocus(Qt.FocusReason.OtherFocusReason)

    def _current_changed(self, _current=None, _previous=None):
        self._pending_apply = None
        if not self.active:
            return
        if self.strip.editor.isVisible():
            self.strip.show_editor(False)
        self.show_item()
        if self._quiet:
            return
        if self.options['auto_play'] and self.current_item() is not None:
            self.play()
        else:
            self.player.stop()
        self._follow.start()
        self._prefetch(self._after_current())

    def _after_current(self):
        model = self.panel.model
        row = self.panel.view.currentIndex().row()
        for later in range(row+1, min(model.rowCount(), row+40)):
            item = model.item(later)
            if item is not None and item.get('state') == 'open':
                return item
        return model.item(row+1)

    def _prefetch(self, item):
        if item is None or self.page.project is None:
            return
        try:
            self.player.prefetch(self.page.project, item)
        except Exception:
            pass

    def _follow_now(self):
        """The picture and the timeline follow the item, a moment later so quick decisions are not held up."""
        page, item = self.page, self.current_item()
        if not self.active or item is None or page.project is None:
            return
        held = QApplication.focusWidget()
        try:
            cue = _cue_of(page, item.get('cue_id'))
            if cue is not None:
                page.session.preferred_subtitle_speaker = cue.speaker_id
                page.select_cue(cue.id)
                page._seek(cue.start_ms/1000.0)
            elif item.get('clock') == 'timeline':
                page._seek(float(item['source_range'][0]))
        except Exception:
            pass
        # Following must never move the keys: the user may already be typing a correction.
        if held is not None and QApplication.focusWidget() is not held and held.isVisible():
            held.setFocus(Qt.FocusReason.OtherFocusReason)

    def allowed(self, item):
        """{decision: '' when it can be taken now, else the sentence that says why not}."""
        project = self.page.project
        result = {}
        for name in parts.DECISION_ORDER:
            if item is None or project is None:
                result[name] = str(tr('没有选中要听的地方'))
            elif item.get('gone') and name != 'skip':
                result[name] = str(tr('这条字幕已经不在工程里了。'))
            elif name == 'correct':
                result[name] = ''
            else:
                try:
                    commands.make_record(project, item, name, check_revision=False)
                    result[name] = ''
                except commands.DecisionRefused as exc:
                    result[name] = str(tr(str(exc)))
                except Exception:
                    result[name] = str(tr('这个决定现在做不了'))
        return result

    def show_item(self, *, keep_message=False):
        strip, item = self.strip, self.current_item()
        model = self.panel.model
        row = self.panel.view.currentIndex().row()
        total = model.rowCount()
        self.panel.footer.setText(str(tr('第 {row} 处，共 {total} 处', row=row+1, total=total)) if item is not None and total
                                  else '')
        allowed = self.allowed(item)
        for name, button in strip.buttons.items():
            button.setEnabled(not allowed[name])
            button.setToolTip(allowed[name])
        fix = self._trusted(item, self._personal_reader)
        strip.apply_after_play.setVisible(bool(fix))
        if fix:
            strip.apply_after_play.setText(str(tr('听后应用「{text}」', text=fix['target'])))
            strip.apply_after_play.setToolTip(str(tr('核实原声后，将「{before}」改成「{after}」。可撤销。',
                                                     before=fix['source'], after=fix['target'])))
        strip.play_button.setEnabled(item is not None)
        strip.trace_button.setEnabled(bool(item and item.get('cue_id') and not item.get('gone')))
        if hasattr(self.panel, "evidence"):
            self.panel.evidence.setEnabled(not item or not (item.get("label_case") or item.get("gone")))
        strip.details_button.setEnabled(item is not None)
        if not keep_message:
            strip.say('')
        if item is None:
            bind_text(strip.title, '智能听校')
            strip.reason.setText(str(tr('这一类里没有要听的地方，换一个分类看看')))
            strip.position.setText('')
            strip.say_sound('')
            strip.wave.set_wave(None)
            strip.details.setText('')
            return
        span = item.get('span')
        text = item.get('text') or ''
        word = text[span[0]:span[1]] if span and span[1] > span[0] else str((item.get('suggestion') or {}).get('text') or '')
        label = str(tr(label_set.kind_text(item)))
        strip.title.setText(f'{label} · 「{word}」' if word and len(word) <= 12 else label)
        proposal = str(parts.suggestion_text(item))
        reason = str(parts.tr_reason(item))
        hints = ((item.get('evidence') or {}).get('learned') or {}).get('hints') or ()   # ready sentences: glossary/listen_suggestions.py
        if item.get('label_case'):
            hints = ()          # a label set is answered by ear alone; the hints stay in the details
        strip.reason.setText(' · '.join(part for part in (reason, proposal, *hints) if part))
        strip.position.setText(f'{row+1} / {total}')
        self._show_sound(item)
        if strip.details_scroll.isVisible():
            strip.details.setText(parts.detail_html(item) or str(tr('这一条没有更多记录。')))

    def _show_sound(self, item):
        from ..playback import listen_clip
        project, strip, player = self.page.project, self.strip, self.player
        self._wave = None
        try:
            window = listen_clip.source_window(project, item, player.scope, before=player.before, after=player.after,
                                               vocals=player.vocals)
        except listen_clip.ClipUnavailable as exc:
            strip.wave.set_wave(None)
            strip.say_sound(str(tr(str(exc))), 'warn')
            return
        except Exception:
            strip.wave.set_wave(None)
            strip.say_sound(str(tr('这一处的原声现在取不到。')), 'warn')
            return
        note = ''
        if window.get('scope') != player.scope:
            note = str(tr('这一段太长，改听较短的范围。'))
        elif player.vocals and not window.get('vocals'):
            note = str(tr('这个素材还没有分离好的人声，听的是原声。'))
        state = player.content_state(window) if hasattr(player, 'content_state') else 'checked'
        if state != 'checked':
            note = ' '.join(part for part in (note, str(tr(listen_clip.CONTENT_NOTES[state]))) if part)
        strip.say_sound(note)
        try:
            data = listen_clip.waveform(project, item, scope=player.scope, before=player.before, after=player.after,
                                        player=player, ready=self._wave_ready)
        except Exception:
            data = None
        self._wave = data
        strip.wave.set_wave(data)

    def _wave_ready(self, item_id, data):
        item = self.current_item()
        if self.active and item is not None and item['id'] == item_id:
            self._wave = data
            self.strip.wave.set_wave(data)

    # ------------------------------------------------------------------ sound
    def _pause_main(self):
        page = self.page
        try:
            video = page.video
            if video.controller and not bool(video.playback_position_snapshot().paused):
                video.set_paused(True)
                page._sync_play_button(True)
        except Exception:
            pass

    def _follow_volume(self):
        """The clip is as loud as the workbench's own volume setting."""
        device, slider = getattr(self.player, 'player', None), getattr(self.page, 'volume_slider', None)
        if device is not None and slider is not None and hasattr(device, 'volume'):
            device.volume = max(0.0, min(1.0, slider.value()/100.0))

    def _main_playback(self, paused):
        if self.active and not paused and self.player.state:
            self.player.stop()                              # the main transport plays: never two sounds at once

    def play(self):
        self._after_play.stop()
        self._pending_apply = None
        item, project = self.current_item(), self.page.project
        if item is None or project is None:
            return False
        started = time.perf_counter()
        self._pause_main()
        self._follow_volume()
        ok = self.player.play(project, item)
        self.timings['play_call_ms'] = (time.perf_counter()-started)*1000
        if ok and self._wave is None:
            data = self.player.waveform()
            if data is not None:
                self._wave_ready(item['id'], data)
        return ok

    def toggle_play(self):
        if self._pending_apply:
            self.strip.say('')
            self._pending_apply = None
        item = self.current_item()
        if item is None:
            return
        if self.player.item_id == item['id'] and self.player.state in ('loading', 'playing', 'paused', 'waiting'):
            self.player.toggle()
        else:
            self.play()

    def _play_failed(self, item_id, message):
        self._pending_apply = None
        item = self.current_item()
        if not self.active or item is None or item['id'] != item_id:
            return
        self.strip.say_sound(str(tr(str(message))), 'warn')
        try:
            from ..playback import listen_clip
            status = listen_clip.identity_status(self.page.project, item)
            if status.get('state') == 'unconfirmed' and status.get('confirmable'):
                if self.player.confirm_identity(self.page.project, item):
                    self.strip.say_sound(str(tr('文件换过位置或改过时间，正在核对是不是原来那个素材…')))
        except Exception:
            pass

    def _identity_checked(self, item_id, status):
        item = self.current_item()
        if not self.active or item is None or item['id'] != item_id:
            return
        if (status or {}).get('state') == 'same':
            self.strip.say_sound('')
            self._show_sound(item)
            self.play()
        else:
            self.strip.say_sound(str(tr(str((status or {}).get('message') or '这个素材不是识别时用的那个文件，不播放。'))), 'warn')

    def _player_state(self, item_id, state):
        if self._pending_apply and (state in ('paused', 'failed') or (not state and not self._after_play.isActive())):
            self._pending_apply = None
            self.strip.say('')
        if not self.active:
            return
        playing = state in ('loading', 'playing', 'waiting')
        bind_text(self.strip.play_button, '暂停' if playing else '听原声')
        if state in ('', 'failed'):
            self.strip.wave.set_head(None)
        if state == 'playing' and self._wave is None:
            data = self.player.waveform()
            if data is not None:
                self._wave_ready(item_id, data)

    def _audible(self):
        """The workbench volume is above zero and the sound device is not muted."""
        device, slider = getattr(self.player, 'player', None), getattr(self.page, 'volume_slider', None)
        if slider is not None and slider.value() <= 0:
            return False
        if device is not None and (getattr(device, 'muted', False) is True
                                   or (hasattr(device, 'volume') and float(device.volume or 0) <= 0)):
            return False
        return True

    def _player_passed(self, item_id):
        """The recognised file played past the end of this item's doubtful part (or to the clip's end).
        Only then, and only when it could be heard, does a decision on it count as made by ear."""
        if self._pending_apply is not None and self._pending_apply[1] == item_id:
            # Finish outside the playback callback. Recheck both consent and evidence after playback.
            if self.active and self._audible() and self._sound_checked(item_id):
                self._after_play.start(0)
            else:
                self._pending_apply = None
                self.strip.say(str(tr('原声未核实，未自动改字。')), 'warn')
        if self.active and item_id and self._audible():
            if self._sound_checked(item_id):
                self._heard[item_id] = True
            else:
                # It counts once that file is proved to be the recognised one.
                self._heard_early[item_id] = str((self.player.last_request or {}).get('original_path') or '')

    def _content_checked(self, status):
        """The whole file was compared with the recognised one. What was played from it before that
        counts from now on, or never; a decision taken in between was saved without being learned."""
        for item_id, path in list(self._heard_early.items()):
            if path == str((status or {}).get('path') or ''):
                del self._heard_early[item_id]
                if self._sound_checked(item_id):
                    self._heard[item_id] = True
        item = self.current_item()
        if self.active and item is not None:
            self._show_sound(item)

    def _sound_checked(self, item_id):
        """Was the sound that just started the file recognition heard? The real player answers; a
        stand-in without the question is taken at its word."""
        check = getattr(self.player, 'sound_verified', None)
        item = self.items.by_id.get(item_id) if self.items is not None else None
        if not callable(check):
            return True
        try:
            return bool(item is not None and check(self.page.project, item))
        except Exception:
            return False

    def _player_position(self, item_id, seconds):
        wave = self._wave
        item = self.current_item()
        if not wave or item is None or item['id'] != item_id:
            return
        length = float(wave['end_s'])-float(wave['start_s'])
        if length > 0:
            self.strip.wave.set_head((float(seconds)-float(wave['start_s']))/length)

    def _scope_chosen(self, scope):
        self.set_option('scope', scope)
        self._heard_differently()

    def _rate_chosen(self, rate):
        self.set_option('rate', float(rate))
        self._heard_differently()

    def _loop_toggled(self, on):
        self.set_option('loop', bool(on))
        self.panel.view.setFocus(Qt.FocusReason.OtherFocusReason)

    def _heard_differently(self):
        item = self.current_item()
        if item is not None:
            self._show_sound(item)
            self.play()
        self.panel.view.setFocus(Qt.FocusReason.OtherFocusReason)

    def options_menu(self):
        from ..design.studio_theme import create_studio_menu
        menu = create_studio_menu(self.page)
        from .quality_review_ui import add_entry
        # Never switch the source audio underneath a pending listen edit.
        if not self.strip.editor.isVisible():
            add_entry(menu, self.page)
        options = self.options

        def tick(title, key):
            action = menu.addAction(str(tr(title)))
            action.setCheckable(True)
            action.setChecked(bool(options[key]))
            action.triggered.connect(lambda checked=False, name=key: self.set_option(name, bool(checked)))

        def choice(title, key, values, wording):
            group = menu.addMenu(str(tr(title)))
            for value in values:
                action = group.addAction(str(tr(wording, value=f'{value:g}')))
                action.setCheckable(True)
                action.setChecked(abs(float(options[key])-float(value)) < 1e-6)
                action.triggered.connect(lambda _checked=False, name=key, chosen=value: self.set_option(name, chosen))

        tick('决定后自动到下一处', 'auto_next')
        tick('到了就自动播放', 'auto_play')
        tick('有分离好的人声就听人声', 'vocals')
        menu.addSeparator()
        choice('循环时每遍之间停', 'repeat_pause_ms', (300, 600, 1000, 1500), '{value} 毫秒')
        choice('疑点前面多听', 'before', (0.4, 0.8, 1.2, 2.0), '{value} 秒')
        choice('疑点后面多听', 'after', (0.3, 0.6, 1.0, 1.5), '{value} 秒')
        self.labels.add_to_menu(menu)
        return menu

    def show_options(self):
        button = self.strip.options_button
        self._options_menu = menu = self.options_menu()
        menu.exec(button.mapToGlobal(QPoint(0, button.height()+2)))
        if self.active:
            self.panel.view.setFocus(Qt.FocusReason.OtherFocusReason)

    def _details_toggled(self, shown):
        strip = self.strip
        strip.details_scroll.setVisible(bool(shown))
        if shown:
            item = self.current_item()
            strip.details.setText((parts.detail_html(item) if item is not None else '') or str(tr('这一条没有更多记录。')))
        if self.active:
            self.panel.view.setFocus(Qt.FocusReason.OtherFocusReason)

    # ------------------------------------------------------------------ decisions
    def run(self, action):
        """One listen command by its registry id (a key, a button, or the assistant)."""
        if not self.active:
            return False
        name = str(action).split('.', 1)[-1]
        if name == 'play':
            self.toggle_play()
        elif name == 'next':
            self.step(1)
        elif name == 'previous':
            self.step(-1)
        elif name == 'undo':
            self.undo()
        elif name == 'exit':
            self.page._set_listen_mode(False)
        elif name in parts.DECISION_ORDER:
            self.decide(name)
        else:
            return False
        return True

    def terms(self):
        if self._terms is None:
            try:
                from ..subtitle_rules.punctuation_style import protected_terms_of
                self._terms = tuple(protected_terms_of(self.page.project))
            except Exception:
                self._terms = ()
        return self._terms

    def _trusted(self, item, reader):
        if (not item or not reader or not reader.options['auto_apply'] or self.options['vocals']
                or not callable(getattr(self.player, 'sound_verified', None))):
            return None
        cue = _cue_of(self.page, item.get('cue_id'))
        if (cue is None or cue.text != item.get('text') or commands.locked_reason(self.page.project, cue, self.page)):
            return None
        # Do not reuse the editor's cached terms: a glossary can change while the sound plays.
        from ..subtitle_rules.punctuation_style import protected_terms_of
        try:
            return reader.trusted_correction(item, terms=protected_terms_of(self.page.project))
        except Exception:
            return None  # A failed evidence check can never permit a write.

    def _hear_to_apply(self):
        item = self.current_item()
        if not self.active or self.strip.editor.isVisible():
            return
        fix = self._trusted(item, self._reader())
        if not fix or fix != self._trusted(item, self._personal_reader):
            self.strip.say(str(tr('修正依据已变化，未自动改字。')), 'warn')
            return
        if not self.play():
            return
        # Ordinary playback, automatic advancement and keyboard commands never arm this action.
        request = (self.player.last_request or {}).get('plan_request')
        if request:
            self._pending_apply = (self.page.project, item['id'], request, fix)
            self.strip.say(str(tr('听完疑点将自动应用这处修正，暂停可取消。')))

    def _apply_heard(self):
        pending, self._pending_apply = self._pending_apply, None
        if not pending or not self.active:
            return
        project, key, request, fix = pending
        item = self.current_item()
        if (project is not self.page.project or not item or item['id'] != key
                or request != (self.player.last_request or {}).get('plan_request')
                or not self._audible() or not self._sound_checked(key) or not self._heard.get(key)
                or self.strip.editor.isVisible() or fix != self._trusted(item, self._reader())):
            self.strip.say(str(tr('修正依据已变化，未自动改字。')), 'warn')
            return
        self.decide('correct', typed=fix['line'], intent=fix['intent'], automatic=True)

    def _attach_heard(self, item, record):
        from ..glossary import listen_learning
        if not listen_learning.settings()['keep_audio']:
            return ''
        try:
            key = record['decision_id']
            sample = listen_learning.active_samples([key]).get(key)
            clip = self.player.evidence_clip(self.page.project, item) if sample else None
            if clip and listen_learning.attach_audio(sample, clip[0], seconds=clip[1], decision_id=key):
                return str(tr('已保留短音频'))
        except Exception:
            pass  # Keeping an optional clip must not interrupt an accepted decision.
        return str(tr('未能保留短音频'))

    def decide(self, name, *, typed=None, intent=None, automatic=False):
        self._pending_apply = None
        page, project, item = self.page, self.page.project, self.current_item()
        if not self.active or item is None or project is None:
            return False
        if name == 'correct' and typed is None:
            self.open_editor()
            return False
        started = time.perf_counter()
        cue = _cue_of(page, item.get('cue_id'))
        if cue is not None and str(item.get('text') or '') != cue.text:
            # The caption was changed behind the list (an edit that is not in the history): the marked
            # characters may no longer be the ones that were heard.
            self._external.start()
            self.strip.say(str(tr('这一句刚改过，已按现在的文字重新显示。请再听一遍再决定。')), 'warn')
            return False
        try:
            # A decision by ear counts as a sample only when this item's doubtful part was played,
            # audibly, and that sound was and still is the recognised file; otherwise it is saved and
            # not learned. The fact goes into the record, fixed now.
            record = commands.make_record(project, item, name, typed=typed, edit_intent=intent,
                                          glossary_terms=self.terms(),
                                          sound_checked=bool(self._heard.get(item['id'])) and self._sound_checked(item['id']))
        except commands.DecisionRefused as exc:
            self.strip.say(str(tr(str(exc))), 'warn')
            return False
        self._applying = True
        try:
            options = dict(learning=None) if automatic else label_set.learning_of(project)
            result = commands.apply(page, record, item=item, **options)
        finally:
            self._applying = False
        if not result.ok:
            self.strip.say(str(tr(str(result.message))), 'warn')
            if result.code in ('stale', 'missing'):
                self._external.start()
            return False
        self.decisions_made += 1
        touched = [key for key in (record.get('cue_id'), record.get('neighbour_cue_id'), item.get('prev_cue_id'),
                                   item.get('next_cue_id'), (record.get('insert') or {}).get('cue_id')) if key]
        if record.get('insert'):
            self.rebuild(keep=item['id'])
            changed = [item['id']]
        else:
            changed = self.items.refresh(project, touched) if touched else []
            if item['id'] not in changed:
                changed = self.items.refresh(project, None)
        self._sync_learning(changed)
        self.panel.model.items_changed(changed)
        self.panel.show_counts(self.items.counts())
        said = str(tr(parts.DECISION_DONE.get(name, name)))
        learned = result.learned or {}
        if automatic:
            said = str(tr('已自动应用，可撤销。未新增学习样本。'))
        elif learned.get('reason') == 'kept_earlier':
            said += ' · ' + str(tr('这次没核对原声，沿用之前听过的那条学习样本'))
        elif learned.get('learned'):
            said += ' · ' + str(tr('已记成一条学习样本'))
            if record.get('sound_checked') and (note := self._attach_heard(item, record)):
                said += ' · ' + note
        elif learned.get('reason') == 'unverified':
            said += ' · ' + str(tr('没核对原声，未学习'))
        elif not (record.get('learning_eligibility') or {}).get('eligible'):
            said += ' · ' + str(tr('不参与学习'))
        if result.boundary_moved:
            said += ' · ' + str(tr('两句的分界时间一起移了'))
        self._stats_timer.start()
        moved = False
        if self.options['auto_next']:
            moved = self._to_next_open()
        if not moved:
            self.show_item()
            if self.options['auto_next']:
                said += ' · ' + str(tr('这一类里的都处理完了'))
        self.strip.say(said, 'ok')
        self.timings['decide_ms'] = (time.perf_counter()-started)*1000
        return True

    def _to_next_open(self):
        model = self.panel.model
        row = self.panel.view.currentIndex().row()
        total = model.rowCount()
        for later in (*range(row+1, total), *range(0, row)):
            item = model.item(later)
            if item is not None and item.get('state') == 'open' and not item.get('gone'):
                return self.select_row(later)
        return False

    def undo(self):
        """Ctrl+Z in the list: the workbench's own undo, then the list shows what came back."""
        page = self.page
        if not page.undo_stack.canUndo():
            self.strip.say(str(tr('没有可以撤销的决定')))
            return
        self._undo_select = True
        page._undo_interactive()

    def _history_moved(self, _index):
        if self.active and not self._applying:
            self._pending_apply = None
            self._external.start()

    def _refresh_all(self):
        page, project = self.page, self.page.project
        if not self.active or project is None:
            return
        select, self._undo_select = self._undo_select, False
        current = self.current_item()
        if len(project.cues) != self._cue_count:
            self.rebuild(keep=current['id'] if current is not None else None)
            changed = list(self.items.by_id)
        else:
            changed = self.items.refresh(project, None)
            changed.extend(self._sync_learning())
            self.panel.model.items_changed(changed)
            self.panel.show_counts(self.items.counts())
        if select:
            back = next((key for key in changed if self.items.by_id.get(key, {}).get('state') == 'open'
                         and self.panel.model.row_of(key) >= 0), None)
            if back is not None:
                self._quiet = True
                try:
                    self.select_item(back)
                finally:
                    self._quiet = False
        self.show_item(keep_message=True)
        if select:
            self.strip.say(str(tr('已撤销，回到这一处')), 'ok')
            self._follow.start()                            # the picture and the timeline come back too; no sound
        self._stats_timer.start()

    def _language_changed(self):
        """Sentences this mode words by hand (reason, proposal, position, counts, learning line) are
        said again in the new language; the rows are painted from the same functions."""
        if not self.active or self.page.project is None:
            return
        self.panel.show_counts(self.items.counts())
        self.panel.view.viewport().update()
        self.show_item()
        self.show_stats()

    # ------------------------------------------------------------------ the correct editor
    def open_editor(self):
        self._pending_apply = None
        item = self.current_item()
        if item is None or item.get('gone'):
            return
        strip = self.strip
        if item.get('cue_id') is None:
            heard = str((item.get('suggestion') or {}).get('text') or '')
            strip.show_editor(True)
            strip.editor.open('', prefill=heard, terms=self.terms(), fixed='ASR_DELETION')
            return
        cue = _cue_of(self.page, item['cue_id'])
        if cue is None:
            strip.say(str(tr('这条字幕已经不在工程里了。')), 'warn')
            return
        span = item.get('span')
        strip.show_editor(True)
        strip.editor.open(cue.text, select=span if span and span[1] > span[0] else None, terms=self.terms())

    def close_editor(self):
        if self.strip is None:
            return
        if self.strip.editor.isVisible():
            self.strip.show_editor(False)
        if self.active:
            self.panel.view.setFocus(Qt.FocusReason.OtherFocusReason)

    def _editor_saved(self, text, intent):
        self.strip.show_editor(False)
        self.panel.view.setFocus(Qt.FocusReason.OtherFocusReason)
        if not self.decide('correct', typed=text, intent=intent or None):
            said, tone = self.strip.message.text(), self.strip.message.property('tone')
            self.open_editor()
            self.strip.editor.input.setText(text)
            self.strip.say(said, tone or 'warn')
            self.strip.editor.warn(said)                    # the decisions' own line is hidden behind the editor

    # ------------------------------------------------------------------ the quiet line
    def show_stats(self):
        if self.strip is None:
            return
        self.strip.stats.setText(stats_text(self.page.project, self.items))


def stats_text(project, items):
    """What the personal learning holds, in counts only: no accuracy and no improvement figure."""
    stats = commands.learning_stats(project)
    if not isinstance(stats, dict):
        return str(tr('个人学习未启用：决定照常保存，不会拿去学习'))
    said = [str(tr('确认过的错误 {count}', count=int(stats.get('confirmed_errors') or 0))),
            str(tr('确认确实有说 {count}', count=int(stats.get('confirmed_real') or 0))),
            str(tr('学习样本 {count}', count=int(stats.get('samples') or 0)))]
    if stats.get('model_samples') is not None:
        said.append(str(tr('可用于模型 {count}', count=int(stats.get('model_samples') or 0))))
    touched = sum(1 for item in items.items
                  if ((item.get('evidence') or {}).get('learned') or {}).get('rank_delta')
                  or ((item.get('evidence') or {}).get('learned') or {}).get('protect'))
    if touched:
        said.append(str(tr('本片有 {count} 处受它影响', count=touched)))
    updated = stats.get('updated_at')
    if isinstance(updated, (int, float)) and not isinstance(updated, bool):
        from datetime import datetime
        updated = datetime.fromtimestamp(updated).strftime('%Y-%m-%d %H:%M') if updated > 0 else ''
    updated = str(updated or '')
    if updated:
        said.append(str(tr('更新于 {when}', when=updated[:16].replace('T', ' '))))
    if stats.get('version') not in (None, ''):
        said.append(str(tr('版本 {version}', version=stats.get('version'))))
    if stats.get('shadow'):
        said.append(str(tr('影子模式：只影响排序')))
    return str(tr('个人学习')) + '：' + ' · '.join(said)


# ---------------------------------------------------------------------- the page's side
class StudioListenCheckMixin:
    """What the workbench page knows about the mode: on, off, and one command entry."""

    _listen_mode = False
    _listen_controller = None

    def _listen_check(self):
        if self._listen_controller is None:
            self._listen_controller = ListenCheck(self)
        return self._listen_controller

    def _set_listen_mode(self, enabled):
        enabled = bool(enabled)
        if enabled == bool(self._listen_mode):
            return bool(self._listen_mode)
        if enabled:
            if not self._listen_check().enter():
                return False
            self._listen_mode = True
            return True
        self._listen_mode = False
        self._listen_check().leave()
        return False

    def _toggle_listen_mode(self):
        return self._set_listen_mode(not self._listen_mode)

    def _listen_run(self, action):
        return bool(self._listen_mode and self._listen_check().run(action))

    def _listen_project_closed(self):
        if offer := getattr(self, '_listen_offer', None):
            offer.dismiss()
        if self._listen_mode:
            self._set_listen_mode(False)
        if self._listen_controller is not None:
            self._listen_controller.drop()
        show_entry_count(self, None)

    def _listen_shutdown(self):
        if self._listen_controller is not None:
            self._listen_controller.shutdown()


def listen_callbacks(page):
    """The ``studio.listen`` commands for the page's command table (the assistant and scripts use it;
    keys reach them through the item list only)."""
    return {'listen.'+name: (lambda action='listen.'+name: page._listen_run(action)) for name in ACTIONS}


def install_listen_entry(page, track_layout):
    """「听校」 beside 全部 / 建议确认 / 需要检查: the way into the mode."""
    from .studio_workspace import CountChip
    button = CountChip('听校', 'listen')
    button.setObjectName('filterChip')
    button.setProperty('listenEntry', True)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setMinimumWidth(0)
    button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    bind_text(button, '听校')
    bind_text(button, '智能听校：逐处听原声，一个键决定是多字、确实有说还是要改', property='toolTip')
    button.clicked.connect(lambda _checked=False: page._set_listen_mode(True))
    track_layout.addWidget(button, 1)
    page.listen_entry_chip = button
    # Four segments share the track's width. The language pass would hold each one as wide as its
    # full text, and four of those are wider than the list at its usual width: they ran into each
    # other. Left free, a segment paints its short word (建议 / 检查) when it is narrow.
    for chip in (*page.cue_filter_buttons.values(), button):
        chip.setProperty('flexibleWidth', True)
    return button


def show_entry_count(page, count):
    chip = getattr(page, 'listen_entry_chip', None)
    if chip is not None:
        chip.setText(str(tr('听校')) if count is None else f"{tr('听校')} {int(count)}")


# ---------------------------------------------------------------------- 标记为识别修正
class _CorrectionOffer(QPushButton):
    """Debounced edit suggestion. No interruption, automatic classification or automatic learning."""

    def __init__(self, page):
        super().__init__(page.cue_filter_track.parentWidget())
        self.page = page
        self.setObjectName('filterChip')
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        bind_text(self, '这像是识别错误，标记这次修正？')
        self.parentWidget().layout().addWidget(self)
        self.expiry = QTimer(self)
        self.expiry.setSingleShot(True)
        self.expiry.timeout.connect(self.dismiss)
        self.clicked.connect(self._accept)
        self.dismiss()

    def offer(self, cue_id, before, after):
        self.change = (self.page.project, cue_id, before, after)
        self.setToolTip(f'{before} → {after}')
        self.show()
        self.expiry.start(12000)

    def dismiss(self):
        self.change = None
        self.expiry.stop()
        self.hide()

    def _accept(self):
        change = self.change
        self.dismiss()
        if not change:
            return
        project, cue_id, before, after = change
        cue = _cue_of(self.page, cue_id)
        from ..glossary import listen_learning
        if (project is self.page.project and cue is not None and cue.text == after
                and not commands.locked_reason(project, cue, self.page)
                and listen_learning.recommend(before, after)):
            open_recognition_fix(self.page, cue_id, original=before)


def offer_recognition_fix(page, cue_id, before, after):
    offer = getattr(page, '_listen_offer', None)
    if offer is not None:
        offer.dismiss()
    if (getattr(page, '_listen_mode', False) or not getattr(page, 'cue_filter_track', None)
            or not page.cue_filter_track.isVisible() or page.project is None):
        return
    from ..glossary import listen_learning
    if listen_learning.recommend(before, after):
        if offer is None:
            offer = page._listen_offer = _CorrectionOffer(page)
        offer.offer(cue_id, before, after)


def _text_before_edit(page, cue_id):
    """The caption's text before its latest edit in this session's history, else the one recognised
    sentence it was made from, else ''. Only a first guess: the user sees and corrects it."""
    project = page.project
    cue = _cue_of(page, cue_id)
    if cue is None:
        return ''

    def texts(command):
        if command is None:
            return
        for index in range(command.childCount()-1, -1, -1):
            yield from texts(command.child(index))
        before = getattr(command, 'before', None)
        if isinstance(before, dict) and 'text' in before and str(getattr(command, 'cue_id', '')) == str(cue_id):
            yield str(before['text'])

    stack = page.undo_stack
    try:
        for index in range(stack.index()-1, -1, -1):
            for text in texts(stack.command(index)):
                if text != cue.text:
                    return text
    except Exception:
        pass
    try:
        from ..projects.document_read import read_value
        evidence = read_value(project, 'generation_metadata', 'evidence', None) or {}
        refs = list(getattr(cue, 'evidence_refs', ()) or ())
        if len(refs) == 1 and isinstance(evidence.get(refs[0]), dict):
            row = evidence[refs[0]]
            source = (row.get('caption_arbitration') or {}).get('provider_source') or {}
            raw = str(source.get('raw_sentence_text') or row.get('text') or '')
            users = sum(1 for other in project.cues if refs[0] in (getattr(other, 'evidence_refs', ()) or ()))
            if raw and raw != cue.text and users == 1:
                return raw
    except Exception:
        pass
    return ''


class RecognitionFixDialog(QDialog):
    """An edit already made in the workbench is marked as a recognition fix: what recognition had
    written, what kind of fix it was. The caption itself is not touched."""

    def __init__(self, page, cue_id, parent=None):
        super().__init__(parent or page.window())
        self.page, self.cue_id = page, cue_id
        self.result_of_mark = None
        cue = _cue_of(page, cue_id)
        self.current_text = cue.text if cue is not None else ''
        self.setWindowTitle(str(tr('标记为识别修正')))
        self.setMinimumWidth(520)
        box = QVBoxLayout(self)
        box.setContentsMargins(20, 16, 20, 16)
        box.setSpacing(8)
        now = QLabel()
        now.setWordWrap(True)
        now.setText(str(tr('现在的字幕：{text}', text=self.current_text)))
        box.addWidget(now)
        label = QLabel()
        bind_text(label, '识别原来写的是')
        box.addWidget(label)
        self.original = QLineEdit(_text_before_edit(page, cue_id))
        self.original.setMinimumHeight(34)
        box.addWidget(self.original)
        kind = QLabel()
        bind_text(kind, '这次修改是')
        box.addWidget(kind)
        holder = QWidget()
        flow = parts.FlowLayout(holder, spacing=4, line_spacing=4)
        self.intents = {}
        for intent, title in parts.EDITOR_INTENTS:
            button = parts.chip(title, intent)
            button.clicked.connect(lambda _checked=False, value=intent: self._picked(value))
            flow.addWidget(button)
            self.intents[intent] = button
        # The workbench's own look of a chosen chip: a dressed dialog draws every button alike,
        # and the chosen kind could not be told from the others.
        from ..design.tray_colours import tray_colours
        tray = tray_colours(parts.theme())
        holder.setObjectName('listenFixKinds')
        holder.setStyleSheet(f'QWidget#listenFixKinds QPushButton#filterChip:checked {{ background: {tray.accent}; '
                             f'color: {tray.on_accent}; border-color: {tray.accent}; }}')
        box.addWidget(holder)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        box.addWidget(self.hint)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        box.addWidget(self.buttons)
        self._manual = False
        self.original.textChanged.connect(self._typed)
        self._typed(self.original.text())

    def intent(self):
        return next((key for key, button in self.intents.items() if button.isChecked()), None)

    def _choose(self, intent):
        for key, button in self.intents.items():
            button.setChecked(key == intent)

    def _picked(self, intent):
        self._manual = True
        self._choose(intent)
        self._say()

    def _typed(self, text):
        if not self._manual:
            found = commands.classify_intent(text, self.current_text) if text and text != self.current_text else {}
            self._choose(found.get('intent'))
        self._say()

    def _say(self, problem=''):
        text, intent = self.original.text(), self.intent()
        if problem:
            self.hint.setText(str(problem))
        elif not text or text == self.current_text:
            bind_text(self.hint, '写下识别原来的文字（和现在的字幕不同），再保存。')
        elif intent is None:
            bind_text(self.hint, '少掉的是重复或语气的字：是没说（识别多写了），还是说了但你不要？选一个再保存。')
        elif intent == 'CREATIVE_EDIT':
            bind_text(self.hint, '按剪辑改写记下：不会用来学习。')
        else:
            bind_text(self.hint, '只记下这次修正，字幕本身不会再改。')
        save = self.buttons.button(QDialogButtonBox.StandardButton.Save)
        if save is not None:
            save.setEnabled(bool(text) and text != self.current_text and intent is not None)

    def accept(self):
        text, intent = self.original.text(), self.intent()
        if not text or text == self.current_text or intent is None:
            self._say()
            return
        cue = _cue_of(self.page, self.cue_id)
        if cue is None or cue.text != self.current_text or commands.locked_reason(self.page.project, cue, self.page):
            self._say(tr('这条字幕已更改或锁定，未标记。'))
            return
        try:
            self.result_of_mark = commands.mark_recognition_fix(self.page, self.cue_id, text, edit_intent=intent)
        except commands.DecisionRefused as exc:
            self._say(tr(str(exc)))
            return
        except Exception:
            self._say(tr('没有记下：这条字幕现在不能标记。'))
            return
        if not self.result_of_mark.ok:
            self._say(tr(str(self.result_of_mark.message)))
            return
        super().accept()


def open_recognition_fix(page, cue_id, *, original=None):
    if page.project is None or _cue_of(page, cue_id) is None:
        return None
    dialog = RecognitionFixDialog(page, cue_id)
    if original is not None:
        dialog.original.setText(original)
    page._listen_fix_dialog = dialog
    if dialog.exec() != QDialog.DialogCode.Accepted or dialog.result_of_mark is None:
        return None
    learned = (dialog.result_of_mark.learned or {}).get('learned')
    bind_text(page.save_state, '已标记为识别修正，并记成一条学习样本' if learned else '已标记为识别修正')
    return dialog.result_of_mark


def add_recognition_fix_menu(page, menu, cue_id):
    """「标记为识别修正…」 in a caption's menu: a normal edit only becomes a sample when the user says so."""
    action = menu.addAction(str(tr('标记为识别修正…')), lambda: open_recognition_fix(page, cue_id))
    action.setObjectName('markRecognitionFix')
    if (os.environ.get("TWOBYTEASR_EVIDENCE_PROOFREAD", "") not in ("0", "off", "false")
            and label_set.info(page.project) is None):
        def show_card():
            from .evidence_proofread_ui import show_evidence
            show_evidence(page, cue_id)
        menu.addAction(str(tr("证据听校")), show_card).setObjectName("evidenceProofreadEntry")
    return action
