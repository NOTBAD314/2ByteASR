"""One page-owned QC process, one running request and one latest waiting request."""
from __future__ import annotations
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from PySide6.QtCore import QObject,Signal
from ..rendering.latest_work import LatestWork
from ..subtitle_rules.qc_process import read_packet,write_packet
from ..timeline.caption_revision_wire import qc_transport


def _read_reply(stream, stopped):
    def obsolete(size):
        if size >= 256 * 1024 and not stopped():
            # Only this IPC thread waits. Let the current transition finish
            # before allocating the issue graph; never starve a review.
            from ..design.transitions import motion_playing
            from ..playback.playback_gc_budget import recent_gui_interaction
            deadline = time.monotonic() + 1.5
            while (not stopped() and time.monotonic() < deadline
                   and (motion_playing() or recent_gui_interaction(.2))):
                time.sleep(.012)
        return stopped()
    return read_packet(stream, cooperative=True, discard_if=obsolete)


class StudioQCWorker(QObject):
    ready=Signal(object,object,object,object)
    failed=Signal(object,str)
    def __init__(self,parent=None):
        super().__init__(parent)
        self._work=LatestWork('studio-qc-ipc')
        self._process=None
        self._job=None
        self._closed=False
        self._lock=threading.Lock()
        self.submitted=self.completed=self.discarded=0
        self._serial=0

    def submit(self,snapshot,config,terminology,token):
        self._serial+=1;serial=self._serial;self.submitted+=1
        with self._work.condition:
            if self._work.pending is not None:self.discarded+=1
        submitted=time.perf_counter()
        self._work.submit(lambda:self._execute(snapshot,config,terminology,token,serial,submitted))

    def _execute(self,snapshot,config,terminology,token,serial,submitted):
        if self._closed or serial!=self._serial:self.discarded+=1;return
        try:
            from ..projects.unified_background import BackgroundRevision
            if isinstance(snapshot, BackgroundRevision):
                stamp = snapshot.stamp
                def obsolete():
                    return (self._closed or serial != self._serial
                            or stamp.session.client.revision != stamp.revision)
                from ..projects.window_first import Superseded
                try:
                    if not snapshot.ticket.ready_for_qc(obsolete):
                        raise Superseded
                    snapshot = snapshot.resolve(qc=True, stopped=obsolete)
                except Superseded:
                    self.discarded += 1
                    if not self._closed and serial == self._serial:
                        # Let the GUI schedule its usual idle refresh. There
                        # is no result to publish for a superseded revision.
                        self.ready.emit(token, None, {'superseded': True}, None)
                    return
                if self._closed or serial != self._serial:
                    self.discarded += 1
                    return
            from ..system.resident_worker import shared_worker
            resident=shared_worker()
            stopped=lambda:self._closed or serial!=self._serial
            if resident is not None:
                from io import BytesIO
                at=time.perf_counter()
                with qc_transport():
                    raw=resident.call('twobyteasr.subtitle_rules.qc_process:resident_packet',
                                      (snapshot,config,terminology),discard_if=stopped)
                if stopped():
                    self.discarded+=1
                    return
                if raw is not None:
                    reply=_read_reply(BytesIO(raw), stopped)
                    if stopped():
                        self.discarded += 1
                        return
                    self.completed+=1
                    self.ready.emit(token,reply['result'],dict(queue_ms=(at-submitted)*1000,
                        roundtrip_ms=(time.perf_counter()-at)*1000,compute_ms=reply['compute_ms'],
                        pid=reply['pid']),reply.get('issue_cache'))
                    return
            with self._lock:
                if self._closed:return
                process=self._process
            if process is None or process.poll() is not None:
                from ..system.processes import popen_hidden_subprocess
                command=([sys.executable,'--studio-qc-worker'] if getattr(sys,'frozen',False)
                         else [sys.executable,'-B',str(Path(__file__).resolve().parents[2]/'quick_start.py'),'--studio-qc-worker'])
                process=popen_hidden_subprocess(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                    purpose='bounded Studio QC computation; no model/provider work',
                    creationflags=4 if sys.platform == 'win32' else 0)
                job=None
                if sys.platform == 'win32':
                    from ..system.process_job import RequestProcessJob
                    try:job=RequestProcessJob(process)
                    except OSError:
                        process.terminate()
                        raise
                with self._lock:
                    if self._closed or serial!=self._serial:
                        process.terminate()
                        if job is not None:job.close(timeout=0)
                        return
                    self._process=process
                    self._job=job
            begin=time.perf_counter()
            with qc_transport():
                write_packet(process.stdin,(snapshot,config,terminology),cooperative=True)
            reply=_read_reply(process.stdout, stopped)
            if self._closed or serial!=self._serial:self.discarded+=1;return
            if 'error' in reply:raise RuntimeError(reply['error'])
            self.completed+=1
            self.ready.emit(token,reply['result'],{'queue_ms':(begin-submitted)*1000,
                'roundtrip_ms':(time.perf_counter()-begin)*1000,'compute_ms':reply['compute_ms'],'pid':process.pid},
                reply.get('issue_cache'))
        except Exception as error:
            with self._lock:
                process,self._process=self._process,None
                job,self._job=self._job,None
            if process is not None and process.poll() is None:
                try:process.terminate()
                except OSError:pass
            if job is not None:
                try:job.close(timeout=0)
                except (OSError,TimeoutError):pass
            if not self._closed and serial==self._serial:self.failed.emit(token,str(error))

    def cancel(self):
        self._serial+=1
        with self._work.condition:self._work.pending=None
        with self._lock:
            process,self._process=self._process,None
            job,self._job=self._job,None
        if process is not None and process.poll() is None:
            try:process.terminate()
            except OSError:pass
        if job is not None:
            # Closing the owned job handle also revokes descendants. No process
            # names or unrelated sessions are inspected or terminated.
            try:job.close(timeout=0)
            except (OSError,TimeoutError):pass
        # No join/wait on the GUI thread. The actor's pipe read unwinds.

    def close(self):
        self._closed=True;self.cancel();self._work.close()

    def snapshot(self):
        process=self._process
        return {'submitted':self.submitted,'completed':self.completed,'discarded':self.discarded,
                'pending':self._work.pending is not None,'pid':process.pid if process else None,
                'alive':bool(process and process.poll() is None)}
