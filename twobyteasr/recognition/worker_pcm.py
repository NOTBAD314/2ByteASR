"""Task-local read-only sample windows for isolated model workers."""
from pathlib import Path
from contextvars import ContextVar
import os

_source = ContextVar("worker_task_pcm",default=None)


def float_window(path, offset=0, count=None, sample_rate=16000):
    import numpy as np
    if sample_rate != 16000:
        raise ValueError("Expected 16 kHz PCM")
    pcm = np.load(path,mmap_mode="r",allow_pickle=False)
    stop = len(pcm) if count is None else offset+count
    if pcm.ndim != 1 or pcm.dtype != np.dtype("<f4") or not 0 <= offset < stop <= len(pcm):
        raise ValueError("Invalid mono float32 PCM window")
    return pcm[offset:stop]


def firered_samples(job):
    """Match the native Kaldi reader's (rate, PCM16) input for each task."""
    import hashlib
    import numpy as np
    path = job["path"]
    if Path(path).suffix.lower()==".npy":
        value = float_window(path,job.get("sample_offset",0),job.get("samples"),job.get("sample_rate",16000))
        if not np.isfinite(value).all() or (job.get("pcm_sha256") and
                hashlib.sha256(memoryview(value)).hexdigest()!=job["pcm_sha256"]):
            raise ValueError("FireRed PCM fingerprint mismatch")
        pcm = np.rint(np.clip(value,-1.,1.)*32767.).astype("<i2")
        pcm.setflags(write=False)
        return 16000,pcm
    try:
        from scipy.io import wavfile
        rate,pcm = wavfile.read(path,mmap=True)
    except (ImportError, ValueError, OSError):
        import kaldiio
        return kaldiio.load_mat(path)
    pcm.setflags(write=False)
    return rate,pcm


def mapped_source(shared_audio):
    import numpy as np
    offset = 0
    path = None
    root = shared_audio
    while isinstance(getattr(root, "base", None), np.ndarray):
        root = root.base
    if (isinstance(root, np.memmap) and root.mode == "r" and root.filename
            and Path(root.filename).suffix.lower() == ".npy" and root.dtype == np.dtype("<f4")
            and root.ndim == shared_audio.ndim == 1 and shared_audio.dtype == root.dtype
            and shared_audio.flags.c_contiguous and root.flags.c_contiguous):
        # Verify that this mapping starts at the real NPY payload (raw memmaps
        # may map any byte range, including one inside a file named .npy).
        try:
            probe = np.load(root.filename, mmap_mode="r", allow_pickle=False)
            try:
                if probe.dtype == root.dtype and probe.shape == root.shape and probe.offset == root.offset:
                    byte_offset = shared_audio.ctypes.data - root.ctypes.data
                    if byte_offset % root.itemsize == 0 and 0 <= byte_offset <= root.nbytes - shared_audio.nbytes:
                        path = os.fspath(root.filename)
                        offset = byte_offset // root.itemsize
            finally:
                probe._mmap.close()
        except (OSError, ValueError, EOFError):
            pass
    return path, offset

def with_task_pcm(audio, run, *args, **kwargs):
    path, offset = mapped_source(audio)
    token = _source.set((audio,path,offset) if path else None)
    try:
        return run(*args, **kwargs)
    finally:
        _source.reset(token)


def request_windows(manifest, role):
    """Prove each proposed canonical range matches the original worker input."""
    source = _source.get()
    if source is None or role not in {"firered","qwen"}:
        return {}
    import hashlib
    import json
    import wave
    import numpy as np
    audio,path,base = source
    overlays = {}
    for job in json.loads(Path(manifest).read_text("utf8"))["jobs"]:
        start = round(float(job["start"] if role=="qwen" else job["offset"])*16000)
        if role=="qwen":
            count = int(job["samples"])
        else:
            if job.get("silent") or Path(job["path"]).suffix.lower() == ".npy":
                continue
            with wave.open(job["path"],"rb") as original:
                if (original.getnchannels(),original.getframerate(),original.getsampwidth()) != (1,16000,2):
                    continue
                count = original.getnframes()
                if start < 0 or start+count > len(audio):
                    continue
                # Same rounding and scale as the public PCM16 writer.
                for cursor in range(0,count,32000):
                    end = min(count,cursor+32000)
                    pcm = np.rint(np.clip(audio[start+cursor:start+end],-1.,1.)*32767.).astype("<i2")
                    if original.readframes(end-cursor) != memoryview(pcm).cast("B"):
                        break
                else:
                    overlays[str(job["segment_id"])] = dict(path=path,sample_offset=base+start,
                        samples=count,sample_rate=16000,pcm_sha256=hashlib.sha256(memoryview(audio[start:start+count])).hexdigest())
            continue
        if 0 <= start < start+count <= len(audio):
            if hashlib.sha256(memoryview(audio[start:start+count])).hexdigest() == job["pcm_sha256"]:
                overlays[str(job["segment_id"])] = dict(path=path,sample_offset=base+start)
    return overlays
