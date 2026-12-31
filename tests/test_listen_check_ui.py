"""智能听校在工作台里：进出、按键、每种决定、撤销、锁定与过期、打字时按键无效、连按一百次、没有学习模块。"""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import time

import pytest
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QInputMethodEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QMenu

from tests.test_listen_candidates import entry, evidence_row, project, words
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.studio import listen_check_ui as ui
from twobyteasr.studio import listen_check_widgets as parts
from twobyteasr.studio.studio_ui import SubtitleStudioPage
from twobyteasr.subtitle_rules import listen_candidates as lc
from twobyteasr.subtitle_rules.current_issues import DECISIONS
from twobyteasr.timeline import listen_commands as cmd


class FakePlayer(QObject):
    """Stands in for the sound device: the same surface as ``ListenPlayer``, and it keeps what was asked."""
    state_changed = Signal(str, str)
    failed = Signal(str, str)
    position = Signal(str, float)
    identity_checked = Signal(str, object)
    passed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.reach = True                 # a play runs past the doubtful part at once, unless a test says it has not yet
        self.loop, self.repeat_pause_ms, self.rate, self.before, self.after = False, 600, 1.0, .8, .6
        self.scope, self.vocals, self.state, self.item_id, self.last_request = 'suspect', False, '', '', None
        self.plays, self.fetched, self.stops, self.closed = [], [], 0, False

    def play(self, project, item, *, scope=None):
        self.item_id, self.state = item['id'], 'playing'
        self.plays.append((item['id'], self.scope, self.rate))
        self.state_changed.emit(self.item_id, 'playing')
        if self.reach:
            self.passed.emit(self.item_id)
        return True

    def stop(self):
        was, self.state = self.state, ''
        self.stops += 1
        if was:
            self.state_changed.emit(self.item_id, '')

    def toggle(self):
        self.stop()

    def prefetch(self, project, item):
        self.fetched.append(item['id'])
        return True

    def waveform(self, bins=240):
        return None

    def confirm_identity(self, project, item):
        return False

    def shutdown(self):
        self.closed = True


class Learning:
    def __init__(self):
        self.records, self.revoked, self.advice = [], [], {}

    def record(self, record, *, item, context):
        if getattr(self, 'keeps', False) and ((item or {}).get('media') or {}).get('verified') is False:
            # as the real store answers an unheard decision that repeats an older, heard answer
            return dict(sample_id=None, learned=False, reason='nothing_to_learn', kept_sample='s-kept')
        self.records.append(record)
        return dict(sample_id=f's{len(self.records)}', learned=True, reason='stored')

    def revoke(self, decision_id):
        self.revoked.append(decision_id)
        return True

    def stats(self, context=None):
        return dict(confirmed_errors=len(self.records), confirmed_real=2, samples=len(self.records)+2, model_samples=1,
                    updated_at='2026-12-24T03:10:00', version=3, shadow=True)

    def advise(self, items, context):
        return dict(self.advice)


LINES = ['今天去哪里啊', '我先看看这个', '然后把它拿过来吧', '好的没问题', '嗯那就这样', '下一个是什么']


def sample():
    """Six captions: a doubtful last word, a doubtful first word, a last word for moving, one the program removed."""
    removed = dict(text='啊', start=13.25, end=13.5, evidence=dict(policy='tail-evidence-v3', where='final_word', signs=['own_row'],
                   main=dict(state='silent'), facts=dict(voiced=0., room=.5, no_voice=True), sound=dict(gain=-9., heard=0.)))
    rows = {3: evidence_row(12., '好的没问题', raw='好的没问题啊', word_rows=words(12., '好的没问题啊'), recording_edit=dict(
        kind='remove_verified_tail', before='好的没问题啊', after='好的没问题', start=13.25, end=13.5,
        verified_by='tail-evidence-v3', evidence=removed['evidence'], words=[removed]))}
    return project(LINES, rows=rows, final_words=[
        entry(1.25, '啊', LINES[0], sound=dict(gain=-8.5, other=.3, heard=.0, near=.0)),
        entry(4.0, '我', LINES[1], where='first_word'),
        entry(9.75, '吧', LINES[2]),
        entry(16.0, '嗯', LINES[4], where='first_word'),
        entry(21.25, '么', LINES[5])])


@pytest.fixture
def studio(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(ui, 'make_player', FakePlayer)
    ui.save_options(dict(ui.DEFAULTS))                  # the settings file is shared by the tests of one run
    pages = []

    def open_(p, learning=None, name='listen'):
        monkeypatch.setattr(cmd, '_learning', lambda: learning)
        path = save_project(p, tmp_path / f'{name}.2byteproj')
        page = SubtitleStudioPage()
        monkeypatch.setattr(page.video, "load", lambda *_a, **_k: None)
        monkeypatch.setattr(page, "_generate_waveform", lambda *_a, **_k: None)
        page.resize(1600, 950)
        page.show()
        page.open_project(path)
        app.processEvents()
        assert page.project is not None
        pages.append(page)
        return page

    yield open_
    for page in pages:
        page.close_page()


def enter(page):
    page.listen_entry_chip.click()
    assert page._listen_mode
    control = page._listen_check()
    QApplication.setActiveWindow(page.window())
    control.panel.view.setFocus()
    QApplication.processEvents()
    return control, control.panel.view


def text(page, cue_id):
    return next(cue for cue in page.project.cues if cue.id == cue_id).text


def saved(page):
    return page.project.studio_state.get(DECISIONS, {})


def go(control, cue_id, heard=True):
    """Select the item of this caption without playing. ``heard``: the person has already listened to
    it (a decision by ear is a sample only then; playing itself has its own tests)."""
    row = next(row for row in range(control.panel.model.rowCount()) if control.panel.model.item(row)['cue_id'] == cue_id)
    control._quiet = True
    try:
        control.select_row(row)
    finally:
        control._quiet = False
    control.show_item()
    if heard:
        control._heard[control.current_item()['id']] = True
    else:
        control._heard.pop(control.current_item()['id'], None)
    return control.current_item()


def settle(ms=30):
    QTest.qWait(ms)
    QApplication.processEvents()


def test_listening_borrows_the_first_run_hint_space_only_until_exit(studio):
    page = studio(sample(), Learning())
    page.resize(1600, 900)
    page.teach_banner.show()
    settle()
    assert page.teach_banner.isVisible()
    page._pending_review_start = (id(page.project), page.session.generation)
    control, view = enter(page)
    settle()
    assert page._pending_review_start is None and not page._review_mode
    assert not page.teach_banner.isVisible()
    assert control.strip.play_button.isVisible() and control.strip.buttons['confirm_extra'].key_label.isVisible()
    assert all(view.viewport().rect().contains(view.visualRect(view.model().index(i))) for i in range(2))
    assert page.video.height() >= 180
    control.panel.back_button.click()
    assert page.teach_banner.isVisible()
    page.teach_close.click()
    control, view = enter(page)
    QTest.keyClick(view, Qt.Key_Escape)
    assert not page._listen_mode and not page.teach_banner.isVisible()


def test_the_mode_takes_the_lists_place_and_gives_it_back(studio):
    page = studio(sample(), Learning())
    assert page.listen_entry_chip.text() == '听校' and not page._listen_mode
    page._set_review_mode(True)
    control, view = enter(page)
    assert not page._review_mode                        # 听校 and the per-caption review never run together
    assert page.cue_list_stack.currentWidget() is control.panel and control.frame.isVisible()
    assert not page.review_summary_strip.isVisible()
    model = control.panel.model
    assert model.rowCount() == 6 and view.currentIndex().row() == 0 and QApplication.focusWidget() is view
    assert control.panel.chips['top'].text() == '最值得确认 6' and control.panel.chips['top'].isChecked()
    assert control.panel.filter_text('done') == '已处理 0' and set(control.panel.chips) == {'top', 'extra', 'missing', 'break', 'dispute'}
    assert control.panel.more.text() == '更多 ▾' and not control.panel.more.isChecked()
    assert not view.findChildren(QLineEdit) and len(view.viewport().children()) <= 2     # painted rows, no row widgets
    assert control.player.plays == []                   # nothing sounds before the user asks
    assert control.strip.stats.text().startswith('个人学习：确认过的错误 0 · 确认确实有说 2 · 学习样本 2')
    assert '%' not in control.strip.stats.text() and '％' not in control.strip.stats.text()
    assert not control.strip.details_scroll.isVisible() and control.strip.buttons['confirm_extra'].isEnabled()
    assert control.strip.buttons['confirm_extra'].key_label.text() == 'A'
    assert control.strip.buttons['move_next'].key_label.text() == 'Shift+F'
    # Esc leaves; the caption list is back with its own filter.
    QTest.keyClick(view, Qt.Key_Escape)
    assert not page._listen_mode and page.cue_list_stack.currentIndex() == 0 and not control.frame.isVisible()
    assert page.listen_entry_chip.text() == '听校 6'
    # Four segments share a narrow track: the language pass does not hold them at their full
    # text's width (they ran into each other in the real window), they stay equal and apart.
    from twobyteasr import i18n, i18n_widgets
    page.cue_filter_track.setFixedWidth(330)
    i18n_widgets.apply(page.cue_filter_track, i18n.current_language())
    QApplication.processEvents()
    segments = [*page.cue_filter_buttons.values(), page.listen_entry_chip]
    assert all(segments[index].geometry().right() < segments[index+1].geometry().x() for index in range(3))
    assert segments[-1].geometry().right() <= 330 and max(s.width() for s in segments)-min(s.width() for s in segments) <= 2
    # The other ways out: a caption filter, the per-caption review, closing the project.
    enter(page)
    page._set_cue_filter('all')
    assert not page._listen_mode and page.cue_list_stack.currentIndex() == 0
    enter(page)
    page._set_review_mode(True)
    assert not page._listen_mode
    page._set_review_mode(False)
    control, view = enter(page)
    page._close_project_session('test')
    assert not page._listen_mode and control.items.items == [] and page.listen_entry_chip.text() == '听校'


def test_each_key_takes_its_decision_as_one_undo_step(studio):
    learning = Learning()
    page = studio(sample(), learning)
    control, view = enter(page)
    stack = page.undo_stack
    # A: the doubtful last word goes; one history step; the next open item is selected and played.
    first = go(control, 'c0')
    before = stack.count()
    QTest.keyClick(view, Qt.Key_A)
    assert text(page, 'c0') == '今天去哪里' and stack.count() == before+1
    entry_ = saved(page)[first['id']]
    assert (entry_['decision'], entry_['edit_intent'], entry_['learned'], entry_['status']) == (
        'confirm_extra', 'ASR_INSERTION', True, 'resolved')
    assert len(learning.records) == 1 and learning.records[0]['original_text'] == '今天去哪里啊'
    assert learning.records[0]['replacement_text'] == '今天去哪里' and learning.records[0]['command'] == 'apply_listen_decision'
    assert first['state'] == 'done' and first['decision_name'] == 'confirm_extra'
    assert control.current_item()['id'] != first['id'] and control.current_item()['state'] == 'open'
    assert control.player.plays[-1][0] == control.current_item()['id']
    assert '已确认多字' in control.strip.message.text() and '已记成一条学习样本' in control.strip.message.text()
    assert parts.state_text(first) == ('已确认多字 · 已学习', 'ok')
    # Ctrl+Z: the word is back, the sample is revoked, the list stands on that item again.
    QTest.keyClick(view, Qt.Key_Z, Qt.ControlModifier)
    settle()
    assert text(page, 'c0') == '今天去哪里啊' and first['id'] not in saved(page) and first['state'] == 'open'
    assert learning.revoked == [learning.records[0]['decision_id']] and control.current_item()['id'] == first['id']
    assert '已撤销' in control.strip.message.text()
    # Redo from the workbench brings it back, and the list follows.
    page._redo_interactive()
    settle()
    assert text(page, 'c0') == '今天去哪里' and first['state'] == 'done' and len(learning.records) == 2
    # F: the first word of c1 moves to the end of c0; every character is kept.
    head = go(control, 'c1')
    joined = text(page, 'c0')+text(page, 'c1')
    QTest.keyClick(view, Qt.Key_F)
    assert text(page, 'c0')+text(page, 'c1') == joined and text(page, 'c1') == '先看看这个' and text(page, 'c0').endswith('我')
    assert saved(page)[head['id']]['decision'] == 'move_prev' and saved(page)[head['id']]['edit_intent'] == 'WORD_BOUNDARY'
    # Shift+F: the last word of c2 moves to the head of c3.
    tail = go(control, 'c2')
    QTest.keyClick(view, Qt.Key_F, Qt.ShiftModifier)
    assert text(page, 'c2') == '然后把它拿过来' and text(page, 'c3') == '吧好的没问题'
    assert saved(page)[tail['id']]['decision'] == 'move_next'
    page.undo_stack.undo()
    settle()
    assert text(page, 'c2') == '然后把它拿过来吧' and text(page, 'c3') == '好的没问题' and tail['state'] == 'open'
    # S on a word the program removed: it is put back.
    gone = go(control, 'c3')
    assert gone['span'][0] == gone['span'][1] and gone['evidence']['action'] == 'remove'
    QTest.keyClick(view, Qt.Key_S)
    assert text(page, 'c3') == '好的没问题啊' and saved(page)[gone['id']]['edit_intent'] == 'ASR_CORRECT_KEEP'
    # X, U, K: nothing is changed and nothing is learned.
    calls = len(learning.records)
    for key, name, intent, cue_id in ((Qt.Key_X, 'editing_choice', 'CREATIVE_EDIT', 'c2'), (Qt.Key_U, 'unsure', 'UNKNOWN', 'c4'),
                                      (Qt.Key_K, 'skip', 'SKIPPED', 'c5')):
        item = go(control, cue_id)
        was = text(page, cue_id)
        QTest.keyClick(view, key)
        assert text(page, cue_id) == was and saved(page)[item['id']]['decision'] == name
        assert saved(page)[item['id']]['edit_intent'] == intent and saved(page)[item['id']]['learned'] is False
        assert '不参与学习' in control.strip.message.text()
    assert len(learning.records) == calls
    assert saved(page)[go(control, 'c5')['id']]['status'] == 'ignored'
    counts = control.items.counts()
    assert counts['open'] == 0 and counts['skipped'] == 1 and control.panel.filter_text('open') == '尚未处理 0'
    assert '这一类里的都处理完了' in control.strip.message.text() or control.current_item()['state'] != 'open'


def test_tab_walks_the_items_space_plays_and_the_sound_options_apply(studio):
    page = studio(sample(), None)
    control, view = enter(page)
    player = control.player
    QTest.keyClick(view, Qt.Key_Tab)
    assert view.currentIndex().row() == 1 and QApplication.focusWidget() is view      # Tab stays in the list
    assert player.plays[-1][0] == control.current_item()['id'] and player.fetched    # played, and the next one is fetched
    QTest.keyClick(view, Qt.Key_Backtab, Qt.ShiftModifier)
    assert view.currentIndex().row() == 0
    played = len(player.plays)
    QTest.keyClick(view, Qt.Key_Space)                  # it plays: Space stops it
    assert player.state == '' and len(player.plays) == played
    QTest.keyClick(view, Qt.Key_Space)                  # and Space again replays
    assert len(player.plays) == played+1 and player.state == 'playing'
    control.strip.scope_group.buttons['line'].click()
    control.strip.rate_group.buttons[0.5].click()
    control.strip.loop_button.click()
    assert (player.scope, player.rate, player.loop) == ('line', 0.5, True) and player.plays[-1][1:] == ('line', 0.5)
    assert QApplication.focusWidget() is view           # the sound controls never keep the focus
    stored = page._studio_preferences()['listen_check']
    assert (stored['scope'], stored['rate'], stored['loop'], stored['auto_next']) == ('line', 0.5, True, True)
    # Without auto-advance the list stays; without auto-play nothing sounds on arrival.
    control.set_option('auto_next', False)
    control.set_option('auto_play', False)
    here = control.current_item()
    QTest.keyClick(view, Qt.Key_U)
    assert control.current_item() is here and here['state'] == 'done'
    played = len(player.plays)
    QTest.keyClick(view, Qt.Key_Tab)
    assert len(player.plays) == played
    # The main transport starting ends the clip: never two sounds at once.
    QTest.keyClick(view, Qt.Key_Space)
    assert player.state == 'playing'
    control._main_playback(False)
    assert player.state == ''
    # The fold shows only what exists for this item.
    go(control, 'c0')
    control.strip.details_button.click()
    shown = control.strip.details.text()
    assert control.strip.details_scroll.isVisible() and '主识别原文' in shown and 'qwen3-asr-flash-filetrans' in shown
    assert '本地声音数值' in shown and 'gain -8.5' in shown
    assert 'FireRed' not in shown and '%' not in shown and '个人学习依据' not in shown
    # With no media the sentence says so instead of playing something else.
    assert control.strip.sound_note.text() and control.strip.sound_note.property('tone') == 'warn'
    fresh = ui.load_options(page)
    assert (fresh['auto_next'], fresh['auto_play'], fresh['scope']) == (False, False, 'line')


def test_correct_opens_an_editor_that_shows_the_kind_of_edit_before_saving(studio):
    learning = Learning()
    page = studio(sample(), learning)
    control, view = enter(page)
    editor = control.strip.editor
    item = go(control, 'c0')
    QTest.keyClick(view, Qt.Key_D)
    assert editor.isVisible() and not control.strip.decisions.isVisible() and QApplication.focusWidget() is editor.input
    assert editor.input.text() == '今天去哪里啊' and editor.input.selectedText() == '啊' and editor.intent() is None
    # Typing letters that are decision keys is just typing.
    QTest.keyClicks(editor.input, 'ask')
    assert editor.input.text() == '今天去哪里ask' and saved(page) == {} and text(page, 'c0') == '今天去哪里啊'
    # An IME composition and its commit go into the text and decide nothing.
    editor.input.setText('今天去里啊')
    editor.input.setCursorPosition(3)
    composing = QInputMethodEvent('ya', [])
    QApplication.sendEvent(editor.input, composing)
    page._studio_ime_composing = True
    QTest.keyClick(view, Qt.Key_A)
    page._studio_ime_composing = False
    commit = QInputMethodEvent()
    commit.setCommitString('那')
    QApplication.sendEvent(editor.input, commit)
    assert editor.input.text() == '今天去那里啊' and saved(page) == {}
    assert editor.intent() == 'ASR_SUBSTITUTION' and '识别错误' in editor.hint.text()
    # The kind can be changed before saving.
    editor.intents['TERMINOLOGY'].click()
    assert editor.intent() == 'TERMINOLOGY'
    editor.intents['ASR_SUBSTITUTION'].click()
    QTest.keyClick(editor.input, Qt.Key_Return)
    assert text(page, 'c0') == '今天去那里啊' and not editor.isVisible() and QApplication.focusWidget() is view
    assert saved(page)[item['id']]['decision'] == 'correct' and saved(page)[item['id']]['edit_intent'] == 'ASR_SUBSTITUTION'
    assert learning.records[-1]['edit_intent'] == 'ASR_SUBSTITUTION'
    # Dropping a filler needs the user's word: not said, or said but unwanted.
    item = go(control, 'c4')
    QTest.keyClick(view, Qt.Key_D)
    editor.input.setText('那就这样')
    assert editor.intent() is None and '选一个再保存' in editor.hint.text()
    calls = len(learning.records)
    QTest.keyClick(editor.input, Qt.Key_Return)
    assert editor.isVisible() and text(page, 'c4') == '嗯那就这样' and item['id'] not in saved(page)
    editor.intents['CREATIVE_EDIT'].click()
    assert '不会用来学习' in editor.hint.text()
    QTest.keyClick(editor.input, Qt.Key_Return)
    assert text(page, 'c4') == '那就这样' and saved(page)[item['id']]['edit_intent'] == 'CREATIVE_EDIT'
    assert saved(page)[item['id']]['learned'] is False and len(learning.records) == calls
    # Esc closes the editor and changes nothing.
    go(control, 'c5')
    QTest.keyClick(view, Qt.Key_D)
    editor.input.setText('别的')
    QTest.keyClick(editor.input, Qt.Key_Escape)
    assert not editor.isVisible() and text(page, 'c5') == '下一个是什么' and page._listen_mode
    assert QApplication.focusWidget() is view


def test_keys_belong_to_the_list_and_do_nothing_elsewhere(studio):
    page = studio(sample(), None)
    control, view = enter(page)
    go(control, 'c0')
    # With the list focused the workbench leaves the listen keys alone, and they reach the list.
    for sequence in ('A', 'S', 'D', 'F', 'Shift+F', 'X', 'U', 'K', 'Space', 'Tab', 'Shift+Tab', 'Ctrl+Z', 'Esc'):
        assert view.owns_shortcut(sequence) and page._dispatch_shortcut_sequence(sequence) is False
    assert saved(page) == {}
    # Focus in a text box: the keys are the text box's.
    page.cue_list_stack.setCurrentWidget(control.panel)
    box = QLineEdit(page)
    box.show()
    box.setFocus()
    QApplication.processEvents()
    assert QApplication.focusWidget() is box
    for sequence in ('A', 'S', 'K'):
        assert page._dispatch_shortcut_sequence(sequence) is False
    QTest.keyClicks(box, 'ask')
    assert box.text() == 'ask' and saved(page) == {} and text(page, 'c0') == '今天去哪里啊'
    box.deleteLater()
    # Focus on the timeline: A is whatever the workbench binds there, never a listen decision.
    page.timeline.setFocus()
    QApplication.processEvents()
    page._dispatch_shortcut_sequence('A')
    page._dispatch_shortcut_sequence('K')
    assert saved(page) == {} and text(page, 'c0') == '今天去哪里啊'
    # While an IME composes in a text box, the list does not claim its keys and they are no commands.
    # (A composing mark left behind with the focus outside any text box is the workbench's to clear.)
    composing = QLineEdit(page)
    composing.show()
    composing.setFocus()
    QApplication.processEvents()
    page._studio_ime_composing = True
    assert not view.owns_shortcut('A')
    assert page._dispatch_shortcut_sequence('A') is False
    page._studio_ime_composing = False
    composing.deleteLater()
    view.setFocus()
    QApplication.processEvents()
    assert saved(page) == {} and text(page, 'c0') == '今天去哪里啊'
    # Out of the mode the commands do nothing, even when asked by name.
    page._set_listen_mode(False)
    assert page._command_callbacks['listen.confirm_extra']() is False and saved(page) == {}
    # A key the user rebinds follows at once; the old one is free again.
    control, view = enter(page)
    go(control, 'c0')
    page._shortcut_values['listen.confirm_extra'] = 'Q'
    assert view.owns_shortcut('Q') and not view.owns_shortcut('A')
    QTest.keyClick(view, Qt.Key_A)
    assert saved(page) == {}
    QTest.keyClick(view, Qt.Key_Q)
    assert text(page, 'c0') == '今天去哪里' and len(saved(page)) == 1


def test_a_locked_track_and_a_changed_caption_refuse_with_a_sentence(studio):
    learning = Learning()
    page = studio(sample(), learning)
    control, view = enter(page)
    item = go(control, 'c0')
    page.project.studio_state['locked_speakers'] = ['S00']
    before = page.undo_stack.count()
    QTest.keyClick(view, Qt.Key_A)
    assert text(page, 'c0') == '今天去哪里啊' and saved(page) == {} and page.undo_stack.count() == before
    assert '锁定' in control.strip.message.text() and control.strip.message.property('tone') == 'warn'
    assert learning.records == [] and control.current_item() is item
    # A decision that changes no text is allowed on a locked caption.
    QTest.keyClick(view, Qt.Key_U)
    assert saved(page)[item['id']]['decision'] == 'unsure'
    page.project.studio_state['locked_speakers'] = []
    # The caption was changed behind the list: nothing is applied, the row shows the new text.
    item = go(control, 'c5')
    next(cue for cue in page.project.cues if cue.id == 'c5').text = '下一个是什么呢'
    QTest.keyClick(view, Qt.Key_A)
    assert text(page, 'c5') == '下一个是什么呢' and item['id'] not in saved(page)
    assert '刚改过' in control.strip.message.text()
    settle()
    assert item['text'] == '下一个是什么呢' and '刚改过' in control.strip.message.text()
    # A decision that makes no sense for the item says why and its button is off.
    inside = go(control, 'c1')                          # 「我」 at the head: it cannot move to the next caption
    assert not control.strip.buttons['move_next'].isEnabled() and '句尾' in control.strip.buttons['move_next'].toolTip()
    QTest.keyClick(view, Qt.Key_F, Qt.ShiftModifier)
    assert '句尾' in control.strip.message.text() and inside['id'] not in saved(page)


def test_a_hundred_quick_decisions_are_a_hundred_saved_decisions_and_one_learning_call_each(studio):
    lines = [f'这是第{index}句话啊' for index in range(100)]
    p = project(lines, final_words=[entry(index*4.+1.75, '啊', line) for index, line in enumerate(lines)])
    learning = Learning()
    page = studio(p, learning)
    control, view = enter(page)
    assert control.panel.model.rowCount() == 100
    before = page.undo_stack.count()
    QTest.keyClick(view, Qt.Key_Space)                  # the first one is played by hand; the rest play on arrival
    started = time.perf_counter()
    for _ in range(100):
        QTest.keyClick(view, Qt.Key_A)
    spent = time.perf_counter()-started
    assert len(saved(page)) == 100 and len(learning.records) == 100 and learning.revoked == []
    assert len({record['decision_id'] for record in learning.records}) == 100
    assert all(cue.text.endswith('句话') for cue in page.project.cues)
    assert page.undo_stack.count() == before+100 and control.items.counts()['open'] == 0
    assert control.decisions_made == 100 and len(control.player.plays) == 100    # one by hand, 99 on arrival
    assert spent < 30, spent
    settle(450)
    assert '学习样本 102' in control.strip.stats.text()


def test_decisions_work_without_the_learning_module_and_survive_reopening(studio, tmp_path):
    page = studio(sample(), None)
    control, view = enter(page)
    assert control.strip.stats.text() == '个人学习未启用：决定照常保存，不会拿去学习'
    first = go(control, 'c0')
    QTest.keyClick(view, Qt.Key_A)
    QTest.keyClick(view, Qt.Key_K)
    assert text(page, 'c0') == '今天去哪里' and saved(page)[first['id']]['learned'] is False
    assert len(saved(page)) == 2 and '学习' not in control.strip.message.text().replace('不参与学习', '')
    path = save_project(page.project, tmp_path / 'again.2byteproj')
    again = load_project(path)
    assert set(again.studio_state[DECISIONS]) == set(saved(page))
    reopened = studio(again, None, name='reopened')
    control, view = enter(reopened)
    counts = control.items.counts()
    assert counts['done'] == 1 and counts['skipped'] == 1 and counts['open'] == 4
    assert control.panel.model.rowCount() == 4          # 最值得确认 holds what is still open
    menu = control.panel.more_menu()                    # what was decided is behind 「更多」
    assert [action.data() for action in menu.actions()] == ['done', 'open', 'skipped', 'learned', 'unlearned']
    next(action for action in menu.actions() if action.data() == 'done').trigger()
    assert control.panel.more.isChecked() and control.panel.more.text().startswith('已处理 ')
    assert not any(button.isChecked() for button in control.panel.chips.values())
    assert control.panel.model.rowCount() == 1 and control.current_item()['id'] == first['id']
    assert control.current_item()['decision_name'] == 'confirm_extra'


def test_the_list_holds_ten_thousand_items_without_a_widget_per_row(studio):
    lines = [f'这是第{index}句话啊' for index in range(10_000)]
    p = project(lines, final_words=[entry(index*4.+1.75, '啊', line) for index, line in enumerate(lines)])
    page = studio(p, None)
    started = time.perf_counter()
    control, view = enter(page)
    opened = time.perf_counter()-started
    assert control.panel.model.rowCount() == 10_000 and opened < 8, opened
    assert len(view.viewport().children()) <= 2 and view.uniformItemSizes()
    started = time.perf_counter()
    for step in range(0, 10_000, 500):
        view.scrollTo(control.panel.model.index(step))
        view.viewport().repaint()
    assert time.perf_counter()-started < 5
    control.select_row(9_999)
    QTest.keyClick(view, Qt.Key_A)
    assert page.project.cues[9_999].text.endswith('句话') and control.timings['decide_ms'] < 2000


def test_a_normal_edit_becomes_a_sample_only_when_marked(studio):
    learning = Learning()
    page = studio(sample(), learning)
    page.cue_controller.set_text('c1', '我先砍砍这个', command_text='编辑原文')
    assert learning.records == []                       # a normal edit teaches nothing by itself
    menu = QMenu(page)
    action = ui.add_recognition_fix_menu(page, menu, 'c1')
    assert action.text() == '标记为识别修正…'
    dialog = ui.RecognitionFixDialog(page, 'c1')
    assert dialog.original.text() == '我先看看这个' and dialog.intent() == 'ASR_SUBSTITUTION'
    before = page.undo_stack.count()
    dialog.accept()
    assert dialog.result_of_mark is not None and text(page, 'c1') == '我先砍砍这个' and page.undo_stack.count() == before+1
    record = learning.records[-1]
    assert (record['original_text'], record['replacement_text'], record['decision']) == ('我先看看这个', '我先砍砍这个', 'correct')
    page.undo_stack.undo()
    assert learning.revoked == [record['decision_id']] and text(page, 'c1') == '我先砍砍这个'
    # Nothing to mark while the text is what recognition wrote, and a creative rewrite is never learned.
    same = ui.RecognitionFixDialog(page, 'c2')
    assert same.original.text() == '' and not same.buttons.button(same.buttons.StandardButton.Save).isEnabled()
    same.original.setText('然后把它拿过来吧吧')
    same.intents['CREATIVE_EDIT'].click()
    calls = len(learning.records)
    same.accept()
    assert same.result_of_mark is not None and len(learning.records) == calls


def test_the_statistics_line_shows_a_date_not_a_raw_clock(monkeypatch):
    """The learning store answers with seconds since 1970; the page says a day and a time."""
    import re
    from types import SimpleNamespace
    from twobyteasr.studio import listen_check_ui as ui
    monkeypatch.setattr(ui.commands, 'learning_stats', lambda project: dict(
        confirmed_errors=1, confirmed_real=2, samples=3, model_samples=0, updated_at=1798057409.0, version=6, shadow=True))
    text = ui.stats_text(None, SimpleNamespace(items=[]))
    assert '1798057409' not in text and re.search(r'20\d\d-\d\d-\d\d \d\d:\d\d', text), text
    assert text.index('1') < text.index('20'), 'the counts come before the date'


# ---------------------------------------------------------------- 复查（G2）证明过的错处


def test_a_decision_without_hearing_the_recognised_sound_is_saved_and_not_learned(studio):
    learning = Learning()
    page = studio(sample(), learning)
    control, view = enter(page)
    control.set_option('auto_next', False)
    # 没播放就按 A：字照删、决定照存，但不算样本，行尾说明原因。
    item = go(control, 'c0', heard=False)
    QTest.keyClick(view, Qt.Key_A)
    entry_ = saved(page)[item['id']]
    assert text(page, 'c0') == '今天去哪里' and entry_['decision'] == 'confirm_extra'
    assert entry_['learned'] is False and entry_['unverified'] is True
    assert learning.revoked == [record['decision_id'] for record in learning.records]   # nothing is left as a sample
    assert item['learn'] == 'unheard' and '没核对原声' in parts.state_text(item)[0]
    assert '没核对原声' in control.strip.message.text()
    # 听过再按：照常学习。
    item = go(control, 'c2', heard=False)
    QTest.keyClick(view, Qt.Key_Space)
    assert control.player.state == 'playing'
    QTest.keyClick(view, Qt.Key_S)
    entry_ = saved(page)[item['id']]
    assert entry_['learned'] is True and 'unverified' not in entry_ and item['learn'] == 'learned'
    # 播放器说放的不是识别时那个文件（或工程里没有记下可核对的文件）：听了也不算。
    control.player.sound_verified = lambda project, item: False
    item = go(control, 'c4', heard=False)
    QTest.keyClick(view, Qt.Key_Space)
    QTest.keyClick(view, Qt.Key_A)
    entry_ = saved(page)[item['id']]
    assert text(page, 'c4') == '那就这样' and entry_['learned'] is False and entry_['unverified'] is True
    # 早先听过、后来文件换了：按下决定时再核对一次，同样不算。
    item = go(control, 'c5')
    QTest.keyClick(view, Qt.Key_A)
    assert saved(page)[item['id']]['learned'] is False and saved(page)[item['id']]['unverified'] is True


def test_the_assistant_cannot_take_listen_decisions(studio):
    from twobyteasr.app.bunny_ui_control import _command_owner
    from twobyteasr.studio import shortcut_registry as registry
    learning = Learning()
    page = studio(sample(), learning)
    control, _view = enter(page)
    go(control, 'c0')
    actions = [action for action in registry.ACTIONS if action.scope == 'studio.listen']
    assert len(actions) == 13 and all(action.id in page._command_callbacks for action in actions)
    for action in actions:
        callback, why = _command_owner(page.window(), action)
        assert callback is None and '兔白不能代为决定' in why
    assert saved(page) == {} and learning.records == [] and text(page, 'c0') == '今天去哪里啊'


def test_keep_is_refused_after_the_users_own_delete_and_the_editor_does_not_preselect_a_long_cut_as_an_error(studio):
    learning = Learning()
    page = studio(sample(), learning)
    control, view = enter(page)
    control.set_option('auto_next', False)
    item = go(control, 'c0')
    QTest.keyClick(view, Qt.Key_A)
    assert text(page, 'c0') == '今天去哪里' and 'Ctrl+Z' in control.allowed(item)['keep_spoken']
    QTest.keyClick(view, Qt.Key_S)
    assert saved(page)[item['id']]['decision'] == 'confirm_extra' and text(page, 'c0') == '今天去哪里'
    assert [record['decision'] for record in learning.records] == ['confirm_extra'] and learning.revoked == []
    assert 'Ctrl+Z' in control.strip.message.text()
    # D 编辑框：删掉一大段默认算剪辑改写；删掉别处两个字仍然先当「没说」，由用户看着决定。
    editor = control.strip.editor
    go(control, 'c2')
    QTest.keyClick(view, Qt.Key_D)
    editor.input.setText('然后')
    assert editor.intent() == 'CREATIVE_EDIT'
    editor.input.setText('把它拿过来吧')
    assert editor.intent() == 'ASR_INSERTION'


# ---------------------------------------------------------------- 第二次复查（G3）证明过的错处


def test_heard_means_played_past_the_doubtful_part_with_the_volume_up(studio):
    learning = Learning()
    page = studio(sample(), learning)
    control, view = enter(page)
    control.set_option('auto_next', False)
    page.volume_slider.setValue(40)
    # 声音刚开始、还没放到疑点就按：字照删、决定照存，不算样本。
    control.player.reach = False
    item = go(control, 'c0', heard=False)
    QTest.keyClick(view, Qt.Key_Space)
    assert control.player.state == 'playing'
    QTest.keyClick(view, Qt.Key_A)
    entry_ = saved(page)[item['id']]
    assert text(page, 'c0') == '今天去哪里' and entry_['learned'] is False and entry_['unverified'] is True
    assert '没核对原声' in control.strip.message.text()
    # 工作台音量是零：放完了也没人听见。
    control.player.reach = True
    page.volume_slider.setValue(0)
    item = go(control, 'c2', heard=False)
    QTest.keyClick(view, Qt.Key_Space)
    QTest.keyClick(view, Qt.Key_S)
    entry_ = saved(page)[item['id']]
    assert entry_['decision'] == 'keep_spoken' and entry_['learned'] is False and entry_['unverified'] is True
    # 音量开着、放过了疑点：照常学习。
    page.volume_slider.setValue(2)
    item = go(control, 'c4', heard=False)
    QTest.keyClick(view, Qt.Key_Space)
    QTest.keyClick(view, Qt.Key_A)
    entry_ = saved(page)[item['id']]
    assert text(page, 'c4') == '那就这样' and entry_['learned'] is True and 'unverified' not in entry_


def test_redo_keeps_what_the_decision_knew_about_the_sound_and_a_repeated_answer_keeps_the_sample(studio):
    learning = Learning()
    page = studio(sample(), learning)
    control, view = enter(page)
    control.set_option('auto_next', False)
    # 没听就按 A，撤销，之后听了一遍，再重做：重做的还是那个「没听」的决定。
    item = go(control, 'c0', heard=False)
    key = item['id']
    QTest.keyClick(view, Qt.Key_A)
    assert saved(page)[key]['unverified'] is True and 'sound_checked' not in saved(page)[key]
    page.undo_stack.undo()
    settle(50)
    assert key not in saved(page) and text(page, 'c0') == '今天去哪里啊'
    QTest.keyClick(view, Qt.Key_Space)
    assert control._heard.get(key) is True
    page.undo_stack.redo()
    settle(50)
    assert text(page, 'c0') == '今天去哪里' and saved(page)[key]['learned'] is False and saved(page)[key]['unverified'] is True
    # 听过按了 S（已学习）；之后没再听又按了一次 S：之前那条样本留着，行尾仍是「已学习」。
    item = go(control, 'c2', heard=False)
    key = item['id']
    QTest.keyClick(view, Qt.Key_Space)
    QTest.keyClick(view, Qt.Key_S)
    first = saved(page)[key]['decision_id']
    assert saved(page)[key]['learned'] is True
    control._heard.clear()                              # e.g. the project was opened again: nothing was played yet
    learning.keeps = True                               # the store says the earlier sample stands
    QTest.keyClick(view, Qt.Key_S)
    entry_ = saved(page)[key]
    assert entry_['learned'] is True and 'unverified' not in entry_ and entry_['decision_id'] == first
    assert first not in learning.revoked
    now = control.current_item()
    assert now['id'] == key and now['learn'] == 'learned' and '已学习' in parts.state_text(now)[0]
    assert '沿用之前听过的那条学习样本' in control.strip.message.text()


def test_the_assistants_press_and_set_tools_refuse_everything_inside_the_listen_check(studio, monkeypatch):
    from twobyteasr.app import bunny_ui_control as bunny
    from twobyteasr.app.bunny_tools import ToolError
    learning = Learning()
    page = studio(sample(), learning)
    control, view = enter(page)
    go(control, 'c0')
    targets = [*control.strip.buttons.values(), control.strip.play_button, control.panel.back_button, view]
    assert len(targets) >= 10
    for widget in targets:
        monkeypatch.setattr(bunny, '_resolve', lambda window, args, kinds, widget=widget: bunny.Element(widget, 'button', '按钮'))
        with pytest.raises(ToolError) as refused:
            bunny._press(page.window(), {'ref': 'e1'})
        assert str(refused.value) == bunny.LISTEN_REFUSAL and '兔白不能代为决定' in bunny.LISTEN_REFUSAL
    control.open_editor()
    monkeypatch.setattr(bunny, '_resolve', lambda window, args, kinds: bunny.Element(control.strip.editor.input, 'text', '修改'))
    with pytest.raises(ToolError) as refused:
        bunny._set(page.window(), {'ref': 'e1', 'value': '今天去哪里'})
    assert str(refused.value) == bunny.LISTEN_REFUSAL
    assert not bunny._in_listen_check(page.volume_slider)        # the rest of the workbench is as before
    settle(50)
    assert saved(page) == {} and learning.records == [] and text(page, 'c0') == '今天去哪里啊'


def test_what_was_heard_while_the_file_was_still_compared_counts_only_when_it_is_the_recognised_one(studio):
    learning = Learning()
    page = studio(sample(), learning)
    control, view = enter(page)
    control.set_option('auto_next', False)
    page.volume_slider.setValue(40)
    player, proved = control.player, []
    player.last_request = dict(original_path='D:/long.mkv')
    player.sound_verified = lambda project, item: bool(proved)
    # 大录播还没核对完：听了、按了，决定照存，不学习。
    item = go(control, 'c0', heard=False)
    QTest.keyClick(view, Qt.Key_Space)
    QTest.keyClick(view, Qt.Key_A)
    entry_ = saved(page)[item['id']]
    assert text(page, 'c0') == '今天去哪里' and entry_['learned'] is False and entry_['unverified'] is True
    # 听了、还没按，这时核对完了，是同一个文件：现在按就算听过。
    item = go(control, 'c2', heard=False)
    QTest.keyClick(view, Qt.Key_Space)
    assert control._heard.get(item['id']) is None
    control._content_checked(dict(state='same', checked=True, path='D:/other.mkv'))      # 另一个文件的结果不相干
    assert control._heard.get(item['id']) is None
    proved.append(True)
    control._content_checked(dict(state='same', checked=True, path='D:/long.mkv'))
    assert control._heard.get(item['id']) is True
    QTest.keyClick(view, Qt.Key_S)
    assert saved(page)[item['id']]['learned'] is True
    # 核对出来不是同一个文件：之前听的那一遍永远不算，之后文件换回来也不算。
    proved.clear()
    item = go(control, 'c4', heard=False)
    QTest.keyClick(view, Qt.Key_Space)
    control._content_checked(dict(state='replaced', checked=True, path='D:/long.mkv'))
    proved.append(True)
    control._content_checked(dict(state='same', checked=True, path='D:/long.mkv'))
    assert control._heard.get(item['id']) is None
    QTest.keyClick(view, Qt.Key_A)
    assert saved(page)[item['id']]['learned'] is False
