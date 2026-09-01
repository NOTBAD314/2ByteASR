"""Runtime environment registry: the single source of truth for interpreters.

MAIN / MOSS / FIRERED_LLM python interpreters must never be derived from the
install directory of a packaged build — ``dist`` is rewritten by every build
and update. Resolution order (first existing interpreter wins):

1. explicit environment override (``TWOBYTEASR_<ROLE>_PYTHON`` and the
   historical ``TWOBYTEASR_MAIN_PYTHON``),
2. the persisted registry (``%LOCALAPPDATA%\\2ByteASR\\runtimes\\registry.json``),
3. legacy in-place venvs (source checkout next to the install root, install
   parent directories, the historical Desktop checkout),
4. the stable per-role root (``%LOCALAPPDATA%\\2ByteASR\\runtimes\\<role>``),
   which is also the only location "repair" is allowed to create.

Existing healthy environments are registered in place; nothing is copied or
re-downloaded. Source mode and packaged mode resolve the same runtimes.
"""

from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from twobyteasr.runtime_paths import user_data_root

RUNTIME_ROLES = ("main", "moss", "firered_llm")

_ROLE_VENV_NAMES = {
    "main": ".venv-main",
    "moss": ".venv-moss",
    "firered_llm": ".venv-firered-llm",
}

_ROLE_DIRS = {
    "main": "main",
    "moss": "moss",
    "firered_llm": "firered-llm",
}

_ROLE_ENV_OVERRIDES = {
    "main": ("TWOBYTEASR_MAIN_PYTHON", "TWOBYTEASR_MAIN_RUNTIME_PYTHON"),
    "moss": ("TWOBYTEASR_MOSS_PYTHON", "TWOBYTEASR_MOSS_RUNTIME_PYTHON"),
    "firered_llm": ("TWOBYTEASR_FIRERED_LLM_PYTHON",),
}

REGISTRY_SCHEMA_VERSION = 1

_LOCK = threading.RLock()
_CACHE: dict[str, str] = {}


@dataclass(frozen=True)
class RuntimeRegistration:
    runtime_id: str
    role: str
    python_executable: str
    root: str
    source: str
    registered_at: str


def runtimes_root() -> Path:
    return Path(user_data_root()) / "runtimes"


def stable_runtime_root(role: str) -> Path:
    return runtimes_root() / _ROLE_DIRS.get(role, role)


def registry_path() -> Path:
    return runtimes_root() / "registry.json"


def _relative_python(role: str, base: Path) -> Path:
    return base / _ROLE_VENV_NAMES.get(role, f".venv-{role}") / "Scripts" / "python.exe"


def _candidate_pythons(role: str) -> list[tuple[Path, str]]:
    """Ordered (python_path, source) candidates for one role."""
    candidates: list[tuple[Path, str]] = []

    def add(path: Path, source: str) -> None:
        if path not in [item[0] for item in candidates]:
            candidates.append((path, source))

    for name in _ROLE_ENV_OVERRIDES.get(role, ()):
        value = str(os.environ.get(name, "") or "").strip()
        if value:
            add(Path(value), f"environment:{name}")

    registered = load_registry().get(role)
    if isinstance(registered, dict):
        python_value = str(registered.get("python_executable") or "").strip()
        if python_value:
            add(Path(python_value), "registry")

    try:
        from twobyteasr.runtime_paths import detect_install_root

        install_root = detect_install_root()
    except Exception:
        install_root = Path.cwd()

    for base, label in (
        (install_root.parent.parent, "legacy_source_checkout"),
        (install_root.parent, "legacy_install_parent"),
        (install_root, "legacy_install_root"),
        (Path.home() / "Desktop" / "2ByteASR", "legacy_desktop_checkout"),
    ):
        try:
            add(_relative_python(role, Path(base)), label)
        except OSError:
            continue

    add(stable_runtime_root(role) / "Scripts" / "python.exe", "stable_root")
    return candidates


def load_registry() -> dict:
    try:
        payload = json.loads(registry_path().read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {}
    entries = payload.get("runtimes") if isinstance(payload, dict) else None
    return dict(entries) if isinstance(entries, dict) else {}


def _save_registry(entries: dict) -> None:
    path = registry_path()
    payload = {
        "schema_version": REGISTRY_SCHEMA_VERSION,
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "runtimes": entries,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def register_runtime(role: str, python_executable: str, *, source: str = "manual") -> RuntimeRegistration:
    """Persist one interpreter in place (never copied)."""
    role = role if role in RUNTIME_ROLES else "main"
    python_path = Path(python_executable)
    root = python_path.parent.parent
    registration = RuntimeRegistration(
        runtime_id=f"{role}-runtime",
        role=role,
        python_executable=str(python_path),
        root=str(root),
        source=source,
        registered_at=datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
    )
    with _LOCK:
        entries = load_registry()
        entries[role] = {
            "runtime_id": registration.runtime_id,
            "python_executable": registration.python_executable,
            "root": registration.root,
            "source": registration.source,
            "registered_at": registration.registered_at,
        }
        try:
            _save_registry(entries)
        except OSError:
            pass
        _CACHE.pop(role, None)
    return registration


def resolve_runtime_python(role: str, *, register: bool = True) -> str:
    """Absolute path to the role interpreter, or '' when none exists.

    Found legacy environments are persisted into the registry so later
    launches skip the discovery walk. Stable-root candidates are also
    remembered, so a repair performed once is reused forever.
    """
    role = role if role in RUNTIME_ROLES else "main"
    with _LOCK:
        cached = _CACHE.get(role)
        if cached and Path(cached).is_file():
            return cached
        for candidate, source in _candidate_pythons(role):
            try:
                if candidate.is_file():
                    resolved = str(candidate.resolve())
                    if register:
                        register_runtime(role, resolved, source=source)
                    _CACHE[role] = resolved
                    return resolved
            except OSError:
                continue
        return ""


def runtime_root(role: str) -> str:
    """Venv root for the resolved interpreter ('' when unresolved)."""
    python_executable = resolve_runtime_python(role)
    return str(Path(python_executable).parent.parent) if python_executable else ""


def intended_runtime_root(role: str) -> str:
    """Where this role's runtime should live (registry entry or stable root).

    Repair and user-facing diagnostics use this so a missing environment is
    reported — and rebuilt — at the stable root, never inside ``dist``.
    """
    registered = load_registry().get(role)
    if isinstance(registered, dict):
        root = str(registered.get("root") or "").strip()
        if root:
            return root
    return str(stable_runtime_root(role))


def runtime_probe_path() -> str:
    """Single source of truth for the standalone environment_probe.py location.

    Source mode: ``<repo>\\twobyteasr\\environment_probe.py``.
    Frozen mode: ``<install_root>\\environment_probe.py`` (shipped next to the
    worker scripts by the PyInstaller spec). MAIN, MOSS and repair share this
    locator — no call site may assemble its own probe path. Returns '' when
    the probe file cannot be found; callers must refuse to spawn and report.
    """
    candidates: list[Path] = []
    try:
        from twobyteasr.runtime_paths import detect_install_root

        candidates.append(Path(detect_install_root()) / "environment_probe.py")
    except Exception:
        pass
    candidates.append(Path(__file__).resolve().parents[1] / "twobyteasr" / "environment_probe.py")
    seen: set[str] = set()
    for candidate in candidates:
        key = os.path.normcase(str(candidate))
        if key in seen:
            continue
        seen.add(key)
        try:
            if candidate.is_file():
                return str(candidate.resolve())
        except OSError:
            continue
    return ""


def reset_runtime_registry_cache() -> None:
    with _LOCK:
        _CACHE.clear()


__all__ = [
    "RUNTIME_ROLES",
    "RuntimeRegistration",
    "intended_runtime_root",
    "load_registry",
    "register_runtime",
    "registry_path",
    "reset_runtime_registry_cache",
    "resolve_runtime_python",
    "runtime_probe_path",
    "runtime_root",
    "runtimes_root",
    "stable_runtime_root",
]
