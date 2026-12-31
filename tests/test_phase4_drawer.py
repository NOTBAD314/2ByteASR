"""Do not decode incoming history arrays on the GUI event path."""
import json
import os
from pathlib import Path
import threading
import time

from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.projects.edit_journal import JsonDelta, JournalRecords
from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
from twobyteasr.studio.history_drawer_ui import HistoryDrawer, HistoryStack, KEY


def pump(app, check):
    end=time.monotonic()+4
    while not check() and time.monotonic()<end:
        app.processEvents()
        time.sleep(.005)
    assert check()


def test_search_huge_history_uses_only_last_query_and_not_gui(tmp_path,monkeypatch):
    app=QApplication.instance() or QApplication([])
    page=QWidget()
    records=[[["cues",0,"text"],["以前"],["现在"+"字"*40000]],
             [["cues",1,"text"],["前文"],["特殊新词"]]]
    raw=JsonDelta(json.dumps(records,ensure_ascii=False).encode())
    original=JsonDelta.records
    def checked(self):
        assert threading.current_thread() is not threading.main_thread()
        return original(self)
    monkeypatch.setattr(JsonDelta,"records",checked)
    project=page.project=SubtitleProject(StudioMedia("sample.wav"))
    page.undo_stack=HistoryStack(page)
    def node(delta):
        return dict(parent="root",label="文本编辑",delta=delta,star=False,time="2026-12-22T08:01:00")
    project.studio_state[KEY]=dict(head="current",nodes={
        "current":node(JournalRecords(raw)),"older":node(JournalRecords.of(records))})
    drawer=HistoryDrawer(page)
    try:
        drawer.show()
        assert drawer.rows.count()==3
        pump(app,lambda:"以前" in drawer.info.toPlainText())
        drawer.query.setText("本来不存在")
        app.processEvents()
        drawer.query.setText("特殊新词")
        pump(app,lambda:drawer.rows.count()==2 and "以前" in drawer.info.toPlainText())
        assert {k for k,_ in drawer.entries}=={"current","older"}
        if os.getenv("TWOBYTEASR_UI_EVIDENCE"):
            dest=Path(os.environ["TWOBYTEASR_UI_EVIDENCE"])
            dest.mkdir(exist_ok=True,parents=True)
            app.processEvents()
            assert drawer.info.viewport().height() >= drawer.info.fontMetrics().lineSpacing()*3
            assert drawer.grab().save(str(dest/"history-search.png"))
        drawer.query.setText("未命中")
        drawer._dispatch()
        drawer.query.clear()
        assert drawer.rows.count()==3
        page.project=SubtitleProject(StudioMedia("other.wav"))
        drawer._dispatch()
        assert not drawer._poll.isActive()
    finally:
        drawer.close()
        drawer.deleteLater()
        page.close()
        app.processEvents()
