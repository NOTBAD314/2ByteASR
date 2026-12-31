"""Supervise isolated MOSS, FireRed and Qwen processes, keeping only compatible weights."""
from __future__ import annotations

import atexit
import json
import os
from pathlib import Path
import queue
import subprocess
import tempfile
import threading
import time
import uuid
import weakref

from .model_lease import lane
from .resident_protocol import MARK, serve

SCRIPTS = {"moss_worker.py":"moss", "firered_aed_worker.py":"firered", "qwen_asr_worker.py":"qwen"}


def _file_version(path):
    source = Path(path)
    try:
        stat = source.stat()
        return str(source.resolve()),stat.st_dev,stat.st_ino,stat.st_size,stat.st_mtime_ns
    except OSError:
        return str(source),None,None


def _identity(command, index, environment):
    args = command[index+1:]
    def option(flag, default=None):
        return args[args.index(flag)+1] if flag in args else default
    role = SCRIPTS[Path(command[index]).name]
    model = Path(option("--model") or option("--model-dir"))
    metadata = []
    if model.is_dir():
        metadata = sorted(_file_version(f) for f in model.iterdir()
                          if f.suffix.lower() in {".bin",".pt",".pth",".tar",".safetensors",".json",".model",".yaml",".ark",".txt",".py"})
    manifest = option("--manifest")
    language = option("--language", environment.get("TWOBYTEASR_TASK_LANGUAGE",""))
    generation = ()
    if manifest and role == "qwen":
        data = json.loads(Path(manifest).read_text("utf-8-sig"))
        policy = data.get("policy",{})
        language = policy.get("language","Chinese"), tuple(sorted({str(j.get("language",policy.get("language","Chinese")))
                                                                    for j in data.get("jobs",())}))
        generation = policy.get("batch_size"),policy.get("max_new_tokens")
    device = option("--device",environment.get("TWOBYTEASR_"+role.upper()+"_DEVICE","cuda" if role=="qwen" else "auto"))
    precision = (option("--dtype",environment.get("TWOBYTEASR_MOSS_DTYPE","auto")),
                 option("--mps-dtype",environment.get("TWOBYTEASR_FIRERED_MPS_DTYPE","float16")),
                 option("--quant"), environment.get("CUDA_VISIBLE_DEVICES"))
    from .run_context import get_runtime_context
    context = get_runtime_context()
    language = (language,getattr(context,"task_language",""),getattr(context,"requested_language",""),
                getattr(context,"language_mode","auto"))
    return (role,_file_version(model),tuple(metadata),_file_version(command[0]),device,precision,
            language,generation,_file_version(command[index])), device != "cpu"


class _Lines:
    def __init__(self):
        self.incoming = queue.Queue(maxsize=256)
        self.closed = threading.Event()

    def put(self, line):
        while not self.closed.is_set():
            try:
                self.incoming.put(line,timeout=.05)
                return
            except queue.Full:
                continue

    def readline(self):
        if self.closed.is_set():
            return ""
        line = self.incoming.get()
        if not line:
            self.closed.set()
        return line

    def __iter__(self):
        return iter(self.readline,"")

    def close(self):
        self.closed.set()
        try:
            self.incoming.put_nowait("")
        except queue.Full:
            pass


class RequestProcess:
    """One task's stdout/stderr, terminal state and cancellation, on a real worker PID."""
    def __init__(self, process, merged):
        self.process = process
        self.stdout = _Lines()
        self.stderr = self.stdout if merged else _Lines()
        self.completed = threading.Event()
        self.cancelled = threading.Event()
        self.returncode = None

    @property
    def pid(self):
        return self.process.pid

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        if not self.completed.wait(timeout):
            raise subprocess.TimeoutExpired("resident ASR request",timeout)
        return self.returncode

    def cancel_request(self):
        self.cancelled.set()
        self.stdout.close()
        self.stderr.close()
        self.wait(5)

    kill = cancel_request

    def finish(self, code):
        self.stdout.put("")
        if self.stderr is not self.stdout:
            self.stderr.put("")
        self.returncode = code
        self.completed.set()


class _Child:
    def __init__(self, command, environment, cwd):
        from ..system.processes import popen_hidden_subprocess
        self.resident = command[-1] == "--resident"
        self.model_pid = None
        self.lines = queue.Queue(maxsize=256)
        self.stop = threading.Event()
        self.module_cache = None
        if self.resident and Path(command[-2]).name == "moss_worker.py" and not environment.get("HF_MODULES_CACHE"):
            self.module_cache = tempfile.TemporaryDirectory(prefix="moss-resident-modules-")
            environment = dict(environment,HF_MODULES_CACHE=self.module_cache.name)
        try:
            self.process = popen_hidden_subprocess(command, purpose="isolated ASR model transport", own_process_tree=True,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                encoding="utf-8", errors="replace", bufsize=1, env=environment, cwd=cwd)
        except BaseException:
            if self.module_cache is not None:
                self.module_cache.cleanup()
            raise
        self.readers = []
        for name in ("stdout","stderr"):
            reader = threading.Thread(target=self._read,args=(name,),daemon=True,name="ASR-model-"+name)
            self.readers.append(reader)
            reader.start()

    def _read(self, name):
        stream = getattr(self.process,name)
        def put(line):
            while not self.stop.is_set():
                try:
                    self.lines.put((name,line),timeout=.05)
                    return
                except queue.Full:
                    pass
        try:
            for line in stream:
                put(line)
        except (OSError,ValueError):
            pass
        finally:
            stream.close()
            put(None)

    def send(self, value):
        self.process.stdin.write(json.dumps(value,ensure_ascii=False)+"\n")
        self.process.stdin.flush()

    def close(self):
        from ..system.processes import stop_process_tree
        self.stop.set()
        if self.resident and self.process.poll() is None:
            try:
                self.send({"shutdown":True})
                self.process.stdin.close()
                self.process.wait(timeout=.6)
            except (ValueError,OSError,subprocess.TimeoutExpired):
                pass
        job = getattr(self.process,"_request_job",None)
        if job is not None:
            job.close(timeout=3)
        elif self.process.poll() is None:
            stop_process_tree(self.process)
        self.process.wait(timeout=3)
        try:
            self.process.stdin.close()
        except (ValueError,OSError):
            pass  # An old CLI can close stdin before the resident handshake.
        for reader in self.readers:
            reader.join(timeout=1)
        handle = getattr(self.process,"_handle",None)
        if os.name == "nt" and hasattr(handle,"Close"):
            handle.Close()
        if self.module_cache is not None:
            self.module_cache.cleanup()

    def ready(self, check):
        until = time.monotonic()+8
        while time.monotonic()<until:
            check()
            try:
                source,line = self.lines.get(timeout=.025)
            except queue.Empty:
                continue
            if line is None:
                return False
            if source=="stdout" and line.startswith(MARK):
                message = json.loads(line[len(MARK):])
                if isinstance(message,dict) and message.get("ready")==1 and type(message.get("pid")) is int:
                    self.model_pid = message["pid"]
                    return True
                return False
        return False


_child = None
_active = None
_previous_caller = None


def _retire():
    global _child
    if _child is not None:
        _child.close()
        _child = None


def close_workers():
    active = _active
    if active is not None and active.poll() is None:
        active.cancel_request()
    lane.close()


def open_request(command, *, environment, cwd=None, merged=False, check=lambda:None, protect_caller=False, patience=None):
    global _child, _active, _previous_caller
    command = list(map(os.fspath,command))
    index = next(i for i,arg in enumerate(command) if Path(arg).name in SCRIPTS)
    identity, accelerator = _identity(command,index,environment)
    lane.enter(identity,accelerator,check,patience)
    try:
        previous = _previous_caller() if _previous_caller else None
        if previous is not None and _child is not None and previous.process is _child.process:
            # The old isolated-ASR caller may still be draining/cancelling and
            # enumerating descendants of its PID. Never lend that PID to a new
            # task until the caller has released its request handle.
            _retire()
        resident = True
        lane.retire = _retire
        lane.alive = lambda: _child is not None and _child.process.poll() is None
        reused = _child is not None and _child.process.poll() is None
        if not reused:
            _retire()
            _child = _Child([*command[:index+1],"--resident"],environment,cwd)
            try:
                resident = _child.ready(check)
            except (ValueError, OSError):
                resident = False
            if not resident:
                _retire()
                _child = _Child(command,environment,cwd)
        token = uuid.uuid4().hex
        if resident:
            try:
                from .worker_pcm import request_windows
                manifest = command[command.index("--manifest")+1] if "--manifest" in command else None
                windows = request_windows(manifest,identity[0]) if manifest else {}
                _child.send({"id":token,"args":command[index+1:],"windows":windows})
            except (OSError,ValueError):
                _retire()
                _child = _Child(command,environment,cwd)
                resident = False
        from .cache import record_run_event
        record_run_event("asr_model_request",role=identity[0],resident=resident,reused=resident and reused,
                         worker_pid=_child.model_pid or _child.process.pid)
        ticket = _active = RequestProcess(_child.process,merged)
        _previous_caller = weakref.ref(ticket) if protect_caller else None
        threading.Thread(target=_forward,args=(ticket,token,resident,command,environment,cwd),
                         daemon=True,name="ASR-model-request").start()
        return ticket
    except BaseException:
        try:
            lane.drop()
        finally:
            lane.leave()
        raise


def _forward(ticket, token, resident, command, environment, cwd):
    global _child, _active
    code = 1
    try:
        while True:
            fences = set()
            eof = set()
            status = None
            accepted = False
            handshake_deadline = time.monotonic()+5
            while not ticket.cancelled.is_set() and len(eof)<2:
                try:
                    name,line = _child.lines.get(timeout=.025)
                except queue.Empty:
                    if resident and not accepted and time.monotonic() >= handshake_deadline:
                        break
                    continue
                if line is None:
                    eof.add(name)
                    continue
                if resident and line.startswith(MARK):
                    try:
                        event = json.loads(line[len(MARK):])
                    except ValueError:
                        break
                    if not isinstance(event,dict):
                        break
                    if name=="stdout" and event.get("accepted")==token:
                        accepted = True
                        continue
                    if name=="stderr" and event.get("fence")==token:
                        fences.add(name)
                    elif name=="stdout" and event.get("done")==token and type(event.get("code")) is int:
                        fences.add(name)
                        status = event["code"]
                    else:
                        break
                    if len(fences)==2:
                        break
                else:
                    getattr(ticket,name).put(line)
            if ticket.cancelled.is_set():
                break
            if not resident:
                code = _child.process.wait(timeout=3)
                break
            if len(fences)==2 and status is not None:
                code = status
                break
            # Lost acknowledgement: release every old descendant before the
            # single-shot local CLI can load a model. Never retry cancellation.
            _retire()
            if ticket.cancelled.is_set():
                break
            _child = _Child(command,environment,cwd)
            ticket.process = _child.process
            resident = False
    except Exception as exc:
        ticket.stderr.put(f"Worker transport failed: {exc}\n")
    finally:
        try:
            if code or not resident:
                lane.drop()
        finally:
            ticket.finish(code)
            _active = None
            lane.leave()


def _exit():
    # An abrupt Windows exit closes the non-inheritable Job handle in the
    # kernel. Graceful exit also joins pipe readers and releases the lease.
    if lane.gate.acquire(timeout=.2):
        try:
            lane.drop()
        finally:
            lane.gate.release()
    elif _child is not None:
        job = getattr(_child.process,"_request_job",None)
        if job is not None:
            job.close(timeout=3)


atexit.register(_exit)
