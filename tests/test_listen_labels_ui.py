"""人工标注在听校里：标注集的清单和进度、菜单里的导出载入、试用时自动存、旧文件不被盖掉。回答都是练习数据。"""
import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from tests.test_listen_check_ui import Learning, enter, sample, saved, settle, studio, text  # noqa: F401 - the fixture
from tests.test_listen_labels import make
from twobyteasr.app import listen_trial
from twobyteasr.projects.studio_project import load_project
from twobyteasr.studio import listen_labels_ui as labels_ui
from twobyteasr.subtitle_rules import listen_label_set as ls
from twobyteasr.subtitle_rules import listen_labels as labels


@pytest.fixture
def quiet(monkeypatch):
    """Dialogs answer by themselves and are kept: (title, text)."""
    said = []
    from twobyteasr.design import studio_theme

    def box(_parent, _icon, title, body, *_buttons, **_more):
        said.append((str(title), str(body)))
        return QMessageBox.StandardButton.Ok
    monkeypatch.setattr(studio_theme, 'studio_message_box', box)
    return said


def fast(control):
    control.options.update(auto_play=False)


def test_a_label_set_opens_as_one_neutral_list_with_its_progress(studio):
    page = studio(make()[0], Learning())
    control, view = enter(page)
    fast(control)
    bar = control.labels.bar
    assert control.panel.model.rowCount() == 6 and bar.isVisible() and not bar.place.isVisible()
    assert bar.progress.text() == '已标注 0 / 6 · 练习'
    assert control.strip.title.text() == '句首的字 · 「哦」'                 # not called wrong before anyone listened
    # Before the answer only the case number shows; what the rules did waits in the details.
    assert control.strip.reason.text() == 'Z-1' and '现行规则' not in control.strip.reason.toolTip()
    from twobyteasr.studio import listen_check_widgets as widgets
    item = control.current_item()
    assert widgets.tr_reason(item) == 'Z-1' and '现行规则会自动去掉它' in widgets.tr_reason(item, full=True)
    assert '现行规则会自动去掉它' in widgets.detail_html(item)
    QTest.keyClick(view, Qt.Key_A)
    settle(200)
    assert text(page, 'a0') == '对不对' and bar.progress.text() == '已标注 1 / 6 · 练习'
    assert control.current_item()['label_case']['id'] == 'Z-2'
    assert page._listen_check().player.plays == []


def test_a_practice_set_teaches_nothing(studio):
    learning = Learning()
    page = studio(make()[0], learning)
    control, view = enter(page)
    fast(control)
    control._heard[control.current_item()['id']] = True
    QTest.keyClick(view, Qt.Key_A)
    assert len(saved(page)) == 1 and learning.records == []


def test_an_ordinary_project_only_gets_the_two_menu_lines(studio, quiet, tmp_path, monkeypatch):
    page = studio(sample(), Learning())
    control, view = enter(page)
    fast(control)
    assert not control.labels.bar.isVisible()
    titles = [action.text() for action in control.options_menu().actions()]
    assert '导出人工标注…' in titles and '载入人工标注…' in titles
    assert control.labels.export() is None and '还没有标注' in control.strip.message.text()
    QTest.keyClick(view, Qt.Key_A)
    target = tmp_path / '导出.json'
    monkeypatch.setattr(labels_ui.QFileDialog, 'getSaveFileName', staticmethod(lambda *_a: (str(target), '')))
    assert control.labels.export() == target
    assert '没有：声音' in quiet[-1][1]
    data = labels.read(target)
    assert data['label_set'] is None and data['coverage']['decided'] == 1 and data['labels'][0]['decision'] == 'extra'
    assert data['labels'][0]['case_id'] is None and data['labels'][0]['media_sha256'] == 'ab'*32


def test_loading_is_one_undo_step_and_twice_is_once(studio, quiet, tmp_path, monkeypatch):
    page = studio(make()[0], Learning(), name='first')
    control, view = enter(page)
    fast(control)
    for key in (Qt.Key_A, Qt.Key_S, Qt.Key_U):
        QTest.keyClick(view, key)
    data = json.loads(json.dumps(control.labels._payload()))
    path = labels.write(tmp_path / 'labels.json', data)
    monkeypatch.setattr(labels_ui.QFileDialog, 'getOpenFileName', staticmethod(lambda *_a: (str(path), '')))
    page._set_listen_mode(False)
    other = studio(make()[0], Learning(), name='second')
    control, view = enter(other)
    fast(control)
    steps = other.undo_stack.count()
    report = control.labels.load()
    settle()
    assert len(report['applied']) == 3 and other.undo_stack.count() == steps+1 and len(saved(other)) == 3
    assert text(other, 'a0') == '对不对' and control.panel.model.rowCount() == 3
    assert control.current_item()['label_case']['id'] == 'Z-4' and '载入了 3 处' in quiet[-1][1]
    before = json.dumps(saved(other), sort_keys=True)
    assert control.labels.load()['unchanged'] == 3
    assert json.dumps(saved(other), sort_keys=True) == before and other.undo_stack.count() == steps+1
    other.undo_stack.undo()
    settle()
    assert saved(other) == {} and text(other, 'a0') == '哦对不对'
    path.write_text('{}', 'utf-8')
    assert control.labels.load() is None and '不是人工标注文件' in quiet[-1][1]


def test_the_trial_keeps_every_answer_in_the_file_and_in_the_project(studio, tmp_path, monkeypatch):
    monkeypatch.setenv(listen_trial.ENV, str(tmp_path / '试用'))
    target = listen_trial.labels_path()
    old = labels.payload(*make())
    old['labels'] = [dict(case_id='Z-6', word='呢', source_range=[13.5, 13.75], decision='spoken', heard=True, made_by='person',
                          practice=True)]
    labels.write(target, old)
    page = studio(make()[0], Learning())
    control, view = enter(page)
    fast(control)
    bar = control.labels.bar
    assert bar.place.isVisible() and str(target) in bar.path.text()
    QTest.keyClick(view, Qt.Key_A)
    settle(400)
    for _ in range(50):
        if page.undo_stack.isClean():
            break
        settle(50)
    data = labels.read(target)
    assert [row['case_id'] for row in data['labels']] == ['Z-1'] and data['practice'] is True
    kept = [p for p in target.parent.glob('*-older-*.json')]                # the answers another copy had made
    assert len(kept) == 1 and labels.read(kept[0])['labels'][0]['case_id'] == 'Z-6'
    assert page.undo_stack.isClean()
    again = load_project(page.project_path)
    items = ls.build(again)
    assert items.counts()['open'] == 5 and items.items[0]['decision_name'] == 'confirm_extra'
    control.undo()
    settle(400)
    assert labels.read(target)['labels'] == [] and len(list(target.parent.glob('*-older-*.json'))) == 1


def test_closing_the_trial_saves_first_and_asks_nothing(studio, tmp_path, monkeypatch):
    monkeypatch.setenv(listen_trial.ENV, str(tmp_path / '试用'))
    page = studio(make()[0], Learning())
    window = page.window()
    window.built_page = lambda _name: page
    found = listen_trial.start(window)
    for _ in range(40):
        if found.entered:
            break
        settle(50)
    if not found.entered:                              # the bare page has no loading gate of its own
        page._set_listen_mode(True)
    control = page._listen_check()
    fast(control)
    assert '智能听校试用' in window.windowTitle()
    QTest.keyClick(control.panel.view, Qt.Key_A)
    assert not page.undo_stack.isClean()
    event = QEvent(QEvent.Type.Close)
    assert found.eventFilter(window, event) is True and not event.isAccepted()
    monkeypatch.setattr(window, 'close', lambda: None)
    for _ in range(60):
        if page.undo_stack.isClean():
            break
        settle(50)
    assert page.undo_stack.isClean() and found.eventFilter(window, QEvent(QEvent.Type.Close)) is False
    assert len(labels.read(listen_trial.labels_path())['labels']) == 1
