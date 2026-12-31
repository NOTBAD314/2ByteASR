"""The 「字幕体检」 button at the foot of the 样式 page: one press, a list, repairs that undo as one step."""
import os
import sys
import threading
import time

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from tests.test_studio_style_controller import _finish, _page
from twobyteasr.caption_style import caption_check as engine
from twobyteasr.design.elided_label import ElidedLabel


@pytest.fixture(autouse=True)
def slot_errors(monkeypatch):
    errors = []
    monkeypatch.setattr(sys, 'excepthook', lambda kind, value, tb: errors.append(repr(value)))
    yield
    assert errors == []


def until(condition, panel):
    end = time.monotonic() + 18
    while not condition() and time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(.005)
    assert condition(), (panel.summary.text(), panel.note.text(), panel.progress.text())


@pytest.fixture
def desk(tmp_path, monkeypatch):
    """Three captions on a white film: ``a`` without an outline, ``b`` too low, ``c`` without an outline."""
    white = QImage(960, 540, QImage.Format_ARGB32_Premultiplied)
    white.fill(QColor('white'))
    monkeypatch.setattr(engine.Film, '_draw', lambda self, ms: white)
    _app, page = _page(tmp_path, monkeypatch)
    for style in page.project.styles:
        style.outline_width, style.primary_color = 4., '#FFFFFF'
    a, b, c = page.project.cues
    a.appearance_override, c.appearance_override = {'outline_width': 0}, {'outline_width': 0}
    b.transform = {'language_layers': {'original': {'position_y': 1130.}}}
    page.seeks = []
    monkeypatch.setattr(page, '_seek', page.seeks.append)
    yield page
    _finish(page)


def run(page):
    panel = page.caption_check
    panel.button.click()
    until(lambda: panel.report is not None, panel)
    return panel


def names(panel):
    return [row.problem.id for row in panel.rows]


def looks(page):
    return [(c.text, dict(c.appearance_override or {}), dict(c.transform or {})) for c in page.project.cues]


def test_it_is_the_last_thing_on_the_style_page(desk):
    panel = desk.caption_check
    layout = panel.parentWidget().layout()
    assert layout.itemAt(layout.count() - 2).widget() is panel and layout.itemAt(layout.count() - 1).spacerItem()
    assert panel not in desk.style_native_hosts and panel.button.text() == '字幕体检'
    assert all(w.isHidden() for w in (panel.progress, panel.summary, panel.all, panel.more, panel.note, *panel.kinds.values()))


def test_one_press_lists_what_to_look_at(desk):
    before = looks(desk)
    panel = run(desk)
    assert panel.summary.text() == '3 句，3 句要看' and names(panel) == ['a', 'b', 'c']
    assert [(chip.text(), chip.isHidden()) for chip in panel.kinds.values()][:2] == [('看不清 2', False), ('放不下 1', False)]
    assert panel.kinds['missing'].isHidden() and panel.all.text() == '3 句全部修好' and panel.button.text() == '再检查一次'
    assert [row.button.text() for row in panel.rows] == ['加上描边', '移回画面里', '加上描边']
    assert looks(desk) == before and not desk.undo_stack.count()
    QTest.mouseClick(panel.rows[1], Qt.MouseButton.LeftButton)
    assert desk.selected_cue_id == 'b' and desk.seeks == [2.0]
    panel.kinds['dim'].click()
    assert names(panel) == ['a', 'c'] and panel.all.text() == '这 2 句一起修好'
    panel.kinds['dim'].click()
    assert names(panel) == ['a', 'b', 'c']


def test_all_repairs_are_one_step_and_undo_brings_the_list_back(desk):
    before = looks(desk)
    panel = run(desk)
    panel.all.click()
    assert desk.undo_stack.count() == 1 and panel.summary.text() == '3 句都修好了' and not panel.rows
    assert panel.note.isHidden() and panel.all.isHidden()
    desk.undo_stack.undo()
    until(lambda: names(panel) == ['a', 'b', 'c'], panel)
    assert looks(desk) == before
    desk.undo_stack.redo()
    until(lambda: not panel.rows, panel)
    assert run(desk).summary.text() == '3 句都没有问题'


def test_one_repair_leaves_the_others(desk):
    panel = run(desk)
    c = looks(desk)[2]
    panel.rows[0].button.click()
    assert names(panel) == ['b', 'c'] and panel.summary.text() == '3 句，2 句要看' and looks(desk)[2] == c
    assert panel.kinds['dim'].text() == '看不清 1' and desk.undo_stack.count() == 1


def test_a_missing_character_goes_with_the_rest_in_one_step(desk):
    desk.project.cues[0].text = '你好\U0010fffd嗎'
    panel = run(desk)
    assert panel.rows[0].findChild(ElidedLabel, 'checkWords').text() == '你好□嗎'
    panel.all.click()
    assert desk.project.cues[0].text == '你好嗎' and desk.undo_stack.count() == 1
    desk.undo_stack.undo()
    assert desk.project.cues[0].text == '你好\U0010fffd嗎'


def test_a_caption_edited_since_is_not_written_over(desk):
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    panel = run(desk)
    desk.undo_stack.push(SetCueFieldsCommand(desk.project, 'a', {'text': 'Mine'}, 'edit', desk._changed))
    until(lambda: names(panel) == ['b', 'c'], panel)
    assert panel.note.text() == '有 1 句后来又改过，再检查一次才知道。'
    panel.all.click()
    assert desk.project.cues[0].text == 'Mine' and desk.project.cues[0].appearance_override['outline_width'] == 0


def test_locked_captions_stay(desk, monkeypatch):
    panel = run(desk)
    monkeypatch.setattr('twobyteasr.timeline.caption_locks.locked_ids', lambda project, page, ids: {'a'} & set(ids))
    panel.all.click()
    assert names(panel) == ['a'] and panel.note.text() == '有 1 句锁定了，没有改。' and not panel.note.isHidden()
    assert desk.project.cues[0].appearance_override == {'outline_width': 0}


def test_a_new_style_or_another_project_ends_the_result(desk):
    panel = run(desk)
    desk.project.styles[0].font_size = 90
    desk.undo_stack.indexChanged.emit(0)
    until(lambda: panel.report is None, panel)
    assert panel.note.text() == '样式改过了，请再检查一次。' and not panel.rows and panel.summary.isHidden()
    run(desk)
    desk._retire_project_panels()                        # what opening or closing a project calls
    assert panel.report is None
    assert panel.note.isHidden() and panel.button.text() == '字幕体检'


def test_stop_keeps_what_was_found_and_no_picture_is_said(desk, monkeypatch):
    seen, go = threading.Event(), threading.Event()
    draw = engine.Film._draw

    def slow(film, ms):
        if ms > 3000:
            seen.set()
            go.wait(10)
        return draw(film, ms)

    monkeypatch.setattr(engine.Film, '_draw', slow)
    panel = desk.caption_check
    panel.button.click()
    assert panel.button.text() == '停止' and not panel.progress.isHidden()
    until(seen.is_set, panel)
    panel.button.click()
    go.set()
    until(lambda: panel.report is not None, panel)
    assert panel.summary.text() == '查了 2 / 3 句，2 句要看' and names(panel) == ['a', 'b']
    monkeypatch.setattr(engine.Film, '_draw', lambda self, ms: None)
    panel = run(desk)
    assert names(panel) == ['b'] and panel.note.text() == '有 2 句拿不到画面，没有检查看不看得清。'      # b's outline holds on any


def test_twenty_rows_at_a_time(desk):
    panel = run(desk)
    problem = panel.report.problems[0]
    from dataclasses import replace
    desk.project.cues[0].text = 'First'
    panel.report.problems = [replace(problem) for _ in range(47)]
    panel._sync()
    assert len(panel.rows) == 20 and panel.more.text() == '再看 20 句' and not panel.more.isHidden()
    panel.more.click()
    assert len(panel.rows) == 40 and panel.more.text() == '再看 7 句'
    panel.more.click()
    assert len(panel.rows) == 47 and panel.more.isHidden()


def test_closing_the_page_ends_the_work(tmp_path, monkeypatch):
    go = threading.Event()
    ended = threading.Event()

    def check(project, cancelled, progress):
        go.set()
        while not cancelled():
            time.sleep(.005)
        ended.set()
        return engine.Report(3)

    monkeypatch.setattr(engine, 'check', check)
    _app, page = _page(tmp_path, monkeypatch)
    page.caption_check.button.click()
    assert go.wait(5)
    _finish(page)
    assert ended.wait(5)


def test_a_failed_check_says_so_and_can_be_started_again(desk, monkeypatch):
    real = engine.check
    monkeypatch.setattr(engine, 'check', lambda *a, **k: 1/0)
    panel = desk.caption_check
    panel.button.click()
    until(lambda: not panel.running(), panel)
    assert panel.note.text().startswith('没有检查完：') and panel.button.text() == '再检查一次'
    monkeypatch.setattr(engine, 'check', real)
    assert run(desk).summary.text() == '3 句，3 句要看'
