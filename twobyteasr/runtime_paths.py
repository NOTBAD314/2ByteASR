"""Stable application roots shared by source and packaged launches.

INSTALL_ROOT is the program location and may be read-only. Mutable data lives
under USER_DATA_ROOT (%LOCALAPPDATA%\\2ByteASR). MODEL_ROOT is discovered once
and persisted so ``python -m twobyteasr`` and ``2ByteASR.exe`` see the same
installed models. Existing multi-gigabyte model trees are registered in place;
they are never copied by default.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable


APP_NAME = "2ByteASR"
RUNTIME_PATHS_FILENAME = "runtime_paths.json"
SCHEMA_VERSION = 1
MODEL_ROOT_ENV = "2BYTEASR_MODEL_ROOT"
INSTALL_ROOT_ENV = "2BYTEASR_INSTALL_ROOT"
USER_DATA_ENV = "2BYTEASR_USER_DATA_ROOT"

_CACHE: "RuntimePaths | None" = None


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

    def to_dict(self) -> dict[str, str]:
        payload = {key: str(value) for key, value in asdict(self).items()}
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
        if required and all((folder / item).is_file() for item in required):
            count += 1
    return count


def discover_legacy_model_roots(install_root: Path, data_root: Path) -> list[Path]:
    """Candidate directories that already hold downloaded models.

    Order is preference, not search exclusivity. Callers pick the best
    populated root and persist it. Nothing is copied.
    """

    candidates: list[Path] = []

    def add(path: Path) -> None:
        try:
            resolved = path.expanduser().resolve()
        except OSError:
            return
        if resolved not in candidates:
            candidates.append(resolved)

    env = os.environ.get(MODEL_ROOT_ENV, "").strip()
    if env:
        add(Path(env))
    if os.environ.get('TWOBYTEASR_TEST_ROOT'):
        if not candidates:
            add(data_root / 'Models')
        return candidates
    add(data_root / "Models")
    add(data_root / "models")
    add(install_root / "models")
    # Packaged ``dist\\2ByteASR`` sitting inside a source checkout.
    add(install_root.parent.parent / "models")
    add(install_root.parent / "models")
    home = Path.home()
    add(home / "Desktop" / "2ByteASR" / "models")
    add(home / "Documents" / "2ByteASR" / "models")
    configured = _read_persisted_model_root(data_root)
    if configured is not None:
        add(configured)
    return candidates


def _read_persisted_model_root(data_root: Path) -> Path | None:
    path = _config_path(data_root)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None
    if not isinstance(payload, dict):
        return None
    value = str(payload.get("model_root") or "").strip()
    if not value:
        return None
    candidate = Path(value).expanduser()
    return candidate if candidate.is_dir() else None


def _pick_model_root(
    install_root: Path,
    data_root: Path,
    *,
    override: str | os.PathLike[str] | None = None,
) -> tuple[Path, str, tuple[Path, ...]]:
    discovered = tuple(discover_legacy_model_roots(install_root, data_root))
    if override is not None:
        chosen = Path(override).expanduser().resolve()
        return chosen, "override", discovered
    env = os.environ.get(MODEL_ROOT_ENV, "").strip()
    if env:
        return Path(env).expanduser().resolve(), "environment", discovered
    persisted = _read_persisted_model_root(data_root)
    if persisted is not None and persisted.is_dir():
        return persisted.resolve(), "persisted", discovered

    default = (data_root / "Models").resolve()
    scored: list[tuple[int, Path]] = []
    for candidate in discovered:
        if not candidate.is_dir():
            continue
        scored.append((complete_model_count(candidate, install_root), candidate))
    populated = [item for item in scored if item[0] > 0]
    if populated:
        populated.sort(key=lambda item: (-item[0], str(item[1]).lower()))
        best = populated[0][1]
        source = "legacy_install" if best == (install_root / "models").resolve() else "legacy_discovered"
        return best, source, discovered
    return default, "default_user_data", discovered


def _project_root(data_root: Path) -> Path:
    settings = data_root / "SubtitleStudioPreview" / "settings.json"
    try:
        payload = json.loads(settings.read_text(encoding="utf-8"))
        custom = str(payload.get("project_root") or "").strip() if isinstance(payload, dict) else ""
        if custom:
            return Path(custom).expanduser()
    except (OSError, ValueError, TypeError):
        pass
    return data_root / "Projects"


def build_runtime_paths(
    *,
    install_root: str | os.PathLike[str] | None = None,
    model_root: str | os.PathLike[str] | None = None,
    persist: bool = False,
) -> RuntimePaths:
    install = detect_install_root(install_root)
    data = user_data_root()
    chosen, source, discovered = _pick_model_root(install, data, override=model_root)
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
    )
    if persist:
        persist_runtime_paths(paths)
    return paths


def persist_runtime_paths(paths: RuntimePaths) -> Path:
    destination = _config_path(paths.user_data_root)
    destination.parent.mkdir(parents=True, exist_ok=True)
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
        "discovered_model_roots": list(paths.discovered_model_roots),
    }
    destination.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.environ[MODEL_ROOT_ENV] = str(paths.model_root)
    return destination


def reset_runtime_paths() -> None:
    global _CACHE
    _CACHE = None


def get_runtime_paths(*, refresh: bool = False) -> RuntimePaths:
    global _CACHE
    if _CACHE is None or refresh:
        _CACHE = build_runtime_paths()
    return _CACHE


def bootstrap_runtime_paths(
    *,
    install_root: str | os.PathLike[str] | None = None,
    persist: bool = True,
) -> RuntimePaths:
    """Resolve and optionally persist roots for this process."""

    global _CACHE
    paths = build_runtime_paths(install_root=install_root, persist=persist)
    _CACHE = paths
    os.environ.setdefault(MODEL_ROOT_ENV, str(paths.model_root))
    for directory in (
        paths.user_data_root,
        paths.model_root,
        paths.cache_root,
        paths.project_root,
        paths.log_root,
        paths.temp_root,
    ):
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError:
            continue
    return paths


def set_model_root(path: str | os.PathLike[str], *, persist: bool = True) -> RuntimePaths:
    global _CACHE
    current = get_runtime_paths()
    paths = build_runtime_paths(
        install_root=current.install_root,
        model_root=path,
        persist=persist,
    )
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
        yield (paths.model_root / name).resolve()
        return
    install = Path(install_root) if install_root is not None else paths.install_root
    ordered = [
        paths.model_root / name,
        install / "models" / name,
        install / name,
    ]
    for extra in discover_legacy_model_roots(install, paths.user_data_root):
        ordered.append(extra / name)
    for candidate in ordered:
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        key = os.path.normcase(str(resolved))
        if key in seen:
            continue
        seen.add(key)
        yield resolved


def resolve_model_dir(folder_name: str, *, install_root: Path | None = None) -> Path:
    """Return the first existing directory for ``folder_name``, else MODEL_ROOT."""

    first = None
    for candidate in iter_model_dir_candidates(folder_name, install_root=install_root):
        if first is None:
            first = candidate
        if candidate.is_dir():
            return candidate
    return first if first is not None else get_runtime_paths().model_root / _leaf_model_name(folder_name)


def source_and_packaged_roots() -> dict[str, str]:
    paths = get_runtime_paths()
    return {
        "frozen": str(bool(getattr(sys, "frozen", False))),
        "install_root": str(paths.install_root),
        "user_data_root": str(paths.user_data_root),
        "model_root": str(paths.model_root),
        "model_root_source": paths.model_root_source,
        "project_root": str(paths.project_root),
        "config_root": str(paths.config_root),
        "cache_root": str(paths.cache_root),
    }


__all__ = [
    "APP_NAME",
    "MODEL_ROOT_ENV",
    "RuntimePaths",
    "bootstrap_runtime_paths",
    "build_runtime_paths",
    "complete_model_count",
    "detect_install_root",
    "discover_legacy_model_roots",
    "get_runtime_paths",
    "iter_model_dir_candidates",
    "model_folder_name",
    "persist_runtime_paths",
    "reset_runtime_paths",
    "resolve_model_dir",
    "set_model_root",
    "source_and_packaged_roots",
    "user_data_root",
]
