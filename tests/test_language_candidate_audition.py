"""A superseded candidate timer must never stop its successor or normal playback."""
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QObject, Signal
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.studio.language_recovery_dialog import show_candidates


class Player(QObject):
    playback_state_changed = Signal(bool)

    def __init__(self):
        super().__init__()
        self.pauses = []

    def set_paused(self, paused):
        self.pauses.append(paused)
        self.playback_state_changed.emit(paused)


class Page(QWidget):
    navigation_preview = Signal(int, str)

    def __init__(self):
        super().__init__()
        self.project = SimpleNamespace(generation_metadata={})
        self.session = SimpleNamespace(generation=1)
        self.video, self.seeks = Player(), []

    def _seek(self, seconds):
        self.navigation_preview.emit(round(seconds * 1000), 'seek')
        self.seeks.append(seconds)


def open_candidates(page):
    region = dict(id='a', start=0., end=30., raw_rows=[
        dict(start=0., end=.075, text='第一段'), dict(start=2., end=2.350, text='第二段'),
        dict(start=4., end=29., text='长段')])
    show_candidates(page, region, 'auto')
    return page._language_candidate_controls


@pytest.fixture
def page():
    app = QApplication.instance() or QApplication([])
    page = Page()
    yield page
    page.close()
    page.deleteLater()
    app.processEvents()


def test_only_the_last_click_can_end_playback(page):
    controls = open_candidates(page)
    controls['listen'].click()
    first = page._language_audition.timer
    controls['rows'].setCurrentRow(1)
    controls['listen'].click()
    assert not first.isActive()
    first.timeout.emit()  # already queued when the second audition began
    QTest.qWait(140)
    assert page.seeks == [0., 2.] and page.video.pauses == [False, False]
    QTest.qWait(280)
    assert page.video.pauses == [False, False, True]
    assert page._language_audition is None


@pytest.mark.parametrize('replacement', ['seek', 'pause', 'close', 'project', 'reopened', 'video', 'new_dialog'])
def test_release_ownership_before_another_playback(page, replacement):
    controls = open_candidates(page)
    controls['listen'].click()
    dialog, old = page._language_candidate_dialog, page._language_audition.timer
    if replacement == 'seek':
        page._seek(18.)
    elif replacement == 'pause':
        page.video.set_paused(True)
    elif replacement == 'close':
        dialog.reject()
    elif replacement == 'project':
        page.project = SimpleNamespace(generation_metadata={})
    elif replacement == 'reopened':
        page.session.generation += 1
    elif replacement == 'video':
        page.video = Player()
    elif replacement == 'new_dialog':
        current = open_candidates(page)
        current['rows'].setCurrentRow(2)
        current['listen'].click()
        assert page._language_audition.timer.interval() == 12000
        dialog.close()
    page.video.set_paused(False)
    began = list(page.video.pauses)
    old.timeout.emit()
    QTest.qWait(125)
    assert page.video.pauses == began and began[-1] is False
