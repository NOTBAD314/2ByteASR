"""Optional system sampler. Unavailable counters are absent, never assumed zero."""
import os
import shutil
import subprocess
import threading
import time
import sys
import json
from pathlib import Path

import psutil


def collect(rec, pid):
    p = psutil.Process(pid)
    pdh = query = counter = card = None
    gpu = {}
    if os.name == 'nt':
        try:
            import win32pdh as pdh
            query = pdh.OpenQuery()
            counter = pdh.AddEnglishCounter(query, r'\PhysicalDisk(_Total)\Avg. Disk sec/Transfer')
        except Exception:
            counter = None
    if shutil.which('nvidia-smi'):
        try:
            card = subprocess.Popen(['nvidia-smi','-i','0','--query-gpu=utilization.gpu,memory.used',
                    '--format=csv,noheader,nounits','-l','1'],stdout=subprocess.PIPE,
                    creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            def read():
                for line in card.stdout:
                    try:
                        g,v = map(int,line.split(b','))
                        gpu.update(gpu=g,vram_mb=v)
                    except ValueError:
                        pass
            threading.Thread(target=read,daemon=True).start()
        except OSError:
            pass
    threads = {}
    try:
        while not rec.stop.is_set() and p.is_running():
            try:
                m,io = p.memory_info(),p.io_counters()
                cur = {t.id:t.user_time+t.system_time for t in p.threads()}
                stats = dict(system_cpu=psutil.cpu_percent(),cpu=p.cpu_percent(),rss_mb=m.rss>>20,
                             free_mb=psutil.virtual_memory().available>>20,read=io.read_bytes,
                             write=io.write_bytes,threads=len(cur),faults=getattr(m,'num_page_faults',None),
                             active_threads=sum(x>threads.get(k,x) for k,x in cur.items()),**gpu)
                threads = cur
                if counter:
                    try:
                        pdh.CollectQueryData(query)
                        stats['disk_ms'] = 1000*pdh.GetFormattedCounterValue(counter,pdh.PDH_FMT_DOUBLE)[1]
                    except Exception:
                        pass
                rec.emit('resource',lane=3,context=rec.active,**stats)
                for child in p.children(recursive=True):
                    try:
                        name = child.name().lower()
                        stage = 'ffmpeg' if 'ffmpeg' in name else 'worker' if 'document' in name else 'playback' if 'mpv' in name else None
                        if stage:
                            t = child.cpu_times()
                            rec.emit(stage,lane=4,context=rec.active,child_cpu=t.user+t.system,
                                     child_mb=child.memory_info().rss>>20)
                    except psutil.Error:
                        pass
            except (OSError,psutil.Error):
                pass
            rec.stop.wait(.50)
    finally:
        if query:
            pdh.CloseQuery(query)
        if card:
            if card.poll() is None:
                card.terminate()
            card.wait(timeout=2)


class Channel:
    active=None

    def __init__(self):
        self.stop=threading.Event()

    def emit(self,stage,*,lane,context,**stats):
        print(json.dumps([time.perf_counter_ns(),stage,lane,stats]),flush=True)


def monitor(rec):
    # Windows process enumeration may hold the GIL for hundreds of ms. The
    # reader only handles fixed numeric records; never run psutil on the UI.
    child=None
    try:
        if getattr(sys,'frozen',False):
            # A packaged Studio executable is not a Python interpreter.
            # Never launch a second editor in place of the sampler.
            rec.errors+=1
            return
        child=subprocess.Popen([sys.executable,'-I','-B',str(Path(__file__).resolve()),str(os.getpid())],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        def read():
            for line in child.stdout:
                stamp,stage,lane,stats=json.loads(line)
                if stage in ('resource','ffmpeg','worker','playback') and lane in (3,4):
                    rec.emit(stage,stamp,stamp,lane=lane,context=(0,0,0),**stats)
        reader=threading.Thread(target=read,daemon=True)
        reader.start()
        while not rec.stop.wait(.2):
            if not rec.detailed and time.perf_counter_ns() > rec.sample_until:
                break
            if child.poll() is not None:
                rec.errors+=1
                break
        child.stdin.close()
        child.wait(timeout=3)
        reader.join(1)
        if child.returncode:
            rec.errors+=1
    except (OSError,subprocess.TimeoutExpired):
        rec.errors+=1
    finally:
        if child and child.poll() is None:
            child.kill()
            child.wait(timeout=2)


if __name__=='__main__':
    channel=Channel()
    def eof():
        sys.stdin.buffer.read(1)
        channel.stop.set()
    threading.Thread(target=eof,daemon=True).start()
    collect(channel,int(sys.argv[1]))
