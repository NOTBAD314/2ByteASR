"""The editor over the picture measures itself when something changed, and then leaves the window alone.

Measuring throws the layout away; the request Qt posts for that asked for the next measuring, for as
long as the editor was open: a third of the window's thread, during every edit made with it open.
"""
import pytest
from PySide6.QtTest import QTest

from tests.test_caption_caret_split import page       # noqa: F401 - the fixture


def geometry(page):
    from PySide6.QtWidgets import QWidget
    dock = page.subtitle_edit_dock
    return {(type(w).__name__, w.objectName(), i): (w.geometry().getRect(), w.isVisible())
            for i, w in enumerate([dock, *dock.findChildren(QWidget)]) if w.isVisible()}


def counted(page, monkeypatch):
    dock, done = page.subtitle_edit_dock, []
    real = dock._fit_component
    monkeypatch.setattr(dock, '_fit_component', lambda: (done.append(1), real())[1])
    return done


def test_an_open_editor_is_measured_a_few_times_and_then_rests(page, monkeypatch):    # noqa: F811
    done = counted(page, monkeypatch)
    page.subtitle_edit_dock.schedule_fit()
    QTest.qWait(400)
    first = len(done)
    QTest.qWait(400)
    assert 1 <= first <= 6 and len(done) == first, (first, len(done))


@pytest.mark.parametrize('change', ['text', 'hint', 'error', 'size'])
def test_every_change_still_ends_in_the_right_place(page, monkeypatch, change):       # noqa: F811
    panel, dock = page.subtitle_edit_card, page.subtitle_edit_dock
    QTest.qWait(200)
    before = geometry(page)
    done = counted(page, monkeypatch)
    if change == 'text':
        page.subtitle_edit_input.setPlainText('今日はここまで。\nまた明日ね。\n三行目')
    elif change == 'hint':
        panel.help_button.setChecked(True)
    elif change == 'error':
        panel.set_error('不能切在这里', '后面没有字')
    else:
        page.window().resize(page.window().width() + 420, page.window().height() + 260)
    QTest.qWait(300)
    settled, count = geometry(page), len(done)
    assert settled != before
    assert 1 <= count <= 12
    for _ in range(4):                                  # what measuring for ever would have ended in
        dock.fit_to_workspace()
        QTest.qWait(30)
    assert geometry(page) == settled
