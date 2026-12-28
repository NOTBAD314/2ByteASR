"""智能查找 in the find card, and what the search engine adds to 万能秒搜.

A stand-in answers for the program, so these always run; the engine's own tests are in native/subtitle_search.
"""
import json
import time
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QUndoStack
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from tests.subtitle_search_stand_in import install
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.studio import caption_search, palette_ask, smart_search_job
from twobyteasr.studio.quick_command_palette import HEADER, HEADER_H, ROLE, Catalog, Hit, QuickPalette, _Captions
from twobyteasr.studio.studio_find_replace import PREVIEW_HTML_ROLE, FindReplaceDialog

APP = QApplication.instance() or QApplication([])
WORDS = ('迪莫来了', '底墨走了，迪莫也走了', '没有人', '这个技能很强', '底墨回来了')


def make_project(words=WORDS):
    return SubtitleProject(media=StudioMedia('clip.mp4', duration_ms=60_000), speakers=[StudioSpeaker('S01', '兔白')],
                           cues=[StudioCue(f'c{i}', i * 1000, i * 1000 + 900, text, speaker_id='S01') for i, text in enumerate(words)])


class Page(QWidget):
    def __init__(self, project):
        super().__init__()
        self.project = project
        self.session = SimpleNamespace(project=project, undo_stack=QUndoStack(self), selected_cue_id='c0', generation=1)
        self.timeline = SimpleNamespace(active_subtitle_layer='original', translation_selected_ids=[], playhead_ms=4000)
        self.selected_cue_id, self.preferences, self.went = 'c0', {}, []

    def selected_cue_ids(self):
        return [self.session.selected_cue_id]

    def _studio_preferences(self):
        return self.preferences

    def _changed(self):
        pass

    def _show_studio_hint(self, *_args):
        pass

    def _seek(self, seconds):
        self.went.append(seconds)

    def select_cue(self, identity):
        self.went.append(identity)

    def texts(self):
        return [cue.text for cue in self.project.cues]


def until(done, seconds=10):
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, 'still waiting'
        APP.processEvents()
        time.sleep(.001)
    APP.processEvents()


@pytest.fixture
def engine(monkeypatch):
    return install(monkeypatch, places=(smart_search_job, palette_ask))


# ---------------------------------------------------------------- the find card

@pytest.fixture
def card(engine):
    page = Page(make_project())
    page.show()
    dialog = FindReplaceDialog(page, page, defer_project=True)
    dialog.present()
    APP.processEvents()
    yield page, dialog
    dialog.reject()
    page.close()


def search(dialog, needle, replacement=''):
    dialog.find_edit.setText(needle)
    dialog.replace_edit.setText(replacement)
    dialog._do_preview()
    until(lambda: not dialog._search_timer.isActive() and not dialog._search_pending)


def rows(dialog):
    return [([hit.original for hit in row], dialog.preview.item(at).checkState() == Qt.CheckState.Checked)
            for at, row in enumerate(dialog._preview_row_hits)]


def test_off_until_asked_for_and_then_only_words_as_typed_come_ticked(card):
    _page, dialog = card
    assert dialog.smart_box.isVisible() and not dialog.smart_box.isChecked()
    search(dialog, '迪莫', '迪摩')
    assert rows(dialog) == [(['迪莫'], True), (['迪莫'], True)] and not dialog.smart_note.isVisible()
    dialog.smart_box.click()
    search(dialog, '迪莫', '迪摩')
    # The caption with both has a row for each, so that ticking one never takes the other along.
    assert sorted(rows(dialog)) == [(['底墨'], False), (['底墨'], False), (['迪莫'], True), (['迪莫'], True)]
    assert dialog.smart_note.isVisible() and '2' in dialog.smart_note.text()
    shown = [dialog.preview.item(at).data(PREVIEW_HTML_ROLE) for at in range(4)]
    assert ['同音' in html for html in shown] == [words == ['底墨'] for words, _ticked in rows(dialog)]


def test_replacing_changes_what_is_ticked_and_one_undo_takes_it_back(card):
    page, dialog = card
    dialog.smart_box.click()
    search(dialog, '迪莫', '迪摩')
    dialog.apply_and_close()
    until(lambda: not dialog.isVisible())
    assert page.texts() == ['迪摩来了', '底墨走了，迪摩也走了', '没有人', '这个技能很强', '底墨回来了']
    page.session.undo_stack.undo()
    assert page.texts() == list(WORDS) and page.session.undo_stack.count() == 1


def test_a_guess_is_replaced_once_it_is_ticked(card):
    page, dialog = card
    dialog.smart_box.click()
    search(dialog, '迪莫', '迪莫')           # correct what only sounds like it; the right ones are not even listed
    assert rows(dialog) == [(['底墨'], False), (['底墨'], False)]
    assert not dialog.all_button.isEnabled() and not dialog.next_button.isEnabled()
    dialog.preview.item(1).setCheckState(Qt.CheckState.Checked)
    assert dialog.all_button.isEnabled()
    dialog.all_button.click()
    until(lambda: not dialog._search_timer.isActive() and not dialog._search_pending)
    assert page.texts() == [*WORDS[:4], '迪莫回来了']


def test_the_words_that_were_changed_are_what_is_learned(card):
    _page, dialog = card
    dialog.smart_box.click()
    search(dialog, '迪莫', '迪莫')
    hits = dialog._preview_hits
    assert dialog._apply_extras(hits)['learn_pair'] == ('底墨', '迪莫')       # not (迪莫, 迪莫), which was typed
    search(dialog, '迪莫', '火花')
    assert 'learn_pair' not in dialog._apply_extras(dialog._preview_hits)      # two spellings: neither is learned


def test_a_pattern_is_never_searched_smartly(card, engine):
    _page, dialog = card
    dialog.smart_box.click()
    dialog.regex_box.click()
    assert not dialog.smart_box.isEnabled() and not dialog._smart_on()
    search(dialog, '迪.')
    assert rows(dialog) == [(['迪莫'], True), (['迪莫'], True)]
    dialog.regex_box.click()
    assert dialog.smart_box.isEnabled() and dialog._smart_on()


def test_an_engine_that_fails_says_so_and_the_ordinary_search_still_works(card, monkeypatch):
    _page, dialog = card
    dialog.smart_box.click()
    broken = SimpleNamespace(find=lambda *_args, **_more: (_ for _ in ()).throw(caption_search.SearchFailed('some reason')))
    monkeypatch.setattr(smart_search_job, 'shared', lambda: broken)
    search(dialog, '迪莫')
    assert '智能查找没有回应' in dialog.status_label.text() and 'some reason' not in dialog.status_label.text()
    dialog.smart_box.click()
    search(dialog, '迪莫')
    assert rows(dialog) == [(['迪莫'], True), (['迪莫'], True)]


def test_an_empty_list_names_the_smart_search_only_where_it_would_help(card):
    _page, dialog = card
    search(dialog, '底末')
    assert '智能查找' in dialog._empty_hint.text()
    dialog.smart_box.click()
    search(dialog, '查无此词')
    assert '智能查找' not in dialog._empty_hint.text()


def test_the_choice_is_kept(card):
    from twobyteasr.app.application_settings import studio_settings_path
    page, dialog = card
    dialog.smart_box.click()
    page.preferences = json.loads(studio_settings_path().read_text(encoding='utf8'))['studio_preferences']
    assert page.preferences['find_smart'] is True
    again = FindReplaceDialog(page, page, defer_project=True)
    assert again.smart_box.isChecked()
    dialog.smart_box.click()
    assert json.loads(studio_settings_path().read_text(encoding='utf8'))['studio_preferences']['find_smart'] is False
    again.deleteLater()


def test_building_the_card_ahead_of_use_shows_no_window(engine):
    class Shown(QObject):
        windows = []

        def eventFilter(self, widget, event):
            if event.type() == QEvent.Type.Show and isinstance(widget, QWidget) and widget.isWindow():
                self.windows.append(widget)
            return False

    page = Page(make_project())
    page.show()
    APP.processEvents()
    watch = Shown()
    APP.installEventFilter(watch)
    try:
        dialog = FindReplaceDialog(page, page, defer_project=True)
        APP.processEvents()
        assert watch.windows == []          # one that comes up, even for a moment, takes the keyboard from the page
    finally:
        APP.removeEventFilter(watch)
    dialog.deleteLater()
    page.close()


def test_without_the_engine_the_card_has_no_such_option(monkeypatch):
    monkeypatch.setattr(caption_search, 'program', lambda: None)
    page = Page(make_project())
    page.preferences = {'find_smart': True}         # kept from a build that had it
    page.show()
    dialog = FindReplaceDialog(page, page, defer_project=True)
    try:
        dialog.present()
        assert not dialog.smart_box.isVisible() and not dialog._smart_on()
        search(dialog, '底末')
        assert '智能查找' not in dialog._empty_hint.text()
        search(dialog, '迪莫')
        assert rows(dialog) == [(['迪莫'], True), (['迪莫'], True)]
    finally:
        dialog.reject()
        page.close()


# ---------------------------------------------------------------- 万能秒搜

def open_palette(page, extra=()):
    captions = _Captions(page)
    captions.prepare()
    jump = lambda identity, start: page.went.append((identity, start))
    palette = QuickPalette(Catalog(list(extra), captions=captions, jump=jump), page)
    palette.show()
    palette_ask.attach(page, palette, captions)
    return palette


def headers(palette):
    data = [palette.results.item(at).data(ROLE) for at in range(palette.results.count())]
    return [entry[1:] for entry in data if entry[0] == HEADER]


@pytest.fixture
def palette(engine):
    page = Page(make_project())
    page.show()
    palette = open_palette(page)
    yield page, palette
    palette.reject()
    page.close()


def test_captions_that_sound_like_it_come_below_the_ones_that_say_it(palette):
    _page, palette = palette
    palette.query.setText('迪莫')
    at_once = [hit.title for hit in palette.hits]
    assert at_once == ['迪莫来了', '底墨走了，迪莫也走了']
    until(lambda: len(palette.hits) > 2)
    assert [hit.title for hit in palette.hits] == [*at_once, '底墨回来了']      # the second holds both and is listed once
    assert palette.hits[-1].hint == '同音' and palette.hits[-1].marked == {0, 1} and palette.current_index() == 0


def test_a_sentence_is_answered_and_says_how_it_was_read(palette):
    page, palette = palette
    palette.query.setText('刚刚那个技能')
    assert palette.hits == []
    until(lambda: palette.hits)
    assert headers(palette) == [('问一句话', '找「技能」 · 最近的先列')]
    assert [(hit.title, hit.note) for hit in palette.hits] == [('这个技能很强', '00:03.000 · 兔白')]
    assert palette.count.text() == '1 项' and palette.details.text() == ''
    palette.execute()
    assert page.went == [3.0, 'c3']


def test_a_sentence_without_an_answer_still_says_how_it_was_read(palette):
    _page, palette = palette
    palette.query.setText('刚刚那个宝箱')
    until(lambda: headers(palette))
    assert headers(palette) == [('问一句话', '找「宝箱」 · 最近的先列')] and palette.hits == []
    assert palette.results.maximumHeight() >= HEADER_H and palette.details.text() == '没有匹配项' and palette.count.text() == ''
    QTest.keyClick(palette.query, Qt.Key.Key_Return)
    assert palette.isVisible()


def test_the_question_carries_the_moment_it_is_asked_at(palette, engine):
    page, palette = palette
    palette.query.setText('刚刚那个技能')
    until(lambda: palette.hits)
    moment = next(fields['moment'] for do, fields in engine[1][0].asked if do == 'ask')
    assert (moment['project_id'], moment['at_ms'], moment['key']) == ('palette', 4000, 'c0')


def test_an_answer_to_something_else_is_dropped(palette):
    _page, palette = palette
    palette.query.setText('没有人')
    until(lambda: not palette.asker.pause.isActive() and not palette.asker.cancel.is_set())      # the new question is out
    before = palette.more
    palette.asker.show_answer('刚刚那个技能', '找「技能」', {'total': 1, 'results': [{'start_ms': 0, 'captions': [], 'sounds': []}]})
    assert palette.more is before and [hit.title for hit in palette.hits] == ['没有人']


def test_a_late_answer_never_moves_the_line_the_user_went_to(palette):
    _page, palette = palette
    palette.query.setText('迪莫')
    QTest.keyClick(palette.query, Qt.Key.Key_Down)
    chosen = palette.hits[palette.current_index()].title
    until(lambda: palette.more[0] == '迪莫')
    QTest.qWait(30)
    assert palette.current_index() == 1 and palette.hits[1].title == chosen and len(palette.hits) == 2


@pytest.mark.parametrize('late', ['answer', 'library'])
def test_what_comes_late_never_takes_a_reason_away(engine, late):
    """Return on something that does not fit says what to select first; that has to stay readable."""
    page = Page(make_project())
    page.show()
    palette = open_palette(page, [Hit('画面效果', '迪莫滤镜', '', lambda: None, check=lambda: '先选中视频片段')])
    try:
        palette.query.setText('迪莫滤镜')
        QTest.keyClick(palette.query, Qt.Key.Key_Return)
        assert palette.isVisible() and palette.details.text() == '先选中视频片段'
        if late == 'answer':
            palette.heard('迪莫滤镜', [('字幕', '', [Hit('字幕', '底墨回来了', '', lambda: None)])])
        else:
            palette.vault_ready(SimpleNamespace(search=lambda *_args, **_more: []))
        assert palette.details.text() == '先选中视频片段' and len(palette.hits) == 1
        palette.query.setText('迪莫')
        assert palette.details.text() == ''
    finally:
        palette.reject()
        page.close()


def test_closing_cancels_the_question(palette):
    _page, palette = palette
    palette.query.setText('迪莫')
    assert palette.asker.pause.isActive()
    palette.reject()
    assert not palette.asker.pause.isActive() and palette.asker.cancel.is_set()


def test_a_broken_engine_leaves_the_palette_as_it_was(palette, monkeypatch):
    _page, palette = palette
    asked = []
    monkeypatch.setattr(palette_ask, 'shared', lambda: asked.append(1) or (_ for _ in ()).throw(caption_search.SearchFailed('gone')))
    palette.query.setText('迪莫')
    until(lambda: asked)
    QTest.qWait(50)
    assert [hit.title for hit in palette.hits] == ['迪莫来了', '底墨走了，迪莫也走了']


def test_without_the_engine_nothing_is_asked(monkeypatch):
    monkeypatch.setattr(caption_search, 'program', lambda: None)
    page = Page(make_project())
    page.show()
    palette = open_palette(page, [Hit('命令', '导出视频', '', lambda: None)])
    try:
        placeholder = palette.query.placeholderText()
        assert not hasattr(palette, 'asker') and '刚刚' not in placeholder
        palette.query.setText('刚刚那个技能')
        QTest.qWait(palette_ask.PAUSE_MS + 60)
        assert palette.hits == []
    finally:
        palette.reject()
        page.close()


def test_a_sound_is_listed_by_its_kind():
    answer = {'total': 1, 'results': [{'start_ms': 61_600, 'captions': [], 'sounds': [{'kind': 'laugh'}]}]}
    went = []
    hit, = palette_ask.hits_of(answer, lambda *where: went.append(where), {})
    assert hit.title == '笑声' and hit.note == '01:01.600'
    hit.run()
    assert went == [(None, 61_600)]
