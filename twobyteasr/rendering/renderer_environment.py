"""Locate shipped renderer sources and share lockfile-matched npm dependencies."""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
import uuid
from functools import lru_cache
from pathlib import Path

from ..runtime_paths import detect_install_root, user_data_root
from .platform_browser import bundled_browser, dependency_root, system_browser

# Hex digits in cache folder names. With the full 64 of a SHA-256, twice, the renderer's Chrome sat about 300
# characters deep and Windows would not start it; 16 digits keep it near 220 even for a 20-letter user name.
_NAME_DIGITS = 16


def shipped_renderer():
    return detect_install_root() / "renderer"


def cli_path(root):
    return root / "node_modules" / ".bin" / ("remotion.cmd" if os.name == "nt" else "remotion")


def dependencies_ready(root):
    modules = root / "node_modules"
    return cli_path(root).is_file() and all((modules / name / "package.json").is_file()
            for name in ("remotion", "@remotion/renderer", "@remotion/bundler", "@remotion/cli", "gsap"))


def _browser_ready(root):
    return bundled_browser(dependency_root(root)).is_file() or system_browser().is_file()


@lru_cache(maxsize=8)
def _lock_digest(lock, stamp):
    return hashlib.sha256(lock.read_bytes()).hexdigest()


def _cache_dir(source):
    lock = source / "package-lock.json"
    return user_data_root() / "renderer-runtime" / _lock_digest(lock, lock.stat().st_mtime_ns)[:_NAME_DIGITS]


@lru_cache(maxsize=8)
def _source_version(source):
    # A daily may update JS or fonts without changing the npm lock.
    digest = hashlib.sha256()
    for directory, children, files in os.walk(source):
        children[:] = sorted(d for d in children if d not in {"node_modules", ".git", ".cache"})
        for name in sorted(files):
            path = Path(directory) / name
            digest.update(path.relative_to(source).as_posix().encode())
            with path.open("rb") as handle:
                for block in iter(lambda: handle.read(1024 * 1024), b""):
                    digest.update(block)
    return digest.hexdigest()


def _publish(staged, target):
    try:
        staged.rename(target)
    except OSError:
        if not target.is_dir():
            raise


def _dependencies(cache):
    pointer = cache / "current-dependencies"
    if pointer.is_file():
        name = pointer.read_text(encoding="ascii").strip()
        if name.startswith("dependencies-") and len(name) == 45 and all(
                c in "0123456789abcdef" for c in name[13:]):
            return cache / name
    return cache / "dependencies"


def _runtime_view(source, cache, deps):
    target = cache / (_source_version(source)[:_NAME_DIGITS] + "-" + deps.name)
    if target.is_dir():
        return target
    with tempfile.TemporaryDirectory(dir=cache) as temp:
        staged = Path(temp) / "renderer"
        shutil.copytree(source, staged, ignore=shutil.ignore_patterns("node_modules", ".git", ".cache"))
        modules = deps / "node_modules"
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(modules), str(staged / "node_modules"))
        else:
            (staged / "node_modules").symlink_to(modules, target_is_directory=True)
        _publish(staged, target)
    return target


def renderer_root():
    source = shipped_renderer()
    if dependencies_ready(source) and _browser_ready(source):
        return source
    if (source / "package-lock.json").is_file():
        cache = _cache_dir(source)
        deps = _dependencies(cache)
        if dependencies_ready(deps):
            return _runtime_view(source, cache, deps)
    return source


def install_renderer():
    from .advanced_renderer import AdvancedRendererBackend
    from ..system.processes import renderer_child_environment, renderer_node_command

    backend = AdvancedRendererBackend()
    if backend.status().available:
        return str(backend.root)
    source = shipped_renderer()
    cache = _cache_dir(source)
    cache.mkdir(parents=True, exist_ok=True)
    node = Path(renderer_node_command(source)[0])
    env = renderer_child_environment()
    env["PATH"] = str(node.parent) + os.pathsep + env.get("PATH", "")
    npm_js = node.parent / "node_modules/npm/bin/npm-cli.js"
    if not npm_js.is_file() and shutil.which("npm", path=env["PATH"]):
        npm_js = Path(shutil.which("npm", path=env["PATH"])).parent / "node_modules/npm/bin/npm-cli.js"
    npm = [str(node), str(npm_js)] if npm_js.is_file() else [
        shutil.which("npm.cmd" if os.name == "nt" else "npm", path=env["PATH"]) or "npm"]

    def run(command, cwd):
        result = subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True,
                                encoding="utf-8", errors="replace", timeout=600,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if result.returncode:
            raise RuntimeError(f"{cwd}\n{(result.stderr or result.stdout)[-3000:]}")

    deps = _dependencies(cache)
    if not dependencies_ready(deps):
        if deps.exists():
            deps = cache / ("dependencies-" + uuid.uuid4().hex)
        with tempfile.TemporaryDirectory(dir=cache) as temp:
            staged = Path(temp) / "dependencies"
            staged.mkdir()
            for name in ("package.json", "package-lock.json"):
                shutil.copy2(source / name, staged / name)
            if dependencies_ready(source):
                shutil.copytree(source / "node_modules", staged / "node_modules", symlinks=True)
            else:
                run([*npm, "ci", "--no-audit", "--no-fund"], staged)
            if not dependencies_ready(staged):
                raise RuntimeError(f"Remotion 依赖不完整：{staged}")
            if not _browser_ready(staged):
                run([str(cli_path(staged)), "browser", "ensure"], staged)
            _publish(staged, deps)
            if deps.name != "dependencies":
                pointer = Path(temp) / "current-dependencies"
                pointer.write_text(deps.name, encoding="ascii")
                pointer.replace(cache / "current-dependencies")
    root = renderer_root()
    if not _browser_ready(root):
        run([str(cli_path(root)), "browser", "ensure"], root)
    backend = AdvancedRendererBackend()
    status = backend.status()
    if not status.available:
        raise RuntimeError(f"{backend.root}\n{status.reason}")
    return str(backend.root)
