"""Cross-platform subprocess launch and termination helpers."""

from __future__ import annotations

import os
import subprocess


def hidden_subprocess_kwargs() -> dict:
    """Prevent console executables from opening a stray window on Windows."""
    if os.name != "nt":
        return {}
    startupinfo = subprocess.STARTUPINFO()
    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startupinfo.wShowWindow = subprocess.SW_HIDE
    return {
        "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0),
        "startupinfo": startupinfo,
    }


def stop_process_tree(process) -> None:
    """终止整个子进程树（含孙进程）并等待其真正退出；幂等。

    Windows 用 ``taskkill /T /F``（按进程树终止）；受限环境下 taskkill
    可能无法结束根进程时直接 kill 兜底。进程已退出时直接返回，不会
    产生新异常——取消与 watchdog 路径可以安全重复调用。
    """
    if process.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            **hidden_subprocess_kwargs(),
        )
        # 受限环境下 taskkill 可能无法结束根进程；直接 kill 作为立即兜底。
        if process.poll() is None:
            process.kill()
    else:
        process.kill()
    try:
        process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=3)


__all__ = ["hidden_subprocess_kwargs", "stop_process_tree"]
