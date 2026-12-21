import pytest
from types import SimpleNamespace as NS
from PySide6.QtCore import QTimer
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox, QWidget
from twobyteasr.projects.project_dirty_guard import ProjectDirtyGuard, DirtyGuardChoice
from twobyteasr.projects.studio_project import MediaAsset, StudioMedia, SubtitleProject, VideoClip, VideoTrack
from twobyteasr.studio.nested_sequence_ui import NestedSequenceWindow
from twobyteasr.timeline import nested_sequences as nests


@pytest.mark.parametrize('situation', ['unchanged-orphan','changed-orphan','empty'])
@pytest.mark.parametrize('action', ['退出应用','打开工程'], ids=['quit','switch'])
def test_parent_can_close_or_keep_unwritable_nested_edits(situation,action):
    app=QApplication.instance() or QApplication([])
    model=SubtitleProject(StudioMedia("base.mp4",duration_ms=2000),media_pool=[
        MediaAsset("a","a.mp4","a","",2000,{}, {})], video_tracks=[
        VideoTrack("V1","V1",[],z_index=0), VideoTrack("V2","V2",[VideoClip("clip","a",0,2000,0,2000,audio_enabled=False)],z_index=1)])
    cmd,info=nests.nest_command(model,["clip"],render=lambda *a:dict(path='old.mkv',digest='a',width=32,height=32,fps=30))
    main=QWidget()
    main.project=model
    main.undo_stack=QUndoStack()
    cmd.redo()
    main.save_state=QLabel()
    sid=info['sequence_id']
    inner=nests.subproject(model,sid)
    win=NestedSequenceWindow.__new__(NestedSequenceWindow)
    QWidget.__init__(win)
    win.main,win.sequence_id,win.finished=main,sid,False
    closed=[]
    win.page=NS(project=inner,undo_stack=QUndoStack(),save_state=QLabel(),close_page=lambda:closed.append(1),
                session=NS(generation=1),project_path="copy",_nested_work_path="copy")
    win._parent_project,win._parent_generation,win._child_id=model,None,inner.project_id
    win._opened()
    win.show()
    main._nested_editors={sid:win}
    if situation=='empty':
        inner.video_tracks[0].clips.clear()
    else:
        if situation=='changed-orphan':
            inner.video_tracks[0].clips[0].transform.opacity=.4
        cmd.undo()
    seen=[]
    def attempt(choice):
        timer=QTimer()
        timer.setSingleShot(True)
        def respond():
            box=QApplication.activeModalWidget()
            if isinstance(box,QMessageBox):
                labels=[b.text() for b in box.buttons()]
                seen.append((box.parentWidget(),labels,box.defaultButton().text()))
                next(b for b in box.buttons() if b.text()==choice).click()
        timer.timeout.connect(respond)
        timer.start(0)
        try:
            return ProjectDirtyGuard(main).confirm(action,choice_provider=lambda _:DirtyGuardChoice.DISCARD)
        finally:
            timer.stop()
    try:
        if situation!='unchanged-orphan':
            assert not attempt('继续编辑')
            assert not win.finished and win.isVisible() and not closed
            assert seen and seen[0][0] is win and seen[0][2]=='继续编辑'
            assert inner.video_tracks[0].clips==[] if situation=='empty' else inner.video_tracks[0].clips[0].transform.opacity==.4
        assert attempt('放弃这些修改并关闭')
        assert win.finished and closed==[1]
        assert len(seen)==(0 if situation=='unchanged-orphan' else 2)
    finally:
        win.finished=True
        win.close()
