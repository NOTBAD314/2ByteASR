"""The candidate window: switching at the same moment, its keys, the suggestions, and 「改这一稿」 from click to result."""
import copy
from types import SimpleNamespace

import pytest
from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QMovie, QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QInputDialog, QWidget

from twobyteasr.caption_design.studio_theme_draft import StudioThemeDraftController
from twobyteasr.caption_design.theme_concept_dialog import ThemeConceptDialog


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


def candidate(folder, key, *, frames=24):
    """A finished candidate with transparent frames, as the renderer leaves it."""
    place = folder/key
    place.mkdir(parents=True)
    for index in range(frames):
        Image.new('RGBA', (96, 54), (index*9, 90, 80, 255)).save(place/f'{index:04}.png')
    ledger = place/'ledger.json'
    ledger.write_text('{}', 'utf8')
    tracks = [{'target': '.wt-w', 'phase': 'build', 'start': 0, 'end': 1, 'ease': 'power2.out', 'from': {'y': 40}, 'to': {'y': 0}}]
    return dict(id=key, name='稿'+key, composition='说明', preview_integrity_verified=True, ledger_path=str(ledger),
                motion_preview=dict(status='motion_ready', fps=24, frame_count=frames, duration_ms=1000, transparent_frames=str(place)),
                authored_theme=dict(name='稿'+key, cueHtml='<div class="cap">{{words}}</div>', cueCss='.wt-w{color:#8A5A34;-webkit-text-stroke:3px #F2E6C8}',
                                    appearance=dict(fontSize=82, fontWeight=900), motionSpec=dict(version=2, buildMs=250, resolveMs=250, tracks=tracks)))


@pytest.fixture
def window(app, tmp_path):
    dialog = ThemeConceptDialog([candidate(tmp_path, key) for key in 'ABC'], {})
    dialog.show()
    app.processEvents()
    yield dialog
    dialog.close()


def chips(dialog):
    row = dialog.rail.change.chips_row
    return [row.itemAt(index).widget() for index in range(row.count())]


def test_switching_stays_at_the_same_moment(window):
    window.seek_frame(14)
    QTest.keyClick(window, Qt.Key_2)
    assert window.current_concept()['id'] == 'B' and window.movie.currentFrameNumber() == 14
    assert window.movie.state() != QMovie.Running           # it was paused there
    window.toggle_play()
    QTest.keyClick(window, Qt.Key_3)
    assert window.current_concept()['id'] == 'C' and window.movie.state() == QMovie.Running


def test_space_shows_the_present_caption_only_while_held(window):
    QTest.keyPress(window, Qt.Key_Space)
    assert not window.picture.show_present                  # there is no picture of it yet
    QTest.keyRelease(window, Qt.Key_Space)
    window.picture.present = QPixmap(96, 54)
    window.picture.present.fill(QColor('#204060'))
    QTest.keyPress(window, Qt.Key_Space)
    assert window.picture.show_present
    QTest.keyRelease(window, Qt.Key_Space)
    assert not window.picture.show_present
    QTest.keyClick(window, Qt.Key_0)
    assert window.picture.show_present
    QTest.keyClick(window, Qt.Key_2)
    assert not window.picture.show_present and window.current_concept()['id'] == 'B'


def test_typing_is_only_typing(window):
    window.picture.present = QPixmap(96, 54)
    field = window.rail.change.text
    field.setFocus()
    QTest.keyClicks(field, '2 1')
    assert field.toPlainText() == '2 1' and window.current_concept()['id'] == 'A' and not window.picture.show_present


def test_a_click_writes_a_sentence_and_a_second_click_takes_it_out(window):
    first, second = chips(window)[:2]
    first.click()
    second.click()
    field = window.rail.change.text
    assert field.toPlainText() == first.suggestion.sentence+'\n'+second.suggestion.sentence
    assert first.isChecked() and second.isChecked()
    first.click()
    assert field.toPlainText() == second.suggestion.sentence and not first.isChecked()
    field.undo()
    assert first.suggestion.sentence in field.toPlainText()


def test_words_not_sent_yet_stay_with_their_candidate(window):
    window.rail.change.text.setPlainText('描边粗一点')
    window.candidate_list.setCurrentRow(1)
    assert window.rail.change.text.toPlainText() == '' and not window.rail.change.send_button.isEnabled()
    window.candidate_list.setCurrentRow(0)
    assert window.rail.change.text.toPlainText() == '描边粗一点' and window.rail.change.send_button.isEnabled()


def test_part_buttons_repeat_only_their_part(app, window):
    enter = window.rail.moves[0]
    enter.click()
    frames = []
    window.movie.frameChanged.connect(frames.append)
    QTest.qWait(700)
    assert window.part == 0 and frames and max(frames) <= 7 and sum(b < a for a, b in zip(frames, frames[1:])) >= 1
    enter.click()
    assert window.part == -1


def test_only_one_change_at_a_time(window):
    window.rail.change.text.setPlainText('描边粗一点')
    window.set_task_states({'B': dict(status='running')})
    assert not window.rail.change.send_button.isEnabled() and window.rail.change.scope.text() == '别的稿还在做，等它做完再改'
    window.set_task_states({})
    assert window.rail.change.send_button.isEnabled()


# ---- 「改这一稿」 with the real controller; only the request to the AI and the renderer are stand-ins

@pytest.fixture
def desk(app, tmp_path, monkeypatch):
    page = QWidget()
    for name in ('_show_studio_hint', '_show_ai_progress_bar', '_stop_storyboard_animation', '_set_ai_input_sections_visible'):
        setattr(page, name, lambda *_: None)
    page.ai_generate, page.project, page._ai_request_generation = SimpleNamespace(setEnabled=lambda *_: None), None, 1
    monkeypatch.setattr('twobyteasr.caption_design.studio_theme_draft.bind_text', lambda *_, **__: None)
    monkeypatch.setattr(QInputDialog, 'getMultiLineText', lambda *_, **__: pytest.fail('the window asks in itself'))
    controller = StudioThemeDraftController(page)
    controller.root, controller.phase, controller.settings = tmp_path/'draft', 'CHOOSING', {}
    controller.project = None
    controller.root.mkdir()
    controller._save_state = lambda *_: None
    controller.current = SimpleNamespace(request_id='job', generation=1, cue_id='cue', text='字幕')
    controller.design = dict(concepts=[candidate(tmp_path/'made', key) for key in 'AB'])
    controller._target_current = lambda: True
    controller._set_phase = lambda *_: None
    controller.provider_request_current = lambda *_: True
    dialog = controller._concept_dialog = ThemeConceptDialog(controller.design['concepts'], {}, page)
    dialog.refine_requested.connect(controller.refine_candidate)
    dialog.redo_requested.connect(controller.redo_candidate)
    dialog.show()
    asked, arrived = [], []
    controller.receive = lambda generation, cue, suggestion: arrived.append(suggestion)

    def answer(route, changed):
        def stand_in(ledger, key, feedback, settings, **options):
            asked.append(dict(route=options.get('revision_kind', route), key=key, feedback=feedback))
            if isinstance(changed, Exception):
                raise changed
            return SimpleNamespace(concepts=[dict(copy.deepcopy(c), **(changed if c['id'] == key else {'name': '不该用的'})) for c in controller.design['concepts']])
        return stand_in

    def stub(changed):
        for name, route in (('redesign_candidate', 'redo'), ('revise_candidate', 'move')):
            monkeypatch.setattr('twobyteasr.caption_design.authored_visual_revision.'+name, answer(route, changed))
    monkeypatch.setattr('twobyteasr.caption_design.authored_preview.render_candidate_preview', lambda concept, *_, **__: dict(
        motion=concept['motion_preview'], picture='', full_frame=''))
    yield SimpleNamespace(controller=controller, dialog=dialog, asked=asked, arrived=arrived, stub=stub)
    dialog.close()
    page.close()


def until(condition):
    for _ in range(100):
        QTest.qWait(20)
        if condition():
            return True
    return False


@pytest.mark.parametrize('text,route', [('描边粗一点', 'art_revision'), ('入场慢一点', 'move'), ('入场慢一点，字大一点', 'scoped_revision')])
def test_a_change_goes_its_route_and_touches_one_candidate(desk, text, route):
    desk.stub(dict(name='改好的A'))
    before = copy.deepcopy(desk.controller.design['concepts'])
    desk.dialog.rail.change.text.setPlainText(text)
    desk.dialog.rail.change.send_button.click()
    assert desk.dialog.action_feedback.text() and until(lambda: desk.arrived)
    assert [row['route'] for row in desk.asked] == [route] and desk.asked[0]['key'] == 'A' and desk.asked[0]['feedback'].startswith(text)
    result = desk.arrived[0].concepts
    assert result[0]['name'] == '改好的A' and result[1] == before[1]


def test_redo_is_written_in_the_window_and_is_one_request(desk):
    desk.stub(dict(name='新A'))
    desk.dialog.menu_items['redo'].trigger()
    change = desk.dialog.rail.change
    assert change.redo and change.send_button.text() == '重做这一稿' and not change.send_button.isEnabled()
    change.text.setPlainText('改成水晶做的字')
    change.send_button.click()
    assert until(lambda: desk.arrived) and desk.asked == [dict(route='redo', key='A', feedback='改成水晶做的字')]


def test_a_failed_change_leaves_the_candidate_usable_and_the_words_in_place(desk):
    desk.stub(ValueError('材质增强改变了保护的结构或动作：motionSpec'))
    desk.dialog.rail.change.text.setPlainText('描边粗一点')
    desk.dialog.rail.change.send_button.click()
    assert until(lambda: not desk.controller.generation_running)
    QTest.qWait(50)
    dialog = desk.dialog
    assert not desk.arrived and dialog.primary.text() == '采用这个字幕' and dialog.primary.isEnabled()
    assert dialog.rail.change.text.toPlainText() == '描边粗一点' and dialog.rail.change.send_button.isEnabled()
    assert '原来那稿没动' in dialog.action_feedback.text() and '没有换上去' in dialog.action_feedback.text()
    assert 'motionSpec' in dialog.details['源码与诊断'].toPlainText() or 'motionSpec' in dialog.action_feedback.toolTip()
    desk.stub(dict(name='改好的A'))
    dialog.rail.change.send_button.click()                  # the next try counts as work at once, not as the old failure
    assert dialog.primary.text() == '停止这一稿' and until(lambda: desk.arrived)


@pytest.mark.parametrize('status', ['failed', 'cancelled'])
def test_redo_terminal_feedback_never_borrows_previous_review(window, status):
    current = window.current_concept()
    current.update(vision_note='上一稿已通过自检', vision_result={'message': '旧稿没有问题'})
    error = 'motionSpec.tracks[0].from.opacity 超出范围'
    window.set_task_states({current['id']: dict(status=status, detail=error)})
    actual = window.action_feedback.text()
    assert '上一稿' not in actual and '旧稿' not in actual and '原来那稿没动' in actual
    assert ('motionSpec.tracks[0]' in actual) == (status == 'failed')
    assert window.primary.isEnabled()
    current.pop('vision_note')
    window.refresh_task_states()
    assert '旧稿没有问题' not in window.action_feedback.text()
