"""Private line protocol for sequential isolated ASR requests. No model imports at startup."""
from contextvars import ContextVar
import gc
import json
import os
import queue
import sys
import threading
import traceback

MARK = "[2BYTEASR_RESIDENT_V1] "


_windows = ContextVar("resident_pcm_windows", default={})


def apply_windows(manifest):
    windows = _windows.get()
    if windows:
        for row in manifest.get("jobs",()):
            row.update(windows.get(str(row["segment_id"]),{}))
    return manifest


class IncompatibleWeights(RuntimeError):
    """Actual runtime configuration differs from this process's loaded model."""


class Weights:
    """The only object retained between requests. Never store prompts, PCM or decoded rows."""
    def __init__(self):
        self.key = None
        self.value = None

    def acquire(self, key, loader):
        if self.key is None:
            self.value = loader()
            self.key = key
        elif key != self.key:
            raise IncompatibleWeights("Resident weight configuration changed inside one worker")
        return self.value


    def release_generation_cache(self):
        # Transformers can stash a static KV cache on the model itself,
        # independently of the past_key_values passed to a single generate().
        entries = self.value if isinstance(self.value,tuple) else (self.value,)
        for entry in entries:
            for model in (entry,getattr(entry,"model",None)):
                cache = getattr(model,"_cache",None)
                if cache is not None and type(cache).__module__.startswith("transformers.cache_utils"):
                    model._cache = None


def _pressure():
    torch = sys.modules.get("torch")
    cuda = getattr(torch, "cuda", None)
    if cuda is None or not cuda.is_initialized():
        return False
    free, _ = cuda.mem_get_info()
    return free < 512 * 1024**2


def serve(run):
    inputs = queue.Queue()
    allow_read = threading.Event()
    def read():
        while True:
            allow_read.wait()
            allow_read.clear()
            line = sys.stdin.readline()
            inputs.put(line or None)
            if not line:
                return

    threading.Thread(target=read, daemon=True, name="asr-request-input").start()
    cache = Weights()
    print(MARK+json.dumps({"ready":1,"pid":os.getpid()}), flush=True)
    allow_read.set()
    while True:
        try:
            line = inputs.get(timeout=2)
        except queue.Empty:
            if cache.key is not None and _pressure():
                return
            continue
        if line is None:
            return
        request = json.loads(line)
        if request.get("shutdown"):
            return
        token = request["id"]
        print(MARK+json.dumps({"accepted":token}),flush=True)
        ranges = _windows.set(request.get("windows",{}))
        previous = sys.argv
        code = 0
        try:
            sys.argv = [previous[0], *request["args"]]
            run(cache)
        except IncompatibleWeights:
            # The supervisor must retire these weights before rerunning the
            # unchanged request through its one-shot CLI.
            print(MARK+json.dumps({"retry_cli":token}),flush=True)
            code = 1
        except (Exception, SystemExit):
            traceback.print_exc()
            code = 1
        finally:
            _windows.reset(ranges)
            sys.argv = previous
            del request, line
            # run() owns each request's imports/hooks, tensors and data. At
            # this point its frame is gone, so temporary tensors can be freed.
            torch = sys.modules.get("torch")
            if torch is not None:
                cache.release_generation_cache()
                gc.collect()
                if torch.cuda.is_initialized():
                    torch.cuda.empty_cache()
        print(MARK+json.dumps({"fence":token}),file=sys.stderr,flush=True)
        print(MARK+json.dumps({"done":token,"code":code}),flush=True)
        if code or (cache.key is not None and _pressure()):
            return
        allow_read.set()
