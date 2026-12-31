"""A real Claude Code connects to the local MCP server, without an account or a model (2026-12-23).

The bridge is the product's own (``McpBridge``) behind a headless window with a three-line test
project; the config is written by ``mcp_clients``; the client is the installed ``claude.exe``. Its
"model" is a script in this process on 127.0.0.1 that answers with the tool calls below, so nothing
is asked of a model and nothing is signed in. Everything lives in a temporary folder: the client
gets its own CLAUDE_CONFIG_DIR, home and app data, and never sees the user's.

The generic config (「其他客户端」) is tried with the official MCP Python SDK client, which is a client
library, not one of the listed programs.

usage: python scripts/verify_real_mcp_client.py --claude <claude.exe> --out <new folder>
The user's click in the approval window is done by this script.
"""
import argparse
import json
import os
import queue
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ("get_status", "get_cues", "preview_text_edits", "apply_plan", "undo_plan")
NEIGHBOUR = '''import json, sys
for line in sys.stdin:
    ask = json.loads(line)
    if "id" not in ask:
        continue
    done = {"initialize": {"protocolVersion": ask.get("params", {}).get("protocolVersion"), "capabilities": {"tools": {}},
                           "serverInfo": {"name": "neighbour", "version": "1"}}, "tools/list": {"tools": []}}
    print(json.dumps({"jsonrpc": "2.0", "id": ask["id"], "result": done.get(ask["method"], {})}), flush=True)
'''


def isolate(out: Path) -> None:
    for name in [n for n in os.environ if n.upper().startswith(("CLAUDE", "ANTHROPIC", "2BYTEASR", "TWOBYTEASR", "CODEX"))]:
        del os.environ[name]
    for name, folder in (("USERPROFILE", "home"), ("HOME", "home"), ("APPDATA", "roaming"), ("LOCALAPPDATA", "local")):
        (out / folder).mkdir(exist_ok=True)
        os.environ[name] = str(out / folder)
    os.environ.update({"2BYTEASR_USER_DATA_ROOT": str(out / "data"), "CLAUDE_CONFIG_DIR": str(out / "claude"),
                       "QT_QPA_PLATFORM": "offscreen", "PYTHONUTF8": "1"})
    (out / "claude").mkdir()


class Script:
    """The stand-in for the model: one tool call per turn, chosen by how many results came back."""

    def __init__(self, turns):
        self.turns, self.seen, self.offered, self.asked, self.agent = turns, [], [], [], ""

    def answer(self, body: dict):
        names = [t.get("name", "") for t in body.get("tools") or []]
        ours = [n for n in names if n.startswith("mcp__2byteasr__")]
        self.asked.append(names)
        if not ours:
            return None                                   # a side request (a title), not the conversation
        self.offered = ours
        results = [part for message in body["messages"] if isinstance(message.get("content"), list)
                   for part in message["content"] if part.get("type") == "tool_result"]
        self.seen = []
        for part in results:
            said = part.get("content")
            text = said if isinstance(said, str) else "".join(p.get("text", "") for p in said or [])
            self.seen.append((bool(part.get("is_error")), text))
        if len(results) >= len(self.turns):
            return None
        tool, arguments = self.turns[len(results)](self.seen)
        return f"mcp__2byteasr__{tool}", arguments


async def sdk_reads(config: str) -> dict:
    """The copied generic config, taken literally by the official SDK client."""
    from mcp.client.session import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client
    entry = json.loads(config)["mcpServers"]["2byteasr"]
    async with stdio_client(StdioServerParameters(**entry)) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        tools = (await session.list_tools()).tools
        cues = await session.call_tool("get_cues", {"offset": 0, "limit": 10})
        return dict(tools=len(tools), error=bool(cues.is_error), text=cues.content[0].text)


def serve(script: Script) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_HEAD(self):
            self.send_response(200)
            self.end_headers()
        do_GET = do_HEAD

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
            script.agent = self.headers.get("user-agent", "")
            if "count_tokens" in self.path:
                return self.reply("application/json", json.dumps({"input_tokens": 1}))
            call = script.answer(body)
            block = ({"type": "tool_use", "id": f"toolu_{time.time_ns()}", "name": call[0], "input": call[1]} if call
                     else {"type": "text", "text": "done"})
            message = {"id": f"msg_{time.time_ns()}", "type": "message", "role": "assistant", "model": body.get("model"),
                       "content": [], "stop_reason": None, "stop_sequence": None,
                       "usage": {"input_tokens": 1, "output_tokens": 1}}
            stop = "tool_use" if call else "end_turn"
            if not body.get("stream"):
                return self.reply("application/json", json.dumps({**message, "content": [block], "stop_reason": stop}))
            start = {**block, "input": {}} if call else {**block, "text": ""}
            delta = ({"type": "input_json_delta", "partial_json": json.dumps(block["input"])} if call
                     else {"type": "text_delta", "text": block["text"]})
            events = [{"type": "message_start", "message": message},
                      {"type": "content_block_start", "index": 0, "content_block": start},
                      {"type": "content_block_delta", "index": 0, "delta": delta},
                      {"type": "content_block_stop", "index": 0},
                      {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None},
                       "usage": {"output_tokens": 1}}, {"type": "message_stop"}]
            self.reply("text/event-stream", "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events))

        def reply(self, kind, text):
            data = text.encode()
            self.send_response(200)
            self.send_header("content-type", kind)
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.handle_error = lambda *_: None                 # the client that is killed on purpose hangs up mid-reply
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--claude", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    options = parser.parse_args()
    out = options.out.resolve()
    out.mkdir(parents=True)
    isolate(out)
    sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
    from PySide6.QtWidgets import QApplication
    app = QApplication([])
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    from test_mcp_bridge import approval_dialogs, make_window
    from twobyteasr.local_mcp import mcp_clients as clients
    from twobyteasr.local_mcp.mcp_bridge import McpBridge
    window, page, _path = make_window(out)
    bridge = McpBridge(window)
    allowed = dict(enabled=True, scope="current", allow_edits=True, allow_export=False)
    bridge.apply_settings(allowed)
    jobs: queue.Queue = queue.Queue()
    log = dict(checks=[], runs=[])

    def pump():
        app.processEvents()
        for dialog in approval_dialogs():
            dialog.approve_button.click()
        try:
            job, done = jobs.get_nowait()
        except queue.Empty:
            return
        job()
        done.set()

    def on_window(job):
        done = threading.Event()
        jobs.put((job, done))
        done.wait(10)

    def check(name, passed, detail=""):
        log["checks"].append(dict(name=name, passed=bool(passed), detail=str(detail)[:600]))
        (out / "result.json").write_text(json.dumps(log, ensure_ascii=False, indent=1), "utf-8")
        print("ok  " if passed else "FAIL", name, "" if passed else str(detail)[:600], flush=True)

    texts = []

    def claude(label, *arguments, shell="", until=lambda: False, **extra):
        # The data folder is left out on purpose: the server must find the window through our entry alone.
        env = {k: v for k, v in os.environ.items() if k not in ("2BYTEASR_USER_DATA_ROOT", "QT_QPA_PLATFORM")}
        # The tools are to be listed in the first request: wait for the servers, no search tool in between.
        env.update(CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1", DISABLE_AUTOUPDATER="1",
                   MCP_CONNECTION_NONBLOCKING="false", ENABLE_TOOL_SEARCH="false", **extra)
        began = time.monotonic()
        with open(out / f"{label}.txt", "wb") as sink:
            process = subprocess.Popen(shell or [str(options.claude), *arguments], stdin=subprocess.DEVNULL, stdout=sink,
                                       stderr=subprocess.STDOUT, env=env, cwd=out / "home", creationflags=0x08000000)
            while process.poll() is None and time.monotonic() - began < 40:
                pump()
                time.sleep(0.01)
                if until():
                    process.kill()                        # the client alone, as when it crashes
                    process.wait()
            if process.poll() is None:
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True)
        text = (out / f"{label}.txt").read_text("utf-8", "replace")
        log["runs"].append(dict(label=label, seconds=round(time.monotonic() - began, 1), code=process.returncode))
        return process.returncode, text

    # 1. the config: another server and other settings are there first
    place = clients.claude_code_location()
    (out / "neighbour.py").write_text(NEIGHBOUR, "utf-8")
    other = {"type": "stdio", "command": sys.executable, "args": [str(out / "neighbour.py")], "env": {"KEEP": "me"}}
    place.path.write_text(json.dumps({"theme": "dark", "mcpServers": {"neighbour": other}}, indent=2), "utf-8")
    command, args = sys.executable, [str(ROOT / "quick_start.py"), "--mcp-stdio"]
    clients.write_entry(place, command, args, "claude_code")
    wrote = json.loads(place.path.read_text("utf-8"))
    check("our code wrote the entry", clients.entry_state(place, command, args, "claude_code") == "written"
          and wrote["theme"] == "dark" and wrote["mcpServers"]["neighbour"] == other, wrote)
    log["version"] = claude("version", "--version")[1].strip()
    code, said = claude("list", "mcp", "list")
    lines = {line.split(":")[0].strip(): line for line in said.splitlines() if ":" in line}
    check("the client parsed it and shook hands", "Connected" in lines.get("2byteasr", ""), said)
    check("the other server is still connected", "Connected" in lines.get("neighbour", ""), said)

    # 2. one conversation: read, one change and its undo, refusals, access back
    def plan_id(seen):
        return json.loads(seen[2][1])["plan_id"]

    def after(settings, tool, arguments):
        def turn(_seen):
            texts.append(page.project.cues[0].text)
            on_window(lambda: bridge.apply_settings(settings))
            return tool, arguments
        return turn

    edit = {"edits": [{"cue_id": "1", "text": "いい天気（試し）"}]}

    def undo(seen):
        texts.append(page.project.cues[0].text)
        return "undo_plan", {"plan_id": plan_id(seen), "wait_seconds": 20}

    script = Script([
        lambda seen: ("get_status", {}), lambda seen: ("get_cues", {"offset": 0, "limit": 10}),
        lambda seen: ("preview_text_edits", edit),
        lambda seen: ("apply_plan", {"plan_id": plan_id(seen), "wait_seconds": 20}), undo,
        after({**allowed, "allow_edits": False}, "preview_text_edits", edit),
        after({**allowed, "enabled": False}, "get_status", {}),
        after(allowed, "get_status", {})])
    server = serve(script)
    ask = ("-p", "test", "--output-format", "json", "--allowedTools", ",".join(f"mcp__2byteasr__{name}" for name in TOOLS))

    def model(at):
        return dict(ANTHROPIC_BASE_URL=f"http://127.0.0.1:{at.server_port}", ANTHROPIC_API_KEY="local-script-no-key")

    code, said = claude("session", *ask, **model(server))
    server.shutdown()
    log.update(agent=script.agent, tools=len(script.offered), results=script.seen, reported=dict(bridge.stats),
               asked=[[len(names), names[:12]] for names in script.asked])
    seen = script.seen + [(None, "")] * (8 - len(script.seen))
    check("the client offers our tools", {f"mcp__2byteasr__{t}" for t in TOOLS} <= set(script.offered), len(script.offered))
    check("it reads the project", seen[0][0] is False and '"cues"' in seen[0][1], seen[0])
    check("it reads the captions", seen[1][0] is False and "おはよう" in seen[1][1], seen[1])
    check("the change was applied", texts[:1] == ["いい天気（試し）"], (texts, seen[3]))
    check("and undone", texts[1:2] == ["いい天気"], (texts, seen[4]))
    check("refused without the edit permission", seen[5][0] is True and page.project.cues[0].text == "いい天気", seen[5])
    check("refused after access was revoked", seen[6][0] is True, seen[6])
    check("works again once allowed", seen[7][0] is False and '"cues"' in seen[7][1], seen[7])
    check("the session ends cleanly", code == 0, said)
    check("the page names the client", clients.same_client("claude_code", bridge.stats.get("client", "")), bridge.stats)

    # 3. the client dies in the middle of a conversation: the server it started must not stay behind
    import psutil
    mark = str(ROOT / "quick_start.py").casefold()

    def servers():
        return [p.pid for p in psutil.process_iter(["cmdline"])
                if any(mark == str(a).casefold() for a in p.info["cmdline"] or [])]

    held_up, hanging = threading.Event(), []

    def hang(_seen):
        hanging.extend(servers())
        held_up.wait(30)
        return "get_status", {}
    cut = Script([lambda seen: ("get_status", {}), hang])
    server = serve(cut)
    claude("cut-off", *ask, until=lambda: bool(hanging), **model(server))
    end = time.monotonic() + 8
    while servers() and time.monotonic() < end:
        time.sleep(0.2)
    check("a killed client leaves no server behind", hanging and not servers(), (hanging, servers()))
    held_up.set()
    server.shutdown()

    # 4. every other client gets the same launch in its own format; the generic one is run by the SDK client
    from twobyteasr.local_mcp import client_files
    launch = {k: clients.configured_entry(place, "claude_code")[k] for k in ("command", "args", "env")}
    for row in clients.CLIENTS:
        if row.command is None:
            text = clients.copy_text(row.id, command, args)
            entry = client_files.parse(text, row.kind)[row.group]["2byteasr"]
            check(f"{row.name}: the same launch, only written", {k: entry[k] for k in launch} == launch, text)
    import asyncio
    box = {}
    thread = threading.Thread(target=lambda: box.update(asyncio.run(sdk_reads(clients.copy_text("other", command, args)))))
    thread.start()
    while thread.is_alive():
        pump()
        time.sleep(0.01)
    check("the generic config works in the official SDK client", box.get("error") is False and "おはよう" in box.get("text", "")
          and box.get("tools") == len(script.offered), box)

    # 5. the copied command, a fresh connection, then our entry goes and nothing else does
    second = out / "claude-by-command"
    second.mkdir()
    line = clients.claude_code_command(command, args).replace("claude ", f'"{options.claude}" ', 1)
    log["command"] = line
    added = claude("add", shell=line, CLAUDE_CONFIG_DIR=str(second))
    held = json.loads((second / ".claude.json").read_text("utf-8")).get("mcpServers", {}).get("2byteasr")
    check("the copied command writes the same entry", held == clients.configured_entry(place, "claude_code"), (added, held))
    check("a new connection works", "Connected" in claude("get", "mcp", "get", "2byteasr")[1])
    before = json.loads(place.path.read_text("utf-8"))    # the client itself moved settings around meanwhile
    clients.remove_entry(place, "claude_code")
    left = json.loads(place.path.read_text("utf-8"))
    ours = before["mcpServers"].pop("2byteasr")
    check("only our entry was removed", bool(ours) and left == before and left["mcpServers"] == {"neighbour": other}, left)
    said = claude("list-after", "mcp", "list")[1]
    check("the client no longer has it, the other one stays connected",
          "2byteasr" not in said and "Connected" in said and "neighbour" in said, said)
    check("no server process is left", not servers(), servers())
    bridge.stop("test")
    print(json.dumps(dict(version=log["version"], tools=log["tools"], runs=log["runs"]), ensure_ascii=False))
    sys.stdout.flush()
    code = 1 if any(not c["passed"] for c in log["checks"]) else 0
    import ctypes                                         # Qt's own teardown can crash after the checks passed
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    kernel32.TerminateProcess(ctypes.c_void_p(kernel32.GetCurrentProcess()), code)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
