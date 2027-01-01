"""Cheap device observations and bounded history of complete native exports.

No benchmark/probe jobs are added to the export click. Encoder functionality
continues to come from the existing capability scan and production fallback.
"""
import hashlib
import json
import os
from pathlib import Path
import threading
import time
import uuid

_LOCK=threading.Lock()
_OBSERVATION=None

def _nvml_device():
    import atexit
    import ctypes as ct
    global _NVML
    with _LOCK:
        if _NVML is None:
            dll = ct.CDLL('nvml.dll',winmode=0x800)
            _nvml_check(dll.nvmlInit_v2)
            try:
                device = ct.c_void_p()
                _nvml_check(dll.nvmlDeviceGetHandleByIndex_v2,0,ct.byref(device))
                uuid_text,driver = ct.create_string_buffer(96),ct.create_string_buffer(96)
                _nvml_check(dll.nvmlDeviceGetUUID,device,uuid_text,len(uuid_text))
                _nvml_check(dll.nvmlSystemGetDriverVersion,driver,len(driver))
                _NVML = dll,device,uuid_text.value.decode(),driver.value.decode()
                atexit.register(dll.nvmlShutdown)
            except BaseException:
                dll.nvmlShutdown()
                raise
        return _NVML


_NVML = None


def _nvml_check(fn,*args):
    if fn(*args):
        raise OSError(fn.__name__)


def _nvml_observation():
    import ctypes as ct
    class Memory(ct.Structure):
        _fields_ = [('total',ct.c_ulonglong),('free',ct.c_ulonglong),('used',ct.c_ulonglong)]
    class Utilization(ct.Structure):
        _fields_ = [('gpu',ct.c_uint),('memory',ct.c_uint)]
    dll,device,uuid_text,driver = _nvml_device()
    memory,util = Memory(),Utilization()
    enc,dec,period = ct.c_uint(),ct.c_uint(),ct.c_uint()
    _nvml_check(dll.nvmlDeviceGetMemoryInfo,device,ct.byref(memory))
    _nvml_check(dll.nvmlDeviceGetUtilizationRates,device,ct.byref(util))
    _nvml_check(dll.nvmlDeviceGetEncoderUtilization,device,ct.byref(enc),ct.byref(period))
    _nvml_check(dll.nvmlDeviceGetDecoderUtilization,device,ct.byref(dec),ct.byref(period))
    return dict(device=uuid_text,driver=driver,total_vram_bytes=memory.total,
                free_vram_bytes=memory.free,gpu_percent=util.gpu,encoder_percent=enc.value,decoder_percent=dec.value)


def device_observation():
    global _OBSERVATION
    with _LOCK:
        if _OBSERVATION and time.monotonic()-_OBSERVATION[0]<5:return dict(_OBSERVATION[1])
    if os.name=='nt':
        try:
            observed = _nvml_observation()
        except (OSError,AttributeError):
            pass
        else:
            with _LOCK:
                _OBSERVATION = (time.monotonic(),observed)
            return dict(observed)
    from ..system.processes import run_hidden_subprocess
    try:
        result=run_hidden_subprocess(['nvidia-smi',
            '--query-gpu=index,uuid,driver_version,memory.total,memory.free,utilization.gpu,utilization.encoder,utilization.decoder',
            '--format=csv,noheader,nounits'],purpose='export device resource observation',
            capture_output=True,text=True,encoding='utf8',errors='replace',timeout=1.5)
        rows=[row.split(',') for row in result.stdout.splitlines()]
        row=next([v.strip() for v in r] for r in rows if r[0].strip()=='0')
        observed=dict(device=row[1],driver=row[2],total_vram_bytes=int(row[3])*1024**2,
            free_vram_bytes=int(row[4])*1024**2,gpu_percent=int(row[5]),
            encoder_percent=int(row[6]),decoder_percent=int(row[7]))
    except Exception:
        observed=dict(unavailable=True)
    with _LOCK:_OBSERVATION=(time.monotonic(),observed)
    return dict(observed)

def forget_observation():
    """The next ``device_observation`` asks the card again."""
    global _OBSERVATION
    with _LOCK:
        _OBSERVATION = None


def _directory():
    from ..projects.studio_project import studio_data_root
    return studio_data_root()/'export-performance-history'

def history_key(job,device,ffmpeg):
    p=Path(job.media_path)
    stat=p.stat()
    s=job.settings
    binary = Path(ffmpeg).resolve()
    binary_stat = binary.stat()
    workload=dict(device=device['device'],driver=device['driver'],ffmpeg=[str(binary),binary_stat.st_size,binary_stat.st_mtime_ns],
        input=[stat.st_size,stat.st_mtime_ns],clock=[s.width,s.height,s.fps,round(job.duration_seconds or 0,2)],
        encode=[s.encoder,s.codec,s.preset,s.quality_mode,s.quality,s.bitrate_kbps,s.pixel_format,
                s.audio_codec,s.audio_bitrate_kbps],graph=bool(job.direct_video_graph))
    if job.export_context.get('_split_command') and job.direct_video_graph:
        # A long uncut recording and a dense edit of the same file and length
        # have very different startup costs. Keep the two sets of timings apart.
        workload['split_cuts'] = [(clip.get('timeline_in_ms'), clip.get('timeline_out_ms'),
                                   clip.get('source_in_ms'), clip.get('playback_rate', 1))
                                  for track in job.direct_video_graph.get('video_tracks', ())
                                  for clip in track.get('clips', ())]
        workload['burn'] = bool(job.ass_path)
    native = job.export_context.get('native_windows')
    if native:
        mask = native.get('mask') or native.get('caption_guard') or {}
        workload['native'] = [bool(native['geometry']),mask.get('use'),mask.get('start_ms'),mask.get('end_ms'),
                              bool(native.get('animated_mask')),bool(job.ass_path),bool(job.preview_callback),
                              job.start_seconds or 0]
        if 'windows' in native:
            workload['roughcut'] = [(a,b,kind) for (a,b),(kind,_,_) in native['windows'].items()]
    # Relocating media or temporary directories is not a hardware/workload change.
    return hashlib.sha256(json.dumps(workload,sort_keys=True,default=str).encode()).hexdigest()

def read_history(key):
    try:
        d=json.loads((_directory()/(key+'.json')).read_text('utf8'))
        if d.get('schema')==1 and time.time()-d.get('updated',0)<30*86400:return d
    except (OSError,ValueError,TypeError):pass
    return {}

def record_outcome(job):
    selection=job.completion_metadata.get('parallel_selection') or {}
    key=selection.get('history_key')
    elapsed=job.completion_metadata.get('elapsed_seconds')
    if not key or not elapsed or not job.completion_metadata.get('output_path'):return
    folder=_directory();folder.mkdir(parents=True,exist_ok=True)
    destination=folder/(key+'.json');stage=destination.with_suffix('.'+uuid.uuid4().hex+'.tmp')
    try:
        data=read_history(key) or dict(schema=1,samples={})
        mode=str(job.completion_metadata.get('parallel_segments') or selection.get('segments',1))
        samples=data.setdefault('samples',{}).setdefault(mode,[])
        samples.append(float(elapsed));del samples[:-5]
        data['updated']=time.time()
        stage.write_text(json.dumps(data),encoding='utf8');os.replace(stage,destination)
        for old in sorted(folder.glob('*.json'),key=lambda p:p.stat().st_mtime,reverse=True)[64:]:old.unlink(missing_ok=True)
    finally:stage.unlink(missing_ok=True)

REST_SECONDS = 600


def note_card_failure(failed, ffmpeg):
    """``failed`` keeps (last failure, resting until) of one route on the card. One failure may be chance: the next film tries again.
    The second within ten minutes gives the route a rest, so that a broken driver does not cost every film an attempt."""
    key, now = str(Path(ffmpeg).resolve()), time.monotonic()
    before = failed.get(key)
    failed[key] = (now, now+REST_SECONDS if before and now-before[0] < REST_SECONDS else 0)


def card_route_rests(failed, ffmpeg):
    return time.monotonic() < failed.get(str(Path(ffmpeg).resolve()), (0, 0))[1]


def note_session_failure(job):
    key=(job.export_context.get('parallel_decision') or {}).get('history_key')
    if not key:return
    folder=_directory();folder.mkdir(parents=True,exist_ok=True)
    destination=folder/(key+'.json')
    data=read_history(key) or dict(schema=1,samples={})
    data.update(updated=time.time(),session_failure_until=time.time()+REST_SECONDS)
    stage=destination.with_suffix('.'+uuid.uuid4().hex+'.tmp')
    try:stage.write_text(json.dumps(data),encoding='utf8');os.replace(stage,destination)
    finally:stage.unlink(missing_ok=True)

def advanced_selection(job):
    from .parallel_video_export import requested_segments
    requested=requested_segments(job)
    selection=dict(mode='auto' if requested==0 else 'single' if requested==1 else 'dual',
        requested_segments=requested,segments=1,reason='advanced captions retain the dedicated fidelity renderer')
    job.export_context['parallel_decision']=selection
    job.completion_metadata.update(parallel_selection=selection,parallel_segments=1)
    from .export_run_log import note_export
    note_export('parallel_selection',selection)
