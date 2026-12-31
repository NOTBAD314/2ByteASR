"""Stable application roots shared by source and packaged launches.

INSTALL_ROOT is the program location and may be read-only. Mutable data lives
under USER_DATA_ROOT (%LOCALAPPDATA%\\2ByteASR). MODEL_ROOT is discovered once
and persisted so ``python -m twobyteasr`` and ``2ByteASR.exe`` see the same
installed models. Existing multi-gigabyte model trees are registered in place;
they are never copied by default. RUNTIME_ROOT (uv, private Pythons, the
per-role environments and their registry) is chosen and persisted the same
way (2026-10-17, see :func:`managed_runtime_root`).
"""

from __future__ import annotations

import datetime
import json
import os
import sys
import threading
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable


APP_NAME = "2ByteASR"
RUNTIME_PATHS_FILENAME = "runtime_paths.json"
SCHEMA_VERSION = 1
MODEL_ROOT_ENV = "2BYTEASR_MODEL_ROOT"
INSTALL_ROOT_ENV = "2BYTEASR_INSTALL_ROOT"
USER_DATA_ENV = "2BYTEASR_USER_DATA_ROOT"
RUNTIME_ROOT_ENV = "2BYTEASR_RUNTIME_ROOT"
RUNTIMES_FOLDER = "runtimes"
# Anything here means runtimes were already prepared in that folder.
_RUNTIME_MARKERS = ("registry.json", "tools", "python", "main", "moss", "firered-llm",
                    "glm_asr", "canary", "mlx", "nemotron", "cohere")
_AUTOMATIC_MODEL_SOURCES = frozenset({
    "default",
    "default_program",
    "default_user_data",
    "legacy_install",
    "legacy_discovered",
    "auto_recovered",
})
_EXPLICIT_MODEL_SOURCES = frozenset({"override", "user_selected", "moved"})
_SKIP_SCAN_DIRS = frozenset({
    "windows",
    "program files",
    "program files (x86)",
    "programdata",
    "$recycle.bin",
    "system volume information",
    "appdata",
    ".git",
    "node_modules",
    "__pycache__",
    "venv",
    ".venv",
    ".venv-main",
    ".venv-moss",
    "runtimes",
    "recovery",
    "perflogs",
    "msocache",
    "config.msi",
    "$windows.~bt",
    "$windows.~ws",
    "onedrivetemp",
})

_CACHE: "RuntimePaths | None" = None
_RUNTIME_ROOT_CACHE: dict[tuple[str, ...], tuple[Path, str]] = {}
_NOTICE_LOCK = threading.Lock()
_LAST_RECOVERY_NOTICE = ""


class RuntimePathsError(RuntimeError):
    """Structured startup path registration error for interactive recovery."""

    def __init__(
        self,
        message: str,
        *,
        config_path: Path,
        registered_model_root: Path | None = None,
        discovered_candidates: tuple[tuple[Path, int], ...] = (),
        reason: str = "",
    ) -> None:
        super().__init__(message)
        self.config_path = Path(config_path)
        self.registered_model_root = Path(registered_model_root) if registered_model_root is not None else None
        self.discovered_candidates = tuple((Path(path), int(count)) for path, count in discovered_candidates)
        self.reason = reason


class CorruptRuntimePathsError(RuntimePathsError):
    """runtime_paths.json exists but could not be parsed."""


class MissingModelRootError(RuntimePathsError):
    """Explicitly registered model_root is unavailable and requires user choice."""


def _set_recovery_notice(message: str) -> None:
    global _LAST_RECOVERY_NOTICE
    with _NOTICE_LOCK:
        _LAST_RECOVERY_NOTICE = str(message or "").strip()


def get_last_path_recovery_notice() -> str:
    with _NOTICE_LOCK:
        return _LAST_RECOVERY_NOTICE


def consume_path_recovery_notice() -> str:
    global _LAST_RECOVERY_NOTICE
    with _NOTICE_LOCK:
        message = _LAST_RECOVERY_NOTICE
        _LAST_RECOVERY_NOTICE = ""
        return message


def _local_app_data() -> Path:
    configured = os.environ.get(USER_DATA_ENV, "").strip()
    if configured:
        return Path(configured).expanduser()
    local = os.environ.get("LOCALAPPDATA", "").strip()
    if local:
        return Path(local)
    return Path.home() / "AppData" / "Local"


def detect_install_root(explicit: str | os.PathLike[str] | None = None) -> Path:
    """Program location: frozen exe directory, otherwise the repository root."""

    if explicit is not None:
        return Path(explicit).expanduser().resolve()
    env = os.environ.get(INSTALL_ROOT_ENV, "").strip()
    if env:
        return Path(env).expanduser().resolve()
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def pipeline_script_root(module_file: str | os.PathLike[str]) -> Path:
    """Locate pipeline workers without treating the macOS executable as resources."""
    if getattr(sys, "frozen", False) and sys.platform == "darwin":
        # The native launcher establishes this trusted resource root before
        # importing pipeline modules. Windows keeps its existing exe-dir layout.
        return detect_install_root()
    return Path(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else module_file)).parent


def user_data_root() -> Path:
    return _local_app_data() / APP_NAME


def _config_path(data_root: Path | None = None) -> Path:
    return (data_root or user_data_root()) / RUNTIME_PATHS_FILENAME


def _leaf_model_name(spec_path: str) -> str:
    return Path(str(spec_path or "").replace("\\", "/")).name


def model_folder_name(spec_path: str) -> str:
    return _leaf_model_name(spec_path)


@dataclass(frozen=True)
class RuntimePaths:
    install_root: Path
    user_data_root: Path
    model_root: Path
    cache_root: Path
    project_root: Path
    config_root: Path
    log_root: Path
    renderer_asset_root: Path
    temp_root: Path
    model_root_source: str = "default"
    discovered_model_roots: tuple[str, ...] = ()
    runtime_root: Path | None = None
    runtime_root_source: str = ""

    @property
    def managed_runtime_root(self) -> Path:
        """Runtime folder; hand-built paths without one use the user-data default."""
        return self.runtime_root if self.runtime_root is not None else self.user_data_root / RUNTIMES_FOLDER

    def to_dict(self) -> dict[str, str]:
        payload = {key: "" if value is None else str(value) for key, value in asdict(self).items()}
        payload["schema_version"] = str(SCHEMA_VERSION)
        return payload


def _load_lock_models(install_root: Path) -> dict:
    lock = install_root / "dependencies.lock.json"
    try:
        payload = json.loads(lock.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {}
    models = payload.get("models")
    return models if isinstance(models, dict) else {}


def complete_model_count(models_parent: Path, install_root: Path | None = None) -> int:
    """How many locked models have every required file under ``models_parent``.

    ``models_parent`` is the directory that *contains* model folders (the
    equivalent of ``<install>/models``).
    """

    root = Path(models_parent)
    if not root.is_dir():
        return 0
    lock_root = install_root or detect_install_root()
    count = 0
    for spec in _load_lock_models(lock_root).values():
        if not isinstance(spec, dict):
            continue
        folder = root / _leaf_model_name(str(spec.get("path") or ""))
        required = tuple(str(item) for item in spec.get("required_files") or ())
        if required and model_files_present(folder, required):
            count += 1
    return count


def model_files_present(folder: Path, required: Iterable[str]) -> bool:
    try:
        names = tuple(required)
        return bool(names) and all((folder / item).is_file() and (folder / item).stat().st_size > 0 for item in names)
    except OSError:
        return False


def partial_model_count(models_parent: Path, install_root: Path | None = None) -> int:
    """How many locked models have partial or manifest files under ``models_parent``."""

    root = Path(models_parent)
    if not root.is_dir():
        return 0
    lock_root = install_root or detect_install_root()
    count = 0
    for spec in _load_lock_models(lock_root).values():
        if not isinstance(spec, dict):
            continue
        folder = root / _leaf_model_name(str(spec.get("path") or ""))
        if not folder.is_dir():
            continue
        try:
            with os.scandir(folder) as entries:
                if any(entry.name and not entry.name.startswith(".") for entry in entries):
                    count += 1
        except OSError:
            continue
    return count


def _known_model_folder_names(install_root: Path) -> set[str]:
    names: set[str] = set()
    for spec in _load_lock_models(install_root).values():
        if isinstance(spec, dict):
            leaf = _leaf_model_name(str(spec.get("path") or ""))
            if leaf:
                names.add(leaf.lower())
    return names


_SCAN_SCOPE = threading.local()


@contextmanager
def single_scan():
    """Within one model scan, resolve each path and read each record once.

    A registry scan looked up ~15 models x several roots and re-resolved the
    same paths and re-read the same files ~200 times (~107 ms per scan, about
    nine scans while the main window opens). Nothing outlives the scan, so an
    install, removal or detach is seen by the next scan as before.
    """
    outer = getattr(_SCAN_SCOPE, "memo", None)
    if outer is None:
        _SCAN_SCOPE.memo = {}
    try:
        yield
    finally:
        if outer is None:
            _SCAN_SCOPE.memo = None


def scan_memo(key, compute):
    """``compute()`` once per key inside :func:`single_scan`, else every call."""
    memo = getattr(_SCAN_SCOPE, "memo", None)
    if memo is None:
        return compute()
    if key not in memo:
        memo[key] = compute()
    return memo[key]


def discover_legacy_model_roots(install_root: Path, data_root: Path) -> list[Path]:
    return list(scan_memo(
        ("legacy_model_roots", str(install_root), str(data_root), os.environ.get(MODEL_ROOT_ENV, ""),
         os.environ.get("TWOBYTEASR_TEST_ROOT", "")),
        lambda: _discover_legacy_model_roots(install_root, data_root)))


def _iter_local_drive_roots(*, check: bool = True) -> list[Path]:
    """Enumerate ready local fixed/removable drive roots on Windows.

    Skipped in isolated test runs so pytest never touches real host drives.
    """
    if (
        os.name != "nt"
        or os.environ.get("TWOBYTEASR_TEST_ROOT")
        or os.environ.get("2BYTEASR_DISABLE_DRIVE_SCAN") == "1"
        or os.environ.get("PYTEST_CURRENT_TEST")
    ):
        return []
    try:
        import ctypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        mask = int(kernel32.GetLogicalDrives())
        drives: list[Path] = []
        for index in range(26):
            if not (mask & (1 << index)):
                continue
            letter = chr(ord("A") + index)
            root_str = f"{letter}:\\"
            drive_type = int(kernel32.GetDriveTypeW(root_str))
            if drive_type in (2, 3):  # DRIVE_REMOVABLE, DRIVE_FIXED
                root = Path(root_str)
                try:
                    if not check or root.is_dir():
                        drives.append(root)
                except OSError:
                    continue
        return drives
    except Exception:
        return []


def _cross_drive_model_candidates(missing_root: Path | None = None, drives: list[Path] | None = None) -> list[Path]:
    """Candidate model folders across local drives (handles drive-letter shifts).

    Visits every disk: only for a search that has a reason, never for a normal start.
    """
    if drives is None:
        drives = _iter_local_drive_roots()
    if not drives:
        return []
    candidates: list[Path] = []
    seen: set[str] = set()

    def add(path: Path) -> None:
        key = os.path.normcase(os.path.abspath(str(path)))
        if key not in seen:
            seen.add(key)
            candidates.append(path)

    if missing_root is not None:
        parts = Path(missing_root).expanduser().parts
        # Windows absolute path starts with e.g. ('D:\\', '2ByteASR', 'models')
        rel_parts = parts[1:] if len(parts) > 1 and (":" in parts[0] or parts[0].startswith("\\\\")) else ()
        if rel_parts:
            for drive in drives:
                add(drive.joinpath(*rel_parts))

    common_relatives = (
        ("2ByteASR", "models"),
        ("2ByteASR", "Models"),
        ("兔白字幕", "models"),
        ("2ByteASR-Models",),
        ("2ByteASR_models",),
        ("Models",),
        ("models",),
        ("Programs", "2ByteASR", "models"),
    )
    for rel in common_relatives:
        for drive in drives:
            add(drive.joinpath(*rel))
    return candidates


def _read_persisted_payload(data_root: Path) -> dict | None:
    path = _config_path(data_root)
    from .storage import kept_copy
    try:
        return kept_copy.load(path)
    except (OSError, ValueError) as exc:
        raise CorruptRuntimePathsError(
            f"无法读取路径登记 {path}：{exc}。原文件未被覆盖。",
            config_path=path,
            reason="corrupt_runtime_paths",
        ) from exc


def _read_saved_dict_best_effort(data_root: Path) -> dict:
    try:
        payload = json.loads(_config_path(data_root).read_text(encoding="utf-8-sig"))
        return payload if isinstance(payload, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _discover_legacy_model_roots(install_root: Path, data_root: Path) -> list[Path]:
    """Candidate directories that already hold downloaded models.

    Order is preference, not search exclusivity. Callers pick the best
    populated root and persist it. Nothing is copied.

    2026-12-23: the registered folders, the ones the last search found (``local_models.
    model_locations``) and the usual places beside the program and the user data. The other disks are
    not visited; :func:`confirm_model_locations` does that when there is a reason. A folder whose
    disk has not answered yet is left out and comes back once it has.
    """
    from .local_models import model_locations
    candidates: list[Path] = []
    seen: set[str] = set()
    isolated = bool(os.environ.get("TWOBYTEASR_TEST_ROOT"))
    wanted: list[Path] = []

    def add(path: Path) -> None:
        wanted.append(path.expanduser())

    def answered() -> list[Path]:
        for path in wanted if isolated else model_locations.usable(wanted, near=(install_root, data_root)):
            try:
                resolved = path.resolve()
            except OSError:
                continue
            key = os.path.normcase(str(resolved))
            if key not in seen:
                seen.add(key)
                candidates.append(resolved)
        return candidates

    env = os.environ.get(MODEL_ROOT_ENV, "").strip()
    if env:
        add(Path(env))
    # Keep explicitly registered earlier destinations discoverable after the
    # user changes the download root. We never move their weights.
    saved = _read_saved_dict_best_effort(data_root)
    if saved.get("model_root"):
        add(Path(str(saved["model_root"])))
    known = model_locations.load(data_root)
    for root in known["roots"]:
        add(root)
    # Before 2026-12-23 this list also held every place on every disk that had been looked at.
    # Until the first search has sorted it out, only what is on the disks in use anyway is taken.
    in_use = {model_locations.drive_of(path) for path in (install_root, data_root, *wanted)}
    for value in saved.get("discovered_model_roots", ()):
        if value and (isolated or model_locations.drive_of(value) in in_use):
            add(Path(str(value)))
    if isolated:
        return answered() or [(data_root / "Models").resolve()]
    add(install_root / "models")
    add(data_root / "Models")
    add(data_root / "models")
    # Packaged ``dist\\2ByteASR`` sitting inside a source checkout.
    add(install_root.parent.parent / "models")
    add(install_root.parent / "models")
    home = Path.home()
    add(home / "Desktop" / "2ByteASR" / "models")
    add(home / "Documents" / "2ByteASR" / "models")
    return answered()


def _is_automatic_model_root(payload: dict, candidate: Path, data_root: Path) -> bool:
    source = str(payload.get("model_root_source") or "").strip()
    if source in _AUTOMATIC_MODEL_SOURCES:
        return True
    if source in _EXPLICIT_MODEL_SOURCES:
        return False
    # Legacy versions overwrote default_program with "persisted" on the second launch.
    # Match against the recorded install_root or user-data defaults so those users
    # recover seamlessly when moving or reinstalling the program.
    if _same_path(candidate, data_root / "Models") or _same_path(candidate, data_root / "models"):
        return True
    old_install = str(payload.get("install_root") or "").strip()
    if old_install:
        try:
            if _same_path(candidate, Path(old_install).expanduser() / "models"):
                return True
        except OSError:
            pass
    return False


def find_relocated_model_roots(
    install_root: Path,
    data_root: Path,
    *,
    missing_root: Path | None = None,
    drives: list[Path] | None = None,
) -> list[tuple[Path, int]]:
    """Return existing directories containing complete locked models, best first."""
    ordered: list[Path] = []
    seen: set[str] = set()

    def add(path: Path) -> None:
        try:
            resolved = path.expanduser().resolve()
        except OSError:
            return
        key = os.path.normcase(str(resolved))
        if key not in seen:
            seen.add(key)
            ordered.append(resolved)

    add(install_root / "models")
    for extra in _cross_drive_model_candidates(missing_root, drives):
        add(extra)
    for candidate in discover_legacy_model_roots(install_root, data_root):
        add(candidate)

    missing_rel: tuple[str, ...] = ()
    if missing_root is not None:
        parts = Path(missing_root).expanduser().parts
        if len(parts) > 1 and (":" in parts[0] or parts[0].startswith("\\\\")):
            missing_rel = tuple(p.lower() for p in parts[1:])

    scored: list[tuple[int, int, str, Path]] = []
    for candidate in ordered:
        if not candidate.is_dir():
            continue
        count = complete_model_count(candidate, install_root)
        if count <= 0:
            continue
        if _same_path(candidate, install_root / "models"):
            priority = 0
        elif missing_rel and tuple(p.lower() for p in candidate.parts[1:]) == missing_rel:
            priority = 1
        else:
            priority = 2
        scored.append((-count, priority, str(candidate).lower(), candidate))
    scored.sort(key=lambda item: (item[0], item[1], item[2]))
    return [(item[3], -item[0]) for item in scored]


def scan_model_roots_deep(
    install_root: Path,
    data_root: Path,
    *,
    max_depth: int = 3,
    cancel=None,
    progress=None,
) -> list[tuple[Path, int, int]]:
    """Bounded shallow scan across local drives and user folders for models.

    Returns ``[(path, complete_count, partial_count), ...]`` sorted best first.
    """
    lock_root = Path(install_root)
    known_folders = _known_model_folder_names(lock_root)
    results: dict[str, tuple[Path, int, int]] = {}
    inspected: set[str] = set()

    def cancelled() -> bool:
        return bool(cancel is not None and cancel())

    def inspect_dir(folder: Path) -> None:
        try:
            resolved = folder.expanduser().resolve()
        except OSError:
            return
        key = os.path.normcase(str(resolved))
        if key in inspected or not resolved.is_dir():
            return
        inspected.add(key)
        has_manifest = (resolved / ".twobyteasr-models.json").is_file()
        has_known_child = False
        if not has_manifest and known_folders:
            try:
                with os.scandir(resolved) as entries:
                    for entry in entries:
                        if entry.name.lower() in known_folders and entry.is_dir(follow_symlinks=False):
                            has_known_child = True
                            break
            except OSError:
                return
        if not has_manifest and not has_known_child:
            return
        complete = complete_model_count(resolved, lock_root)
        partial = partial_model_count(resolved, lock_root)
        if complete > 0 or partial > 0:
            results[key] = (resolved, complete, partial)

    saved = _read_saved_dict_best_effort(data_root)
    raw_missing = str(saved.get("model_root") or "").strip()
    missing_root = Path(raw_missing).expanduser() if raw_missing else None
    for candidate in discover_legacy_model_roots(lock_root, data_root):
        if cancelled():
            break
        inspect_dir(candidate)
    for candidate in _cross_drive_model_candidates(missing_root):
        if cancelled():
            break
        inspect_dir(candidate)

    walk_roots: list[Path] = list(_iter_local_drive_roots())
    if not os.environ.get("TWOBYTEASR_TEST_ROOT") and not os.environ.get("PYTEST_CURRENT_TEST"):
        home = Path.home()
        if home.is_dir():
            walk_roots.append(home)

    visited_walk: set[str] = set()
    stack: list[tuple[Path, int]] = [(root, 0) for root in reversed(walk_roots)]
    while stack:
        if cancelled():
            break
        current, depth = stack.pop()
        try:
            resolved = current.resolve()
        except OSError:
            continue
        key = os.path.normcase(str(resolved))
        if key in visited_walk:
            continue
        visited_walk.add(key)
        if progress is not None and depth <= 2:
            try:
                progress(str(resolved))
            except Exception:
                pass
        inspect_dir(resolved)
        if depth >= max_depth:
            continue
        try:
            with os.scandir(resolved) as entries:
                subdirs: list[Path] = []
                for entry in entries:
                    if cancelled():
                        break
                    name_lower = entry.name.lower()
                    if not entry.name or entry.name.startswith(".") or entry.name.startswith("$"):
                        continue
                    if name_lower in _SKIP_SCAN_DIRS or name_lower in known_folders:
                        continue
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            subdirs.append(Path(entry.path))
                    except OSError:
                        continue
                for sub in reversed(sorted(subdirs, key=lambda p: p.name.lower())):
                    stack.append((sub, depth + 1))
        except OSError:
            continue

    ordered = sorted(
        results.values(),
        key=lambda item: (-item[1], -item[2], str(item[0]).lower()),
    )
    return ordered


def _read_persisted_model_root(data_root: Path) -> Path | None:
    payload = _read_persisted_payload(data_root)
    if not payload:
        return None
    value = str(payload.get("model_root") or "").strip()
    if not value:
        return None
    candidate = Path(value).expanduser()
    if not candidate.is_dir():
        path = _config_path(data_root)
        raise MissingModelRootError(
            f"已登记的模型目录不可用：{candidate}。请恢复磁盘连接或在路径登记（{path}）中更正位置；不会重新下载。",
            config_path=path,
            registered_model_root=candidate,
            reason="missing_model_root",
        )
    return candidate


def _recover_model_root(payload: dict, persisted: Path, install_root: Path, data_root: Path,
                        *, drives: list[Path] | None = None) -> tuple[Path, str]:
    """Another folder for a registered one that is gone, or MissingModelRootError.

    Visits ``drives`` (default: every local disk) besides the known places."""
    default = (data_root / "Models").resolve()
    populated = find_relocated_model_roots(install_root, data_root, missing_root=persisted, drives=drives)
    if drives is None:
        _remember_model_roots(data_root, [path for path, _count in populated], searched=True)
    is_auto = _is_automatic_model_root(payload, persisted, data_root)
    if populated:
        clear_winner = (
            len(populated) == 1
            or populated[0][1] > populated[1][1]
            or _same_path(populated[0][0], install_root / "models")
            or is_auto
        )
        if clear_winner:
            best, count = populated[0]
            source = "legacy_install" if _same_path(best, install_root / "models") else "auto_recovered"
            _set_recovery_notice(
                f"原模型目录 {persisted} 不可用，已自动找回并切换至 {best}（发现 {count} 个模型）。"
            )
            return best, source
        config_file = _config_path(data_root)
        raise MissingModelRootError(
            f"已登记的模型目录不可用：{persisted}，且本机发现多个模型目录，请选择要使用的目录（路径登记：{config_file}）；不会重新下载。",
            config_path=config_file,
            registered_model_root=persisted,
            discovered_candidates=tuple(populated),
            reason="multiple_model_roots",
        )
    if is_auto:
        program = _program_model_root(install_root)
        chosen, source = (program, "default_program") if program is not None else (default, "default_user_data")
        _set_recovery_notice(f"原默认模型目录 {persisted} 已不存在，已自动切换至 {chosen}。")
        return chosen, source
    config_file = _config_path(data_root)
    raise MissingModelRootError(
        f"已登记的模型目录不可用：{persisted}。请恢复磁盘连接或在路径登记（{config_file}）中更正位置；不会重新下载。",
        config_path=config_file,
        registered_model_root=persisted,
        discovered_candidates=(),
        reason="missing_model_root",
    )


def _pick_model_root(
    install_root: Path,
    data_root: Path,
    *,
    override: str | os.PathLike[str] | None = None,
    override_source: str = "override",
    defer: bool = False,
) -> tuple[Path, str, tuple[Path, ...]]:
    """``defer`` (the start): a registered folder that is not there or whose disk has not answered is
    kept as it is, and no other disk is searched. :func:`confirm_model_locations` settles it after Home."""
    global _UNSETTLED
    discovered = tuple(discover_legacy_model_roots(install_root, data_root))
    if override is not None:
        chosen = Path(override).expanduser().resolve()
        return chosen, (override_source or "override"), discovered
    env = os.environ.get(MODEL_ROOT_ENV, "").strip()
    if env:
        return Path(env).expanduser().resolve(), "environment", discovered
    payload = _read_persisted_payload(data_root)
    default = (data_root / "Models").resolve()
    raw_persisted = str(payload.get("model_root") or "").strip() if payload else ""
    if payload and raw_persisted:
        persisted = Path(raw_persisted).expanduser()
        persisted_source = str(payload.get("model_root_source") or "").strip() or "persisted"
        if defer:
            from .local_models import model_locations
            state = model_locations.state_of(persisted, near=(install_root, data_root))
            if state != "here":
                _UNSETTLED = state
                return Path(os.path.abspath(persisted)), persisted_source, discovered
        if persisted.is_dir():
            # The old automatic default, still empty, is chosen again below so the
            # first download follows the program folder (2026-10-14). A root that
            # holds any file, or any other registered folder, is kept as it is.
            if not (persisted.resolve() == default and _holds_no_files(persisted)):
                return persisted.resolve(), persisted_source, discovered
        else:
            chosen, source = _recover_model_root(payload, persisted, install_root, data_root)
            return chosen, source, discovered

    scored: list[tuple[int, Path]] = []
    places = list(discovered)
    if payload is None or not raw_persisted:
        from .local_models import model_locations
        if model_locations.load(data_root)["searched"]:
            pass
        elif defer:
            _UNSETTLED = "first"
        else:
            # Nothing registered and never searched: old models may be on any disk.
            places += [path for path in _cross_drive_model_candidates() if path not in places]
    for candidate in places:
        if not candidate.is_dir():
            continue
        scored.append((complete_model_count(candidate, install_root), candidate))
    populated = [item for item in scored if item[0] > 0]
    if len(places) > len(discovered):
        _remember_model_roots(data_root, [item[1] for item in populated], searched=True)
    if populated:
        populated.sort(key=lambda item: (-item[0], str(item[1]).lower()))
        best = populated[0][1]
        source = "legacy_install" if _same_path(best, install_root / "models") else "legacy_discovered"
        return best, source, discovered
    program = _program_model_root(install_root)
    if program is not None:
        return program, "default_program", discovered
    return default, "default_user_data", discovered


# Why the model folder of this start still has to be looked at: "" (settled), "waiting" (its disk has
# not answered), "missing" or "first" (nothing registered and the disks were never searched).
_UNSETTLED = ""


def model_root_state() -> str:
    return _UNSETTLED


def _remember_model_roots(data_root: Path, roots, *, searched: bool = False) -> None:
    from .local_models import model_locations
    if os.environ.get("TWOBYTEASR_TEST_ROOT"):
        return
    drives = [model_locations.drive_of(path) for path in _iter_local_drive_roots()] if searched else []
    model_locations.add(data_root, roots, drives=drives or (["-"] if searched else ()))


def _holds_models(folder: Path, install_root: Path) -> bool:
    try:
        return folder.is_dir() and (complete_model_count(folder, install_root) > 0
                                    or partial_model_count(folder, install_root) > 0)
    except OSError:
        return False


def search_model_locations(install_root: Path, data_root: Path, *, drives: list[Path] | None = None) -> list[Path]:
    """Look for model folders on ``drives`` (default: all local ones), a thread for each disk, and
    write what is there into the index. For a worker thread: a sleeping disk takes its time."""
    from .local_models import model_locations
    everything = drives is None
    if everything:
        drives = _iter_local_drive_roots()
    saved = _read_saved_dict_best_effort(data_root)
    raw = str(saved.get("model_root") or "").strip()
    by_drive: dict[str, list[Path]] = {}
    earlier = [Path(str(value)) for value in saved.get("discovered_model_roots", ()) if value]
    wanted = [*(root for root in earlier if not model_locations.away(root)),
              *_cross_drive_model_candidates(Path(raw).expanduser() if raw else None, drives)]
    for path in wanted:
        by_drive.setdefault(model_locations.drive_of(path), []).append(path)
    found: list[Path] = []

    def look(paths: list[Path]) -> None:
        found.extend(path for path in paths if _holds_models(path, install_root))

    threads = [threading.Thread(target=look, args=(paths,), name="find-models", daemon=True)
               for paths in by_drive.values()]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    ordered = [path for path in dict.fromkeys(wanted) if path in found]
    # A disk that is unplugged now keeps its place: its folders count again once it is back.
    known = model_locations.load(data_root)
    kept = [root for root in [*earlier, *known["roots"]] if model_locations.unreachable(root)]
    names = [model_locations.drive_of(path) for path in drives] or ["-"]
    if everything:
        # Asked for by the user: what is no longer there leaves the index.
        still = [root for root in known["roots"] if _holds_models(root, install_root)]
        model_locations.save(data_root, [*ordered, *still, *kept], known["drives"] | set(names))
    else:
        model_locations.add(data_root, [*ordered, *kept], drives=names)
    return ordered


def confirm_model_locations() -> dict:
    """What the start left open, on a worker thread once Home stands.

    Waits for the registered folder's disk; looks for the folder elsewhere only when it is really
    gone; searches the disks once when they never were, and later only a disk that is new.
    Returns ``{'state': 'here' | 'missing', 'changed': bool, 'notice': str, 'searched': [...]}``.
    """
    global _UNSETTLED
    from .local_models import model_locations
    paths = get_runtime_paths()
    install, data, root = paths.install_root, paths.user_data_root, paths.model_root
    was, changed, notice, searched = _UNSETTLED, False, "", []
    state, found = "here", []
    if not os.environ.get("TWOBYTEASR_TEST_ROOT") and not model_locations.load(data)["searched"]:
        # Before anything below marks the disks as searched: this one also reads the folders an older version registered.
        before = {model_locations.key(path) for path in discover_legacy_model_roots(install, data)}
        drives = _iter_local_drive_roots(check=False)
        found = search_model_locations(install, data, drives=drives)
        searched = [model_locations.drive_of(drive) for drive in drives]
        changed = any(model_locations.key(path) not in before for path in found)
    if was in ("waiting", "missing"):
        if not model_locations.away(root) and root.is_dir():
            changed = True                 # it was only slow: the model list read without it is read again
            model_locations.wait_for(root)
        else:
            # An unplugged disk is no reason to wake the others at every start: they were searched
            # before, and a disk that is new since then (the same one under another letter) is below.
            known = model_locations.load(data)
            drives = _iter_local_drive_roots(check=False)
            if known["searched"] and model_locations.away(root):
                drives = [drive for drive in drives if model_locations.drive_of(drive) not in known["drives"]]
            else:
                drives = None
            try:
                chosen, source = _recover_model_root(_read_persisted_payload(data) or {}, root, install, data,
                                                     drives=drives)
                os.environ.pop(MODEL_ROOT_ENV, None)
                set_model_root(chosen, source=source, install_root=install)
                ensure_runtime_directories(get_runtime_paths())
                changed, notice = True, consume_path_recovery_notice()
            except MissingModelRootError as error:
                state, notice = "missing", str(error)
    known = model_locations.load(data)
    if not os.environ.get("TWOBYTEASR_TEST_ROOT"):
        drives = _iter_local_drive_roots(check=False)
        fresh = drives if not known["searched"] else [
            drive for drive in drives if model_locations.drive_of(drive) not in known["drives"]]
        if fresh:
            before = {model_locations.key(path) for path in discover_legacy_model_roots(install, data)}
            newly = search_model_locations(install, data, drives=fresh)
            searched = [*searched, *(model_locations.drive_of(drive) for drive in fresh)]
            changed = changed or any(model_locations.key(path) not in before for path in newly)
            found = [*found, *newly]
        if was == "first" and found and not _holds_models(root, install):
            best = max(found, key=lambda path: complete_model_count(path, install))
            if complete_model_count(best, install) > 0:
                os.environ.pop(MODEL_ROOT_ENV, None)
                set_model_root(best, source="legacy_discovered", install_root=install)
                changed = True
    _UNSETTLED = "" if state == "here" else state
    return dict(state=state, changed=changed, notice=notice, searched=searched)


def _holds_no_files(folder: Path) -> bool:
    try:
        for _directory, _dirs, files in os.walk(folder):
            if files:
                return False
    except OSError:
        return False
    return True


def _program_model_root(install_root: Path) -> Path | None:
    """New Windows installs keep models beside the program (2026-10-14).

    Users pick the program folder in Setup (often another drive) or unpack
    Lite/Portable where they like; models then live on that drive and move
    with the folder instead of filling C:. Setup and the in-app updater never
    delete files added under the program folder later (see
    ``installer/2ByteASR-frozen.iss``). ``%LOCALAPPDATA%`` stays the default
    on macOS (the app bundle is no place for weights), in isolated test
    roots, for a dev build in ``<checkout>/dist`` (replaced on every daily
    swap) and when the program folder is not writable.
    """
    if os.name != "nt" or os.environ.get("TWOBYTEASR_TEST_ROOT"):
        return None
    root = Path(install_root)
    if root.parent.name.lower() == "dist" and (root.parent.parent / ".git").exists():
        return None
    candidate = root / "models"
    try:
        import tempfile
        # Actual write access, rather than guessing from the path or ACLs.
        # The folder itself is created by bootstrap once it is chosen.
        with tempfile.TemporaryFile(dir=candidate if candidate.is_dir() else root):
            pass
        return candidate.resolve()
    except OSError:
        return None


_AUTOMATIC_RUNTIME_SOURCES = ("default_program", "default_user_data", "legacy_user_data")


def _read_persisted_runtime_root(data_root: Path) -> tuple[Path, str] | None:
    """Registered runtime folder and how it was chosen."""
    try:
        payload = json.loads(_config_path(data_root).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, TypeError):
        return None
    if not isinstance(payload, dict) or not str(payload.get("runtime_root") or "").strip():
        return None
    path = Path(os.path.abspath(Path(str(payload["runtime_root"]).strip()).expanduser()))
    source = str(payload.get("runtime_root_source") or "persisted")
    # An automatic choice that was never filled (or whose program folder was
    # reinstalled elsewhere) is chosen again. A folder the user moved runtimes
    # to is kept even while its disk is away: falling back would download
    # ~5 GB per environment again onto another drive.
    if source in _AUTOMATIC_RUNTIME_SOURCES and not path.is_dir():
        return None
    if source in ("", "persisted") and not path.is_dir():
        old_install = str(payload.get("install_root") or "").strip()
        if old_install and _same_path(path, Path(old_install).expanduser() / RUNTIMES_FOLDER):
            return None
        if _same_path(path, data_root / RUNTIMES_FOLDER):
            return None
    return path, source


def _holds_runtimes(folder: Path) -> bool:
    try:
        return any((folder / name).exists() for name in _RUNTIME_MARKERS)
    except OSError:
        return False


def _program_runtime_root(install_root: Path) -> Path | None:
    """New Windows installs keep runtimes beside the program (2026-10-17).

    Like :func:`_program_model_root`, but for the packaged app only: a source
    checkout keeps its ``.venv-*`` and the user-data runtimes.
    """
    if os.name != "nt" or not getattr(sys, "frozen", False) or os.environ.get("TWOBYTEASR_TEST_ROOT"):
        return None
    root = Path(install_root)
    if root.parent.name.lower() == "dist" and (root.parent.parent / ".git").exists():
        return None
    candidate = root / RUNTIMES_FOLDER
    try:
        import tempfile
        with tempfile.TemporaryFile(dir=candidate if candidate.is_dir() else root):
            pass
        return candidate
    except OSError:
        return None


def _pick_runtime_root(install_root: Path, data_root: Path) -> tuple[Path, str]:
    """Runtime folder for ``data_root``: override, registered, existing, program, user data."""
    env = os.environ.get(RUNTIME_ROOT_ENV, "").strip()
    if env and _same_path(data_root, user_data_root()) and _inside_test_root(Path(env)):
        return Path(os.path.abspath(Path(env).expanduser())), "environment"
    persisted = _read_persisted_runtime_root(data_root)
    if persisted is not None and _inside_test_root(persisted[0]):
        return persisted
    program = _program_runtime_root(install_root)
    if program is not None and _holds_runtimes(program):
        return program, "default_program"
    legacy = data_root / RUNTIMES_FOLDER
    if _holds_runtimes(legacy):
        return legacy, "legacy_user_data"
    if program is not None:
        return program, "default_program"
    return legacy, "default_user_data"


def _inside_test_root(path: Path) -> bool:
    """Isolated runs never install into or clean a runtime folder outside their root."""
    boundary = os.environ.get("TWOBYTEASR_TEST_ROOT", "").strip()
    if not boundary:
        return True
    return Path(os.path.abspath(path)).is_relative_to(Path(os.path.abspath(boundary)))


def _same_path(first: Path, second: Path) -> bool:
    return os.path.normcase(os.path.abspath(first)) == os.path.normcase(os.path.abspath(second))


def managed_runtime_root(data_root: str | os.PathLike[str] | None = None) -> Path:
    """Folder holding uv, private Pythons, per-role environments, registry and download cache.

    The single source for every runtime path (registry, installers, cleanup,
    storage page). Decided once and persisted with the model root; see
    :func:`_pick_runtime_root` for the order.
    """
    data = Path(data_root) if data_root is not None else user_data_root()
    current = _CACHE
    if current is not None and current.runtime_root is not None and _same_path(data, current.user_data_root):
        return current.runtime_root
    install = current.install_root if current is not None else detect_install_root()
    key = (os.path.normcase(os.path.abspath(data)), os.path.normcase(str(install)),
           os.environ.get(RUNTIME_ROOT_ENV, ""), os.environ.get("TWOBYTEASR_TEST_ROOT", ""))
    if key not in _RUNTIME_ROOT_CACHE:
        _RUNTIME_ROOT_CACHE[key] = _pick_runtime_root(install, data)
    return _RUNTIME_ROOT_CACHE[key][0]


def _project_root(data_root: Path) -> Path:
    settings = data_root / "SubtitleStudioPreview" / "settings.json"
    try:
        payload = json.loads(settings.read_text(encoding="utf-8-sig"))
        custom = str(payload.get("project_root") or "").strip() if isinstance(payload, dict) else ""
        if custom:
            return Path(custom).expanduser()
    except FileNotFoundError:
        pass
    except (OSError, ValueError, TypeError) as exc:
        raise RuntimeError(f"无法读取工程库设置 {settings}：{exc}。原文件未被覆盖。") from exc
    return data_root / "Projects"


def build_runtime_paths(
    *,
    defer: bool = False,
    install_root: str | os.PathLike[str] | None = None,
    model_root: str | os.PathLike[str] | None = None,
    model_root_source: str | None = None,
    runtime_root: str | os.PathLike[str] | None = None,
    persist: bool = False,
) -> RuntimePaths:
    install = detect_install_root(install_root)
    data = user_data_root()
    chosen, source, discovered = _pick_model_root(
        install,
        data,
        override=model_root,
        override_source=model_root_source or "override",
        defer=defer,
    )
    if runtime_root is not None:
        runtimes, runtime_source = Path(os.path.abspath(Path(runtime_root).expanduser())), "override"
    else:
        runtimes, runtime_source = _pick_runtime_root(install, data)
    paths = RuntimePaths(
        install_root=install,
        user_data_root=data,
        model_root=chosen,
        cache_root=data / "cache",
        project_root=_project_root(data),
        config_root=data,
        log_root=data / "logs",
        renderer_asset_root=install / "renderer",
        temp_root=data / "tmp",
        model_root_source=source,
        discovered_model_roots=tuple(str(item) for item in discovered),
        runtime_root=runtimes,
        runtime_root_source=runtime_source,
    )
    if persist:
        persist_runtime_paths(paths)
    return paths


def persist_runtime_paths(paths: RuntimePaths) -> Path:
    destination = _config_path(paths.user_data_root)
    destination.parent.mkdir(parents=True, exist_ok=True)
    # An environment override is for this process only; keep what was registered.
    runtime = ((_read_persisted_runtime_root(paths.user_data_root) or (None, ""))
               if paths.runtime_root_source == "environment"
               else (paths.runtime_root, paths.runtime_root_source))
    from .local_models import model_locations
    discovered = list(paths.discovered_model_roots)
    if not os.environ.get("TWOBYTEASR_TEST_ROOT") and not model_locations.load(paths.user_data_root)["searched"]:
        # Folders an older version registered on disks this start did not ask: the first search
        # (after Home) reads them here and puts the ones that count into the index.
        earlier = _read_saved_dict_best_effort(paths.user_data_root).get("discovered_model_roots", ())
        discovered = list(dict.fromkeys([*discovered, *(str(value) for value in earlier if value)]))
    payload = {
        "schema_version": SCHEMA_VERSION,
        "install_root": str(paths.install_root),
        "user_data_root": str(paths.user_data_root),
        "model_root": str(paths.model_root),
        "model_root_source": paths.model_root_source,
        "cache_root": str(paths.cache_root),
        "project_root": str(paths.project_root),
        "config_root": str(paths.config_root),
        "log_root": str(paths.log_root),
        "renderer_asset_root": str(paths.renderer_asset_root),
        "temp_root": str(paths.temp_root),
        "discovered_model_roots": discovered,
    }
    if runtime[0] is not None:
        payload["runtime_root"] = str(runtime[0])
        payload["runtime_root_source"] = runtime[1]
    from .storage import kept_copy
    kept_copy.write_json(destination, payload)
    os.environ[MODEL_ROOT_ENV] = str(paths.model_root)
    return destination


def reset_runtime_paths() -> None:
    global _CACHE
    _CACHE = None
    _RUNTIME_ROOT_CACHE.clear()
    from .local_models import model_locations
    model_locations.forget_answers()
    _set_recovery_notice("")


def get_runtime_paths(*, refresh: bool = False) -> RuntimePaths:
    global _CACHE
    if _CACHE is None or refresh:
        _CACHE = build_runtime_paths()
    return _CACHE


def ensure_runtime_directories(paths: RuntimePaths) -> None:
    for directory in (
        paths.user_data_root,
        # A folder that is away is not made again: an empty one in its place would look like it.
        *(() if _UNSETTLED in ("waiting", "missing") else (paths.model_root,)),
        paths.cache_root,
        paths.project_root,
        paths.log_root,
        paths.temp_root,
    ):
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError:
            continue


def bootstrap_runtime_paths(
    *,
    install_root: str | os.PathLike[str] | None = None,
    persist: bool = True,
    defer: bool = False,
) -> RuntimePaths:
    """Resolve and optionally persist roots for this process. ``defer``: see :func:`_pick_model_root`."""

    global _CACHE, _UNSETTLED
    _UNSETTLED = ""
    paths = build_runtime_paths(install_root=install_root, persist=persist, defer=defer)
    _CACHE = paths
    os.environ.setdefault(MODEL_ROOT_ENV, str(paths.model_root))
    ensure_runtime_directories(paths)
    return paths


def set_model_root(
    path: str | os.PathLike[str],
    *,
    persist: bool = True,
    source: str = "user_selected",
    install_root: str | os.PathLike[str] | None = None,
) -> RuntimePaths:
    global _CACHE, _UNSETTLED
    resolved_install = (
        detect_install_root(install_root)
        if install_root is not None
        else (_CACHE.install_root if _CACHE is not None else detect_install_root())
    )
    if _CACHE is not None:
        _remember_model_roots(_CACHE.user_data_root, [_CACHE.model_root])     # its models stay in use
    paths = build_runtime_paths(
        install_root=resolved_install,
        model_root=path,
        model_root_source=source,
        persist=persist,
    )
    _CACHE = paths
    _UNSETTLED = ""            # chosen now, whatever the start had left open
    return paths


def recover_missing_model_root_to_default(
    *,
    install_root: str | os.PathLike[str] | None = None,
    persist: bool = True,
) -> RuntimePaths:
    """Switch from an unavailable model_root to the installation's default root."""
    install = detect_install_root(install_root)
    data = user_data_root()
    program = _program_model_root(install)
    if program is not None:
        chosen, source = program, "default_program"
    else:
        chosen, source = (data / "Models").resolve(), "default_user_data"
    paths = set_model_root(chosen, persist=persist, source=source, install_root=install)
    ensure_runtime_directories(paths)
    return paths


def backup_and_rebuild_runtime_paths(
    *,
    install_root: str | os.PathLike[str] | None = None,
    persist: bool = True,
) -> tuple[RuntimePaths, Path | None]:
    """Preserve a corrupt runtime_paths.json as a .bak file and rebuild cleanly."""
    data = user_data_root()
    config = _config_path(data)
    backup: Path | None = None
    if config.exists():
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        candidate = config.with_name(f"{config.name}.corrupt-{stamp}.bak")
        counter = 1
        while candidate.exists():
            candidate = config.with_name(f"{config.name}.corrupt-{stamp}-{counter}.bak")
            counter += 1
        config.replace(candidate)
        backup = candidate
        from .storage import kept_copy
        kept_copy.good_path(config).unlink(missing_ok=True)     # rebuilt, not brought back
    reset_runtime_paths()
    paths = bootstrap_runtime_paths(install_root=install_root, persist=persist)
    return paths, backup


def set_runtime_root(path: str | os.PathLike[str], *, source: str = "moved") -> RuntimePaths:
    """Register a new runtime folder (after its contents were moved there)."""
    global _CACHE
    from dataclasses import replace
    current = get_runtime_paths()
    paths = replace(current, runtime_root=Path(os.path.abspath(Path(path).expanduser())), runtime_root_source=source)
    persist_runtime_paths(paths)
    _RUNTIME_ROOT_CACHE.clear()
    _CACHE = paths
    return paths


def iter_model_dir_candidates(
    folder_name: str,
    *,
    install_root: Path | None = None,
) -> Iterable[Path]:
    """Yield existing locations for one model folder, preferred first."""

    name = _leaf_model_name(folder_name)
    seen: set[str] = set()
    paths = get_runtime_paths()
    if os.environ.get("TWOBYTEASR_TEST_ROOT"):
        from .local_models.model_associations import is_model_detached
        candidate = (paths.model_root / name).resolve()
        for parent in (paths.model_root, *(Path(p) for p in paths.discovered_model_roots)):
            path = parent / name
            candidate = scan_memo(("resolve", str(path)), path.resolve)
            key = os.path.normcase(str(candidate))
            if key not in seen and not is_model_detached(candidate):
                seen.add(key)
                yield candidate
        return
    install = Path(install_root) if install_root is not None else paths.install_root
    from .local_models import model_locations
    ordered = [
        *(root / name for root in model_locations.usable([paths.model_root], near=(install, paths.user_data_root))),
        install / "models" / name,
        install / name,
    ]
    for extra in discover_legacy_model_roots(install, paths.user_data_root):
        ordered.append(extra / name)
    for candidate in ordered:
        try:
            resolved = scan_memo(("resolve", str(candidate)), candidate.resolve)
        except OSError:
            continue
        key = os.path.normcase(str(resolved))
        from .local_models.model_associations import is_model_detached
        if is_model_detached(resolved):
            continue
        if key in seen:
            continue
        seen.add(key)
        yield resolved


def resolve_model_dir(folder_name: str, *, install_root: Path | None = None) -> Path:
    """Return the first existing directory for ``folder_name``, else MODEL_ROOT."""

    candidates = list(iter_model_dir_candidates(folder_name, install_root=install_root))
    specs = _load_lock_models(install_root or get_runtime_paths().install_root)
    required = next((spec.get('required_files', ()) for spec in specs.values()
                     if _leaf_model_name(spec.get('path', '')) == _leaf_model_name(folder_name)), ())
    for candidate in candidates:
        if model_files_present(candidate, required):
            return candidate
    found = next((p for p in candidates if p.is_dir()), None)
    if found is None and _UNSETTLED in ("waiting", "missing"):
        # Its disk is away or asleep: the registered folder stays the place for models, not the next one.
        return get_runtime_paths().model_root / _leaf_model_name(folder_name)
    return found or (candidates[0] if candidates else user_data_root() / 'Models' / _leaf_model_name(folder_name))


def source_and_packaged_roots() -> dict[str, str]:
    paths = get_runtime_paths()
    return {
        "frozen": str(bool(getattr(sys, "frozen", False))),
        "install_root": str(paths.install_root),
        "user_data_root": str(paths.user_data_root),
        "model_root": str(paths.model_root),
        "model_root_source": paths.model_root_source,
        "runtime_root": str(paths.managed_runtime_root),
        "runtime_root_source": paths.runtime_root_source,
        "project_root": str(paths.project_root),
        "config_root": str(paths.config_root),
        "cache_root": str(paths.cache_root),
    }


__all__ = [
    "APP_NAME",
    "CorruptRuntimePathsError",
    "MODEL_ROOT_ENV",
    "MissingModelRootError",
    "RuntimePaths",
    "RuntimePathsError",
    "backup_and_rebuild_runtime_paths",
    "bootstrap_runtime_paths",
    "build_runtime_paths",
    "confirm_model_locations",
    "model_root_state",
    "search_model_locations",
    "complete_model_count",
    "consume_path_recovery_notice",
    "detect_install_root",
    "discover_legacy_model_roots",
    "ensure_runtime_directories",
    "find_relocated_model_roots",
    "get_last_path_recovery_notice",
    "get_runtime_paths",
    "iter_model_dir_candidates",
    "managed_runtime_root",
    "model_folder_name",
    "partial_model_count",
    "persist_runtime_paths",
    "recover_missing_model_root_to_default",
    "reset_runtime_paths",
    "resolve_model_dir",
    "RUNTIME_ROOT_ENV",
    "scan_model_roots_deep",
    "set_model_root",
    "set_runtime_root",
    "source_and_packaged_roots",
    "user_data_root",
]
