from types import SimpleNamespace
from PySide6.QtWidgets import QApplication, QWidget
from PySide6.QtGui import QUndoStack
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
import time
import pytest


@pytest.fixture
def page(monkeypatch):
    app = QApplication.instance() or QApplication([])
    from twobyteasr.studio import shot_review_ui as ui
    from twobyteasr.timeline import shot_review as review
    w = QWidget()
    w.project = object()
    w.timeline = SimpleNamespace(playhead_ms=0)
    w.undo_stack = QUndoStack(w)
    w._show_studio_hint = lambda *_:None
    w._seek = lambda s: setattr(w.timeline,'playhead_ms',round(1000*s))
    w._marks = []
    monkeypatch.setattr(ui, 'set_events', lambda _,events,**flags: w._marks.append(tuple(events)))
    monkeypatch.setattr(review, 'snapshot_targets', lambda p: (SimpleNamespace(path='clip.mp4', clip_id='A'),))
    monkeypatch.setattr(review, 'project_events', lambda *a: (SimpleNamespace(kind='cut',time_ms=2180,
        label='切点', action='split', track_id='V1', frame_count=0,reason='',clip_id='A'),))
    w.show()
    yield w
    ui.dispose(w)
    w.close()
    app.processEvents()


def wait(condition):
    until=time.monotonic()+4
    while not condition() and time.monotonic()<until:
        QTest.qWait(20)
    assert condition()


def test_scan_navigate_overlay_and_close(page,monkeypatch):
    from twobyteasr.studio import shot_review_ui as ui
    monkeypatch.setattr(ui,'scan_source',lambda *a,**k:SimpleNamespace(cache_hit=True))
    dialog=ui.open_shot_review(page)
    dialog.scan.click()
    wait(lambda: bool(page._marks and page._marks[-1]))
    assert not page.undo_stack.count()
    dialog.jump(1)
    assert page.timeline.playhead_ms==2180
    dialog.close()
    assert page._marks[-1]
    ui.dispose(page)
    assert not page._marks[-1]


def test_ignored_late_result(page,monkeypatch):
    from twobyteasr.studio import shot_review_ui as ui
    def slow(*a,**k):
        time.sleep(.13)
        return SimpleNamespace(cache_hit=False)
    monkeypatch.setattr(ui,'scan_source',slow)
    dialog=ui.open_shot_review(page)
    dialog.scan.click()
    dialog.scan.click()
    QTest.qWait(300)
    assert not any(page._marks)
    dialog.scan.click()
    page.project=object()
    QTest.qWait(300)
    assert not any(page._marks)


def test_has_palette_entry():
    from twobyteasr.studio.palette_places import PLACES
    assert any(p.title=='镜头检测' for p in PLACES)


def test_no_change_clock_checks_unsampled_content(tmp_path, monkeypatch):
    import os
    from twobyteasr.system import preparation_cache
    from twobyteasr.media.shot_cache import source_stamp
    monkeypatch.setattr(preparation_cache,'change_time',lambda stream:None)
    path=tmp_path/'disk.mkv'
    path.write_bytes(b'0'*800000)
    old=source_stamp(path)
    with path.open('r+b') as stream:
        stream.seek(100000)
        stream.write(b'1')
    os.utime(path,ns=(old[2],old[2]))
    assert source_stamp(path)!=old
    with pytest.raises(InterruptedError):
        source_stamp(path,cancelled=lambda:True)


def test_auto_opt_in_only_and_stop_on_replacement(page,monkeypatch):
    from twobyteasr.studio import shot_review_ui as ui
    prefs = {}
    monkeypatch.setattr(ui,'_options',lambda: prefs)
    monkeypatch.setattr(ui,'scan_source',lambda *a,**k:SimpleNamespace(cache_hit=False))
    ui.media_added(page)
    assert not getattr(page,'_shot_review',None)
    prefs['auto']=True
    ui.media_added(page)
    wait(lambda: bool(page._marks and page._marks[-1]))
    assert not page._shot_review.isVisible()
    assert page._shot_review.last_stats['cache_hits']==0
    ui.dispose(page)
    ui.media_added(page)
    page.project=object()
    QTest.qWait(620)
    assert not page._shot_review


def test_manual_cancel_supersedes_delayed_auto_scan(page,monkeypatch):
    from twobyteasr.studio import shot_review_ui as ui
    monkeypatch.setattr(ui,'_options',lambda: {'auto':True})
    monkeypatch.setattr(ui,'scan_source',lambda *a,**k:SimpleNamespace(cache_hit=True))
    ui.media_added(page)
    dialog=ui.open_shot_review(page)
    dialog.scan.click()
    dialog.scan.click()
    QTest.qWait(680)
    assert not dialog.events and dialog.stop is None and '取消' in dialog.summary.text()
