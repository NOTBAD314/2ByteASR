"""Qt buffer/sink ownership and shutdown do not depend on UI refill events."""
from PySide6.QtCore import QObject,QThread,QBuffer,QByteArray,QIODevice,QCoreApplication,QEvent
from PySide6.QtWidgets import QApplication
import PySide6.QtMultimedia as multimedia
from twobyteasr.playback.audio_output_worker import AudioOutputSink
import pytest

APP=QApplication.instance() or QApplication([])


def test_output_and_buffer_share_worker_thread_and_controls_are_synchronous(monkeypatch):
    calls=[]
    class Sink(QObject):
        def __init__(self,_device,_format,parent):super().__init__(parent);calls.append(("create",QThread.currentThread()))
        def setBufferSize(self,_v):pass
        def reset(self):calls.append(("reset",QThread.currentThread()))
        def start(self,buffer):
            assert buffer.thread()==self.thread()==QThread.currentThread()
            calls.append((bytes(buffer.readAll()),QThread.currentThread()))
        def setVolume(self,_v):pass
        def suspend(self):calls.append(("pause",QThread.currentThread()))
        def resume(self):calls.append(("resume",QThread.currentThread()))
        def stop(self):calls.append(("stop",QThread.currentThread()))
        def processedUSecs(self):return 10
        def state(self):return multimedia.QAudio.State.ActiveState
        def error(self):return multimedia.QAudio.Error.NoError
        def bufferSize(self):return 7680
    monkeypatch.setattr(multimedia,"QAudioSink",Sink)
    parent=QObject();output=AudioOutputSink(None,None,parent)
    buffer=QBuffer();buffer.setData(QByteArray(b"complete pcm"));buffer.open(QIODevice.ReadOnly)
    output.start(buffer);output.suspend();output.resume()
    assert [x[0] for x in calls]==["create","reset",b"complete pcm","pause","resume"]
    assert all(thread!=QThread.currentThread() for _,thread in calls)
    assert output.processedUSecs()==10 and output.bufferSize()==7680
    output.shutdown();assert output.closed and not output._worker_thread.isRunning()
    output.shutdown()


@pytest.mark.parametrize("ending",["reset","start","shutdown"])
def test_a_paused_output_goes_on_silently_before_it_is_reset(monkeypatch,ending):
    """reset() of a suspended sink never returned on Windows, and the window waited for it (2026-12-22)."""
    State=multimedia.QAudio.State;calls=[]
    class Sink(QObject):
        loud,now=1.0,State.StoppedState
        def __init__(self,_d,_f,parent):super().__init__(parent)
        def setBufferSize(self,_v):pass
        def state(self):return self.now
        def volume(self):return self.loud
        def setVolume(self,value):self.loud=value
        def start(self,_buffer):self.now=State.ActiveState
        def suspend(self):self.now=State.SuspendedState
        def resume(self):calls.append(("resume",self.loud));self.now=State.ActiveState
        def reset(self):
            assert self.now!=State.SuspendedState,"would wait for ever"
            calls.append(("reset",self.loud));self.now=State.StoppedState
    monkeypatch.setattr(multimedia,"QAudioSink",Sink)
    output=AudioOutputSink(None,None,parent:=QObject())
    buffer=QBuffer();buffer.setData(QByteArray(b"pcm"));buffer.open(QIODevice.ReadOnly)
    output.setVolume(.5);output.start(buffer);output.suspend();calls.clear()
    sink=output.worker.sink
    getattr(output,ending)(*([buffer] if ending=="start" else []))
    assert calls==[("resume",0.0),("reset",0.0)] and sink.loud==.5
    output.shutdown();assert parent is not None


def test_destroying_owner_stops_output_thread(monkeypatch):
    class Sink(QObject):
        def __init__(self,_d,_f,parent):super().__init__(parent)
        def setBufferSize(self,_v):pass
        def state(self):return multimedia.QAudio.State.StoppedState
        def reset(self):pass
    monkeypatch.setattr(multimedia,"QAudioSink",Sink)
    parent=QObject();output=AudioOutputSink(None,None,parent)
    thread=output._worker_thread;thread.setParent(None)
    parent.deleteLater();QCoreApplication.sendPostedEvents(parent,QEvent.DeferredDelete);APP.processEvents()
    assert output.closed and not thread.isRunning()
    thread.deleteLater()


def test_initialization_failure_leaves_no_running_thread(monkeypatch):
    class BadSink:
        def __init__(self,*_args):raise RuntimeError("device unavailable")
    monkeypatch.setattr(multimedia,"QAudioSink",BadSink)
    parent=QObject()
    with pytest.raises(RuntimeError,match="device unavailable"):
        AudioOutputSink(None,None,parent)
    output=next(x for x in parent.children() if isinstance(x,AudioOutputSink))
    assert output.closed and not output._worker_thread.isRunning()
