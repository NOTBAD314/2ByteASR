"""Standalone source worker. Only accepts a local model directory and a closed list of IDs."""
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from time import perf_counter
import wave

MODELS = {"paraformer": "Paraformer-zh", "sensevoice": "SenseVoiceSmall"}
SAMPLE = "6181ccda30a870d334e8f1e50f562475b0511ea57b1f60a3c7252286abfa7244"
TERMS = ("兔白字幕", "时间轴", "录播精华")


def offline(event, _args):
    if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto"}:
        raise PermissionError("offline")


def sample():
    path = Path(__file__).with_name("pairing_sample.wav")
    if hashlib.sha256(path.read_bytes()).hexdigest() != SAMPLE:
        raise ValueError("sample")
    with wave.open(str(path)) as audio:
        if audio.getparams()[:3] != (1, 2, 16000):
            raise ValueError("format")
        return audio.readframes(audio.getnframes())


def trial(root, key, pcm):
    folder = root / MODELS[key]
    files = ("model.pt", "config.yaml", "configuration.json", "am.mvn",
             "tokens.json" if key == "paraformer" else "chn_jpn_yue_eng_ko_spectok.bpe.model")
    if not all((folder / name).is_file() for name in files):
        raise FileNotFoundError(key)
    import numpy as np
    from funasr import AutoModel
    data = np.frombuffer(pcm, dtype="<i2").astype("float32") / 32768
    start = perf_counter()
    engine = AutoModel(model=str(folder), device="cpu", ncpu=1, disable_update=True,
                       trust_remote_code=False, disable_pbar=True)
    loaded = perf_counter()
    rows = engine.generate(input=data, **({"language": "zh", "use_itn": True} if key == "sensevoice" else {}))
    done = perf_counter()
    text = re.sub(r"<\|[^>]*\|>", "", "".join(row["text"] for row in rows)).strip()
    if not text:
        raise ValueError("empty")
    return dict(model=key, load=round(loaded-start, 3), seconds=round(done-loaded, 3),
                text=text, terms=[term for term in TERMS if term in text], sample=SAMPLE)


def main(root, keys):
    if (not root.is_absolute() or root.drive.startswith(chr(92) * 2) or not keys
            or not set(keys) <= MODELS.keys() or len(keys) != len(set(keys))):
        raise ValueError("invalid selection")
    sys.addaudithook(offline)
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1")
    pcm = sample()
    for key in keys:
        print("START", key, flush=True)
        try:
            row = trial(root, key, pcm)
        except Exception as exc:
            import traceback
            traceback.print_exc()
            row = dict(model=key, error=type(exc).__name__)
        print("PAIRING_RESULT " + json.dumps(row), flush=True)


def watch_panel():
    """Windows venv python.exe may be a launcher. The interpreter owns the pipe."""
    import threading

    def wait_until_closed():
        try:
            if os.name == "nt":
                # A blocking CRT read holds the descriptor lock during native module
                # initialization. Inspect the Qt pipe without locking stdin.
                import ctypes
                import msvcrt
                import time
                from ctypes import wintypes
                peek = ctypes.WinDLL("kernel32", use_last_error=True).PeekNamedPipe
                peek.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                                 ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
                peek.restype = wintypes.BOOL
                handle = msvcrt.get_osfhandle(0)
                available = wintypes.DWORD()
                while peek(handle, None, 0, None, ctypes.byref(available), None) and not available.value:
                    time.sleep(0.1)
            else:
                os.read(0, 1)
        except OSError:
            pass
        os._exit(0)

    threading.Thread(target=wait_until_closed, name="pairing-owner", daemon=True).start()


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["--panel"]:
        watch_panel()
        args = args[1:]
    main(Path(args[0]), args[1:])
