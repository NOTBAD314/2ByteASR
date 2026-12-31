"""One UI-to-worker-to-portable-save round trip. Use only a private copy."""
import json
import os
from pathlib import Path
import sys
import time


def main():
    src, output = (Path(x).absolute() for x in sys.argv[1:3])
    output.mkdir(parents=True, exist_ok=False)
    os.environ.update(LOCALAPPDATA=str(output/'local'), APPDATA=str(output/'roaming'),
                      TEMP=str(output), TMP=str(output), **{'2BYTEASR_USER_DATA_ROOT':str(output/'user')})
    from twobyteasr.app.settings_profile import configure_gui_settings_profile
    configure_gui_settings_profile()
    from PySide6.QtCore import Qt,QSettings,QEventLoop,QTimer
    from PySide6.QtWidgets import QApplication,QLineEdit
    from PySide6.QtTest import QTest
    assert Path(QSettings("2ByteASR","2ByteASR").fileName()).resolve().is_relative_to(output)
    from twobyteasr.studio.document_client import DocumentClient
    from twobyteasr.studio.document_window import DocumentWindow
    app=QApplication([])
    log=[]
    def step(name,start):
        log.append(dict(step=name,ms=round((time.perf_counter()-start)*1000,3)))
        print(log[-1],flush=True)
    def pump(delay):
        loop=QEventLoop()
        QTimer.singleShot(delay,loop.quit)
        loop.exec()
    def wait(predicate, timeout=12):
        end=time.monotonic()+timeout
        while not predicate():
            if time.monotonic()>=end:
                raise TimeoutError(w.statusBar().currentMessage())
            pump(12)
    target=output/'S6-Document.2byteproj'
    start=time.perf_counter()
    with DocumentClient(src) as c:
        w=DocumentWindow(c)
        w.player.error.connect(lambda s:print('player error',s,flush=True))
        w.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        w.show()
        wait(lambda:w.isVisible() and w.windowHandle().isExposed())
        step('open',start)
        try:
            pump(1200)
            print('player',w.source,w.player.controller,w.player._startup_state,flush=True)
            wait(lambda:w.player.controller is not None and w.player.controller.running,16)
            pump(850)
            w.player.set_paused(True)
            w.player.controller.set_paused(True)
            w.grab().save(str(output/'before.png'))
            first=w.model.row(0)
            assert len(w.timeline.rows)<777
            index=w.model.index(0,2)
            w.table.setCurrentIndex(index)
            w.table.edit(index)
            pump(50)
            editor=w.table.findChild(QLineEdit)
            assert editor
            text=first['text']+'字'
            editor.setText(text)
            QTest.keyClick(editor,Qt.Key_Return)
            pump(100)
            assert c.revision==1 and w.model.row(0)['text']==text
            w.actions_by_name['undo'].trigger()
            assert w.model.row(0)['text']==first['text']
            w.actions_by_name['redo'].trigger()
            assert w.model.row(0)['text']==text
            video=c.request('page',kind='video',limit=1)[0]
            w.select(video,80)
            t=time.perf_counter()
            w.actions_by_name['q'].trigger()
            assert c.revision==4,w.statusBar().currentMessage()
            app.processEvents()
            app.processEvents()
            step('q',t)
            w.actions_by_name['undo'].trigger()
            assert c.revision==5
            t=time.perf_counter()
            assert w.save(target)
            step('save_dispatch',t)
            wait(lambda:not w.saving,25)
            assert c.saved_revision==5,w.statusBar().currentMessage()
            step('save_durable',t)
            assert w.commit('text',id='cue:'+first['id'],text=text+'2')
            wait(lambda:c.saved_revision==6)
            w.grab().save(str(output/'after.png'))
            t=time.perf_counter()
            assert w.perform('export'),w.statusBar().currentMessage()
            step('freeze_revision',t)
            wait(lambda:hasattr(w,'_export_window'),20)
            step('render_projection_and_open',t)
            ui=w._export_window
            assert ui.project.cues[0].text==text+'2' and not ui.project.edit_history
            assert 'editor_branch_journal_v1' not in ui.project.studio_state
            pump(300)
            ui.grab().save(str(output/'export.png'))
            ui.close()
            pump(80)
        finally:
            w.autosave.stop()
            w.hide()
            w.player.close_player()
    t=time.perf_counter()
    with DocumentClient(target) as c:
        assert c.revision==6 and c.request('page',limit=1)[0]['text']==text+'2'
        step('reload',t)
        c.undo()
        assert c.request('page',limit=1)[0]['text']==text
        c.redo()
        print(c.request('stats'))
    (output/'timing.json').write_text(json.dumps(log,indent=2))
    print('PASS',flush=True)


if __name__=='__main__':
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    main()
