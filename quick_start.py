# SPDX-License-Identifier: GPL-3.0-only
"""Developer / source-mode 2ByteASR launcher, also the code inside the packaged EXE.

Users start ``dist\\2ByteASR\\2ByteASR.exe`` (or the tiny ``2ByteASR.exe``
bootstrapper that hands off to it); running this file directly is the
developer/source mode.  The EXE itself is PyInstaller-built from this file
(packaging/2byteasr_main.spec), so ``main()`` below is the start of every
launch: windowless modes (--mcp-stdio, worker roles, acceptance flags) first,
then the single-instance guard and twobyteasr.app.ui.run_desktop_app.
See ARCHITECTURE.md.

Never bypass the real GUI via direct MainWindow construction in acceptance.
"""

from __future__ import annotations

import os
import ctypes
import hashlib
import importlib.util
import json
import sys
import traceback

# Source-only opt-in. Dispatch before logging, settings and single-instance setup.
if (__name__ == "__main__" and not getattr(sys, "frozen", False)
        and os.environ.get("TWOBYTE_UNIFIED_STUDIO") != "1"
        and len(sys.argv) == 2 and sys.argv[1].lower().endswith(".2byteproj")):
    from twobyteasr.studio.document_client import native_file
    if native_file(sys.argv[1]):
        sys.argv.insert(1, "--rust-document")

if (__name__ == "__main__" and not getattr(sys, "frozen", False)
        and sys.argv[1:2] == ["--rust-document"]):
    from twobyteasr.studio.document_client import main as document_main
    raise SystemExit(document_main(sys.argv[2:]))

if (__name__ == "__main__" and not getattr(sys, "frozen", False)
        and sys.argv[1:2] == ["--rust-rescue"]):
    import runpy
    _rescue = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rust-render")
    sys.path.insert(0, _rescue)
    del sys.argv[1]
    runpy.run_path(os.path.join(_rescue, "rescue.py"), run_name="__main__")
    raise SystemExit(0)

_native_browser_launch = len(sys.argv) >= 2 and (
    sys.argv[1].startswith("chrome-extension://")
    or sys.argv[1].lower().replace("\\", "/").endswith("/browser-helper-host-firefox.json"))

if len(sys.argv) >= 2 and (_native_browser_launch or sys.argv[1] in {
        '--batch', '--director', '--mcp-stdio', '--playback-diagnostic', '--launch-motion', '--studio-audio-worker',
        '--studio-render-cache', '--prepare-haas',
        '--download-repository-artifact', '--mascot-audio', '--bunny-loop'}):
    # No ordinary startup log before these isolated/windowless entry points.
    # The diagnostic coordinator installs its temporary profile first; audited
    # GUI children then use normal startup logging inside their own profiles.
    def _startup_mark(*_args, **_details):
        return None
else:
    from twobyteasr.diagnostics.startup_trace import mark as _startup_mark




PIPELINE_BUILD_ID = "2026.08.10-v7.18-asr-result-schema-v2"


def application_root() -> str:
    """Return the deployed app root in both source and frozen launches."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def _instance_root() -> str:
    """An isolated Studio must never forward a project to another profile."""
    if os.environ.get("TWOBYTE_UNIFIED_STUDIO") == "1":
        from twobyteasr.system.studio_mode import daily
        if daily():
            return application_root()
        from twobyteasr.studio.unified_open import isolated_home
        return str(isolated_home())
    return application_root()


def _startup_runtime_snapshot() -> dict[str, object]:
    """Capture import-resolution state before application dependencies load."""
    path_entries = [str(item) for item in sys.path]
    encoded_path = json.dumps(path_entries, ensure_ascii=False, separators=(",", ":"))
    try:
        numpy_spec = importlib.util.find_spec("numpy")
        numpy_origin = str(getattr(numpy_spec, "origin", "") or "")
        numpy_locations = [str(item) for item in (getattr(numpy_spec, "submodule_search_locations", None) or ())]
    except Exception as exc:
        numpy_origin = ""
        numpy_locations = []
        numpy_error = f"{type(exc).__name__}: {exc}"
    else:
        numpy_error = ""
    return {
        "PROCESS_EXE": str(sys.executable),
        "SYS_PREFIX": str(sys.prefix),
        "SYS_BASE_PREFIX": str(sys.base_prefix),
        "SYS_PATH": path_entries,
        "SYS_PATH_HASH": hashlib.sha256(encoded_path.encode("utf-8")).hexdigest(),
        "CWD": os.getcwd(),
        "PYTHONPATH": os.environ.get("PYTHONPATH", ""),
        "PYTHONHOME": os.environ.get("PYTHONHOME", ""),
        "PATH": os.environ.get("PATH", ""),
        "FROZEN": bool(getattr(sys, "frozen", False)),
        "MEIPASS": str(getattr(sys, "_MEIPASS", "") or ""),
        "NUMPY_SPEC_ORIGIN": numpy_origin,
        "NUMPY_SPEC_LOCATIONS": numpy_locations,
        "NUMPY_SPEC_ERROR": numpy_error,
        "MAIN_RUNTIME_OVERRIDE": os.environ.get("TWOBYTEASR_MAIN_PYTHON", ""),
    }


def _log_path():
    if getattr(sys, "frozen", False):
        from twobyteasr.runtime_paths import user_data_root
        directory = user_data_root() / "logs"
        return str(directory / "2byteasr-startup.log")
    try:
        root = application_root()
        return os.path.join(root, "2byteasr-startup.log")
    except Exception:
        return os.path.join(os.getcwd(), "2byteasr-startup.log")


def _append_startup_log(message: str) -> None:
    try:
        path = _log_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8", errors="replace") as f:
            from twobyteasr.diagnostics.event_log import Sanitizer
            f.write(Sanitizer().string(message).rstrip() + "\n")
    except Exception:
        pass


def _flush_owned_clipboard() -> None:
    """Keep what the user copied after the hard exit below (2026-10-22).

    Qt hands copied text to Windows lazily and writes it out only while the
    application object is torn down, which TerminateProcess skips: "复制
    JSON", close the app, paste gave nothing. OleFlushClipboard on the GUI
    thread renders it now; nothing happens when another program owns the clipboard.
    """
    if os.name != "nt" or "PySide6.QtWidgets" not in sys.modules:
        return
    try:
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance()
        if app is not None and app.clipboard().ownsClipboard():
            result = ctypes.windll.ole32.OleFlushClipboard()
            _append_startup_log(f"clipboard flushed hr=0x{result & 0xFFFFFFFF:08x}")
    except Exception as exc:
        _append_startup_log(f"clipboard flush failed: {exc}")


def _show_error(title: str, message: str) -> None:
    """Show a native message box; never fail silently (pythonw has no console).

    Writes a startup log entry first so even if the dialog is missed or the
    process exits abruptly there is a persistent record.
    """
    _append_startup_log(f"[ERROR DIALOG] {title}\n{message}")
    # Try native Win32 first (works even without a QApplication and under pythonw)
    try:
        import ctypes  # type: ignore
        # MB_ICONERROR | MB_SETFOREGROUND | MB_TOPMOST so startup errors are never hidden behind other windows.
        ctypes.windll.user32.MessageBoxW(0, message, title, 0x10 | 0x10000 | 0x40000)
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
        from twobyteasr.diagnostics.event_log import emit, exception_info
        info = exception_info(exc)
        emit("startup.exception", level="ERROR", result="failed", exception=info)
        tb = json.dumps(info, ensure_ascii=False)
        _append_startup_log("=== STARTUP CRASH ===\n" + tb + "=== END CRASH ===")
    except Exception:
        pass


def _write_setup_marker() -> None:
    """Self-heal: once the app starts, record that configuration finished.

    Legacy installs configured before the marker feature existed would
    otherwise keep showing the first-run dialog. The marker is written next
    to this script; the path is normalized and confined to the script dir.
    """
    if os.environ.get('TWOBYTEASR_TEST_ROOT') or os.environ.get('TWOBYTE_UNIFIED_HOME'):
        # A source acceptance run owns its profile, not the operator's install.
        return
    try:
        import datetime
        import pathlib
        root = os.path.normpath(application_root())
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


def _studio_audio_worker():
    # The windowed Windows bootloader leaves sys.stderr unset even when the
    # parent supplied an inherited stderr handle.
    if sys.platform == 'win32' and sys.stderr is None:
        import msvcrt
        from ctypes import wintypes
        get_handle = ctypes.WinDLL('kernel32').GetStdHandle
        get_handle.argtypes = [wintypes.DWORD]
        get_handle.restype = wintypes.HANDLE
        handle = get_handle(-12 & 0xffffffff)
        if handle and handle != ctypes.c_void_p(-1).value:
            sys.stderr = os.fdopen(msvcrt.open_osfhandle(handle, os.O_WRONLY),
                                   'w', encoding='utf-8', buffering=1)
    try:
        from twobyteasr.playback.audio_process import main as audio_main
        return audio_main(sys.argv[2:])
    except Exception:
        if sys.stderr is not None:
            traceback.print_exc(file=sys.stderr)
        return 1


def _tolerant_console() -> None:
    """A console that cannot show a character must not stop the program (2026-11-22).

    Started from a Traditional Chinese console (cp950: a batch file, a script
    that redirects output), the startup line 「[流水线版本]」 could not be
    encoded; the UnicodeEncodeError ended in 「运行环境不完整」. Output keeps the
    console's encoding and shows such characters as '?'. Not used for the MCP
    stdio server, whose stdout is a protocol stream."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, 'reconfigure', None)
        if reconfigure is None:
            continue
        try:
            reconfigure(errors='replace')
        except (ValueError, OSError):
            pass


def main() -> int:
    if sys.argv[1:2] == ['--director']:
        from twobyteasr.automation.director_cli import main as director_main
        return director_main(sys.argv[2:])
    if sys.argv[1:2] == ['--batch']:
        from twobyteasr.automation.cli import main as batch_main
        return batch_main(sys.argv[2:])
    if _native_browser_launch:
        from twobyteasr.app.browser_native_host import run
        return run(application_root(), sys.argv[1:])
    if len(sys.argv) > 1 and sys.argv[1] == '--prepare-haas':
        from twobyteasr.local_models.haas_preparation import main as prepare_haas
        return prepare_haas(sys.argv[2:])
    if len(sys.argv) > 1 and sys.argv[1] == '--download-repository-artifact':
        from pathlib import Path
        import runpy
        from twobyteasr.local_models.haas_preparation import bind_worker_output
        bind_worker_output()
        sys.argv = [str(Path(application_root()) / 'scripts' / 'download_file_fast.py'), *sys.argv[2:]]
        runpy.run_path(sys.argv[0], run_name='__main__')
        return 0
    browser_request = None
    if len(sys.argv) == 3 and sys.argv[1] == "--browser-link":
        from twobyteasr.app.browser_link_protocol import public_protocol
        try:
            browser_request = public_protocol(sys.argv[2])
        except ValueError:
            return 2
        del sys.argv[1:]
    if len(sys.argv) == 3 and sys.argv[1] == '--launch-motion':
        # 2026-11-20: the launch screen's animation, drawn by a helper process of its own so the
        # main process's loading (which holds Python's lock for long stretches) cannot stall it.
        from twobyteasr.app.launch_motion import child_main
        return child_main(sys.argv[2])
    if len(sys.argv) == 2 and sys.argv[1] == '--mascot-audio':
        from twobyteasr.app.mascot_audio import child_main
        return child_main()
    if len(sys.argv) == 3 and sys.argv[1] == '--bunny-loop':
        # 2026-12-04: 兔白's resting loop while a project opens, played by a process of its own
        # (plain Win32, no Qt) so the loading cannot stall her.
        from twobyteasr.app.bunny_loop_player import child_main
        return child_main(sys.argv[2])
    if len(sys.argv) == 2 and sys.argv[1] == '--recognition-queue-worker':
        import multiprocessing
        multiprocessing.freeze_support()
        from twobyteasr.recognition.queue_process import main as recognition_queue_main
        return recognition_queue_main()
    if len(sys.argv) >= 2 and sys.argv[1] == '--mcp-stdio':
        # Local MCP server for desktop AI clients: protocol on stdout only, no
        # GUI, no logs or data writes; it forwards to the running window.
        from twobyteasr.local_mcp.mcp_stdio import main as mcp_stdio_main
        return mcp_stdio_main(sys.argv[2:])
    _tolerant_console()
    if len(sys.argv) == 3 and sys.argv[1] == '--listen-trial':
        # The isolated listen-check trial (app.listen_trial): its own data folder, its label set opened.
        from twobyteasr.app import listen_trial
        try:
            sys.argv[1:] = [str(listen_trial.prepare(sys.argv[2]))]
        except listen_trial.TrialError as exc:
            _show_error("2ByteASR 智能听校试用", str(exc))
            return 2
    if len(sys.argv) >= 2 and sys.argv[1] == '--ai-cut':
        # AI 剪辑命令行（2026-12-13）：素材索引、编剪辑稿、读回、导出、渲染，不开窗口。
        from twobyteasr.timeline.cut_cli import main as ai_cut_main
        return ai_cut_main(sys.argv[2:])
    if len(sys.argv) == 3 and sys.argv[1] == '--data-roots-inspect':
        from twobyteasr.diagnostics.data_roots_inspect import main as inspect_data_roots
        return inspect_data_roots(sys.argv[2])
    if len(sys.argv) > 1 and sys.argv[1] == '--playback-diagnostic':
        from twobyteasr.diagnostics.playback_diagnostic import main as playback_diagnostic
        return playback_diagnostic(sys.argv[2:])
    from twobyteasr.acceptance.offline_audit_io import install as install_offline_audit_io
    install_offline_audit_io()
    if len(sys.argv) == 3 and sys.argv[1] == '--reasoning-settings-audit':
        from twobyteasr.acceptance.reasoning_settings_audit import main as reasoning_settings_audit
        return reasoning_settings_audit(sys.argv[2])
    if len(sys.argv)==3 and sys.argv[1]=='--export-reliability-audit':
        from twobyteasr.acceptance.export_reliability_audit import main as export_reliability_audit
        return export_reliability_audit(sys.argv[2])
    if len(sys.argv)==3 and sys.argv[1]=='--runtime-recovery-audit':
        from twobyteasr.acceptance.runtime_recovery_audit import main as runtime_recovery_audit
        return runtime_recovery_audit(sys.argv[2])
    if len(sys.argv)==3 and sys.argv[1]=='--fidelity-report-audit':
        from twobyteasr.acceptance.fidelity_report_audit import main as fidelity_report_audit
        return fidelity_report_audit(sys.argv[2])
    if len(sys.argv) == 3 and sys.argv[1] == '--cover-font-self-test':
        from twobyteasr.acceptance.cover_font_selftest import main as cover_font_self_test
        return cover_font_self_test(sys.argv[2])
    if len(sys.argv) == 3 and sys.argv[1] == '--caption-cli-audit':
        from twobyteasr.acceptance.caption_cli_audit import main as caption_cli_audit
        return caption_cli_audit(sys.argv[2])
    if len(sys.argv) == 3 and sys.argv[1] == '--caption-provider-self-test':
        from twobyteasr.acceptance.caption_provider_selftest import main as caption_self_test
        return caption_self_test(sys.argv[2])
    if len(sys.argv) == 3 and sys.argv[1] == '--grouping-quality-audit':
        from twobyteasr.acceptance.qwen31_grouping_audit import main as quality_audit
        return quality_audit(sys.argv[2])
    if len(sys.argv) == 3 and sys.argv[1] == '--asr-provider-self-test':
        from twobyteasr.acceptance.stage9_acceptance_audit import main as asr_self_test_main
        return asr_self_test_main(sys.argv[2])
    if len(sys.argv) == 3 and sys.argv[1] == '--moss-full-context-audit':
        from twobyteasr.acceptance.moss_full_context_audit import main as moss_audit
        return moss_audit(sys.argv[2])
    if len(sys.argv) == 3 and sys.argv[1] == '--paid-answers-audit':
        from twobyteasr.acceptance.paid_answers_audit import main as paid_answers_audit
        return paid_answers_audit(sys.argv[2])
    if len(sys.argv) > 2 and sys.argv[1] == '--glossary-update-self-test':
        # 真实联网词库更新自检（源码与冻结 EXE 同入口；不写词库，只落结果 JSON）
        from twobyteasr.acceptance.glossary_update_selftest import main as glossary_self_test
        return glossary_self_test(sys.argv[2:])
    if len(sys.argv) > 2 and sys.argv[1] == '--glossary-update-ui-loop':
        # 有界面的真实联网闭环（真实 UI+真实引擎；默认不写词库，截图+结果 JSON 留证）
        from twobyteasr.acceptance.glossary_ui_loop import main as glossary_ui_loop
        return glossary_ui_loop(sys.argv[2:])
    if len(sys.argv) > 2 and sys.argv[1] == '--playback-audit':
        # 真实工程播放验收自检（源码与冻结 EXE 同链路；不写用户工程/素材）
        from twobyteasr.acceptance.playback_audit_selftest import main as playback_audit
        return playback_audit(sys.argv[2:])
    if len(sys.argv) > 1 and sys.argv[1] == '--runtime-fixes-audit':
        # 2026-09-20 三修自检（日志横滚/子进程UTF-8/失效模型；不写用户数据）
        from twobyteasr.acceptance.runtime_fixes_audit import main as runtime_fixes_audit
        return runtime_fixes_audit(sys.argv[2:])
    if len(sys.argv) > 2 and sys.argv[1] == '--studio-screen-probe':
        from twobyteasr.acceptance.visible_pixel_probe import main as screen_probe_main
        screen_probe_main(sys.argv[2])
        return 0
    if len(sys.argv) > 1 and sys.argv[1] == '--studio-video-worker':
        from twobyteasr.playback.video_decode_worker import main as video_worker_main
        return video_worker_main()
    if len(sys.argv) > 1 and sys.argv[1] == '--check-model-download':
        from twobyteasr.local_models.model_download_diagnostic import main as download_check_main
        return download_check_main(sys.argv[2:])
    if len(sys.argv) > 1 and sys.argv[1] == '--studio-audio-worker':
        return _studio_audio_worker()
    if len(sys.argv) > 1 and sys.argv[1] == '--studio-render-cache':
        from twobyteasr.exports.render_cache_worker import main as render_cache_main
        return render_cache_main(sys.argv[2:])
    if len(sys.argv) > 1 and sys.argv[1] == '--studio-qc-worker':
        from twobyteasr.subtitle_rules.qc_process import main as qc_main
        return qc_main()
    if len(sys.argv) > 1 and sys.argv[1] == '--glossary-summary-worker':
        from twobyteasr.glossary.summary_process import main as glossary_summary_main
        return glossary_summary_main()
    if len(sys.argv) == 2 and sys.argv[1] == '--storage-maintenance-worker':
        # 2026-11-23: the six-hourly cache maintenance, outside the window's Python lock.
        from twobyteasr.storage.maintenance_process import main as storage_maintenance_main
        return storage_maintenance_main()
    if len(sys.argv) > 1 and sys.argv[1] == '--subtitle-export-worker':
        from twobyteasr.exports.subtitle_export_process import main as subtitle_export_main
        return subtitle_export_main()
    if len(sys.argv) == 2 and sys.argv[1] == '--asr-api-worker':
        # Cloud recognition request process (2026-10-13): runs with the app's
        # own executable so cloud-only users need no local model runtime.
        from twobyteasr.providers.cloud_api_worker import main as cloud_api_worker_main
        return cloud_api_worker_main()
    # An empty second launch only needs the existing local socket and its ACK.
    if len(sys.argv) == 1 and browser_request is None:
        from twobyteasr.app.single_instance import SingleInstanceGuard
        if SingleInstanceGuard.wake_existing(_instance_root()):
            return 0
    import multiprocessing

    multiprocessing.freeze_support()
    os.environ["TWOBYTEASR_PROCESS_ROLE"] = "main-gui"
    # 2026-11-19: Qt asks Direct3D 9 for the graphics card inside its first window (0.3-0.45 s on
    # the GUI thread). The same question is asked now, on a thread of its own, beside the imports.
    from twobyteasr.system.gpu_probe_warmup import start as _start_gpu_probe
    _start_gpu_probe()
    from twobyteasr.app.settings_profile import configure_gui_settings_profile
    configure_gui_settings_profile()
    from twobyteasr.media.media_intake import parse_media_arguments
    media_arguments = parse_media_arguments(sys.argv[1:])
    _startup_mark("PYTHON_ENTRY", parent_pid=os.getppid(),
                  entry="packaged" if getattr(sys, "frozen", False) else "source",
                  mode="browser-link" if browser_request else "desktop")
    # ``platform`` starts cmd.exe twice to learn the Windows version (2026-12-23).
    from twobyteasr.system.windows_version import answer_platform_from_registry
    answer_platform_from_registry()
    from twobyteasr.diagnostics.editor_diagnostics import install_early
    diagnostic_session = install_early(prepare_source_identity=not getattr(sys, "frozen", False),
                                       defer_gui_modules=True)
    _startup_mark("DIAGNOSTICS_READY")
    from PySide6.QtWidgets import QApplication
    from twobyteasr.app.single_instance import SingleInstanceGuard
    app = QApplication.instance() or QApplication([sys.argv[0]])
    from twobyteasr.design.hover_hints import install_hover_hint_policy
    install_hover_hint_policy(app)
    from twobyteasr.design.smooth_scroll import install as install_smooth_scroll
    install_smooth_scroll(app)   # 2026-11-18: wheel notches glide on the calm spring
    from twobyteasr.design.press_motion import install as install_press_motion
    install_press_motion(app)    # 2026-11-18: every button gives a little when pressed
    from twobyteasr.design.transitions import install as install_dialog_motion
    install_dialog_motion(app)   # 2026-11-18: dialogs grow out of their button and shrink back
    _startup_mark("EARLY_QT_READY")
    instance_guard = SingleInstanceGuard(SingleInstanceGuard.application_name(_instance_root()))
    _startup_mark("EARLY_INSTANCE_GUARD_CREATED")
    launch = instance_guard.route_launch(media_arguments, browser_request)
    if launch != "owner":
        _startup_mark("EARLY_INSTANCE_FORWARDED", acknowledged=launch == "forwarded",
                      media_count=len(media_arguments), browser_link=browser_request is not None,
                      outcome=launch)
        clean = launch in {"forwarded", "duplicate_activation"}
        if not clean:
            if media_arguments or browser_request is not None:
                _show_error("2ByteASR 暂时无法接收文件",
                            "现有实例未确认接收。请稍后重试；如窗口无响应，请关闭该实例后重开。文件没有被修改。")
            else:
                _show_error("2ByteASR 无法启动",
                            "无法建立应用的本地通信，请重试。若问题持续，请查看启动日志。")
        if diagnostic_session is not None:
            diagnostic_session.finish(clean=clean)
        return 0 if clean else 2
    _startup_mark("EARLY_INSTANCE_OWNER")
    # 2026-11-19 (user: opening takes five seconds, it should be under one): Home as it was last
    # time is on screen from here on, while the imports and the main window are done
    # (app.launch_picture).
    from twobyteasr.app import launch_picture
    launch_window = launch_picture.show(app, arguments=media_arguments)
    if launch_window is not None:
        _startup_mark("LAUNCH_PICTURE_SHOWN", kind=launch_window.kind)
    del launch_window
    # 2026-11-19: Qt loads every installed font family the first time a text needs a fallback font
    # (0.2 s or more). That first measurement is made now, on a thread of its own, beside the imports.
    from twobyteasr.design.font_warmup import start as _start_font_warmup
    _start_font_warmup()
    app._instance_guard = instance_guard
    app.aboutToQuit.connect(instance_guard.release)
    from twobyteasr.diagnostics.editor_diagnostics import install_early
    diagnostic_session = install_early()
    # Ensure we have a record even for very early interpreter crashes.
    packaged = bool(getattr(sys, "frozen", False))
    if packaged:
        os.environ.setdefault("TWOBYTEASR_LAUNCH_MODE", "packaged")
    else:
        os.environ.setdefault("TWOBYTEASR_LAUNCH_MODE", "source-dev")
    _append_startup_log(
        f"=== 2ByteASR {'packaged' if packaged else 'developer/source-mode'} cold start "
        f"pid={os.getpid()} argv={sys.argv} ==="
    )
    try:
        _append_startup_log(
            "STARTUP_RUNTIME_CONTEXT="
            + json.dumps(_startup_runtime_snapshot(), ensure_ascii=False, separators=(",", ":"))
        )
    except Exception as exc:
        _append_startup_log(f"STARTUP_RUNTIME_CONTEXT_ERROR={type(exc).__name__}: {exc}")
    try:
        # IMPORTANT: These imports can fail if a role environment is broken.
        # We intentionally keep them here so the real launch path exercises the
        # same contract/repair surface as a packaged user run.  Failures are
        # logged + shown and do not mutate live environments.
        from twobyteasr.diagnostics.build_identity import (
            load_build_identity,
            runtime_fingerprint_lines,
            startup_identity_lines,
            write_launch_identity,
        )
        from pathlib import Path
        from twobyteasr.runtime_paths import (
            RuntimePathsError,
            bootstrap_runtime_paths,
            get_last_path_recovery_notice,
            model_root_state,
        )

        if os.environ.get('TWOBYTEASR_ACCEPTANCE_DIR'):
            from twobyteasr.acceptance.studio_acceptance_audit import isolate_acceptance_settings
            isolate_acceptance_settings()

        try:
            # 2026-12-23: only registered and known model folders, no search over the disks, and no
            # waiting for one that is asleep or away (app.model_location_check settles it after Home).
            runtime_paths = bootstrap_runtime_paths(install_root=application_root(), persist=True, defer=True)
            _startup_mark("PATHS_READY", model_root_state=model_root_state() or "here")
        except RuntimePathsError as path_exc:
            launch_picture.dismiss(fade=False)
            _append_startup_log(f"PATH_REGISTRATION_ERROR={path_exc}")
            from twobyteasr.app.path_recovery_dialog import recover_runtime_paths_interactively

            runtime_paths = recover_runtime_paths_interactively(
                path_exc,
                install_root=Path(application_root()),
            )
            if runtime_paths is None:
                try:
                    instance_guard.release()
                except Exception:
                    pass
                _append_startup_log("PATH_RECOVERY_CANCELLED")
                raise SystemExit(0)
        recovery_notice = get_last_path_recovery_notice()
        if recovery_notice:
            _append_startup_log(f"PATH_AUTO_RECOVERY={recovery_notice}")
        def record_identity():
            identity = load_build_identity()
            if diagnostic_session is not None:
                diagnostic_session.finish_source_identity()
            identity_path = write_launch_identity(identity)
            _append_startup_log(f"BUILD_IDENTITY_PATH={identity_path}")
            for line in startup_identity_lines(identity, model_root=runtime_paths.model_root,
                                               project_root=runtime_paths.project_root):
                _append_startup_log(line)
            return identity

        build_identity = None

        def finish_identity():
            nonlocal build_identity
            if build_identity is None:
                build_identity = record_identity()
                _startup_mark("IDENTITY_READY")

        if packaged:
            finish_identity()
        try:
            from pathlib import Path
            from twobyteasr.app.recognition_entry import RecognitionEntry
            services = RecognitionEntry(
                Path(application_root()), os.path.realpath(sys.executable if packaged else __file__),
                PIPELINE_BUILD_ID, on_verified=_write_setup_marker,
            )
            from twobyteasr.app.ui import after_startup_idle, run_desktop_app  # type: ignore
        except BaseException:
            finish_identity()
            raise

        def write_runtime_fingerprint():
            for line in runtime_fingerprint_lines(build_identity):
                _append_startup_log(line)

        # The fingerprint imports the Studio module tree to read its feature
        # symbols (~0.4 s); it is written once the window is interactive.
        after_startup_idle(write_runtime_fingerprint)
        from threading import Thread

        def clean_link_requests():
            # Its module brings the web client and OpenSSL; nothing on Home needs them (2026-12-23).
            from twobyteasr.media.link_authorization import clean_expired_requests
            clean_expired_requests()
        after_startup_idle(lambda: Thread(target=clean_link_requests, daemon=True,
                                          name="link-request-cleanup").start())

        _startup_mark("IMPORTS_DONE")

        _startup_mark("BOOTLOADER_DONE")
        _append_startup_log("imports ok; calling run_desktop_app (real cold-start path)")
        try:
            rc = run_desktop_app(
                services.legacy,
                services.pipeline,
                None,
                select_media=False,
                initial_paths=media_arguments,
                browser_request=browser_request,
                instance_guard=instance_guard,
                before_present=finish_identity if not packaged else None,
            )
        finally:
            # Keep the identity receipt even if building Home failed before show().
            finish_identity()
        _append_startup_log(f"run_desktop_app returned {rc}")
        launch_picture.flush()          # the picture kept at closing is on disk before the process ends
        if diagnostic_session is not None:
            diagnostic_session.finish(clean=(rc == 0))
    except SystemExit as exit_request:
        # Allow intentional exits from inside the app, but still hard-terminate:
        # 2026-09-07（打包关停滞留）——run_desktop_app 以 SystemExit 结束时若直接
        # 放行，Py_Finalize→PySide 清理会楔在 ~QMediaPlayer/驱动线程上。
        rc = exit_request.code if isinstance(exit_request.code, int) else 0
        _append_startup_log(f"run_desktop_app raised SystemExit({rc})")
        if diagnostic_session is not None:
            diagnostic_session.finish(clean=rc == 0)
    except Exception as exc:
        launch_picture.dismiss(fade=False)   # the error box is not hidden behind the kept picture
        try:
            instance_guard.release()
        except Exception:
            pass
        _write_full_traceback(exc)
        if diagnostic_session is not None:
            diagnostic_session.finish_source_identity()
        recovery = (
            "请重新运行本版本安装包修复程序文件；模型环境可在模型工坊中重试。\n"
            if getattr(sys, "frozen", False) else
            "请双击 setup_2byteasr.bat 重新完成配置，或在配置器中点击“重新检查”。\n"
        )
        _show_error(
            "2ByteASR 启动失败",
            "运行环境不完整（可能上次配置中断或修复失败），无法启动工作台。\n\n"
            f"{recovery}"
            "已下载的内容会自动续传、不会重复下载。\n\n"
            f"详细错误日志：{_log_path()}。\n\n"
            f"详细信息：\n{exc}",
        )
        rc = 1
    finally:
        try:
            _append_startup_log("=== 2ByteASR cold start exit ===")
        except Exception:
            pass
        # 2026-09-07（打包关停滞留）：主窗口完整关闭后，解释器/CRT/DLL 拆卸链
        # （Py_Finalize→~QGuiApplication→QThreadPool 等待；ExitProcess 的 DLL
        # detach 与媒体后端/显卡驱动工作线程在堆锁上互等）在 frozen 上必楔。
        # 应用层关闭链（含 autosave/actor 关停）此时已 100% 完成——硬终止进程。
        try:
            sys.stdout.flush()
            sys.stderr.flush()
        except Exception:
            pass
        _flush_owned_clipboard()
        # The normal interpreter exit hooks below will not run. Only touch
        # an already loaded worker pool, after the application closed its pages.
        memory = sys.modules.get("twobyteasr.glossary.adaptive_service")
        if memory is not None:
            try:
                memory.shutdown()
            except Exception:
                pass
        workers = sys.modules.get("twobyteasr.system.resident_worker")
        if workers is not None:
            try:
                workers.close_shared_worker()
            except Exception as exc:
                _append_startup_log(f"worker shutdown failed: {type(exc).__name__}")
        # 2026-10-10: the untyped call truncated the pseudo handle of
        # GetCurrentProcess() to 32 bits, so TerminateProcess failed with
        # ERROR_INVALID_HANDLE and every exit fell through to the full
        # interpreter/Qt teardown — after long sessions that teardown aborted
        # and the process ended 0xC0000409 instead of rc. Typed, on a private
        # WinDLL so no other caller's ctypes declarations change.
        try:
            from ctypes import wintypes
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.GetCurrentProcess.restype = wintypes.HANDLE
            kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
            kernel32.TerminateProcess.restype = wintypes.BOOL
            _append_startup_log(f"terminate issued rc={rc}")
            kernel32.TerminateProcess(kernel32.GetCurrentProcess(), int(rc) & 0xFFFFFFFF)
            # Only reached when the call failed.
            _append_startup_log(f"terminate failed: error {ctypes.get_last_error()}; os._exit")
        except Exception as exc:
            _append_startup_log(f"terminate failed: {exc}; os._exit")
        os._exit(int(rc))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
