"""One table of AI clients: what is written into each client's config, and what never is (2026-12-23).

User (3.png): the external AI page only knew Claude Desktop. Every test points
the home and data folders at tmp_path; no real client config is read or written.
"""
import json
import os
import shutil
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from twobyteasr.local_mcp import client_files, mcp_clients, mcp_probe
from twobyteasr.local_mcp import mcp_common as common

EXE = r"C:\Program Files\兔白 字幕\2ByteASR.exe"
ARGS = ["--mcp-stdio"]
JSON_EXE = json.dumps(EXE, ensure_ascii=False)
WRITABLE = [row.id for row in mcp_clients.CLIENTS if row.writable]


@pytest.fixture
def home(tmp_path, monkeypatch):
    for name, folder in (("APPDATA", "Roaming"), ("LOCALAPPDATA", "Local")):
        monkeypatch.setenv(name, str(tmp_path / folder))
    for name in ("CODEX_HOME", "CLAUDE_CONFIG_DIR", "XDG_CONFIG_HOME", "2BYTEASR_USER_DATA_ROOT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "home"))
    monkeypatch.setattr(mcp_clients, "_which", lambda name: False)
    return tmp_path


def config_of(client, text=None):
    place = mcp_clients.location_for(client)
    place.path.parent.mkdir(parents=True, exist_ok=True)
    if text is not None:
        place.path.write_bytes(text.encode("utf-8"))
    return place.path


CODEX = '''# my Codex settings
model = "gpt-5"   # the one I like
approval_policy = "on-request"

[mcp_servers.files]
command = "npx"
args = ["-y", "fs", 'C:\\work']   # literal path
env = { TOKEN = "keep" }

[mcp_servers.files.tools.read]
approval_mode = "prompt"

# profiles stay last
[profiles.fast]
model = "gpt-5-mini"
'''
CODEX_AFTER = CODEX + '''
[mcp_servers.2byteasr]
command = %s
args = ["--mcp-stdio"]
''' % JSON_EXE
CURSOR = '''{
  // servers of my own
  "mcpServers": {
    "files": { "command": "npx", "args": ["-y", "fs"], "env": { "TOKEN": "keep" } } // do not touch
  }
}
'''
CURSOR_AFTER = '''{
  // servers of my own
  "mcpServers": {
    "files": { "command": "npx", "args": ["-y", "fs"], "env": { "TOKEN": "keep" } }, // do not touch
    "2byteasr": {
      "type": "stdio",
      "command": %s,
      "args": [
        "--mcp-stdio"
      ]
    }
  }
}
''' % JSON_EXE
VSCODE = '{\r\n\t"inputs": [],\r\n\t"servers": {\r\n\t\t"git": { "type": "http", "url": "https://x" },\r\n\t},\r\n}\r\n'
VSCODE_AFTER = ('{\r\n\t"inputs": [],\r\n\t"servers": {\r\n\t\t"git": { "type": "http", "url": "https://x" },\r\n'
                '\t\t"2byteasr": {\r\n\t\t\t"type": "stdio",\r\n\t\t\t"command": %s,\r\n\t\t\t"args": [\r\n'
                '\t\t\t\t"--mcp-stdio"\r\n\t\t\t]\r\n\t\t},\r\n\t},\r\n}\r\n' % JSON_EXE)
GEMINI = '{"theme":"GitHub","mcpServers":{"a":{"command":"x","trust":false}}}'
GEMINI_AFTER = ('{"theme":"GitHub","mcpServers":{"a":{"command":"x","trust":false}, '
                '"2byteasr": {"command": %s, "args": ["--mcp-stdio"]}}}' % JSON_EXE)


@pytest.mark.parametrize("client, before, after", [
    ("codex", CODEX, CODEX_AFTER), ("cursor", CURSOR, CURSOR_AFTER), ("vscode", VSCODE, VSCODE_AFTER),
    ("gemini", GEMINI, GEMINI_AFTER), ("claude_desktop", GEMINI, GEMINI_AFTER)])
def test_only_our_entry_is_added_and_taking_it_out_gives_the_same_file_back(home, client, before, after):
    path = config_of(client, before)
    place = mcp_clients.location_for(client)
    assert mcp_clients.entry_state(place, EXE, ARGS, client) == "not_written"
    change = mcp_clients.plan_write(place, EXE, ARGS, client)
    assert path.read_bytes().decode() == before                      # a preview writes nothing
    assert change.snippet.replace("\r\n", "\n").strip() in after.replace("\r\n", "\n")   # shown = written
    backup = mcp_clients.apply_change(change)
    assert path.read_bytes().decode() == after
    assert backup.read_bytes().decode() == before                    # putting it back restores the file
    assert mcp_clients.entry_state(place, EXE, ARGS, client) == "written"
    assert mcp_clients.plan_write(place, EXE, ARGS, client).nothing  # a second write has nothing to do
    mcp_clients.remove_entry(place, client)
    assert path.read_bytes().decode() == before
    assert mcp_clients.entry_state(place, EXE, ARGS, client) == "not_written"


@pytest.mark.parametrize("client", WRITABLE)
def test_a_missing_file_is_made_with_our_entry_alone(home, client):
    path = config_of(client)
    place = mcp_clients.location_for(client)
    assert place.path == path and home in path.parents               # never the real one
    assert mcp_clients.write_entry(place, EXE, ARGS, client) is None
    row = mcp_clients.adapter(client)
    held = client_files.parse(path.read_text("utf-8"), row.kind)
    entry = {**({"type": "stdio"} if row.typed else {}), "command": EXE, "args": ARGS}
    assert held == {row.group: {"2byteasr": entry}}


BROKEN = {"json": ['{"mcpServers": {', '[1]', '{"mcpServers": []}', '{"a": 1,}', '{/* c */}'],
          "jsonc": ['{"mcpServers": {', '{"servers": 3, "mcpServers": 3}', '{"a": 1 "b": 2}', '{"a": 1} x', '{ /* open'],
          "toml": ['[mcp_servers', 'a = ', 'a = 1\na = 2\n', '[t]\nx=1\n[t]\n', 'mcp_servers = 3\n', 's = "open\n',
                   'a = 1 b = 2\n', 'mcp_servers = { a = { command = "x" } }\n']}


@pytest.mark.parametrize("client", ["claude_code", "vscode", "cursor", "codex"])
def test_a_file_that_cannot_be_edited_safely_is_left_alone(home, client):
    for text in BROKEN[mcp_clients.adapter(client).kind]:
        path = config_of(client, text)
        with pytest.raises(mcp_clients.ConfigError):
            mcp_clients.write_entry(mcp_clients.location_for(client), EXE, ARGS, client)
        assert path.read_text("utf-8") == text
        assert [p.name for p in path.parent.iterdir() if "2byteasr" in p.name] == []


def test_an_update_keeps_what_the_user_added_to_our_entry(home):
    path = config_of("codex", '''[mcp_servers.2byteasr]
command = "D:\\\\old\\\\2ByteASR.exe" # moved
args = ["--mcp-stdio"]
enabled = false
tool_timeout_sec = 600

[mcp_servers.2byteasr.tools.apply_plan]
approval_mode = "prompt"
''')
    place = mcp_clients.location_for("codex")
    assert mcp_clients.entry_state(place, EXE, ARGS, "codex") == "outdated"
    mcp_clients.write_entry(place, EXE, ARGS, "codex")
    assert path.read_text("utf-8") == '''[mcp_servers.2byteasr]
command = %s # moved
args = ["--mcp-stdio"]
tool_timeout_sec = 600

[mcp_servers.2byteasr.tools.apply_plan]
approval_mode = "prompt"
''' % JSON_EXE
    mcp_clients.remove_entry(place, "codex")
    assert path.read_text("utf-8").strip() == ""
    # One file for the CLI and the desktop app: writing for one is written for the other.
    mcp_clients.write_entry(place, EXE, ARGS, "codex_app")
    assert mcp_clients.written_at("codex", place) and mcp_clients.entry_state(place, EXE, ARGS, "codex") == "written"
    path.write_text(path.read_text("utf-8") + "enabled = false\n", "utf-8")
    assert mcp_clients.entry_state(place, EXE, ARGS, "codex") == "off"


def test_the_toml_reader_agrees_with_a_real_one():
    tomli = pytest.importorskip("tomli")
    text = CODEX_AFTER + '''
title = """
two "quoted" \\
    lines"""
raw = \'\'\'C:\\a\'\'\'
"quoted key".b.c = [1, 0x1F, true, [ "x", ], { y = 'z' }, # note
]
[[jobs]]
name = "a\\u00e9\\t"
[[jobs]]
name = "b"
[jobs.more]
n = -3
'''
    assert client_files.parse(text, "toml") == tomli.loads(text)
    assert tomli.loads(CODEX_AFTER)["mcp_servers"]["2byteasr"]["command"] == EXE     # spaces and Chinese


def test_a_file_changed_after_the_preview_is_not_overwritten(home):
    path = config_of("cursor", CURSOR)
    change = mcp_clients.plan_write(mcp_clients.location_for("cursor"), EXE, ARGS, "cursor")
    path.write_text('{"mcpServers": {"new": {"command": "y"}}}', "utf-8")
    with pytest.raises(mcp_clients.ConfigError, match="预览"):
        mcp_clients.apply_change(change)
    assert path.read_text("utf-8") == '{"mcpServers": {"new": {"command": "y"}}}'


def test_a_file_written_by_the_client_in_the_last_moment_is_left_alone(home, monkeypatch):
    """Between the check and the replacement, and a file that was not there when the change was worked out."""
    path = config_of("cursor", '{"mcpServers": {}}')
    place = mcp_clients.location_for("cursor")
    change = mcp_clients.plan_write(place, EXE, ARGS, "cursor")
    theirs, real = '{"mcpServers": {"new": {"command": "y"}}}', mcp_clients._backup

    def late(target):
        backup = real(target)
        path.write_text(theirs, "utf-8")
        return backup
    with monkeypatch.context() as held:
        held.setattr(mcp_clients, "_backup", late)
        with pytest.raises(mcp_clients.ConfigError, match="预览"):
            mcp_clients.apply_change(change)
    assert path.read_text("utf-8") == theirs
    assert [p.name for p in path.parent.iterdir() if p.name.startswith((path.name + mcp_clients.BACKUP_MARK, "."))] == []
    old = path.with_name("older.json")
    old.write_text('{"mcpServers": {}}', "utf-8")
    moved = mcp_clients.plan_write(mcp_clients.ConfigLocation(path, old, False, True), EXE, ARGS, "cursor")
    with pytest.raises(mcp_clients.ConfigError, match="预览"):
        mcp_clients.apply_change(moved)
    assert path.read_text("utf-8") == theirs


def test_an_entry_typed_by_hand_with_odd_values_can_be_put_right(home):
    path = config_of("cursor", '{"mcpServers": {"2byteasr": {"command": "x", "args": 5, "env": ["A=1"]}}}')
    place = mcp_clients.location_for("cursor")
    assert mcp_clients.entry_state(place, EXE, ARGS, "cursor") == "outdated"
    mcp_clients.apply_change(mcp_clients.plan_write(place, EXE, ARGS, "cursor"))
    assert mcp_clients.entry_state(place, EXE, ARGS, "cursor") == "written" and path.exists()


def test_every_row_has_an_official_page_and_offers_only_what_the_server_speaks(home, monkeypatch):
    monkeypatch.setenv("2BYTEASR_USER_DATA_ROOT", r"D:\兔白 数据")
    for row in mcp_clients.CLIENTS:
        assert row.docs.startswith("https://") and row.manual
        text = mcp_clients.copy_text(row.id, EXE, ARGS)
        assert "2BYTEASR_USER_DATA_ROOT" in text and "http" not in text      # stdio only: no address, no port
        assert not any(word in text.lower() for word in ("trust", "allow", "approv", "key\"", "token"))
    assert mcp_clients.location_for("other") is None
    assert mcp_clients.same_client("codex", "codex-mcp-client") and mcp_clients.same_client("codex_app", "codex-mcp-client")
    assert mcp_clients.same_client("claude_code", "claude-code") and not mcp_clients.same_client("claude_desktop", "claude-code")
    assert not mcp_clients.same_client("cursor", "")
    seen = dict(client="claude-code", last_tool_at=95, last_method="get_cues")
    assert "别的客户端" in mcp_clients.connection_lines(seen, True, "written", now=100, client="cursor")[-1]


def test_a_write_that_fails_leaves_no_copy_and_copies_are_as_private_as_the_config(home, monkeypatch):
    """The config can hold other servers' tokens: a backup was readable by everyone, a failed write left a copy."""
    path = config_of("claude_code", '{"mcpServers": {}}')
    os.chmod(path, 0o600)
    like, real = [], shutil.copymode
    monkeypatch.setattr(shutil, "copymode", lambda source, target: like.append((Path(source), Path(target))) or real(source, target))
    place = mcp_clients.location_for("claude_code")
    before = path.read_bytes()
    with monkeypatch.context() as held:
        held.setattr(os, "replace", lambda *_paths: (_ for _ in ()).throw(PermissionError("in use")))
        with pytest.raises(OSError):
            mcp_clients.apply_change(mcp_clients.plan_write(place, EXE, ARGS, "claude_code"))
    assert path.read_bytes() == before and not list(path.parent.glob(".*2byteasr.tmp"))
    backup = mcp_clients.apply_change(mcp_clients.plan_write(place, EXE, ARGS, "claude_code"))
    assert backup.read_bytes() == before and (path, backup) in like
    if os.name == "posix":
        assert backup.stat().st_mode & 0o777 == path.stat().st_mode & 0o777 == 0o600


def test_pressing_the_test_twice_still_shows_the_client_that_connected_before(home, monkeypatch):
    """The test starts the real server, whose hello wrote over the start of a client that had connected."""
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from twobyteasr.app.settings_mcp_clients import McpClientPanel
    bridge = SimpleNamespace(stats=dict(client="codex", client_started_at=time.time() - 125), listening=lambda: True)

    def probe(*_args, **_how):
        bridge.stats["client_started_at"] = time.time()
        return mcp_probe.ProbeResult(True, protocol="2025-06-18", tools=40, seconds=.1)
    monkeypatch.setattr(mcp_probe, "probe", probe)
    panel = McpClientPanel(None, bridge=lambda: bridge, enabled=lambda: True, permissions=lambda: "只读")
    try:
        for _press in range(2):
            panel._test()
            run, until = panel._probe, time.monotonic() + 5
            while run["result"] is None and time.monotonic() < until:
                time.sleep(.005)
            panel._probe_step()
            assert "测试通过" in panel.status.text() and "2 分钟前" in panel.status.text(), panel.status.text()
        bridge.stats["client_started_at"] = time.time() + 1        # a client that starts later is shown again
        panel.refresh()
        assert "2 分钟前" not in panel.status.text() and "还没有调用工具" in panel.status.text()
    finally:
        panel.deleteLater()
        app.processEvents()


def test_the_connection_test_really_starts_the_server():
    command, args = common.server_command()
    found = mcp_probe.probe(command, args, timeout=30)
    assert found.ok, found
    assert found.tools > 20 and found.protocol


def test_the_connection_test_ends_when_the_program_does_not_answer():
    silent = ["-c", "import time; time.sleep(30)"]
    assert mcp_probe.probe(sys.executable, silent, timeout=0.6).reason == "timeout"
    assert mcp_probe.probe(sys.executable, silent, cancelled=lambda: True).reason == "cancelled"
    assert mcp_probe.probe(sys.executable, ["-c", "import sys; sys.exit('no such mode')"]).detail == "no such mode"
    assert mcp_probe.probe(r"C:\nowhere\兔白.exe", []).reason == "not_found"
