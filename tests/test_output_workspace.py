from twobyteasr.exports.studio_export_ui import StudioExportWorkspace
from twobyteasr.exports.output_collection import Collection


def test_product_entry():
    assert callable(StudioExportWorkspace.open_outputs)
    assert callable(Collection.compose)

from hashlib import sha256
import json
import os
from pathlib import Path
from time import monotonic
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt
from twobyteasr.projects.studio_project import (StudioMedia, StudioCue, StudioSpeaker,
    SubtitleProject, save_project, load_project)
from twobyteasr.projects.project_range import set_range
from twobyteasr.system.platform_media import ffmpeg_tool
from twobyteasr.system.processes import run_hidden_subprocess
from twobyteasr.exports.studio_render_queue import get_render_queue, RenderQueueStore
from twobyteasr.exports.studio_render import run_render_job
from twobyteasr.studio.studio_ui import SubtitleStudioPage
from twobyteasr.test_isolation import require_isolated_paths


def wait(app, fn, label, timeout=45):
    end = monotonic()+timeout
    while not fn():
        assert monotonic()<end, label
        from time import sleep
        app.processEvents()
        sleep(.025)
    app.processEvents()


def sample(root):
    media = root/'source.mp4'
    run_hidden_subprocess([str(ffmpeg_tool()),'-v','error','-nostdin','-f','lavfi','-i',
        'testsrc2=size=320x180:rate=30:duration=6','-f','lavfi','-i','sine=duration=6',
        '-c:v','libx264','-threads','1','-c:a','aac',str(media)],
        purpose="synthetic one recording", check=True, timeout=15, capture_output=True)
    project = SubtitleProject(StudioMedia(str(media),duration_ms=6000,width=320,height=180),
        speakers=[StudioSpeaker("S00","主播")],
        cues=[StudioCue(str(n),100+n*1000,800+n*1000,f"Line {n}") for n in range(6)])
    project.validate()
    set_range(project,0,1000)
    return save_project(project, root/"one.2byteproj"), media


def digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def workflow(root, screenshots=None):
    app = QApplication.instance() or QApplication([])
    require_isolated_paths("output-workspace")
    path, media = sample(root)
    original = digest(media)
    queue = get_render_queue(ffmpeg_tool(),start=False)
    assert queue.runner is run_render_job
    print("queue",queue.store.path,"worker",os.environ.get("TWOBYTE_DOCUMENT_EXE"),flush=True)
    def click(button):
        assert button.isEnabled(), button.text()
        QTest.mouseClick(button,Qt.MouseButton.LeftButton)
        app.processEvents()
    def capture(name):
        if screenshots:
            QTest.qWait(170)
            assert page.grab().save(str(screenshots/(name+".png")))
    def enter():
        page=SubtitleStudioPage()
        page.resize(1420,900)
        page.open_project(path)
        page.show()
        wait(app,lambda:page.project is not None,"open")
        page.video.set_paused(True)
        print("opened",page.project.project_id,flush=True)
        if os.environ.get("TWOBYTE_UNIFIED_STUDIO") == "1":
            from twobyteasr.projects.unified_document import attached
            wait(app,lambda:attached(page.project) is not None,"rust binding")
            core=attached(page.project)
            assert core.client.proc.poll() is None
            print("Rust attached",core.client.proc.pid,core.client.path,flush=True)
        assert page.studio_render_button.isVisible()
        if screenshots:
            assert page.grab().save(str(screenshots/("studio-"+str(len(queue.summaries()))+".png")))
        click(page.studio_render_button)
        w=page.export_workspace
        assert w is not None
        w.directory.setText(str(root/"exports"))
        QTest.qWait(250)
        assert w.outputs_button.isVisible()
        if screenshots:
            assert page.grab().save(str(screenshots/("entry-"+str(len(queue.summaries()))+".png")))
        click(w.outputs_button)
        panel=getattr(w,"outputs_panel",None)
        assert panel is not None, getattr(w,"_last_failure","missing panel")
        assert panel.isVisible()
        return page,w,panel
    def leave():
        click(panel.return_button)
        assert w.pages.currentWidget() is w.setup_page
        w._back()
        app.processEvents()
        assert page.export_workspace is None
        page.close_page()
        page.close()
        page.deleteLater()
        QTest.qWait(100)
    page,w,panel=enter()
    book=panel.book
    def command(name):
        click(panel.buttons[name])
    def deliver(name):
        command(name)
        wait(app,lambda:panel.worker is None,name)
        print(name,panel.note.text(),[book.receipt(k) for k in book.ids],flush=True)
    for n,(name,x,y) in enumerate([("A",320,180),("B",180,320),("C",240,240)]):
        command("复制" if n==1 else "新增")
        if n==0:
            assert panel.fields["end"].value()==1000
        panel.fields["name"].setText(name)
        for field,value in dict(start=n*1000,end=(n+1)*1000,cover=n*1000+300,
                                width=x,height=y,size=56+n*8,gain=-3*n).items():
            panel.fields[field].setValue(value)
        panel.more.setText(f"{(n+3)*1000}-{(n+4)*1000}")
        command("应用设置")
        assert book.settings(book.active)["name"]==name,panel.note.text()
    a,b,c=book.ids
    from twobyteasr.timeline.studio_edit_sequence import projected_cues
    for n,key in enumerate(book.ids):
        cut=book.compose(key)
        views=projected_cues(cut)
        print("cut",n,book.project(key).render_settings.get("_cue_domain"),[(v.id,v.text,v.start_ms) for v in views],flush=True)
        assert [(v.text,v.start_ms,v.end_ms) for v in views]==[
            (f"Line {n}",100,800),(f"Line {n+3}",1100,1800)]
    assert book.project(b).cues[0].text=="Line 0"
    panel.films.setCurrentRow(0)
    assert [panel.cues.itemData(k) for k in range(panel.cues.count())]==["0","3"]
    panel.text.setText("Manual")
    command("采用勘误")
    assert book.project(a).cues[0].text=="Manual"
    assert book.project(b).cues[0].text=="Line 0"
    panel.films.setCurrentRow(1)
    before=book.settings(b)
    command("撤销")
    assert book.settings(b)!=before and book.settings(c)["width"]==240
    command("重做")
    assert book.settings(b)==before
    panel.more.setText("5990-7000")
    command("应用设置")
    assert book.settings(b)==before
    command("放弃修改")
    deliver("一键检查")
    assert panel.checked and not any(i.blocking for r in panel.checked.values() for i in r)
    capture("three")
    blocked=[]
    from threading import Lock
    lock = Lock()
    def inject():
        with lock:
            collide()
    def collide():
        for row in queue.summaries():
            target=Path(row["output_path"])
            if not blocked and row["status"]=="Rendering" and target.parent.name.startswith(b+"-"):
                blocked.append(target)
                with target.open("xb") as f:
                    f.write(b"occupied by QA")
    queue.add_listener(inject)
    try:
        deliver("批次交付")
    finally:
        queue.remove_listener(inject)
    print("formal rows",[(r["id"],r["status"],r["error"]) for r in queue.summaries()],flush=True)
    assert [book.receipt(k)["status"] for k in book.ids]==["done","failed","done"]
    assert blocked and blocked[0].read_bytes()==b"occupied by QA"
    capture("failed")
    ids=[book.receipt(k)["job_id"] for k in book.ids]
    assert [r["id"] for r in queue.summaries()]==ids
    def good():
        return [(digest(p),Path(p).stat().st_mtime_ns) for p in
                (book.receipt(k)["output"] for k in (a,c))]
    saved=good()
    blocked[0].rename(blocked[0].with_suffix(".qa-collision"))
    leave()
    page,w,panel=enter()
    book=panel.book
    assert book.ids==(a,b,c) and book.active==b
    assert book.project(a).cues[0].text=="Manual" and book.settings(b)==before
    deliver("重试此片")
    assert [r["id"] for r in queue.summaries()]==ids and good()==saved
    assert [book.receipt(k)["attempts"] for k in book.ids]==[1,2,1]
    assert all(book.receipt(k)["status"]=="done" for k in book.ids)
    print("unchanged A/C",saved,flush=True)
    for n,item in enumerate(queue.jobs()):
        target=Path(item.job.output_path)
        assert target.is_file() and target.with_suffix(".cover.png").stat().st_size>0
        clips=item.job.video_graph["video_tracks"][0]["clips"]
        assert [(clip["source_in_ms"],clip["source_out_ms"]) for clip in clips]==[
            (n*1000,n*1000+1000),(n*1000+3000,n*1000+4000)]
        assert Path(item.job.media_path)==media
        assert all(clip["gain_db"]==-3*n for clip in item.job.video_graph["audio_tracks"][0]["clips"])
        lines=[l for l in Path(item.job.ass_path).read_text(encoding="utf-8-sig").splitlines() if l.startswith("Dialogue:")]
        print("ASS",lines,flush=True)
        assert len(lines)==2 and lines[0].endswith("Manual" if not n else f"Line {n}")
        assert lines[1].endswith(f"Line {n+3}") and "0:00:01.10,0:00:01.80" in lines[1]
        print("validated",item.id,target,item.job.duration_seconds,clips[1]["source_in_ms"],digest(target),flush=True)
    deliver("一键检查")
    assert panel.checked and not any(i.blocking for r in panel.checked.values() for i in r)
    capture("retry")
    command("复制")
    assert "复制成片" == panel.buttons["复制"].text()
    def cancel():
        if len(queue.summaries())==4:
            from PySide6.QtCore import QMetaObject
            QMetaObject.invokeMethod(panel.cancel,"click",Qt.ConnectionType.QueuedConnection)
    queue.add_listener(cancel)
    try:
        deliver("批次交付")
    finally:
        queue.remove_listener(cancel)
    print("cancelled job",queue.summaries()[-1]["id"],queue.summaries()[-1]["status"],flush=True)
    assert queue.summaries()[-1]["status"]=="Cancelled"
    assert book.receipt(book.active)["status"]=="cancelled" and good()==saved
    assert not Path(queue.summaries()[-1]["output_path"]).exists()
    capture("cancel")
    leave()
    assert original==digest(media)
    prior=digest(path)
    book.path.rename(book.path.with_suffix(".disabled"))
    assert load_project(path).cues[0].text=="Line 0" and prior==digest(path)
    print("rollback",prior,"media",original,flush=True)
    queue.stop()


def test_real_workspace(tmp_path):
    workflow(tmp_path)
