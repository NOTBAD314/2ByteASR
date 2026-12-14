"""这次用哪些词库: the window's own answers, through its real buttons (2026-12-12)."""
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor, QUndoStack
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton, QWidget

from twobyteasr.glossary import multilingual_terms as m
from twobyteasr.glossary import translation_terms as t
from twobyteasr.glossary.term_window import WORD, TermWindow
from twobyteasr.glossary.translation_terms_ui import captions_of, project_widget
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from tests.test_multilingual_terms import store    # noqa: F401 - fixture: an isolated personal glossary
from tests.test_term_usage import LINES, _library

APP = QApplication.instance() or QApplication([])


@pytest.fixture
def libraries(store):
    return (_library(store, '鳴潮', [('長離', '长离'), ('ブラント', ''), ('ローバー', '漂泊者')]),
            _library(store, '节目', [('ローバー', 'Rover')]))


def wait(ready, ms=8000):
    for _ in range(ms // 20):
        if ready(): return True
        QTest.qWait(20)
    return bool(ready())


def open_window(policy=None, *, source_ids=(), lines=LINES, direction=('ja', 'zh-Hans')):
    window = TermWindow(policy or {}, source_ids=None if source_ids is None else list(source_ids), direction=direction,
                        lines=[(cue_id, n * 5000, text) for n, (cue_id, text) in enumerate(lines)])
    window.show()
    assert wait(lambda: window.usage is not None and (not window.lines or window._suggestions_ready), 8000)
    return window


def name_row(window, source):
    return next(row for row in window.name_rows if row.source == source)


def test_only_the_switches_decide_and_both_uses_are_one_undo_step(store, libraries):
    game, show = libraries
    p = SubtitleProject(StudioMedia('missing.mp4', duration_ms=9000), cues=[StudioCue('a', 0, 900, '長離さん')],
                        glossary_ids=['test'], generation_metadata={'language': {'code': 'ja'}})
    stack, parent = QUndoStack(), QWidget()
    page = SimpleNamespace(project=p, session=SimpleNamespace(project=p, undo_stack=stack), _changed=lambda: None)
    widget = project_widget(page, parent)
    from PySide6.QtCore import QTimer
    def choose():
        window = QApplication.activeModalWidget()
        assert isinstance(window, TermWindow) and window.rows['test'].source.isChecked()
        assert (window.source_language, window.target_language) == ('ja', 'zh-Hans')
        window.rows['test'].source.click(); window.rows[game].source.click(); window.rows[game].translate.click()
        window.use_button.click()
    QTimer.singleShot(30, choose); widget.edit()
    stored = p.generation_metadata[t.KEY]
    assert p.glossary_ids == [game] and stored['enabled'] and stored['concept_library_ids'] == [game]
    assert stored['libraries'] == [] and stack.count() == 1
    QTimer.singleShot(30, lambda: QApplication.activeModalWidget().use_button.click()); widget.edit()
    assert stack.count() == 1                   # the same answer again is not another step
    stack.undo()
    assert p.glossary_ids == ['test'] and t.KEY not in p.generation_metadata
    parent.close()


def test_rows_show_what_these_captions_use_and_what_is_missing(store, libraries):
    game, show = libraries
    window = open_window(dict(enabled=True, concept_library_ids=[game]))
    row = window.rows[game]
    assert '2' in row.state.text() and '3' in row.state.text()
    assert 'ブラント' in row.missing.text() and not row.missing.isHidden()
    assert [r.source for r in window.name_rows] == ['ブラント', 'カルロッタ']       # a missing name first, then new ones
    assert window.state_of(t.match_text('長離')) == ('ready', '长离')
    # 节目 is off: its Rover is counted on its row but changes nothing in the captions.
    assert window.state_of(t.match_text('ローバー')) == ('ready', '漂泊者') and window.rows[show].used()
    assert '长离' in window.text.toPlainText() and '黒海岸' not in window.text.toPlainText()
    window.close()


def test_a_missing_name_is_written_into_its_library_and_can_be_taken_back(store, libraries):
    game, show = libraries
    window = open_window(dict(enabled=True, concept_library_ids=[game]))
    window.rows[game].fill.click(); QTest.qWait(30)
    row = name_row(window, 'ブラント')
    assert not row.button.isEnabled()
    row.field.insert('布兰特'); QTest.keyClick(row.field, Qt.Key.Key_Return)
    live = lambda: t.relevant(m.hydrate_policy(window.value(), store), 'ja', 'zh-Hans', 'ブラント')
    assert live()[0]['target'] == '布兰特' and window.isVisible()         # Enter adds the name, it does not close
    assert wait(lambda: window.state_of(t.match_text('ブラント'))[0] == 'ready', 5000)
    assert '布兰特' in window.text.toPlainText()
    row.take_back()
    assert not live() and wait(lambda: window.state_of(t.match_text('ブラント'))[0] == 'missing', 5000)
    window.close()


def test_a_new_name_goes_into_the_chosen_library_and_switches_it_on(store, libraries):
    game, show = libraries
    window = open_window(dict(enabled=True, concept_library_ids=[game]))
    window.into.setCurrentIndex(window.into.findData(show))
    row = name_row(window, 'カルロッタ'); row.field.setText('珂莱塔'); row.button.click()
    assert window.rows[show].translate.isChecked() and window.value()['concept_library_ids'] == [game, show]
    assert any(c['names'].get('zh-Hans', {}).get('name') == '珂莱塔' for c in m.read_concepts(store, show))
    assert row in window.name_rows and not row.done.isHidden()
    window.close()


def test_picking_characters_or_a_marked_name_in_the_captions(store, libraries):
    game, _show = libraries
    window = open_window(dict(enabled=True, concept_library_ids=[game]))
    document = window.text.document()
    at = document.toPlainText().index('呼ばれる')
    cursor = QTextCursor(document); cursor.setPosition(at); cursor.setPosition(at + 4, QTextCursor.MoveMode.KeepAnchor)
    window.text.setTextCursor(cursor)
    window.name_selected(window.selected_text())
    assert name_row(window, '呼ばれる').picked
    window.rows[game].source.click()                        # a switch redraws the list; the picked name stays
    assert name_row(window, '呼ばれる')
    # Offscreen text has no width, so a click cannot land on a word; the real-window script clicks it.
    cursor = QTextCursor(document); cursor.setPosition(document.toPlainText().index('長離') + 1)
    window.name_selected(cursor.charFormat().property(WORD))
    row = name_row(window, '長離')
    assert row.field.text() == '长离' and row.word.library_id == game
    row.field.setText('长璃'); row.button.click()
    assert t.relevant(m.hydrate_policy(window.value(), store), 'ja', 'zh-Hans', '長離')[0]['target'] == '长璃'
    window.close()


def test_a_selection_leaves_out_times_and_small_translations(store, libraries):
    game, _show = libraries
    window = open_window(dict(enabled=True, concept_library_ids=[game]))
    cursor = window.text.textCursor(); cursor.setPosition(0)
    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
    window.text.setTextCursor(cursor)
    assert window.selected_text() == LINES[0][1]
    window.close()


def test_names_two_libraries_translate_differently_are_settled_in_place(store, libraries):
    game, show = libraries
    window = open_window(dict(enabled=True, concept_library_ids=[game, show]))
    key = t.match_text('ローバー')
    answers = lambda: {b.text().split('　')[0]: b for b in window.findChildren(QPushButton, 'termPill') if b.isCheckable() and not b.isHidden()}
    assert window.state_of(key)[0] == 'clash' and {'漂泊者', 'Rover'} <= set(answers())
    answers()['Rover'].click(); QTest.qWait(30)
    assert window.state_of(key) == ('ready', 'Rover') and answers()['Rover'].isChecked()
    live = t.relevant(m.hydrate_policy(window.value(), store), 'ja', 'zh-Hans', 'ローバー')
    assert [row['target'] for row in live] == ['Rover'] and not live[0].get('conflict')
    window.close()


def test_without_captions_only_the_library_list_shows(store, libraries):
    game, show = libraries
    window = open_window(dict(enabled=True, concept_library_ids=[game, show]), source_ids=None, lines=(), direction=('', 'zh-Hans'))
    assert window.captions.isHidden() and window.rows[game].source.parent() is None
    assert '2' in window.rows[game].state.text()
    assert window._clash_options(t.match_text('ローバー'))      # still settled before anything was recognised
    window.accept()
    assert window.result_source_ids is None


def test_a_new_library_is_made_here_and_switched_on(store):
    window = open_window({}, source_ids=['test'])
    window.new_button.click(); window.new_field.insert('新节目'); QTest.keyClick(window.new_field, Qt.Key.Key_Return)
    made = next(row['id'] for row in store.glossary_catalog() if row['name'] == '新节目')
    assert window.isVisible() and window.value()['concept_library_ids'] == [made]
    assert window.source_selection() == ['test', made] and window.into.currentData() == made
    window.reject()


def test_a_library_this_computer_lacks_stays_chosen(store, libraries):
    window = open_window(dict(enabled=True, concept_library_ids=['elsewhere', libraries[0]]), source_ids=['elsewhere'])
    assert window.value()['concept_library_ids'] == ['elsewhere', libraries[0]] and window.source_selection() == ['elsewhere']
    window.close()


def test_the_languages_follow_the_caller_then_the_project():
    p = SubtitleProject(StudioMedia('missing.mp4', duration_ms=9000), cues=[StudioCue('a', 0, 900, '長離さん')],
                        generation_metadata={'language': {'code': 'ja'}})
    assert captions_of(p)['direction'] == ('ja', 'zh-Hans')
    assert captions_of(p, source='auto', target='en')['direction'] == ('ja', 'en')
    assert captions_of(p, source='en', target='zh-Hans')['direction'] == ('en', 'zh-Hans')
    p.generation_metadata['language'] = {'code': 'zh', 'script': 'zh-Hant'}
    spoken, target = captions_of(p)['direction']
    assert spoken == 'zh-Hant' and t.language(target) != 'zh'
