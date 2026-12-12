"""Windows mpv decode fallback, scoped to the selected adapter and its installed driver."""
from __future__ import annotations

from functools import lru_cache
import hashlib
import json
import math
import threading
import time


# The same 60-second incident window used to bound canvas rebuilds.
CRASH_WINDOW_SECONDS = 60
PROBE_AFTER_SECONDS = 7 * 24 * 60 * 60
_cache_lock = threading.Lock()


def _driver(name):
    import winreg
    key = r'SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}'
    versions = []
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as parent:
        for i in range(winreg.QueryInfoKey(parent)[0]):
            sub = winreg.EnumKey(parent, i)
            try:
                with winreg.OpenKey(parent, sub) as device:
                    if winreg.QueryValueEx(device, "DriverDesc")[0].casefold() == name.casefold():
                        versions.append(winreg.QueryValueEx(device, "DriverVersion")[0])
            except OSError:
                continue
    return ",".join(sorted(set(versions)))


@lru_cache(maxsize=1)
def adapter():
    from .effect_device import _adapters, _release
    try:
        choices = _adapters()
        try:
            name = choices[0][1] if choices else ""
        finally:
            for _, _, ptr in choices:
                _release(ptr)
        try:
            driver = _driver(name) if name else ""
        except OSError:
            driver = ""
        return name, driver
    except (OSError, AttributeError):
        return "", ""


def arguments(name, level):
    result = ["--hwdec=" + ("auto-safe", "d3d11va-copy", "no", "no")[level]]
    if level == 3:
        result.append("--d3d11-warp=yes")
    elif name:
        result.append("--d3d11-adapter=" + name)
    return result


def route_path(identity):
    from ..projects.studio_project import studio_data_root
    digest = hashlib.sha256(repr(identity).encode()).hexdigest()
    return studio_data_root() / "player-cache" / (digest + ".level")


def _state(path):
    try:
        data = json.loads(path.read_text("ascii"))
        if type(data) is int:  # legacy cache had no timestamps
            data = {"level": data, "since": path.stat().st_mtime}
        level, since = data["level"], float(data["since"])
        if type(level) is int and 0 <= level <= 3 and math.isfinite(since):
            crashes = {str(mode): float(ts) for mode, ts in data.get("crashes", {}).items()
                       if str(mode) in ("0", "1", "2", "3") and math.isfinite(float(ts))}
            return dict(level=level, since=since, crashes=crashes)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        pass
    return dict(level=0, since=0., crashes={})


def _save(path, state):
    from ..storage.atomic_files import write_text_atomic
    try:
        write_text_atomic(path, json.dumps(state, separators=(",", ":")))
    except OSError:
        pass  # an unwritable cache does not invalidate a usable picture


def remembered(identity, *, now=None):
    """Initial route. Probe one step higher after seven days without disturbing active playback."""
    if not all(identity):
        return 0
    state = _state(route_path(identity))
    level = state["level"]
    age = (time.time() if now is None else now) - state["since"]
    return max(0, level - 1) if age >= PROBE_AFTER_SECONDS else level


def record_crash(identity, level, *, now=None):
    """Remember this incident across launches; return whether this exact mode recently crashed twice."""
    if not all(identity) or level not in (0, 1, 2, 3):
        return False
    now = time.time() if now is None else now
    with _cache_lock:
        path = route_path(identity)
        state = _state(path)
        recent = {key: ts for key, ts in state["crashes"].items() if 0 <= now-ts <= CRASH_WINDOW_SECONDS}
        repeated = str(level) in recent
        recent[str(level)] = now
        state["crashes"] = recent
        _save(path, state)
    return repeated


def remember(identity, level, failure=None, manual=False, *, now=None):
    """Only confirmed pictures may change the saved default or renew a failed weekly trial."""
    if not all(identity) or level not in (0, 1, 2, 3):
        return
    now = time.time() if now is None else now
    with _cache_lock:
        path = route_path(identity)
        state = _state(path)
        last = state["level"]
        probe = manual or now - state["since"] >= PROBE_AFTER_SECONDS
        fell_back = failure is not None and failure[0] == identity and failure[1] < level
        if level > last and not (fell_back and failure[2]):
            return  # an isolated crash only changes this player instance
        if level < last and not probe:
            return
        if level == last and not (probe and fell_back):
            return  # ordinary successful starts must not postpone the next trial
        state.update(level=level, since=now)
        _save(path, state)
