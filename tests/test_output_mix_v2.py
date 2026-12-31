import os
from pathlib import Path
from PySide6.QtWidgets import QApplication, QPushButton
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt, QMetaObject
from twobyteasr.projects.studio_project import (load_project,save_project,MediaAsset,AudioTrack,AudioClip)
from twobyteasr.timeline.studio_edit_sequence import HighlightCandidate,sequence_of,store_sequence
from twobyteasr.projects.unified_document import attached
from twobyteasr.system.processes import run_hidden_subprocess
from twobyteasr.system.platform_media import ffmpeg_tool
from twobyteasr.exports.studio_render_queue import get_render_queue
from twobyteasr.studio.studio_ui import SubtitleStudioPage
from tests.test_output_workspace import sample,wait,digest


def workflow(tmp_path, pictures=None):
    app=QApplication.instance() or QApplication([])
    def grab(name):
        if pictures:
            QTest.qWait(160)
            assert page.grab().save(str(pictures/(name+".png")))
    def click(button):
        assert button.isEnabled(),button.text()
        QTest.mouseClick(button,Qt.MouseButton.LeftButton)
        app.processEvents()
    path,media=sample(tmp_path)
    bgm=tmp_path/"score.wav"
    run_hidden_subprocess([str(ffmpeg_tool()),"-v","error","-nostdin","-f","lavfi","-i",
        "sine=frequency=883:duration=6",str(bgm)],purpose="BGM synthetic probe",timeout=12,check=True)
    p=load_project(path)
    p.media_pool.append(MediaAsset("tone",str(bgm),duration_ms=6000,audio_metadata={"sample_rate":44100}))
    p.audio_tracks.append(AudioTrack("music","BGM",[AudioClip("score","tone",0,6000,0,6000,gain_db=-6)]))
    seq=sequence_of(p)
    seq.clip_candidates=[HighlightCandidate("accepted","第二段",3000,4000,status="accepted",
        origin="manual",range_status="manual",source_path=str(media),source_duration_ms=6000)]
    store_sequence(p,seq)
    path=save_project(p,tmp_path/"mix.2byteproj")
    queue=get_render_queue(ffmpeg_tool(),start=False)
    page=SubtitleStudioPage()
    page.resize(1540,1000)
    page.open_project(path)
    page.show()
    try:
        wait(app,lambda:page.project is not None and attached(page.project),"Rust")
        print("Rust",attached(page.project).client.proc.pid,flush=True)
        page.video.set_paused(True)
        QTest.qWait(550)
        grab("timeline")
        click(page.output_add_button)
        app.processEvents()
        w=page.export_workspace
        panel=getattr(w,"outputs_panel",None)
        assert panel,getattr(w,"_last_failure","no I/O entry")
        assert panel.book.settings(panel.book.active)["end"]==1000
        grab("io")
        click(panel.return_button)
        w._back()
        app.processEvents()
        box=page._highlight_surface
        page.context_drawer.setCurrentIndex(page.highlight_tab_index)
        page.context_panel.show()
        box.ensure_controls()
        box.set_project_status(page.project)
        box.set_tool("highlights")
        box.reload_candidates(sequence_of(page.project).clip_candidates)
        box.show_candidates_stage()
        print("bin visibility",box.isVisible(),box.bin_header.isVisible(),flush=True)
        from PySide6.QtWidgets import QToolButton
        buttons=box.bin_header.findChildren(QToolButton)
        chosen=next(b for b in buttons if b.text()=="分段＋")
        QTest.qWait(180)
        grab("bin")
        assert chosen.visibleRegion().contains(chosen.rect().center())
        assert box.clear_bin_button.visibleRegion().contains(box.clear_bin_button.rect().center())
        click(chosen)
        w=page.export_workspace
        panel=w.outputs_panel
        assert panel.book.settings(panel.book.active)["more"]==[[3000,4000]]
        click(panel.return_button)
        w.directory.setText(str(tmp_path/"exports"))
        wait(app,lambda:w.encoder.findData("h264_nvenc")>=0,"NVENC selection",25)
        w.encoder.setCurrentIndex(w.encoder.findData("h264_nvenc"))
        print("selected",w._render_settings(commit=False),flush=True)
        grab("encoder")
        click(w.outputs_button)
        panel=w.outputs_panel
        book=panel.book
        def press(name):
            click(panel.buttons[name])
        for n,(width,height) in enumerate(((320,180),(180,320),(240,240))):
            if n:
                press("新增")
            panel.fields["name"].setText("ABC"[n])
            panel.ratio.setCurrentIndex(n+1)
            panel.ratio.activated.emit(n+1)
            assert panel.fields["width"].value()*height==panel.fields["height"].value()*width
            for k,v in dict(width=width,height=height,cover=300+1000*n,gain=-3*n).items():
                panel.fields[k].setValue(v)
            editor=panel.more
            if n:
                editor.a.setValue(n*1000)
                editor.b.setValue(n*1000+1000)
                click(editor.actions["修改"])
                editor.a.setValue(3000+n*1000)
                editor.b.setValue(4000+n*1000)
                click(editor.actions["新增段"])
            assert editor.rows==[[1000*n,1000*n+1000],[3000+n*1000,4000+n*1000]], editor.rows
            panel.fields["cover"].setValue(300+1000*n)
            press("应用设置")
            assert book.settings(book.active)["width"]==width,panel.note.text()
        a,b,c=book.ids
        panel.films.setCurrentRow(1)
        grab("segments")
        def run(name):
            press(name)
            wait(app,lambda:panel.worker is None,name,80)
            print(name,panel.note.text(),[(r["id"],r["status"],r["error"]) for r in queue.summaries()],flush=True)
            print("issues",[(k,book.receipt(k)["issues"]) for k in book.ids],flush=True)
        run("一键检查")
        assert panel.checked and not any(i.blocking for r in panel.checked.values() for i in r)
        fired=[]
        def cancel_second():
            rows=queue.summaries()
            if not fired and len(rows)==2 and rows[-1]["status"] in ("Queued","Rendering"):
                fired.append(True)
                QMetaObject.invokeMethod(panel.cancel_one,"click",Qt.ConnectionType.QueuedConnection)
        queue.add_listener(cancel_second)
        try:
            run("批次交付")
        finally:
            queue.remove_listener(cancel_second)
        grab("cancel")
        assert [r["status"] for r in queue.summaries()]==["Completed","Cancelled","Completed"]
        assert not Path(queue.summaries()[1]["output_path"]).exists()
        first=Path(book.receipt(a)["output"])
        third=Path(book.receipt(c)["output"])
        stamp=digest(first),first.stat().st_mtime_ns,digest(third),third.stat().st_mtime_ns
        ids=[r["id"] for r in queue.summaries()]
        run("重试此片")
        assert [r["id"] for r in queue.summaries()]==ids
        assert book.receipt(b)["status"]=="done" and book.receipt(c)["attempts"]==1
        grab("retry-only")

        assert all(book.receipt(k)["status"]=="done" for k in book.ids)
        assert stamp==(digest(first),first.stat().st_mtime_ns,digest(third),third.stat().st_mtime_ns)
        print("A/C unchanged",stamp,flush=True)
        for n,row in enumerate(queue.jobs()):
            job=row.job
            print("job",row.id,job.settings.encoder,job.settings.width,job.settings.height,job.output_path,flush=True)
            print("route",job.export_context.get("delivery_mode"),job.export_context.get("parallel_segments"),flush=True)
            assert job.settings.encoder=="h264_nvenc" and job.export_context["studio_engine_v2"]
            assert len(job.video_graph["audio_tracks"])>=2
            assert Path(job.output_path).with_suffix(".cover.png").is_file()
            assert Path(job.media_path)==media
        grab("done")
    finally:
        page.close_page()
        page.close()
        queue.stop()


def test_real_mix(tmp_path):
    workflow(tmp_path)
