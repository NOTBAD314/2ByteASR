import os, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from types import SimpleNamespace
with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
    root = Path(temp)
    os.environ.update(TWOBYTEASR_HANG_DUMP="0", QT_QPA_PLATFORM="windows", LOCALAPPDATA=temp, **{"2BYTEASR_USER_DATA_ROOT":temp})
    from tests.test_quick_palette_20261216 import workbench, QApplication, QTest, Qt, QPoint, clips
    app = QApplication([])
    session = workbench.__wrapped__(app, SimpleNamespace(mktemp=lambda name: root))
    page = next(session)
    t = page.timeline
    QTest.qWait(250)
    print(app.platformName(), t.isVisible(), t.tool_mode, page._shortcut_lookup.get("Shift+Delete"))
    def state():
        return [[(c.timeline_in_ms,c.timeline_out_ms) for c in track.clips] for track in [*page.project.video_tracks,*page.project.audio_tracks]]
    assert t.isVisible() and app.platformName()=="windows"
    for mode in ('linked','caption','gap','video','sound'):
        if mode == 'video':
            from twobyteasr.timeline.studio_media_pool import detach_clip_audio
            detach_clip_audio(page.project, 'V1', clips(page)[0][1].id)
            t.set_project(page.project)
        if mode == 'gap':
            page._commit_clip_edit('V1','trim', clip_id=clips(page)[0][1].id, start=0,end=3500)
            QTest.qWait(80)
        t.set_visible_window(0, 10000)
        row = t._video_track_rect('V1') if mode!='sound' else next(iter(t._audio_track_rects().values()))
        p = QPoint(round(t._time_to_x(4200 if mode=='gap' else 2500)),round(row.center().y()))
        if mode=='caption': p=t._active_cue_rect('cue-2').center().toPoint()
        QTest.mouseClick(t, Qt.LeftButton, Qt.NoModifier,p)
        QTest.qWait(120)
        print(mode,p,t.clip_selection(),t.selected_gap,t.selected_track_header,page._manual_selection_hold,t.hasFocus(),state(),page.undo_stack.index())
        before, index = state(), page.undo_stack.index()
        assert t.hasFocus()
        selection = t.clip_selection()
        if mode == 'video': assert selection.video_ids and not selection.audio_ids
        if mode == 'sound': assert selection.audio_ids and not selection.video_ids
        if mode == 'linked': assert selection.video_ids and selection.audio_ids
        QTest.keyClick(t,Qt.Key_Delete,Qt.ShiftModifier)
        QTest.qWait(100)
        print('after',state(),page.undo_stack.index(),page.save_state.text())
        assert page.undo_stack.index() == index + 1
        end = {'caption':9200, 'gap':8500}.get(mode,5000)
        assert all(track[-1][1] == end for track in state())
        if page.undo_stack.index():
            QTest.keyClick(t,Qt.Key_Z,Qt.ControlModifier)
            QTest.qWait(80)
            print('undo',state(),page.undo_stack.index())
            assert state()==before and page.undo_stack.index()==index
        if mode=='gap':
            page.undo_stack.undo()
    next(session, None)
