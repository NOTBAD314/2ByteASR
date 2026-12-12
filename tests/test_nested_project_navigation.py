from pathlib import Path
from PySide6.QtWidgets import QApplication
from twobyteasr.projects.project_dirty_guard import ProjectDirtyGuard, DirtyGuardChoice
from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, VideoClip, VideoTrack, load_project, save_project
from twobyteasr.studio.nested_sequence_ui import open_nested_sequence
from twobyteasr.timeline import nested_sequences as nests
from .layer_parity import SIZE, write_movie
from .test_w2e_object_mask_and_tracking import await_gui


def project_pair(folder):
    movie = write_movie(folder/'film.mkv')
    p = SubtitleProject(StudioMedia(str(movie),movie.name,1000,width=SIZE[0],height=SIZE[1]))
    p.validate()
    asset=p.media_pool[0]
    asset.audio_metadata['has_audio']=False
    asset.video_metadata.update(has_video=True,width=SIZE[0],height=SIZE[1],fps=25)
    p.video_tracks.append(VideoTrack('V2','overlay',[VideoClip('layer',asset.asset_id,0,1000,0,1000,audio_enabled=False)],z_index=1))
    cmd, info = nests.nest_command(p,['layer'])
    cmd.redo()
    a=save_project(p,folder/'source.2byteproj')
    b=save_project(SubtitleProject(StudioMedia(str(movie),movie.name,1000)),folder/'result.2byteproj')
    return a,b,info


def test_main_exit_and_recognition_result_never_lose_open_nest(tmp_path,monkeypatch):
    import subtitle_core as legacy
    import moss_firered_pipeline
    from twobyteasr.app.ui import MainWindow
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv('TWOBYTEASR_DIAGNOSTIC_NO_PLAYER','1')
    a,b,info = project_pair(tmp_path)
    main=MainWindow([],legacy,moss_firered_pipeline,None)
    main.show()
    prompts=[]
    choice=[DirtyGuardChoice.CANCEL]
    monkeypatch.setattr(ProjectDirtyGuard,'_prompt',lambda guard,action:prompts.append(action) or choice[0])
    sid=info['sequence_id']
    def opacity(project):
        return nests.record_of(project,sid)['video_tracks'][0]['clips'][0]['transform']['opacity']
    def edit(page,alpha):
        win = open_nested_sequence(page,info['track_id'],info['clip_id'])
        await_gui(lambda:win.ready,seconds=15)
        t=next(t for t in win.page.project.video_tracks if t.clips)
        win.page._video_transform_committed(t.id,t.clips[0].id,dict(opacity=alpha))
        assert win.changed()
        return win
    page=None
    try:
        ready=[]
        page=main.studio_page
        main._switch_page(page)
        page.open_project(a,on_ready=lambda:ready.append('a'))
        await_gui(lambda:ready==['a'], lambda: (page._project_view_state,getattr(page,'project_path',None)),seconds=18)
        captured=page.project
        from twobyteasr.exports import nested_render
        from twobyteasr.studio.nested_sequence_ui import _drawings
        # Real main page, real inner edit, write-back and undo. Only the drawing fault is injected.
        for alpha,exc in ((.2,InterruptedError()),(.3,ValueError("画面失败")),(.4,OSError(28,"磁盘满"))):
            inner=edit(page,alpha)
            errors=[]
            def fail(*args,**kwargs):
                errors.append(type(exc).__name__)
                raise exc
            with monkeypatch.context() as change:
                change.setattr(nested_render,"render_graph",fail)
                assert inner.close() and inner.finished
                await_gui(lambda:errors and not _drawings().running,seconds=5)
                assert opacity(captured)==alpha
                page.undo_stack.undo()
                assert opacity(captured)==1.
        win=edit(page,.47)
        main.open_studio_project(str(b),source='studio_recognition',on_ready=lambda:ready.append('b'))
        sess=main._studio_loading_session
        await_gui(lambda:prompts or page.project_path==b or sess.state=='failed',
                  lambda:(ready,sess.state,sess.active,sess.view.label.text(),page.project_path),seconds=15)
        assert sess.state!='failed',sess.view.label.text()
        assert prompts and page.project is captured and win.finished and opacity(captured)==.47
        # Reject a repeated automatic skip as well: the nest window has already written back.
        prompts.clear()
        main.open_studio_project(str(b),source='studio_recognition',on_ready=lambda:ready.append('b'))
        await_gui(lambda:prompts or page.project_path==b,seconds=12)
        assert prompts and page.project is captured
        page.undo_stack.undo()
        assert opacity(captured)==1.
        # A new nested edit reaches the real window-close, save, queued resume, and on-disk reload.
        win=edit(page,.63)
        prompts.clear()
        choice[0]=DirtyGuardChoice.SAVE
        main.close()
        await_gui(lambda:not main.isVisible(), lambda:(prompts,main.isVisible(),page._close_requested),seconds=18)
        assert prompts and win.finished and opacity(load_project(a))==.63
    finally:
        choice[0]=DirtyGuardChoice.DISCARD
        if page is not None:
            for w in tuple(vars(page).get('_nested_editors',{}).values()):
                if not w.finished:
                    w.finished=True
                    w.page.close_page()
                    w.close()
        if main.isVisible():
            main.close()
        app.processEvents()


def test_hub_skip_cannot_drop_open_nested_edits(tmp_path,monkeypatch):
    from .studio_layers import opened
    a,_,info=project_pair(tmp_path)
    with opened(a,monkeypatch) as page:
        old=page.project
        win=open_nested_sequence(page,info['track_id'],info['clip_id'])
        await_gui(lambda:win.ready,seconds=10)
        inner=win.page.project.video_tracks[0]
        win.page._video_transform_committed(inner.id,inner.clips[0].id,dict(opacity=.33))
        monkeypatch.setattr(ProjectDirtyGuard,'_prompt',lambda *args:DirtyGuardChoice.CANCEL)
        try:
            assert not page.show_project_hub(skip_dirty_guard=True)
            assert page.project is old and win.finished
            assert nests.record_of(old,info['sequence_id'])['video_tracks'][0]['clips'][0]['transform']['opacity']==.33
        finally:
            if not win.finished:
                win.finished=True;win.page.close_page();win.close()

def test_skipped_transition_without_nested_work_keeps_existing_behavior():
    from types import SimpleNamespace as S
    from twobyteasr.projects.project_dirty_guard import nested_navigation_pending
    class UnrelatedDirtyStack:
        def isClean(self):
            raise AssertionError("ordinary navigation must not inspect the undo stack")
    page=S(project=object(),undo_stack=UnrelatedDirtyStack())
    assert not nested_navigation_pending(page)
