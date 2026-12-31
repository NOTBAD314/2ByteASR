"""Real Windows editing routes on a disposable recording copy. Never touches the clipboard."""
import argparse
import json
from pathlib import Path
from benchmark_studio_frames import now, studio


def main(args):
    out = args.output.resolve()
    data = {"steps": []}

    def emit():
        (out/"sequence.json").write_text(json.dumps(data, indent=1))

    with studio(args.project, out) as (app, p, wait):
        from PySide6.QtCore import Qt, QMimeData
        from PySide6.QtGui import QInputMethodEvent
        from PySide6.QtTest import QTest
        from twobyteasr.projects.document_read import read_cue_by_id, read_records_only
        from twobyteasr.projects.studio_save import capture_manual_save
        from twobyteasr.studio.studio_cue_controller import MutationOrigin
        from twobyteasr.studio.cue_list_inline_edit import begin_list_inline_edit
        from twobyteasr.timeline.selection_scope import SelectionScope
        from twobyteasr.timeline.studio_commands import delete_cues_command, split_cue_command
        from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command

        project, stack, ctrl, runtime = p.project, p.undo_stack, p.cue_controller, p.session.runtime
        owner = vars(project)["_formal_owner"]
        if args.ownership:
            import traceback
            retire = owner.retire

            def observed_retirement():
                if not owner.legacy:
                    data["first_release"] = [[Path(v.filename).name, v.lineno, v.name]
                                             for v in traceback.extract_stack(limit=22)]
                    emit()
                retire()

            owner.retire = observed_retirement
        rows = read_records_only(project)
        keys = [v.id for v in rows]
        n = len(keys)

        def text(key):
            return read_cue_by_id(project, key).text

        def size():
            return len(read_records_only(project))

        def step(name, fn):
            before = runtime.revision
            video = getattr(p, "_video_composition_generation", 0)
            start = now()
            fn()
            command = now()
            app.processEvents()
            app.processEvents()
            data["steps"].append(dict(name=name, start=start, end=now(), command_ms=round((command-start)*1000, 3),
                ms=round((now()-start)*1000, 3), revision=runtime.revision-before,
                media=getattr(p, "_video_composition_generation", 0)-video, cues=size(),
                managed=not owner.legacy))
            emit()

        def transport(paused):
            QTest.mouseClick(p.play_button, Qt.LeftButton)
            wait(lambda: p.video._paused == paused, 4)

        def erase(ids):
            stack.push(delete_cues_command(project, ids, ctrl.model_changed))

        def cut(key):
            cue = read_cue_by_id(project, key)
            pos = (cue.start_ms+cue.end_ms)//2
            stack.push(split_cue_command(project, key, pos, cue.text[:-1], cue.text[-1:], ctrl.model_changed))

        def verify_keys():
            assert [c.id for c in read_records_only(project)] == keys
            assert not runtime.subscriber_errors

        key = keys[450]
        p.select_cue(key)
        p._seek(rows[450].start_ms/1000.)
        QTest.qWait(280)
        step("play", lambda: transport(False))
        QTest.qWait(180)
        step("pause", lambda: transport(True))
        p.select_cue(key)
        original = text(key)
        begin_list_inline_edit(p, key, "original")
        editor = p._list_inline_editor
        field = editor.fields["original"]
        assert editor.is_open and field.isVisible()
        QTest.keyClick(field, Qt.Key_End, Qt.ControlModifier)
        before = runtime.revision
        step("ime-preedit", lambda: app.sendEvent(field, QInputMethodEvent("ce", [])))
        assert field.composing and not editor.commit_for_save()
        event = QInputMethodEvent()
        event.setCommitString("测")
        step("ime-commit", lambda: app.sendEvent(field, event))
        step("keys", lambda: QTest.keyClicks(field, "abc"))
        step("backspace", lambda: QTest.keyClick(field, Qt.Key_Backspace))
        mime = QMimeData()
        mime.setText("试")
        step("paste-mime", lambda: field.insertFromMimeData(mime))
        assert runtime.revision == before and text(key) == original
        typed = field.toPlainText()
        assert typed.endswith("测ab试")
        step("enter", lambda: QTest.keyClick(field, Qt.Key_Return))
        assert not editor.is_open and text(key) == typed
        snap = capture_manual_save(p, project, 1)
        assert any(c.id == key and c.text == typed for c in snap.cues)
        step("undo-input", stack.undo)
        assert text(key) == original
        step("redo-input", stack.redo)
        assert text(key) == typed
        step("split-1", lambda: cut(keys[451]))
        step("split-2", lambda: cut(keys[452]))
        assert size() == n+2
        step("delete-unselected", lambda: erase([keys[453]]))
        assert size() == n+1
        assert not owner.legacy
        step("undo-delete", stack.undo)
        assert size() == n+2
        step("redo-delete", stack.redo)
        assert size() == n+1
        p.select_cue(key)
        p.style_scope.setCurrentIndex(p.style_scope.findData("current"))
        app.processEvents()
        assert p._style_target_ids() == [key]
        if args.delivery:
            from twobyteasr.timeline.studio_commands import merge_cues_command
            step("merge", lambda: stack.push(merge_cues_command(
                project, [keys[455], keys[456]], ctrl.model_changed)))
            assert size() == n
            step("undo-merge", stack.undo)
            assert size() == n+1
            p.select_cue(key)
            app.processEvents()
        step("size", lambda: p.style_controller._commit_canvas_style(font_size=p.style_font_size.value()+2))
        assert data["steps"][-1]["revision"]
        step("scroll", lambda: p.timeline.set_visible_window(
            p.timeline.visible_start_ms+250, p.timeline.visible_duration_ms))
        step("zoom", lambda: p._zoom_timeline(1.25))
        step("play-again", lambda: transport(False))
        QTest.qWait(170)
        step("playing-edit", lambda: ctrl.set_text(keys[459], text(keys[459])+"动"))
        step("playing-delete", lambda: erase([keys[460]]))
        assert size() == n
        if not p.video._paused:
            step("pause-again", lambda: transport(True))
        for _ in range(6):
            stack.undo()
            app.processEvents()
        verify_keys()
        assert text(key) == typed
        p.select_cue(key)
        QTest.qWait(100)
        step("accepted-model-write", lambda: ctrl.set_text(key, typed+"校", origin=MutationOrigin.MODEL_ADOPTION))
        assert text(key) == typed+"校"
        stack.undo()
        assert text(key) == typed
        for label, indexes in (("current", [450]), ("last", [n-1]), ("multi", [450,452,454]),
                               ("range", list(range(450,461)))):
            ids = [keys[i] for i in indexes]
            scope = (SelectionScope.row_range(indexes[0], indexes[-1], active_id=ids[0])
                     if label == "range" else SelectionScope.explicit(ids, ids[0]))
            ctrl.apply_selection_scope(scope)
            app.processEvents()
            assert set(ctrl.selected_cue_ids()) == set(ids)
            step("delete-"+label, ctrl.delete_current)
            assert size() == n-len(ids) and not owner.legacy
            # Removing the last cue changes the maximum caption end. The
            # existing duration fence may then invalidate the playback map.
            if label != "last":
                assert data["steps"][-1]["media"] == 0
            assert not set(ids).intersection(c.id for c in read_records_only(project))
            step("undo-"+label, stack.undo)
            verify_keys()
        p.select_cue(key)
        QTest.qWait(100)
        p.screen().grabWindow(int(p.winId())).save(str(out/"combo.png"))
        if all(track.locked for track in project.video_tracks):
            track = next(t for t in project.video_tracks if t.clips)
            p.timeline.selected_video_track_id = track.id
            p.timeline.selected_video_clip_id = track.clips[0].id
            step("unlock-track", p._unlock_selected_video_track)
            assert not track.locked
        if args.delivery:
            from twobyteasr.studio import studio_cut_flow as flow, cut_list as cuts
            from twobyteasr.studio.ai_rough_cut import plan_project_rough_cut, set_cues_cut_marks
            from twobyteasr.studio.studio_rough_cut_marks import edit_marks
            from twobyteasr.timeline.studio_edit_sequence import timeline_duration_ms
            from twobyteasr.timeline.object_masks import Shape
            step("panel-style", lambda: p._toggle_drawer(1))
            step("panel-motion", lambda: p._toggle_drawer(p.motion_tab_index))
            step("panel-mask", lambda: p.object_mask_button.setChecked(True))
            masks = p.video.object_masks
            masks.set_tool("rect")
            wait(lambda: masks.target and masks.frame is not None and masks.paused, 5)
            before_mask = stack.index()
            masks.new_mask()
            step("mask-box", lambda: masks.commit_shape(Shape.box("rect", (.2,.2,.5,.6))))
            assert stack.index() == before_mask+1 and masks.current() is not None
            p.screen().grabWindow(int(p.winId())).save(str(out/"mask.png"))
            p.object_mask_button.setChecked(False)
            step("undo-mask", stack.undo)
            assert stack.index() == before_mask
            step("assistant", p._open_clip_assistant)
            wait(lambda: flow.panel_of(p) is not None)
            chosen = keys[455:462:3]
            step("manual-marks", lambda: edit_marks(p, project, set_cues_cut_marks, chosen,
                                                    marked=True, refresh_ids=chosen))
            plan = plan_project_rough_cut(project)
            assert 1 < len(plan.cut_ranges) <= 4 and not plan.blocked, (len(plan.cut_ranges), plan.blocked)
            row = next(r for r in cuts.rows_of(project) if r.cut)
            step("audition", lambda: flow.listen(p,row,"content"))
            wait(lambda: not p.video._paused, 3)
            QTest.qWait(220)
            step("audition-stop", lambda: flow.stop_listening(p))
            # Returning from audition requests a seek. Paused is not an
            # acknowledgement: a later decoder tick may still move the cursor.
            settle_start = now()
            wait(lambda: p.video._paused and not p.video._playback_clock.exact_seek_pending
                 and getattr(getattr(p, "_caption_seek_preparation", None), "pending", None) is None, 5)
            QTest.qWait(150)
            data["return_to_origin_ms"] = (now()-settle_start)*1000
            p.screen().grabWindow(int(p.winId())).save(str(out/"cut.png"))
            old_ms, index = timeline_duration_ms(project), stack.index()
            step("apply", lambda: flow.apply(p))
            wait(lambda: not getattr(p, "_rough_cut_request", None), 10)
            data["batch_result"] = dict(history=stack.index()-index,
                planned=plan.total_cut_ms, actual=old_ms-timeline_duration_ms(project))
            emit()
            assert stack.index() == index+1 and old_ms-timeline_duration_ms(project)==plan.total_cut_ms, (
                data["batch_result"], flow.panel_of(p).list_notice.words.text())
            data["applied_ms"] = plan.total_cut_ms
            step("undo-batch", stack.undo)
            assert timeline_duration_ms(project)==old_ms
            verify_keys()
            step("undo-marks", stack.undo)
            from twobyteasr.projects.persistence_queue import queue_for
            from twobyteasr.projects.studio_project import load_project
            from twobyteasr.exports.studio_subtitle_export import SubtitleExportOptions, export_subtitle_artifacts
            from twobyteasr.projects.subtitle_import import read_subtitles
            def save():
                p.save()
                wait(lambda:not queue_for(p).busy,15)
                assert queue_for(p).last_formal
            step("save", save)
            copy = load_project(out/"case.2byteproj")
            assert len(copy.cues)==n and copy.cues[450].text==typed
            srt = export_subtitle_artifacts(copy,out/"subtitles","movie",SubtitleExportOptions())[0].path
            readback = read_subtitles(srt).rows
            expected = [(c.start_ms,c.end_ms) for c in copy.cues]
            actual = [(c.start_ms,c.end_ms) for c in readback]
            data["srt"] = dict(count=len(actual), anchors=[actual[i] for i in (0,len(actual)//2,-1)],
                               all_times_equal=sorted(expected)==sorted(actual))
            emit()
            assert data["srt"]["all_times_equal"]
        a = read_cue_by_id(project, key).start_ms
        step("media-ripple", lambda: stack.push(ripple_ranges_command(project, [(a,a+100)], page=p)))
        assert data["steps"][-1]["revision"]
        step("undo-ripple", stack.undo)
        verify_keys()
        assert text(key) == typed
        if any(row["name"] == "unlock-track" for row in data["steps"]):
            step("undo-unlock", stack.undo)
            assert all(t.locked for t in project.video_tracks)
        actor = getattr(p, "_ass_actor", None)
        if actor is not None and hasattr(actor, "telemetry"):
            data["ass6"] = actor.telemetry()
        data["verified"] = True
        emit()
    data["closed"] = True
    emit()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("project", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--delivery", action="store_true")
    parser.add_argument("--ownership", action="store_true")
    main(parser.parse_args())
