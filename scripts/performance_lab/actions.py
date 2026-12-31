"""Only synthetic projects on the private test desktop."""
from types import SimpleNamespace
from unittest.mock import patch
from time import perf_counter
import shutil
from pathlib import Path


def seed(page, n, pump):
    before = page.undo_stack.index()
    for i in range(n):
        page.cue_controller.set_text('c'+str(i%10),f'History {i}')
        pump(2)
    if page.undo_stack.index()!=before+n:
        raise RuntimeError('history depth was not reached')


def extra(page,measure,pump,view,player,movie,report,rec,app):
    from PySide6.QtCore import Qt,QPoint
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtTest import QTest
    from twobyteasr.projects.document_read import read_cues
    from twobyteasr.studio import caption_clipboard
    from twobyteasr.projects.unified_document import attached
    t,model,table,ctl = page.timeline,page.cue_model,page.cue_table,page.cue_controller
    undo = page.undo_stack.undo
    view()
    point = QPoint(round(t._time_to_x(1000)),8)
    def drag():
        QTest.mousePress(t,Qt.LeftButton,pos=point)
        for offset in range(20,121,20):
            QTest.mouseMove(t,point+QPoint(offset,0))
        QTest.mouseRelease(t,Qt.LeftButton,pos=point+QPoint(120,0))
    previous = t.playhead_ms
    measure('drag',drag)
    assert t.playhead_ms!=previous
    duration = t.visible_duration_ms
    event = QWheelEvent(point,t.mapToGlobal(point),QPoint(),QPoint(0,120),
                        Qt.NoButton,Qt.ControlModifier,Qt.ScrollUpdate,False)
    measure('zoom',lambda:app.sendEvent(t,event))
    assert event.isAccepted() and t.visible_duration_ms!=duration
    pump(150)
    for pause in (False,True):
        measure('pause' if pause else 'play',lambda:player.controller.set_paused(pause))
        pump(180)
        assert bool(player.controller.get_property('pause'))==pause
    report['drops'] = player.controller.get_property('frame-drop-count')
    table.scrollToBottom()
    pump(60)
    pos = table.verticalScrollBar().value()
    measure('list-scroll',table.scrollToTop)
    assert table.verticalScrollBar().value()<pos
    qindex=model.index(model.row_for_cue_id('c1'),3)
    rect=table.visualRect(qindex).intersected(table.viewport().rect())
    assert rect.isValid()
    measure('caption-select',lambda:QTest.mouseClick(table.viewport(),Qt.LeftButton,pos=rect.center()))
    assert page.selected_cue_id=='c1'
    # Keep desktop clipboard untouched, use the actual object serializer and paste command.
    class Clipboard:
        def setMimeData(self,mime):
            self.mime=mime
        def mimeData(self):
            return self.mime
    buf = Clipboard()
    count = model.rowCount()
    with patch.object(caption_clipboard,'QApplication',SimpleNamespace(clipboard=lambda:buf)):
        measure('copy',lambda:caption_clipboard.copy_captions(page))
        assert buf.mime.hasFormat(caption_clipboard.MIME)
        measure('paste',lambda:caption_clipboard.paste_captions(page),1)
        assert model.rowCount()>count
        undo()
    cue=read_cues(page.project)[1]
    text=cue.text+'!'
    measure('caption-write',lambda:ctl.set_text(cue.id,text),1)
    assert read_cues(page.project)[1].text==text
    undo()
    mid=(cue.start_ms+cue.end_ms)//2
    measure('caption-split',lambda:ctl.split_at(cue.id,mid),1)
    assert model.rowCount()==count+1
    ids=[read_cues(page.project)[i].id for i in (1,2)]
    measure('caption-merge',lambda:ctl.merge_pair(*ids),1)
    assert model.rowCount()==count
    undo()
    undo()
    measure('export-panel',page._open_render_dialog)
    assert page.export_workspace is not None
    page._close_export_workspace()
    pump(150)
    # Actual Studio encoder and completion validation on a fixed two-second control.
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
    from contextlib import nullcontext
    from threading import Thread
    from concurrent.futures import Future
    folder=Path(page.project_path).parent
    ass=folder/'bench.ass'
    ass.write_text("[Script Info]\nScriptType: v4.00+\nPlayResX: 320\nPlayResY: 180\n"
                   "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
                   "Dialogue: 0,0:00:00.00,0:00:01.80,Default,,0,0,0,,Lab\n",'utf8')
    job=RenderJob(str(movie),str(ass),str(folder/'bench.mp4'),
                  RenderSettings(encoder='libx264',preset='veryfast',audio_codec='aac',fps=25),
                  start_seconds=0,duration_seconds=2)
    first=[]
    def progress(data):
        if data.get('stage')=='encode' and not first and str(data.get('frame','')).strip().isdigit() and int(data['frame'])>0:
            first.append(perf_counter())
            if rec:
                rec.emit('frame',count=int(data['frame']))
    future=Future()
    def encode():
        try:
            future.set_result(run_render_job(shutil.which('ffmpeg'),job,progress=progress,
                                             cancelled=lambda:perf_counter()-start>30))
        except BaseException as exc:
            future.set_exception(exc)
    with rec.span('encode',attached(page.project).client.revision) if rec else nullcontext() as encode_trace:
        start=perf_counter()
        report.update(encode_trace=encode_trace,encode_ns=round(start*1e9))
        thread=Thread(target=rec.wrap(encode,'ffmpeg') if rec else encode,daemon=True)
        thread.start()
        while not future.done() and perf_counter()-start<40:
            pump(10)
        future.result(timeout=1)
        thread.join(2)
    assert first and Path(job.output_path).stat().st_size>0
    report['one_frame_ms']=1000*(first[0]-start)
