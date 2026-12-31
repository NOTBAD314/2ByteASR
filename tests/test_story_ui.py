"""Qt gesture contracts. The full private desktop driver is separate from these offscreen checks."""
import time
from pathlib import Path

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from tests.story_fixture import source, write_vfr
from twobyteasr.studio.highlight_story import open_planner
from twobyteasr.exports.output_collection import Collection
from twobyteasr.exports.output_collection_ui import OutputPanel
from twobyteasr.exports import story_chapters
from twobyteasr.timeline.studio_edit_commands import generate_edit_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def until(predicate):
    end = time.monotonic()+12
    while not predicate():
        assert time.monotonic()<end
        QTest.qWait(25)


class Host(QWidget):
    def __init__(self, project):
        super().__init__()
        self.project = project
        self.undo_stack = QUndoStack(self)

    def _apply_highlight_plan(self,items):
        self.undo_stack.push(generate_edit_command(self.project, candidates=items))
        return True


@pytest.fixture(scope="module")
def media(tmp_path_factory):
    path = tmp_path_factory.mktemp("silent")/"vfr.mkv"
    write_vfr(path,long=False)
    return path


def test_no_apply_before_frame_preview_pin_refresh_and_undo(app,media):
    page=Host(source(media,long=False))
    page.show()
    planner=open_planner(page,story=True)
    try:
        tab=planner.story_editor
        assert tab.mode.currentData()=="bin" and tab.plan.problems
        tab.apply.click()
        assert not page.undo_stack.count()
        tab.mode.setCurrentIndex(tab.mode.findData("event"))
        assert not tab.apply.isEnabled() and not tab.plan.problems
        tab.preview.click()
        until(lambda:tab.apply.isEnabled())
        assert tab.picture.pixmap() and not tab.picture.pixmap().isNull()
        tab.slider.setValue(tab.plan.duration_ms-1)
        tab.slider.sliderReleased.emit()
        until(lambda:tab.apply.isEnabled())
        assert tab.list.currentRow()==len(tab.plan.beats)-1
        assert "PTS" in tab.position.text()
        assert sequence_of(page.project).is_identity()
        tab.list.setCurrentRow(2)
        chosen=tab.plan.beats[2].candidate.id
        tab.pin.click()
        assert not tab.apply.isEnabled() and not tab.remove.isEnabled()
        assert tab.plan.beats[2].candidate.id==chosen and tab.plan.beats[2].pinned
        tab.pin.click()
        assert not tab.plan.beats[2].pinned
        tab.list.setCurrentRow(1)
        tab.remove.click()
        assert tab.plan.problems and not tab.apply.isEnabled()
        tab.omitted.setCurrentIndex(tab.omitted.findData("g0"))
        tab.recover.click()
        assert not tab.plan.problems
        tab.preview.click()
        until(lambda:tab.apply.isEnabled())
        tab.apply.click()
        assert page.undo_stack.count()==1 and not sequence_of(page.project).is_identity()
        page.undo_stack.undo()
        assert sequence_of(page.project).is_identity()
    finally:
        if planner.isVisible():
            planner.close()
        page.close()


def test_stale_after_preview_is_never_committed(app,media):
    page=Host(source(media,long=False))
    planner=open_planner(page,story=True)
    try:
        tab=planner.story_editor
        tab.mode.setCurrentIndex(tab.mode.findData("time"))
        tab.preview.click()
        until(lambda:tab.apply.isEnabled())
        seq=sequence_of(page.project)
        seq.clip_candidates[-1].user_confirmed=True
        tab.apply.click()
        assert not page.undo_stack.count() and "变化" in tab.note.text()
        assert seq.is_identity()
    finally:
        planner.close()
        page.close()


def test_real_output_panel_actions_follow_the_occurrence(app,tmp_path,media):
    p=source(media,long=False)
    book=Collection(p,tmp_path/"collection.outputs.json")
    key=book.accept_ranges([(1000,3000),(3000,5000),(1000,3000)])
    panel=OutputPanel(book,"ffmpeg",tmp_path,None)
    panel.show()
    try:
        panel.buttons["章节与封面"].click()
        win=panel.chapter_dialog
        assert win.isVisible()
        win.title.setText("首次亮相")
        win.rename.click()
        win.which.setCurrentIndex(2)
        win.title.setText("再来一次")
        win.rename.click()
        win.lock.click()
        assert not win.rename.isEnabled()
        win.part.setCurrentIndex(1)
        win.speed.setCurrentIndex(win.speed.findData(2.))
        win.retime.click()
        assert win.text.toPlainText().splitlines()[2]=="00:03 再来一次"
        win.close_button.click()
        panel.more.list.setCurrentRow(2)
        panel.more.actions["上移"].click()
        panel.more.actions["上移"].click()
        assert panel._dirty()
        panel.buttons["应用设置"].click()
        assert not panel._dirty(),panel.note.text()
        after=story_chapters.outline(book,key)
        assert [r["title"] for r in after[:2]]==["再来一次","首次亮相"]
        assert after[0]["locked"]
        panel.buttons["撤销"].click()
        assert story_chapters.outline(book,key)[0]["title"]=="首次亮相"
        panel.buttons["重做"].click()
        assert story_chapters.outline(Collection(p,book.path),key)==after
    finally:
        panel.close()


def test_existing_chapter_wizard_stages_events_and_refuses_stale_or_manual(app,media):
    from tests.test_chapter_wizard import _page, _open, _close
    from twobyteasr.studio.highlight_story import arrange
    from twobyteasr.timeline.studio_edit_sequence import store_sequence

    project=source(media,long=False)
    suggestion=arrange(project,mode="event")
    page=_page(duration=suggestion.duration_ms)
    page.timeline.playhead_ms=0
    page.project=project
    page.undo_stack.push(generate_edit_command(project,candidates=suggestion.candidates()))
    wizard=_open(page)
    try:
        before=page.undo_stack.count()
        wizard.split.story_preview.trigger()
        assert wizard.pending_source=="story"
        assert [r["start_ms"] for r in wizard.chapters()]==[0,2000,14000]
        assert not wizard.controller.stored()["chapters"]
        # The author changed a candidate between preview and explicit adoption.
        original=sequence_of(project).clip_candidates[-1].title
        sequence_of(project).clip_candidates[-1].title="新标题"
        wizard.adopt_pending(0)
        assert not wizard.controller.stored()["chapters"] and page.undo_stack.count()==before
        sequence_of(project).clip_candidates[-1].title=original
        wizard.split.story_preview.trigger()
        wizard.adopt_pending(0)
        assert page.undo_stack.count()==before+1 and len(wizard.controller.stored()["chapters"])==3
        wizard.split.manuscript.retitled.emit(1,"我自己的标题")
        wizard.split.story_preview.trigger()
        assert wizard.pending_chapters is None
        assert wizard.controller.stored()["chapters"][1]["title"]=="我自己的标题"
    finally:
        _close(page,wizard)


def test_filter_by_final_chapter_keeps_original_frame_clock(app,media,tmp_path):
    from twobyteasr.exports.story_cover_ui import within_chapter
    from twobyteasr.cover.cover_frame_picker import event_frames
    p=source(media,long=False)
    book=Collection(p,tmp_path/"frames.outputs.json")
    key=book.accept_ranges([(3000,7000),(11000,13000)])
    story_chapters.edit(book,"speed",0,.75)
    story_chapters.edit(book,"split",0,2100)
    chapter=story_chapters.outline(book,key)[1]
    selection=within_chapter(story_chapters.frame_windows(book,key),chapter)
    picks=event_frames(media,selection)
    assert picks
    assert all(chapter["start_ms"]<=p.timeline_ms<chapter["end_ms"] for p in picks)
    assert all(3000<=p.source_ms<7000 for p in picks)
