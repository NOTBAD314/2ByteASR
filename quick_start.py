"""Fast 2ByteASR launcher: open the workbench first, then drop media into it.

Real cold-start entry point. All acceptance must use this path (or 2ByteASR.bat
or the packaged exe). Never bypass via direct MainWindow construction.
"""

from __future__ import annotations

import os
import sys
import traceback

from twobyteasr.startup_trace import mark as _startup_mark


_startup_mark("PYTHON_ENTRY")


PIPELINE_BUILD_ID = "2026.08.10-v7.17-asr-backends-model-lock"


def _log_path():
    try:
        root = os.path.dirname(os.path.abspath(__file__))
        return os.path.join(root, "2byteasr-startup.log")
    except Exception:
        return os.path.join(os.getcwd(), "2byteasr-startup.log")


def _append_startup_log(message: str) -> None:
    try:
        path = _log_path()
        with open(path, "a", encoding="utf-8", errors="replace") as f:
            f.write(message.rstrip() + "\n")
    except Exception:
        pass


def _show_error(title: str, message: str) -> None:
    """Show a native message box; never fail silently (pythonw has no console).

    Writes a startup log entry first so even if the dialog is missed or the
    process exits abruptly there is a persistent record.
    """
    _append_startup_log(f"[ERROR DIALOG] {title}\n{message}")
    # Try native Win32 first (works even without a QApplication and under pythonw)
    try:
        import ctypes  # type: ignore
        ctypes.windll.user32.MessageBoxW(0, message, title, 0x10)  # MB_ICONERROR
        return
    except Exception:
        pass
    # Fallbacks (may be suppressed under pythonw but still attempt)
    try:
        print(f"[{title}] {message}", file=sys.stderr)
    except Exception:
        pass
    try:
        import tkinter as tk  # type: ignore
        from tkinter import messagebox  # type: ignore
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror(title, message)
        root.destroy()
    except Exception:
        pass


def _write_full_traceback(exc: BaseException) -> None:
    try:
        tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        _append_startup_log("=== STARTUP CRASH ===\n" + tb + "=== END CRASH ===")
    except Exception:
        pass


def _write_setup_marker() -> None:
    """Self-heal: once the app starts, record that configuration finished.

    Legacy installs configured before the marker feature existed would
    otherwise keep showing the first-run dialog. The marker is written next
    to this script; the path is normalized and confined to the script dir.
    """
    try:
        import datetime
        import pathlib
        root = os.path.normpath(os.path.dirname(os.path.abspath(__file__)))
        required = (".venv-main/Scripts/python.exe",)
        if not all(os.path.isfile(os.path.join(root, *item.split("/"))) for item in required):
            return
        marker = os.path.join(root, "2byteasr.setup-complete")
        if not os.path.abspath(marker).startswith(os.path.abspath(root) + os.sep):
            return
        pathlib.Path(marker).write_text(
            datetime.datetime.now().isoformat(), encoding="ascii")
    except Exception:
        pass


def main() -> int:
    # Ensure we have a record even for very early interpreter crashes.
    _append_startup_log(
        f"=== 2ByteASR cold start pid={os.getpid()} argv={sys.argv} ==="
    )
    try:
        # IMPORTANT: These imports can fail if a role environment is broken.
        # We intentionally keep them here so the real launch path exercises the
        # same contract/repair surface as a packaged user run.  Failures are
        # logged + shown and do not mutate live environments.
        import moss_firered_pipeline  # type: ignore
        import subtitle_core  # type: ignore
        from twobyteasr.ui import run_desktop_app  # type: ignore

        _startup_mark("IMPORTS_DONE")

        moss_firered_pipeline.verify_pipeline_contract(
            subtitle_core,
            os.path.realpath(__file__),
            PIPELINE_BUILD_ID,
        )
        _startup_mark("BOOTLOADER_DONE")
        _write_setup_marker()
        _append_startup_log("imports ok; calling run_desktop_app (real cold-start path)")
        rc = run_desktop_app(
            subtitle_core,
            moss_firered_pipeline,
            None,
            select_media=False,
            initial_paths=sys.argv[1:],
        )
        _append_startup_log(f"run_desktop_app returned {rc}")
        return rc
    except SystemExit:
        # Allow intentional exits from inside the app to propagate.
        raise
    except Exception as exc:
        _write_full_traceback(exc)
        _show_error(
            "2ByteASR 启动失败",
            "运行环境不完整（可能上次配置中断或修复失败），无法启动工作台。\n\n"
            "请双击 setup_2byteasr.bat 重新完成配置，或在配置器中点击“重新检查”。\n"
            "已下载的内容会自动续传、不会重复下载。\n\n"
            "详细错误已写入 2byteasr-startup.log。\n\n"
            f"详细信息：\n{exc}",
        )
        return 1
    finally:
        try:
            _append_startup_log("=== 2ByteASR cold start exit ===")
        except Exception:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
