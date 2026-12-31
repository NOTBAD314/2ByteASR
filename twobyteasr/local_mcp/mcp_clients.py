"""Connect desktop AI clients to the local MCP server (2026-10-13).

Claude Desktop reads local stdio servers from ``claude_desktop_config.json``.
This module adds or removes only the ``2byteasr`` entry there:

* other servers, preferences and unknown keys are kept exactly;
* the file is backed up before every change, and a file that does not parse
  is never rewritten (the user is told where it is instead);
* the Microsoft Store (MSIX) build of Claude reads a per-package copy under
  ``%LOCALAPPDATA%\\Packages\\Claude_*\\LocalCache\\Roaming\\Claude``; when that
  package exists the entry is written there, merged from whichever file the
  app currently reads. Newer Store builds (seen with 19.56994, 2026-12-23) keep
  everything in ``%LOCALAPPDATA%\\Claude-Data\\<package>`` instead and leave the
  older places empty: when that folder exists, it is the one.

"Written" is not "connected": the app counts a client as connected only after
it actually called a tool through the pipe (see ``connection_lines``).

2026-10-17: Claude Desktop reads this file only when it starts and, while it
runs, writes its in-memory copy back whenever its own preferences change, so
an entry added meanwhile disappears within seconds (seen in its main.log:
the app wrote at 23:21:28, Claude rewrote the file at 23:22:00). Writing is
therefore refused while Claude Desktop runs, every write is read back, and a
small record (``mcp/clients.json`` in this app's data folder) remembers what
was written so a vanished entry is reported as overwritten rather than as
never written. Claude Code (also the Code tab inside Claude Desktop) reads
user-level servers from ``~/.claude.json`` instead; ``claude_code_location``.

MCPB (``.mcpb``) bundles are not generated: the format packs the server into
the bundle, while this server is the installed 兔白 program itself, and the
specification does not define launching a program outside the bundle.

2026-12-23: every client is one row of ``CLIENTS`` (where its config is, its
format, how our entry looks there, what to do afterwards, the official page
the format was checked against on that day). The page and the tests only read
that table; a new client is a new row. This server speaks stdio only, so no
row offers an address to connect to, and nothing listens on the network. A
client whose own documentation does not state the file and the format gets no
row: 「其他客户端」 gives it the copy. Text edits live in ``client_files``.

Checked pages:
  Claude Desktop  https://modelcontextprotocol.io/docs/develop/connect-local-servers
  Claude Code     https://code.claude.com/docs/en/mcp (user scope: ``~/.claude.json``)
  Codex, ChatGPT  https://learn.chatgpt.com/docs/extend/mcp ("The ChatGPT desktop app, Codex CLI, and IDE
                  extension share this configuration": ``~/.codex/config.toml``, ``CODEX_HOME``)
  Cursor          https://cursor.com/docs/context/mcp (``~/.cursor/mcp.json``, ``"type": "stdio"`` required)
  VS Code         https://code.visualstudio.com/docs/copilot/reference/mcp-configuration (``servers`` in the
                  profile's ``mcp.json``; the default profile's folder is ``User``, see
                  src/vs/platform/userDataProfile/common/userDataProfile.ts)
  Gemini CLI      https://github.com/google-gemini/gemini-cli/blob/main/docs/tools/mcp-server.md
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import client_files
from . import mcp_common as common
from .client_files import ConfigError

CONFIG_NAME = "claude_desktop_config.json"
CLAUDE_CODE_CONFIG_NAME = ".claude.json"
BACKUP_MARK = ".2byteasr-backup-"
KEEP_BACKUPS = 5
CLAUDE_DOWNLOAD_URL = "https://claude.ai/download"
CLAUDE_MCP_HELP_URL = "https://modelcontextprotocol.io/docs/develop/connect-local-servers"
DESKTOP, CODE = "claude_desktop", "claude_code"
# Install folders of Claude Desktop's own claude.exe (Store build, per-user
# installer). Claude Code's claude.exe has the same name and lives under
# "...\Claude\claude-code\<version>\", so the name alone is not enough.
_DESKTOP_FOLDERS = ("\\windowsapps\\claude_", "\\anthropicclaude\\")


@dataclass(frozen=True)
class ConfigLocation:
    path: Path          # the file the client reads (and the one we write)
    source: Path        # the file to merge from (differs only for a fresh MSIX copy)
    store_app: bool     # Microsoft Store (MSIX) build of Claude
    installed: bool     # Claude Desktop looks installed on this computer


def _msix_packages() -> list[Path]:
    local = os.environ.get("LOCALAPPDATA", "")
    if not local:
        return []
    try:
        return sorted(p for p in (Path(local) / "Packages").glob("Claude_*") if p.is_dir())
    except OSError:
        return []


def claude_desktop_location(platform: str | None = None) -> ConfigLocation | None:
    """Where Claude Desktop keeps its config here; None where it does not exist (Linux)."""
    platform = platform or sys.platform
    if platform == "darwin":
        folder = Path.home() / "Library" / "Application Support" / "Claude"
        installed = any(p.exists() for p in (Path("/Applications/Claude.app"),
                                             Path.home() / "Applications" / "Claude.app", folder))
        return ConfigLocation(folder / CONFIG_NAME, folder / CONFIG_NAME, False, installed)
    if platform != "win32":
        return None
    roaming = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "Claude" / CONFIG_NAME
    packages = _msix_packages()
    if packages:
        moved = packages[0].parent.parent / "Claude-Data" / packages[0].name.lower()
        if moved.is_dir():                       # what lies in the older places is not read any more
            return ConfigLocation(moved / CONFIG_NAME, moved / CONFIG_NAME, True, True)
        packaged = packages[0] / "LocalCache" / "Roaming" / "Claude" / CONFIG_NAME
        return ConfigLocation(packaged, packaged if packaged.exists() or not roaming.exists() else roaming,
                              True, True)
    local = Path(os.environ.get("LOCALAPPDATA", "")) / "AnthropicClaude" if os.environ.get("LOCALAPPDATA") else None
    installed = roaming.parent.is_dir() or bool(local and local.is_dir())
    return ConfigLocation(roaming, roaming, False, installed)


def claude_code_location() -> ConfigLocation:
    """Claude Code's user-level config (``claude mcp add --scope user`` writes here)."""
    folder = os.environ.get("CLAUDE_CONFIG_DIR", "").strip()
    path = (Path(folder) if folder else Path.home()) / CLAUDE_CODE_CONFIG_NAME
    installed = path.exists() or (Path.home() / ".claude").is_dir()
    return ConfigLocation(path, path, False, installed)


def is_claude_desktop_process(name: str, exe: str, platform: str | None = None) -> bool:
    platform = platform or sys.platform
    if platform == "win32":
        folded = str(exe or "").replace("/", "\\").casefold()
        return (str(name or "").casefold() == "claude.exe" and "\\claude-code\\" not in folded
                and any(mark in folded for mark in _DESKTOP_FOLDERS))
    if platform == "darwin":
        return str(exe or "").endswith("/Claude.app/Contents/MacOS/Claude")
    return False


def _windows_processes(image: str) -> list[tuple[str, str, float]] | None:
    """(name, full path, start epoch) of processes named ``image``; a Toolhelp
    snapshot takes milliseconds where psutil's first full scan took 2.5 s."""
    import ctypes
    from ctypes import wintypes

    class Entry(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                    ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                    ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_wchar * 260)]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.Process32FirstW.argtypes = kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                    ctypes.POINTER(wintypes.DWORD)]
    kernel32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    snapshot = kernel32.CreateToolhelp32Snapshot(0x2, 0)       # TH32CS_SNAPPROCESS
    if not snapshot or snapshot == wintypes.HANDLE(-1).value:
        return None
    found = []
    try:
        entry = Entry()
        entry.dwSize = ctypes.sizeof(Entry)
        more = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            if entry.szExeFile.casefold() == image:
                handle = kernel32.OpenProcess(0x1000, False, entry.th32ProcessID)  # QUERY_LIMITED_INFORMATION
                if handle:
                    try:
                        buffer, size = ctypes.create_unicode_buffer(32768), wintypes.DWORD(32768)
                        times = [wintypes.FILETIME() for _ in range(4)]
                        if kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)) and \
                                kernel32.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
                            ticks = (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
                            found.append((entry.szExeFile, buffer.value, ticks / 1e7 - 11644473600))
                    finally:
                        kernel32.CloseHandle(handle)
            more = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snapshot)
    return found


def claude_desktop_started_at(platform: str | None = None) -> float | None:
    """When the running Claude Desktop started (epoch s); 0.0 when it is not
    running; None when processes cannot be listed (then nothing is refused)."""
    platform = platform or sys.platform
    try:
        if platform == "win32":
            rows = _windows_processes("claude.exe")
        else:
            import psutil
            rows = []
            for proc in psutil.process_iter(["name", "exe", "create_time"]):
                info = proc.info
                if str(info.get("name") or "").casefold().startswith("claude"):
                    rows.append((info.get("name") or "", info.get("exe") or "", info.get("create_time") or 0))
    except Exception:  # noqa: BLE001 - an optional check: when it fails nothing is refused
        return None
    if rows is None:
        return None
    started = [float(when) for name, exe, when in rows if is_claude_desktop_process(name, exe, platform)]
    return min(started) if started else 0.0


def _records_path() -> Path:
    return common.settings_root() / "mcp" / "clients.json"


def _records() -> dict:
    try:
        payload = json.loads(_records_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _remember(client: str, path: Path | None) -> None:
    """Record (or with ``path=None`` forget) that our entry was written there."""
    records, client = _records(), adapter(client).record
    if path is None:
        if records.pop(client, None) is None:
            return
    else:
        records[client] = {"path": str(path), "written_at": time.time()}
    target = _records_path()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(target.name + ".tmp")
        temporary.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary, target)
    except OSError:
        pass  # only improves the status wording


def written_at(client: str, location: ConfigLocation | None) -> float:
    """When this app last wrote its entry into ``location`` (0 when it did not)."""
    record = _records().get(adapter(client).record)
    if location is None or not isinstance(record, dict):
        return 0.0
    if os.path.normcase(str(record.get("path") or "")) != os.path.normcase(str(location.path)):
        return 0.0
    try:
        return float(record.get("written_at") or 0)
    except (TypeError, ValueError):
        return 0.0


def read_config(path: Path, client: str = DESKTOP) -> dict:
    """The parsed config ({} when absent); ConfigError when it cannot be read as one."""
    return _parsed(path, _text(path), adapter(client))


def _text(path: Path) -> str:
    try:
        return path.read_bytes().decode("utf-8-sig")
    except FileNotFoundError:
        return ""
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"读不到 {path}：{exc}") from exc


def _parsed(path: Path, text: str, client: ClientAdapter) -> dict:
    try:
        payload = client_files.parse(text, client.kind)
    except (client_files.ParseError, RecursionError) as exc:
        raise ConfigError(f"{path}：{exc}，没有修改它") from exc
    servers = payload.get(client.group)
    if servers is not None and not isinstance(servers, dict):
        raise ConfigError(f"{path} 里的 {client.group} 不是对象，没有修改它")
    return payload


def configured_entry(location: ConfigLocation | None, client: str = DESKTOP) -> dict | None:
    """What the client's config holds for us now (None when it has no such entry)."""
    if location is None:
        return None
    current = (read_config(location.source, client).get(adapter(client).group) or {}).get(common.SERVER_NAME)
    return current if isinstance(current, dict) else None


def entry_state(location: ConfigLocation | None, command: str, args: list[str], client: str = DESKTOP) -> str:
    """missing_client / invalid / not_written / lost / outdated / off / written.

    ``lost``: this app wrote the entry there and did not remove it, but it is
    gone (Claude Desktop rewrote the file from memory while running). ``off``:
    the entry is right but switched off in the client itself."""
    if location is None:
        return "missing_client"
    try:
        current = configured_entry(location, client)
    except ConfigError:
        return "invalid"
    if current is None:
        if written_at(client, location):
            return "lost"
        return "not_written" if location.installed else "missing_client"
    wanted = common.server_entry(command, args)
    ours = "2BYTEASR_USER_DATA_ROOT"
    env = current.get("env")                     # typed by hand it can be anything: then it is not ours as we write it
    same = current.get("command") == wanted["command"] and (current.get("args") or []) == wanted["args"] \
        and (env if isinstance(env, dict) else {}).get(ours) == wanted.get("env", {}).get(ours)
    if same and (current.get("enabled") is False or current.get("disabled") is True):
        return "off"
    return "written" if same else "outdated"


def _write_like(target: Path, data: bytes, like: Path) -> None:
    """Write a new file that is private from its first byte, then as open or closed as ``like``.

    A client's config can hold the tokens of other servers. Nothing is left behind when it fails."""
    try:
        target.unlink(missing_ok=True)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
        with os.fdopen(os.open(target, flags, 0o600), "wb") as stream:
            stream.write(data)
        if like.exists():
            shutil.copymode(like, target)
    except OSError:
        _discard(target)
        raise


def _discard(path: Path) -> None:
    try:
        os.chmod(path, 0o600)                    # a read-only file cannot be deleted on Windows
        path.unlink()
    except OSError:
        pass


def _backup(path: Path) -> Path | None:
    if not path.exists():
        return None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = path.with_name(f"{path.name}{BACKUP_MARK}{stamp}")
    counter = 1
    while backup.exists():
        counter += 1
        backup = path.with_name(f"{path.name}{BACKUP_MARK}{stamp}-{counter}")
    _write_like(backup, path.read_bytes(), path)
    old = sorted(path.parent.glob(f"{path.name}{BACKUP_MARK}*"), key=lambda p: p.stat().st_mtime)
    for stale in old[:-KEEP_BACKUPS]:
        _discard(stale)
    return backup


def _write(path: Path, text: str, *, check=lambda: None) -> None:
    """``check`` is asked once more right before the file is replaced; what it raises leaves the file as it is."""
    path = Path(os.path.realpath(path))          # a config linked from a dotfiles folder stays a link
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.2byteasr.tmp")
    _write_like(temporary, text.encode("utf-8"), path)
    try:
        check()
        os.replace(temporary, path)
    except (OSError, ConfigError):               # the client holds its config open, or has just written it
        _discard(temporary)
        raise


def _entry(client: str, command: str, args: list[str], current: dict | None = None) -> dict:
    """Our entry for this client; what the user added to it (a timeout, approvals) is kept."""
    fresh = common.server_entry(command, args)
    if adapter(client).typed:
        fresh = {"type": "stdio", **fresh}
    if not current:
        return fresh
    env = current.get("env")
    env = {k: v for k, v in env.items() if k != "2BYTEASR_USER_DATA_ROOT"} if isinstance(env, dict) else {}
    env.update(fresh.pop("env", {}))
    kept = {k: v for k, v in current.items() if k not in ("url", "httpUrl", "serverUrl", "env", "enabled", "disabled")}
    return {**kept, **fresh, **({"env": env} if env else {})}


@dataclass(frozen=True)
class Change:
    """One edit of a client's config, worked out but not written: the page shows it first."""
    client: str
    path: Path
    source: Path
    before: str          # the text it was worked out from
    after: str
    snippet: str         # exactly what is added (or, when removing, what goes)
    removes: bool = False
    replaces: bool = False

    @property
    def nothing(self) -> bool:
        return self.before == self.after and self.path == self.source


def plan_write(location: ConfigLocation, command: str, args: list[str], client: str = DESKTOP) -> Change:
    kind, text = adapter(client), _text(location.source)
    current = (_parsed(location.source, text, kind).get(kind.group) or {}).get(common.SERVER_NAME)
    current = current if isinstance(current, dict) else None
    try:
        after, snippet = client_files.set_entry(text, kind.kind, kind.group, common.SERVER_NAME,
                                                _entry(client, command, args, current))
    except ConfigError as exc:
        raise ConfigError(f"{location.path}：{exc}，没有修改它") from exc
    return Change(client, location.path, location.source, text, after, snippet, replaces=current is not None)


def plan_removal(location: ConfigLocation, client: str = DESKTOP) -> Change | None:
    """None when the config has no entry of ours."""
    kind, text = adapter(client), _text(location.source)
    servers = _parsed(location.source, text, kind).get(kind.group) or {}
    if common.SERVER_NAME not in servers:
        return None
    try:
        after = client_files.remove_entry(text, kind.kind, kind.group, common.SERVER_NAME)
    except ConfigError as exc:
        raise ConfigError(f"{location.path}：{exc}，没有修改它") from exc
    held = servers[common.SERVER_NAME]
    snippet = (client_files.toml_block(kind.group, common.SERVER_NAME, held) if kind.kind == "toml"
               else json.dumps({common.SERVER_NAME: held}, ensure_ascii=False, indent=2))
    return Change(client, location.path, location.source, text, after, snippet, removes=True)


def apply_change(change: Change) -> Path | None:
    """Back up, write, read back; returns the backup (None for a new file).

    A file that changed since the preview is not touched: what the user agreed
    to is no longer what would be written."""
    def unchanged() -> None:
        # Worked out from an older place (Claude Desktop from the Store): the file it goes to was not there yet.
        appeared = change.path != change.source and change.path.exists()
        if appeared or _text(change.source) != change.before:
            raise ConfigError(f"{change.path} 在预览之后又变了，没有修改它，请再看一次预览")

    unchanged()
    backup = _backup(change.path)
    marked = change.source.exists() and change.source.read_bytes().startswith(b"\xef\xbb\xbf")
    try:
        _write(change.path, ("\ufeff" if marked else "") + change.after, check=unchanged)
    except (OSError, ConfigError):
        if backup is not None:                   # nothing was changed: it would only push out a real one
            _discard(backup)
        raise
    again = configured_entry(ConfigLocation(change.path, change.path, False, True), change.client)
    if change.removes:
        _remember(change.client, None)
    elif again != _named(change.after, change.client):
        raise ConfigError(f"写入后重新读取 {change.path}，里面没有 2byteasr（可能被正在运行的程序改回了）")
    else:
        _remember(change.client, change.path)
    return backup


def _named(text: str, client: str) -> dict | None:
    kind = adapter(client)
    return (client_files.parse(text, kind.kind).get(kind.group) or {}).get(common.SERVER_NAME)


def write_entry(location: ConfigLocation, command: str, args: list[str], client: str = DESKTOP) -> Path | None:
    """Add or update only our server entry, then read it back; returns the
    backup path (None for a new file). ConfigError when the read-back misses it."""
    return apply_change(plan_write(location, command, args, client))


def remove_entry(location: ConfigLocation, client: str = DESKTOP) -> Path | None:
    change = plan_removal(location, client)
    if change is None:
        _remember(client, None)
        return None
    return apply_change(change)


def copy_text(client: str, command: str, args: list[str]) -> str:
    """What 复制配置 puts on the clipboard: the client's own format, complete enough to paste."""
    kind = adapter(client)
    if kind.command is not None:
        return kind.command(command, args)
    entry = _entry(client, command, args)
    if kind.kind == "toml":
        return client_files.toml_block(kind.group, common.SERVER_NAME, entry)
    return json.dumps({kind.group: {common.SERVER_NAME: entry}}, ensure_ascii=False, indent=2)


def claude_code_command(command: str, args: list[str]) -> str:
    """The one-line ``claude mcp add`` for Claude Code (user scope).

    ``-e`` takes every word up to the next option, so the server's name must not follow it."""
    def quote(value: str) -> str:
        return f'"{value}"' if any(ch in value for ch in ' \t&()^%!;,') or not value else value
    entry = common.server_entry(command, args)
    env = "".join(f" -e {key}={quote(value)}" for key, value in (entry.get("env") or {}).items())
    return f"claude mcp add{env} --scope user {common.SERVER_NAME} -- " + " ".join(quote(p) for p in [command, *args])


# ------------------------------------------------------------ the client table
_FOUND: dict[str, tuple[float, bool]] = {}


def _which(name: str) -> bool:
    """Is a command on PATH? The page asks every second; PATH is walked once in 15 s."""
    now = time.monotonic()
    at, found = _FOUND.get(name, (-60.0, False))
    if now - at > 15:
        found = shutil.which(name) is not None
        _FOUND[name] = (now, found)
    return found


def _any(*paths: Path | None) -> bool:
    return any(path is not None and path.exists() for path in paths)


def _env_folder(name: str) -> Path | None:
    value = os.environ.get(name, "").strip()
    return Path(value) if value else None


def _codex_home() -> Path:
    return _env_folder("CODEX_HOME") or Path.home() / ".codex"


def codex_location() -> ConfigLocation:
    path = _codex_home() / "config.toml"
    return ConfigLocation(path, path, False, _codex_home().is_dir() or _which("codex"))


def codex_app_location() -> ConfigLocation:
    """The desktop app reads the CLI's file; only whether the app is here differs."""
    path, installed = _codex_home() / "config.toml", _codex_home().is_dir()
    if sys.platform == "win32" and not installed:
        local = _env_folder("LOCALAPPDATA")
        try:
            installed = bool(local and next((local / "Packages").glob("OpenAI.*"), None))
        except OSError:
            installed = False
    elif sys.platform == "darwin":
        installed = installed or _any(Path("/Applications/Codex.app"), Path("/Applications/ChatGPT.app"))
    return ConfigLocation(path, path, False, installed)


def cursor_location() -> ConfigLocation:
    folder, local = Path.home() / ".cursor", _env_folder("LOCALAPPDATA")
    path = folder / "mcp.json"
    return ConfigLocation(path, path, False, _any(folder, local and local / "Programs" / "cursor",
                                                  Path("/Applications/Cursor.app")) or _which("cursor"))


def vscode_location() -> ConfigLocation:
    """The default profile's ``mcp.json`` (MCP: Open User Configuration opens the active profile's)."""
    if sys.platform == "win32":
        base = _env_folder("APPDATA") or Path.home() / "AppData" / "Roaming"
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = _env_folder("XDG_CONFIG_HOME") or Path.home() / ".config"
    path = base / "Code" / "User" / "mcp.json"
    return ConfigLocation(path, path, False, (base / "Code").is_dir() or _which("code"))


def gemini_location() -> ConfigLocation:
    # Other Google tools share ~/.gemini, so the folder alone does not say the CLI is here.
    path = Path.home() / ".gemini" / "settings.json"
    return ConfigLocation(path, path, False, path.exists() or _which("gemini"))


@dataclass(frozen=True)
class ClientAdapter:
    id: str
    name: str
    docs: str                                    # the official page the row was checked against
    group: str = "mcpServers"                    # the table that holds the servers
    kind: str = "json"                           # json (strict) / jsonc (comments allowed) / toml
    typed: bool = False                          # the entry states "type": "stdio"
    locate: Callable[[], ConfigLocation | None] | None = None        # None: nothing is written, copy only
    command: Callable[[str, list[str]], str] | None = None           # copied instead of a config
    record: str = ""                             # the written-at record; shared by clients that share a file
    after: str = ""                              # what makes the client read the change
    manual: str = ""                             # how to do it by hand
    names: tuple[str, ...] = ()                  # how it introduces itself when it connects

    def __post_init__(self):
        object.__setattr__(self, "record", self.record or self.id)

    @property
    def writable(self) -> bool:
        return self.locate is not None


CLIENTS: tuple[ClientAdapter, ...] = (
    ClientAdapter(DESKTOP, "Claude Desktop", CLAUDE_MCP_HELP_URL, locate=lambda: claude_desktop_location(),
                  after="打开 Claude，在对话里问“兔白里打开的是哪个工程？”。Claude 的对话和 Code 页都会读这一项。",
                  manual="Claude 的设置 → Developer → Edit Config，把复制的内容并进 mcpServers。",
                  names=("claude-ai", "claude desktop", "claude")),
    ClientAdapter(CODE, "Claude Code", "https://code.claude.com/docs/en/mcp", typed=True,
                  locate=lambda: claude_code_location(), command=lambda c, a: claude_code_command(c, a),
                  after="新开一个 Claude Code 会话，问“兔白里打开的是哪个工程？”。",
                  manual="复制命令，在终端运行一次。", names=("claude-code", "claude code")),
    ClientAdapter("codex", "OpenAI Codex CLI", "https://learn.chatgpt.com/docs/extend/mcp?surface=cli",
                  group="mcp_servers", kind="toml", locate=codex_location,
                  after="新开一个 Codex 会话，问“兔白里打开的是哪个工程？”。",
                  manual="把复制的内容贴到 ~/.codex/config.toml 的末尾。", names=("codex-mcp-client", "codex")),
    ClientAdapter("codex_app", "Codex / ChatGPT 桌面应用", "https://learn.chatgpt.com/docs/extend/mcp",
                  group="mcp_servers", kind="toml", locate=codex_app_location, record="codex",
                  after="重启桌面应用。它和 Codex CLI、IDE 扩展共用一份配置，写一次都能用。",
                  manual="设置 → MCP servers → Add server，选 STDIO，填复制内容里的 command 和 args，保存后点 Restart。",
                  names=("codex-mcp-client", "chatgpt", "codex")),
    ClientAdapter("cursor", "Cursor", "https://cursor.com/docs/context/mcp", kind="jsonc", typed=True,
                  locate=cursor_location, after="在 Cursor 的 MCP 列表里打开 2byteasr 的开关，再在对话里问“兔白里打开的是哪个工程？”。",
                  manual="把复制的内容并进 ~/.cursor/mcp.json 的 mcpServers。", names=("cursor-vscode", "cursor")),
    ClientAdapter("vscode", "VS Code", "https://code.visualstudio.com/docs/copilot/reference/mcp-configuration",
                  group="servers", kind="jsonc", typed=True, locate=vscode_location,
                  after="VS Code 第一次启动它时会问你是否信任。只写默认配置文件（Profile）；用别的 Profile 请复制配置。",
                  manual="命令面板运行 MCP: Open User Configuration，把复制的内容并进 servers。",
                  names=("visual studio code", "vscode")),
    ClientAdapter("gemini", "Gemini CLI", "https://github.com/google-gemini/gemini-cli/blob/main/docs/tools/mcp-server.md",
                  kind="jsonc", locate=gemini_location, after="新开一个 Gemini CLI 会话，问“兔白里打开的是哪个工程？”。",
                  manual="把复制的内容并进 ~/.gemini/settings.json 的 mcpServers。", names=("gemini-cli", "gemini")),
    ClientAdapter("other", "其他客户端（复制配置）", "https://modelcontextprotocol.io/docs/develop/connect-local-servers",
                  manual="多数客户端用这种 mcpServers 写法；贴到它的 MCP 设置里。传输方式选 stdio（本机启动一个程序），"
                         "只接受网址的客户端连不上兔白。"),
)
_BY_ID = {client.id: client for client in CLIENTS}


def adapter(client: str) -> ClientAdapter:
    return _BY_ID.get(client) or _BY_ID["other"]


def location_for(client: str) -> ConfigLocation | None:
    kind = adapter(client)
    return kind.locate() if kind.locate is not None else None


def config_lines(client: str, state: str, written: float = 0.0, started: float | None = None) -> list[str]:
    """What the client's config holds, and for Claude Desktop whether it can
    still be written (``started``: Claude Desktop's start time, 0 = not running)."""
    from ..i18n import tr
    when = time.strftime("%m-%d %H:%M", time.localtime(written)) if written else ""
    kind = adapter(client)
    if not kind.writable:
        return [tr("配置：由你复制后贴到客户端，兔白看不到它写了没有")]
    if client != DESKTOP:
        name = tr(kind.name)
        return [{
            "written": tr("{name} 配置：已写入（之后新开的会话可用）", name=name),
            "outdated": tr("{name} 配置：已有 2byteasr 条目，但指向另一个位置；可重新写入", name=name),
            "off": tr("{name} 配置：已写入，但在客户端里被停用了；在客户端里打开它，或重新写入", name=name),
            "not_written": tr("{name} 配置：尚未写入", name=name),
            "lost": tr("{name} 配置：兔白 {when} 写入的 2byteasr 已经不在了；可再写入一次", name=name, when=when),
            "invalid": tr("{name} 配置：文件无法解析，未做修改；可以复制配置自己贴", name=name),
            "missing_client": tr("{name}：这台电脑上没有找到", name=name),
        }.get(state, "")]
    running = bool(started)
    if state == "written" and running and written and started < written:
        lines = [tr("Claude Desktop 配置：已写入，但 Claude 在写入前就已打开——它读不到这一项，"
                    "还会在改自己的设置时把它覆盖。请完全退出 Claude 后再写入一次")]
    elif state == "written" and running and written:
        lines = [tr("Claude Desktop 配置：已写入，Claude 打开时已读到")]
    else:
        lines = [{
            "written": tr("Claude Desktop 配置：已写入（完全退出并重新打开 Claude 后生效）"),
            "outdated": tr("Claude Desktop 配置：已有 2byteasr 条目，但指向另一个位置；可重新写入"),
            "not_written": tr("Claude Desktop 配置：尚未写入"),
            "lost": tr("Claude Desktop 配置：兔白 {when} 写入的 2byteasr 被 Claude 覆盖了——Claude 运行时"
                       "只用它打开时读到的设置，改设置时会整份写回", when=when),
            "invalid": tr("Claude Desktop 配置：文件无法解析，未做修改"),
            "missing_client": tr("Claude Desktop：这台电脑上没有找到"),
        }.get(state, "")]
    if running and state != "written":
        lines.append(tr("Claude 正在运行：要先完全退出 Claude（任务栏托盘图标 → 退出，只关窗口不算），再写入"))
    return lines


def same_client(client: str, reported: str) -> bool:
    """Does the name a client gave itself when it connected belong to this row?"""
    reported = str(reported or "").casefold()
    if not reported:
        return False
    best = max(((len(name), row.id, row.record) for row in CLIENTS for name in row.names
                if reported.startswith(name)), default=None)
    return best is not None and adapter(client).record == best[2]


def connection_lines(stats: dict, listening: bool, state: str, now: float | None = None, *,
                     client: str = DESKTOP, written: float = 0.0, started: float | None = None) -> list[str]:
    """Plain status lines: generated / written / client started / actually connected."""
    from ..i18n import tr
    now = time.time() if now is None else now
    lines = config_lines(client, state, written, started)
    if not listening:
        lines.append(tr("连接：兔白未开启 MCP 访问，客户端调用会被拒绝"))
        return [line for line in lines if line]
    asked, client = client, stats.get("client") or tr("未报告名称的客户端")
    last_tool = float(stats.get("last_tool_at") or 0)
    started = float(stats.get("client_started_at") or 0)
    if last_tool:
        lines.append(tr("连接：实际已连线 — {client} 在 {ago} 调用了 {method}",
                        client=client, ago=_ago(now - last_tool), method=stats.get("last_method") or "?"))
        if stats.get("client") and adapter(asked).writable and not same_client(asked, client):
            lines.append(tr("这次连线来自别的客户端，{name} 还没有连过", name=tr(adapter(asked).name)))
    elif started:
        lines.append(tr("连接：客户端已启动兔白的 MCP 服务（{ago}），还没有调用工具",
                        ago=_ago(now - started)))
    else:
        lines.append(tr("连接：正在等待客户端（本次启动后还没有客户端连接）"))
    return lines


def _ago(seconds: float) -> str:
    from ..i18n import tr
    seconds = max(0, int(seconds))
    if seconds < 60:
        return tr("{n} 秒前", n=seconds)
    if seconds < 3600:
        return tr("{n} 分钟前", n=seconds // 60)
    return tr("{n} 小时前", n=seconds // 3600)
