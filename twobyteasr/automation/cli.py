"""Headless, non-interactive batch entry. stdout is exclusively the event stream."""
from __future__ import annotations

import argparse
from contextlib import redirect_stdout
import io
import json
import math
import os
from pathlib import Path
import signal
import sys
import threading
import time

from ..recognition.service import CancelledError
from ..recognition.task_journal import TaskBusy
from .intake import discover, StableFiles
from .profile import AutomationProfile, series_profile
from .queue_store import QueueStore, item_plans, planned_paths, resolve_profile
from .report import reason
from .runner import BatchControl, BatchRunner

OK, INTERNAL, INVALID, FAILED, BUDGET, BUSY, CANCELLED = 0, 1, 2, 3, 4, 5, 130


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def _parser():
    parser = _Parser(prog="2ByteASR --batch", allow_abbrev=False, add_help=False,
                     description="批量识别和导出，不打开主窗口。")
    parser.add_argument("-h", "--help", action="store_true", help="显示用法")
    parser.add_argument("--input", action="extend", nargs="+", default=[], metavar="PATH",
                        help="文件、文件夹或通配符，可重复")
    parser.add_argument("--profile", help="自动化配方 JSON 或 series:系列ID")
    parser.add_argument("--watch", metavar="DIR", help="监听目录，稳定后自动加入")
    parser.add_argument("--stable-seconds", type=float, default=3., help="文件稳定等待秒数，默认 3")
    parser.add_argument("--resume", help="队列 ID 或队列文件夹")
    parser.add_argument("--only", type=int, metavar="N", help="只续跑指定条目，序号从 1 开始")
    parser.add_argument("--output-dir", help="覆盖配方输出目录")
    parser.add_argument("--dry-run", action="store_true", help="只预览计划，不启动引擎或写入队列")
    parser.add_argument("--max-cost-usd", type=float, help="美元费用上限，无法确认最高费用时停止")
    parser.add_argument("--json-events", action="store_true", help="向标准输出写入 UTF-8 JSONL")
    parser.add_argument("--control-stdin", action="store_true", help="从管道接收 pause / resume / cancel")
    return parser


def _path(raw):
    base = os.environ.get("TWOBYTEASR_INVOKER_CWD") or os.getcwd()
    return Path(base) / Path(raw).expanduser()


def _profile(raw):
    if not raw:
        return AutomationProfile()
    if raw.startswith("series:"):
        return series_profile(raw[len("series:"):])
    return AutomationProfile.load(_path(raw))


def _human(event):
    kind = event["event"]
    if kind == "help":
        return event["text"]
    if kind == "queue":
        return f"队列 {event['queue_id']}　{event['total']} 条\n{event['directory']}"
    if kind == "report":
        counts = event["counts"]
        return f"完成 {counts['done']}，失败 {counts['failed']}，跳过 {counts['skipped']}\n日报 {event['path']}"
    if kind == "plan":
        return f"{event['index']}. {event['source']}\n" + "\n".join(event["outputs"].values()) + event.get("error", "")
    if kind == "item":
        return f"{event['index']}. {event['source']}　{event['state']} {event.get('target', '')} {event['error']}"
    if kind == "progress":
        return f"{event['index']}. {event['label']}"
    return str(event.get("message") or event.get("error") or event.get("command") or kind)


class _Events:
    def __init__(self, stream, as_json, control):
        self.stream, self.as_json, self.control = stream, as_json, control
        self.lock = threading.Lock()

    def __call__(self, event):
        line = json.dumps(event, ensure_ascii=False, allow_nan=False) if self.as_json else _human(event)
        with self.lock:
            try:
                self.stream.write(line + "\n")
                self.stream.flush()
            except (BrokenPipeError, OSError):
                self.control.cancel()


def _read_command(fd, control):
    if os.name != "nt":
        return os.read(fd, 1024)
    # Even a direct blocking ReadFile interferes with the Windows loader
    # while importing NumPy for ASS. Only read bytes known to be available.
    import ctypes
    from ctypes import wintypes
    import msvcrt
    peek = ctypes.WinDLL("kernel32", use_last_error=True).PeekNamedPipe
    peek.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
                     ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
    peek.restype = wintypes.BOOL
    count = wintypes.DWORD()
    handle = msvcrt.get_osfhandle(fd)
    while not control.is_cancelled:
        if not peek(handle, None, 0, None, ctypes.byref(count), None):
            break
        if count.value:
            return os.read(fd, min(count.value, 1024))
        time.sleep(.05)
    return b""


def _listen(control, events):
    if sys.stdin is None and sys.platform == "win32":
        from ..app.browser_native_host import _std_binary
        sys.stdin = io.TextIOWrapper(_std_binary(-10, "rb", None), encoding="utf-8")
    if sys.stdin is None or sys.stdin.isatty():
        raise ValueError("--control-stdin 需要标准输入管道")
    fd = sys.stdin.fileno()

    def read():
        # Never block CPython's buffered stdin lock during interpreter shutdown.
        buffer = b""
        actions = {"pause": control.pause, "resume": control.resume, "cancel": control.cancel}
        try:
            while not control.is_cancelled:
                data = _read_command(fd, control)
                if not data:
                    break
                buffer += data
                while b"\n" in buffer:
                    row, buffer = buffer.split(b"\n", 1)
                    key = row.strip().decode("ascii", errors="replace")
                    if key in actions:
                        actions[key]()
                        events(dict(event="control", command=key))
                if len(buffer) > 1024:
                    break
        except OSError:
            pass
        finally:
            control.cancel()
    threading.Thread(target=read, daemon=True, name="batch-input").start()


def _run(args, control, events):
    if args.max_cost_usd is not None and (args.max_cost_usd < 0 or not math.isfinite(args.max_cost_usd)):
        raise ValueError("--max-cost-usd 必须是非负有限数值")
    if not .25 <= args.stable_seconds <= 86400:
        raise ValueError("--stable-seconds 应在 0.25 与 86400 之间")
    if args.only is not None and (not args.resume or args.only < 1 or args.watch):
        raise ValueError("--only 仅适用于 --resume 单条续跑")
    watch = _path(args.watch).resolve() if args.watch else None
    if watch and not watch.is_dir():
        raise ValueError("--watch 需要已存在的目录")
    if args.control_stdin and not args.dry_run:
        _listen(control, events)
    if args.resume:
        if args.profile or args.input or args.output_dir:
            raise ValueError("续跑使用已保存的配方、素材和输出位置，请勿同时指定新队列参数")
        ref = args.resume if len(args.resume) == 32 and args.resume.isalnum() else _path(args.resume)
        store = QueueStore.open(ref)
        if watch and str(watch) != store.watch:
            raise ValueError("续跑监听目录与队列记录不一致")
        profile, rows = store.profile, store.items()
        if args.only and args.only > len(rows):
            raise ValueError("队列中没有指定的条目")
    else:
        inputs = discover((_path(p) for p in args.input), check=control.check)
        if not inputs and not watch:
            raise ValueError("未找到可用素材，请指定 --input、--watch 或 --resume")
        profile = _profile(args.profile)
        output = _path(args.output_dir) if args.output_dir else None
        if not output and profile.output_dir:
            output = _path(profile.output_dir)
        if args.dry_run:
            preview = list(dict.fromkeys([*inputs, *(discover([watch]) if watch else [])]))
            profile, name = resolve_profile(profile, preview, output, watch)
            rows = list(item_plans(preview, profile, name, check=control.check))
        else:
            store = QueueStore.create(profile, inputs, output_dir=output, watch=watch,
                                      max_cost_usd=args.max_cost_usd, check=control.check)
            rows = store.items()
    if args.dry_run:
        if watch:
            events(dict(event="watch", message=f"计划监听 {watch}", directory=str(watch)))
        invalid = False
        for row in rows:
            if args.only and row.index != args.only:
                continue
            paths = planned_paths(profile, row) if row.planned else {}
            events(dict(event="plan", index=row.index, source=row.source, state=row.state,
                        outputs={**paths, **row.outputs}, error=row.error))
            invalid |= not row.planned
        return INVALID if invalid else OK

    # Qt's text measurement and export code require a font database even without a window.
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtWidgets import QApplication
    application = QApplication.instance() or QApplication(["2ByteASR --batch"])
    application.setQuitOnLastWindowClosed(False)
    watcher = None
    if watch:
        events(dict(event="watch", message=f"正在监听 {watch}", directory=str(watch)))
        watcher = StableFiles(watch, stable_seconds=args.stable_seconds, known=rows).watch(control)
    runner = BatchRunner(store, emit=events, control=control)
    try:
        report = runner.run(only=args.only, watcher=watcher, max_cost_usd=args.max_cost_usd)
    finally:
        service = sys.modules.get("twobyteasr.providers.provider_service")
        if service:
            service.GLOBAL_PROVIDER_SERVICE.shutdown(timeout=3.)
        render = sys.modules.get("twobyteasr.exports.studio_render")
        if render:
            from ..exports.render_lifecycle import join_workers
            join_workers(render.cancel_encoder_scans(), time.monotonic() + 5.)
    if report["cancelled"]:
        return CANCELLED
    if runner.budget_blocked.is_set():
        return BUDGET
    return FAILED if any(r["state"] == "failed" and (not args.only or r["index"] == args.only)
                         for r in report["items"]) else OK


def main(argv=None):
    # Like other windowless workers, bind inherited pipes in GUI-subsystem EXEs.
    from ..local_models.haas_preparation import bind_worker_output
    bind_worker_output()
    argv = list(sys.argv[1:] if argv is None else argv)
    control = BatchControl()
    events = _Events(sys.stdout, "--json-events" in argv, control)
    parser = _parser()
    signals = {}
    with redirect_stdout(sys.stderr):
        try:
            args = parser.parse_args(argv)
            if args.help:
                events(dict(event="help", text=parser.format_help()))
                return OK
            if threading.current_thread() is threading.main_thread():
                for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
                    signum = getattr(signal, name, None)
                    if signum is not None:
                        signals[signum] = signal.signal(signum, lambda *_: control.cancel())
            return _run(args, control, events)
        except (KeyboardInterrupt, CancelledError):
            code, message = CANCELLED, "已取消"
        except TaskBusy as exc:
            code, message = BUSY, str(exc)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            code, message = INVALID, reason(exc)
        except Exception as exc:
            code, message = INTERNAL, reason(exc) or type(exc).__name__
        finally:
            control.cancel()
            for signum, previous in signals.items():
                signal.signal(signum, previous)
        events(dict(event="error", exit_code=code, message=message))
        return code
