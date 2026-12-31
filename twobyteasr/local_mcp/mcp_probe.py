"""Start the MCP server the way a client would and shake hands with it (2026-12-23).

「测试连接」 runs the very command that stands in the client's config: start the
process, ``initialize``, ``tools/list``, close. It proves that the command
works and speaks the protocol. It calls no tool, so it reads no project and
needs no permission; whether the window accepts calls is a separate line of
the page. The run is bounded, can be cancelled, and leaves no process behind.
"""
from __future__ import annotations

import json
import os
import queue
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

PROTOCOL_VERSION = "2025-06-18"
TIMEOUT = 40.0


@dataclass(frozen=True)
class ProbeResult:
    ok: bool
    reason: str = ""          # not_found / exited / timeout / cancelled / protocol
    detail: str = ""          # the program's own last words
    server: str = ""
    protocol: str = ""
    tools: int = 0
    seconds: float = 0.0


def probe(command: str, args: list[str], env: dict | None = None, *, timeout: float = TIMEOUT,
          cancelled: Callable[[], bool] = lambda: False) -> ProbeResult:
    began = time.monotonic()
    try:
        process = subprocess.Popen([command, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, env={**os.environ, **(env or {})},
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, ValueError) as exc:
        return ProbeResult(False, "not_found", str(exc))
    lines: queue.Queue = queue.Queue()
    said: list[str] = []

    def read_replies():
        for raw in process.stdout:
            lines.put(raw)
        lines.put(None)

    def read_errors():
        for raw in process.stderr:
            said.append(raw.decode("utf-8", "replace").rstrip())
            del said[:-20]

    threads = [threading.Thread(target=work, daemon=True) for work in (read_replies, read_errors)]
    for thread in threads:
        thread.start()

    def result(ok: bool, reason: str = "", detail: str = "", **known) -> ProbeResult:
        return ProbeResult(ok, reason, detail or next((line for line in reversed(said) if line.strip()), ""),
                           seconds=time.monotonic() - began, **known)

    def send(message: dict) -> None:
        process.stdin.write(json.dumps({"jsonrpc": "2.0", **message}).encode("utf-8") + b"\n")
        process.stdin.flush()

    def reply(number: int):
        while True:
            if cancelled():
                raise InterruptedError
            if time.monotonic() - began > timeout:
                raise TimeoutError
            try:
                raw = lines.get(timeout=0.1)
            except queue.Empty:
                continue
            if raw is None:
                raise EOFError
            message = json.loads(raw)
            if message.get("id") == number:
                if "error" in message:
                    raise ValueError(str(message["error"].get("message") or "error"))
                return message["result"]

    answered = False
    try:
        send({"id": 1, "method": "initialize", "params": {
            "protocolVersion": PROTOCOL_VERSION, "capabilities": {},
            "clientInfo": {"name": "2byteasr-connection-test", "version": "1"}}})
        hello = reply(1)
        send({"method": "notifications/initialized"})
        send({"id": 2, "method": "tools/list"})
        tools = reply(2)
        answered = True
        return result(True, detail=" ", server=str((hello.get("serverInfo") or {}).get("name") or ""),
                      protocol=str(hello.get("protocolVersion") or ""), tools=len(tools.get("tools") or []))
    except InterruptedError:
        return result(False, "cancelled", " ")
    except TimeoutError:
        return result(False, "timeout")
    except (EOFError, OSError):
        threads[1].join(0.5)                     # its last words may still be on their way
        return result(False, "exited")
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        return result(False, "protocol", str(exc))
    finally:
        _close(process, 1.5 if answered else 0.1)


def _close(process: subprocess.Popen, patience: float) -> None:
    """The end of its input ends the server; one that stays is stopped with its children."""
    try:
        process.stdin.close()
    except OSError:
        pass
    try:
        process.wait(patience)
        return
    except subprocess.TimeoutExpired:
        pass
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    process.kill()
    process.wait(5)


__all__ = ["PROTOCOL_VERSION", "ProbeResult", "TIMEOUT", "probe"]
