"""Project-owned model storage inventory and management UI."""

from __future__ import annotations

import atexit
import hashlib
import json
import logging
import os
import shutil
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

import qtawesome as qta
from PySide6.QtCore import QCoreApplication, QObject, QPoint, QRectF, QSize, QThread, QTimer, QUrl, Qt, Signal
from PySide6.QtGui import QColor, QDesktopServices, QPainter, QPainterPath
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .model_registry import ModelHealth, scan_model_registry
from .storage_leftovers import RUNTIMES, size_text
from ..runtime_paths import get_runtime_paths
from ..design.candy_chrome_qss import build_candy_chrome_qss
from ..design.elided_label import ElidedLabel
from ..design.theme_manager import theme_key
from ..design.ui_theme import blend_hex, theme_definition
from ..design.ui_widgets import PillLabel

from ..i18n import bind_text

from ..i18n import tr
from ..design.typography import emphasized

_log = logging.getLogger(__name__)


def format_bytes(value: int) -> str:
    size = float(max(0, int(value)))
    units = ("B", "KiB", "MiB", "GiB", "TiB")
    for unit in units:
        if size < 1024 or unit == units[-1]:
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.2f} {unit}"
        size /= 1024
    return "0 B"


def directory_size(path: Path, *, max_files: int | None = None) -> int:
    if not path.is_dir():
        return 0
    total = 0
    from .model_removal import _link
    def failure(exc): raise exc
    for directory, dirs, files in os.walk(path, followlinks=False, onerror=failure):
        base = Path(directory)
        dirs[:] = [name for name in dirs if not _link(base / name)]
        for name in files:
            item = base / name
            if not _link(item): total += item.stat().st_size
    return total


def _environment_bytes(path: Path) -> int:
    """Exact size for tiny fixtures; skip walking a real Python environment."""

    try:
        children = list(path.iterdir())
    except OSError:
        return 0
    if any(
        child.is_dir() and child.name.lower() in {"lib", "scripts", "include", "bin"}
        for child in children
    ):
        return 0
    return directory_size(path)


def _owned_child(root: Path, candidate: Path, owner: str) -> bool:
    resolved_root = root.resolve()
    resolved_owner = (resolved_root / owner).resolve()
    resolved = candidate.resolve()
    return resolved_owner in resolved.parents and resolved != resolved_owner


@dataclass(frozen=True)
class StorageEntry:
    model_key: str
    key: str
    name: str
    role: str
    languages: tuple[str, ...]
    path: Path
    installed: bool
    expected_bytes: int
    actual_bytes: int
    environment_name: str
    environment_path: Path | None
    environment_bytes: int
    current: bool
    revision: str
    measurement_error: str = ''


@dataclass(frozen=True)
class ComponentStorageEntry:
    """An installed optional component (optional_components), listed after the models (2026-12-10)."""
    id: str
    title: str
    size_bytes: int
    summary: str = ''              # its row's plain line (draft A, 2026-12-10)
    path: Path | None = None       # 「⋯ → 打开文件夹」


def installed_components() -> list[ComponentStorageEntry]:
    """Registered components with files in their install folder; none (logged) when the registry is unreadable."""
    from . import optional_components
    try:
        found = optional_components.components()
        return [ComponentStorageEntry(key, found[key].title, size, found[key].summary,
                                      optional_components.install_dir(key))
                for key in optional_components.COMPONENT_IDS
                if key in found and (size := optional_components.installed_size(key)) > 0]
    except Exception as exc:  # a broken override file must not stop the models from being listed
        _log.warning('Optional components are not listed: %s', exc)
        return []


@dataclass(frozen=True)
class ScanFailed:
    """A scan that stopped on an error (or was told to stop): the window says 「统计未完成」."""
    reason: str


class _ScanSignals(QObject):
    done = Signal(int, object)


class _ScanThread:
    """A read-only scan on a background Python thread; ``done(token, payload)`` arrives in the
    window's thread and always comes, an error as ``ScanFailed``. ``stop`` asks it to end early
    between its steps. Kept in ``_LIVE_SCANS`` until it has ended; a window that closes only drops
    the result.

    Not a QThread: Qt ends the program when a running QThread is destroyed (seen 2026-12-10 when a
    window was deleted under its scan), and a scan can still be running when the program ends:
    one step (a folder walk in another module) cannot be cut short, and PySide destroys every
    QThread at exit whatever still refers to it (tried 2026-12-10). A daemon thread is left to the
    end of the process instead."""

    def __init__(self, token: int):
        self.token = token
        self.stop = threading.Event()
        self._signals = _ScanSignals()
        self.done = self._signals.done
        self._thread = threading.Thread(target=self._run, daemon=True, name='model-storage-scan')

    def start(self):
        self._thread.start()

    def isRunning(self) -> bool:
        return self._thread.is_alive()

    def isFinished(self) -> bool:
        return self._thread.ident is not None and not self._thread.is_alive()

    def wait(self, milliseconds: int | None = None) -> bool:
        if self._thread.ident is not None:
            self._thread.join(None if milliseconds is None else milliseconds / 1000)
        return not self._thread.is_alive()

    def scan(self, stopped):
        raise NotImplementedError

    def failed(self, exc: Exception):
        return ScanFailed(str(exc) or type(exc).__name__)

    def _run(self):
        try:
            payload = self.scan(self.stop.is_set)
        except Exception as exc:  # noqa: BLE001 - shown as 「统计未完成」 with the reason
            _log.warning('Storage scan stopped: %s', exc, exc_info=True)
            payload = self.failed(exc)
        try:
            self.done.emit(self.token, payload)
        except RuntimeError:            # the program is ending and Qt is gone: nobody waits for it
            pass


class _StorageScanThread(_ScanThread):
    def __init__(self, root: Path, models: tuple[object, ...], current: set[str], token: int = 0):
        super().__init__(token)
        self.root = root
        self.models = models
        self.current = current

    def scan(self, stopped):
        # MFA's conda env (2026-10-19) is walked once: its own row and the MFA model row's runtime column.
        from .model_runtime_cleanup import plan_mfa_runtime_removal
        runtime = plan_mfa_runtime_removal()
        return (scan_storage(self.root, self.models, self.current, mfa_runtime=runtime, stop=stopped), runtime,
                installed_components())


class _ActionThread(QThread):
    """One storage action off the GUI thread (removing ticked leftovers, a component or MFA's runtime,
    verifying a model's files); ``result`` is (its return value, '') or (None, the error)."""
    completed = Signal(object)

    def __init__(self, action, parent=None):
        super().__init__(parent)
        self.action = action

    def run(self):
        try:
            self.result = (self.action(), '')
        except Exception as exc:
            self.result = (None, str(exc))
        self.completed.emit(self.result)


_UNSCANNED = object()


def scan_storage(root: Path, models: Iterable[object], current_keys: set[str], *,
                 mfa_runtime: object = _UNSCANNED, stop=None) -> list[StorageEntry]:
    """``mfa_runtime``: an already made ``plan_mfa_runtime_removal()`` (None: not on disk).
    ``stop()`` true ends the scan between two models (InterruptedError)."""
    from ..recognition import mfa_aligner
    root = Path(root).resolve()
    registry = scan_model_registry(install_root=root, measure_size=False)
    entries: list[StorageEntry] = []
    environment_sizes: dict[Path, int] = {}
    mfa_keys = set(mfa_aligner.LANGUAGE_MODELS.values())
    models = tuple(models)
    if mfa_runtime is _UNSCANNED and any(getattr(model, "download_key", "") in mfa_keys for model in models):
        from .model_runtime_cleanup import plan_mfa_runtime_removal
        mfa_runtime = plan_mfa_runtime_removal()
    for model in models:
        if stop is not None and stop():
            raise InterruptedError('storage scan stopped')
        download_key = str(getattr(model, "download_key", "") or "")
        if not download_key:
            continue
        record = registry.record(download_key)
        env_name = ""
        path = root / "models" / "__invalid__"
        expected_bytes = 0
        actual_bytes = 0
        revision = ""
        installed = False
        measurement_error = ''
        if record is not None:
            path = record.installation_path
            expected_bytes = record.expected_bytes
            actual_bytes = record.size_bytes
            revision = record.version
            installed = record.health is ModelHealth.INSTALLED
            env_name = record.runtime_environment
        if not env_name:
            env_name = ".venv-moss" if download_key == "moss" else ".venv-main"
        env_path = (root / env_name).resolve() if env_name else None
        env_bytes = 0
        if download_key in mfa_keys:
            # Its own conda env under the runtime root, not a venv next to the program.
            env_name = mfa_aligner.RUNTIME_DIR_NAME
            env_path = getattr(mfa_runtime, "root", None) or mfa_aligner.runtime_prefix()
            env_bytes = getattr(mfa_runtime, "logical_bytes", 0) if getattr(mfa_runtime, "ready", False) else 0
        elif env_path and env_path.is_dir():
            if env_path not in environment_sizes:
                environment_sizes[env_path] = _environment_bytes(env_path)
            env_bytes = environment_sizes[env_path]
        if record and record.health is ModelHealth.UNREADABLE:
            measurement_error = str(tr('目录不可访问，统计未完成'))
        elif path.is_dir():
            try: actual_bytes = directory_size(path)
            except OSError as exc: measurement_error = str(exc)
        entries.append(StorageEntry(
            model_key=str(getattr(model, "key", download_key)),
            key=download_key,
            name=str(getattr(model, "name", download_key)),
            role=str(getattr(model, "role", "")),
            languages=tuple(getattr(model, "languages", ()) or ()),
            path=path,
            installed=installed,
            expected_bytes=expected_bytes,
            actual_bytes=actual_bytes,
            environment_name=env_name,
            environment_path=env_path,
            environment_bytes=env_bytes,
            current=str(getattr(model, "key", "")) in current_keys,
            revision=revision,
            measurement_error=measurement_error,
        ))
    return entries


def verify_model_files(root: Path, key: str, *, cancelled=lambda: False) -> tuple[bool, str]:
    if cancelled():
        return False, "校验已取消"
    try:
        lock = json.loads((Path(root) / "dependencies.lock.json").read_text(encoding="utf-8"))
        spec = lock["models"][key]
    except (OSError, ValueError, TypeError, KeyError):
        return False, "依赖清单中没有这个模型。"
    registry = scan_model_registry(install_root=Path(root))
    record = registry.record(str(key))
    path = record.installation_path if record is not None else (Path(root) / str(spec.get("path") or "")).resolve()
    missing = [name for name in spec.get("required_files") or () if not (path / name).is_file()]
    if missing:
        return False, "缺少关键文件：\n" + "\n".join(missing[:8])
    for relative, expected in (spec.get("sha256") or {}).items():
        if cancelled():
            return False, "校验已取消"
        file_path = path / relative
        if not file_path.is_file():
            return False, f"缺少校验文件：{relative}"
        digest = hashlib.sha256()
        try:
            with file_path.open("rb") as stream:
                for block in iter(lambda: stream.read(4 * 1024 * 1024), b""):
                    if cancelled():
                        return False, "校验已取消"
                    digest.update(block)
        except OSError as exc:
            return False, f"读取失败：{exc}"
        if digest.hexdigest().lower() != str(expected).lower():
            return False, f"SHA-256 不匹配：{relative}"
    return True, "关键文件与已有 SHA-256 校验均通过。"


def residual_files(root: Path) -> list[Path]:
    """Explicit downloader receipts only; checkout tmp is development data."""
    from .model_download_cache import scan_download_transactions
    return [path for transaction in scan_download_transactions(get_runtime_paths().model_root / '.downloads')
            for path in transaction.paths]


TAG_HEIGHT = 20          # the tags are pills: a fixed height and a radius of half of it
ROW_BAR_WIDTH = 150
SIZE_WIDTH = 78
BUTTON_HEIGHT = 30       # row buttons and the bottom row
CLEANUP_HEIGHT = 44


def _zoomed(widget, **sizes):
    """Logical sizes that follow the app's zoom (``app/ui_zoom``, imported here: the app layer sits above)."""
    from ..app.ui_zoom import set_size
    set_size(widget, **sizes)
    return widget


def _repolish(widget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def _folder(path) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


@dataclass(frozen=True)
class StorageUsage:
    """The three parts of the usage bar in 存储管理 (2026-12-10, draft A). Every folder counts once.

    models: the listed models' folders (a folder two cards share counts once) and the installed
      optional components.
    runtimes: the environments next to the program that the listed models use, MFA's runtime with
      its installer, and the managed runtimes the runtime scan keeps (in use, the rollback). An
      environment with a real Python inside is not walked (``_environment_bytes``) and adds nothing.
    leftovers: what 「清理用不到的文件」 can remove now (None while it is being looked for). An old
      runtime counts here and never also under runtimes.
    incomplete: something was not counted to the end (a model folder that could not be measured,
      the scan of the installed things, or one kind of old files): the big number says 「统计未完成」.
    """
    models: int
    runtimes: int
    leftovers: int | None
    incomplete: bool

    @property
    def total(self) -> int:
        return self.models + self.runtimes + (self.leftovers or 0)


def _on_disk(path: Path) -> bool:
    try:
        return Path(path).exists()
    except OSError:              # there, but not readable
        return True


def listed_entry(entry: StorageEntry) -> bool:
    """Installed, or something is really on disk that could not be measured (shown as 「统计未完成」,
    never with 卸载: it is not installed)."""
    return entry.installed or bool(entry.measurement_error and _on_disk(entry.path))


def storage_usage(entries, mfa_runtime, components, leftovers, *, failed: bool = False) -> StorageUsage:
    """``failed``: the scan of the installed things stopped on an error."""
    listed = [entry for entry in entries if listed_entry(entry)]
    models: dict[str, int] = {}
    for entry in listed:
        if not entry.measurement_error:
            models.setdefault(_folder(entry.path), int(entry.actual_bytes))
    runtimes: dict[str, int] = {}
    if mfa_runtime is not None and getattr(mfa_runtime, 'root', None) is not None:
        runtimes[_folder(mfa_runtime.root)] = int(getattr(mfa_runtime, 'total_bytes', 0) or 0)
    for entry in listed:
        if entry.environment_path is not None and entry.environment_bytes > 0:
            runtimes.setdefault(_folder(entry.environment_path), int(entry.environment_bytes))
    leftover_bytes = None
    if leftovers is not None:
        kept = leftovers[RUNTIMES].kept if RUNTIMES in leftovers else ()
        for plan in kept:
            if getattr(plan, 'removal', None) is not None:
                runtimes.setdefault(_folder(plan.root), int(plan.removal.logical_bytes))
        leftover_bytes = sum(item.size_bytes for item in leftovers.values())
    unfinished = (failed or any(entry.measurement_error for entry in listed) or
                  (leftovers is not None and any(item.error for item in leftovers.values())))
    return StorageUsage(sum(models.values()) + sum(int(item.size_bytes) for item in components),
                        sum(runtimes.values()), leftover_bytes, unfinished)


class _SegmentBar(QWidget):
    """A rounded bar painted in parts: the usage bar (three parts) or one row's share."""

    def __init__(self, height: int, parent=None):
        super().__init__(parent)
        self._values: list[int] = []
        self._colors: list[str] = []
        self._fraction: float | None = None
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        _zoomed(self, fixed_h=height)

    def set_values(self, values, colors) -> None:
        self._values = [max(0, int(value or 0)) for value in values]
        self._colors = list(colors)
        self._fraction = None
        self.update()

    def set_fraction(self, fraction: float, color: str) -> None:
        self._fraction = max(0.0, min(1.0, float(fraction)))
        self._values, self._colors = [], [color]
        self.update()

    def values(self) -> list[int]:
        return list(self._values)

    def fraction(self) -> float | None:
        return self._fraction

    def paintEvent(self, event):  # noqa: N802 - Qt override
        rect = QRectF(self.rect())
        radius = rect.height() / 2
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillPath(path, QColor(theme_definition(theme_key()).input_surface))
        painter.setClipPath(path)
        if self._fraction is not None:
            # A share too small to see still shows as a sliver.
            parts = [(max(self._fraction, .01), self._colors[0])] if self._fraction > 0 else []
        else:
            total = sum(self._values)
            parts = [(value / total, color) for value, color in zip(self._values, self._colors) if value] if total else []
        left = rect.left()
        for share, color in parts:
            width = rect.width() * share
            painter.fillRect(QRectF(left, rect.top(), width, rect.height()), QColor(color))
            left += width
        painter.end()


class _StorageRow(QFrame):
    """One installed thing (2026-12-10, draft A): icon, name and tag, one plain line, its share of the
    largest, its size, one button and 「⋯」 (校验文件, 打开文件夹)."""

    def __init__(self, *, kind: str, key: str, item, icon: str, name: str, tag: str, tone: str, line: str,
                 size: int | None, fraction: float, color: str, action: str, action_enabled: bool, action_tip: str,
                 on_action, menu_entries, tooltip: str, current: bool, parent=None):
        super().__init__(parent)
        from ..design.studio_theme import create_studio_menu
        self.kind, self.key, self.item, self.size, self.current = kind, key, item, size, current
        theme = theme_definition(theme_key())
        self.setObjectName('storageRow')
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 11, 16, 11)
        layout.setSpacing(12)
        self.icon = QLabel()
        self.icon.setObjectName('storageRowIcon')
        self.icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.icon.setPixmap(qta.icon(icon, color=theme.accent_text).pixmap(18, 18))
        _zoomed(self.icon, fixed_w=34, fixed_h=34)
        layout.addWidget(self.icon)
        column = QVBoxLayout()
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(1)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.name_label = ElidedLabel(name, mode=Qt.TextElideMode.ElideRight, minimum=60)
        self.name_label.setObjectName('storageModelName')
        top.addWidget(self.name_label)
        self.tag = PillLabel(tag, 'storageTag')
        self.tag.setProperty('tone', tone)
        self.tag.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        _zoomed(self.tag, fixed_h=TAG_HEIGHT)
        top.addWidget(self.tag)
        top.addStretch(1)
        column.addLayout(top)
        self.line_label = ElidedLabel(line, mode=Qt.TextElideMode.ElideRight, minimum=40)
        self.line_label.setObjectName('storageRowLine')
        column.addWidget(self.line_label)
        layout.addLayout(column, 1)
        self.bar = _SegmentBar(8)
        _zoomed(self.bar, fixed_w=ROW_BAR_WIDTH)
        self.bar.set_fraction(fraction, color)
        layout.addWidget(self.bar)
        self.size_label = QLabel(size_text(size) if size is not None else tr('统计未完成'))
        self.size_label.setObjectName('storageRowSize')
        self.size_label.setProperty('incomplete', size is None)
        self.size_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        _zoomed(self.size_label, fixed_w=SIZE_WIDTH)
        layout.addWidget(self.size_label)
        self.action = QPushButton(action)
        self.action.setObjectName('storageRowAction')
        _zoomed(self.action, fixed_w=66, fixed_h=BUTTON_HEIGHT)
        self.action.setEnabled(action_enabled)
        self.action.setToolTip(action_tip)
        if on_action is not None:
            self.action.clicked.connect(lambda _checked=False: on_action())
        layout.addWidget(self.action)
        self.more = QPushButton()
        self.more.setObjectName('storageMore')
        self.more.setIcon(qta.icon('fa5s.ellipsis-h', color=theme.text_secondary, color_disabled=theme.disabled))
        self.more.setIconSize(QSize(14, 14))
        self.more.setToolTip(tr('更多'))
        _zoomed(self.more, fixed_w=BUTTON_HEIGHT, fixed_h=BUTTON_HEIGHT)
        self.menu = create_studio_menu(self, theme_on_show=True)
        # Real window, 2026-12-10: an opaque menu window filled the corners outside its rounded border
        # square. See-through, without the system's square shadow, only the rounded card is painted.
        self.menu.setWindowFlags(self.menu.windowFlags() | Qt.WindowType.FramelessWindowHint
                                 | Qt.WindowType.NoDropShadowWindowHint)
        self.menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        for text, callback in menu_entries:
            self.menu.addAction(text).triggered.connect(lambda _checked=False, run=callback: run())
        self.more.setEnabled(bool(menu_entries))
        self.more.clicked.connect(self._open_menu)
        layout.addWidget(self.more)
        if tooltip:
            self.setToolTip(tooltip)

    def menu_position(self) -> QPoint:
        """Under 「⋯」, its right edge on the button's: the button sits at the window's right edge."""
        width = self.menu.width() if self.menu.isVisible() else self.menu.sizeHint().width()
        return self.more.mapToGlobal(QPoint(self.more.width() - width, self.more.height()))

    def _open_menu(self, _checked=False):
        self.menu.popup(self.menu_position())
        self.menu.move(self.menu_position())     # its theme is put on as it opens, which changes its width


class _LeftoverScanThread(_ScanThread):
    """Looks for what 「清理用不到的文件」 could remove (read-only); every kind comes back, a failed one
    with its error."""

    def __init__(self, root: Path, token: int):
        super().__init__(token)
        self.root = root

    def scan(self, stopped):
        from . import storage_leftovers
        return storage_leftovers.scan_all(self.root, stop=stopped)

    def failed(self, exc: Exception):
        from . import storage_leftovers
        return {kind: storage_leftovers.Leftovers(kind, error=str(exc) or type(exc).__name__)
                for kind in storage_leftovers.KINDS}


_LIVE_SCANS: set = set()   # a running scan stays here after its window is gone
SCAN_EXIT_WAIT_MS = 5000


def _start_scan(thread: _ScanThread) -> None:
    _reap_scans()
    _LIVE_SCANS.add(thread)
    thread.start()


def _reap_scans() -> None:
    for thread in [thread for thread in _LIVE_SCANS if thread.isFinished()]:
        _LIVE_SCANS.discard(thread)


@atexit.register
def _end_scans() -> None:
    """Ask every scan to stop and wait for them, at most ``SCAN_EXIT_WAIT_MS`` in all; one still
    in a step that cannot be cut short ends with the process (a daemon thread)."""
    threads = list(_LIVE_SCANS)
    for thread in threads:
        thread.stop.set()
    deadline = time.monotonic() + SCAN_EXIT_WAIT_MS / 1000
    for thread in threads:
        thread.wait(max(0, int((deadline - time.monotonic()) * 1000)))
    if any(thread.isRunning() for thread in threads):
        _log.info('A storage scan was still reading at exit; it ends with the process')


class ModelStorageDialog(QDialog):
    """存储管理 (draft A, chosen by the user on 2026-12-10).

    Top to bottom: what the window is for; one card with the space used, a bar in three parts
    (模型 / 运行环境 / 用不到的旧文件) and one cleanup button; the installed things, largest first,
    each with one button and 「⋯」; where the models are kept. The cleanup button replaces the three
    old buttons: their scans run in the background, their removals run unchanged after one checklist
    (``storage_cleanup_dialog``).
    """

    def __init__(
        self,
        root: Path,
        models: Iterable[object],
        current_keys: Callable[[], set[str]],
        download: Callable[[str, str], object],
        uninstall: Callable[[str], None],
        parent=None,
    ):
        super().__init__(parent)
        self.root = Path(root).resolve()
        self.models = tuple(models)
        self.current_keys = current_keys
        self.download_callback = download
        self.uninstall_callback = uninstall
        self._entries: list[StorageEntry] = []
        self._mfa_runtime = None  # model_runtime_cleanup.MfaRuntimePlan of the last scan
        self._components: list[ComponentStorageEntry] = []
        self._leftovers = None    # storage_leftovers.scan_all() of the last scan; None while looking
        self._scan_error = ''     # why the last scan of the installed things stopped
        self._leftover_scan: _LeftoverScanThread | None = None
        self._scan_token = 0
        self._rescan = False
        self._rows: list[_StorageRow] = []
        self.usage = StorageUsage(0, 0, None, False)
        self._scanner: _StorageScanThread | None = None
        self._action_worker: _ActionThread | None = None
        self._closed = False      # closed by the user: scan results are dropped, an action's result is still shown
        self._quitting = False    # the program is ending: an action's result is not shown any more
        self.setObjectName("modelStorageDialog")
        self.setModal(True)
        self._build()
        finished = getattr(parent, 'removal_finished', None)
        if finished is not None:            # the workshop uninstalls in the background
            finished.connect(self._workshop_removal_finished)
        app = QCoreApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self._wait_for_action)
        self.refresh()

    def _build(self):
        from ..app.candy_chrome import CandyChrome
        self.chrome = CandyChrome(self, '存储管理', 'fa5s.hdd', maximizable=False)
        self.chrome.mark.hide()
        self.chrome.title_bar.layout().setContentsMargins(26, 20, 18, 0)
        self.resize(*CandyChrome.outer_size(1040, 740))
        self.setMinimumSize(*CandyChrome.outer_size(840, 600))
        body = self.chrome.layout
        body.setContentsMargins(26, 0, 26, 22)
        body.setSpacing(0)
        subtitle = QLabel()
        subtitle.setObjectName('storageSubtitle')
        subtitle.setWordWrap(True)
        bind_text(subtitle, '看看模型占了多少空间。不用的可以卸载，以后要用再下载。')
        body.addWidget(subtitle)
        body.addSpacing(16)
        body.addWidget(self._build_usage())
        body.addSpacing(18)

        heading = QHBoxLayout()
        heading.setContentsMargins(2, 0, 2, 0)
        heading.setSpacing(12)
        self.list_heading = QLabel()
        self.list_heading.setObjectName('storageSectionTitle')
        self.list_heading.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        heading.addWidget(self.list_heading, 1)
        self.store_link = QPushButton()
        self.store_link.setObjectName('storageLink')
        self.store_link.setCursor(Qt.CursorShape.PointingHandCursor)
        bind_text(self.store_link, '去模型工坊下载更多 ›')
        self.store_link.clicked.connect(self.close)
        heading.addWidget(self.store_link)
        body.addLayout(heading)
        body.addSpacing(8)

        scroll = QScrollArea()
        scroll.setObjectName("storageScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        host = QWidget()
        host.setObjectName('storageHost')
        host_layout = QVBoxLayout(host)
        host_layout.setContentsMargins(0, 0, 0, 0)
        host_layout.setSpacing(0)
        self.list_card = QFrame()
        self.list_card.setObjectName('storageListCard')
        self.rows = QVBoxLayout(self.list_card)
        self.rows.setContentsMargins(0, 0, 0, 0)
        self.rows.setSpacing(0)
        host_layout.addWidget(self.list_card)
        self.empty_label = QLabel()
        self.empty_label.setObjectName('storageEmpty')
        self.empty_label.setWordWrap(True)
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        bind_text(self.empty_label, '还没有装任何模型。到模型工坊挑一个下载。')
        self.loading_label = QLabel()
        self.loading_label.setObjectName('storageEmpty')
        self.loading_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        bind_text(self.loading_label, '正在看模型占了多少空间…')
        for label in (self.empty_label, self.loading_label):
            _zoomed(label, min_h=120)
            label.hide()
            host_layout.addWidget(label)
        host_layout.addStretch(1)
        scroll.setWidget(host)
        body.addWidget(scroll, 1)
        body.addSpacing(14)

        bottom = QHBoxLayout()
        bottom.setContentsMargins(2, 0, 0, 0)
        bottom.setSpacing(8)
        where = QHBoxLayout()
        where.setSpacing(5)
        prefix = QLabel()
        prefix.setObjectName('storageRootPrefix')
        bind_text(prefix, '模型放在')
        where.addWidget(prefix)
        self.model_root_label = ElidedLabel(str(get_runtime_paths().model_root), mode=Qt.TextElideMode.ElideMiddle)
        self.model_root_label.setObjectName('storageRootPath')
        where.addWidget(self.model_root_label)
        bottom.addLayout(where)
        bottom.addStretch(1)
        self.change_root_button = QPushButton()
        self.change_root_button.setObjectName('storageOutline')
        bind_text(self.change_root_button, '换个位置')
        _zoomed(self.change_root_button, fixed_h=BUTTON_HEIGHT)
        self.change_root_button.clicked.connect(self._change_model_root)
        bottom.addWidget(self.change_root_button)
        self.scan_root_button = QPushButton()
        self.scan_root_button.setObjectName('storageGhost')
        bind_text(self.scan_root_button, '这里已经有模型？扫描一下')
        _zoomed(self.scan_root_button, fixed_h=BUTTON_HEIGHT)
        self.scan_root_button.clicked.connect(self._scan_existing_models)
        bottom.addWidget(self.scan_root_button)
        body.addLayout(bottom)
        self.setStyleSheet(build_storage_qss())

    def _build_usage(self) -> QFrame:
        theme = theme_definition(theme_key())
        card = QFrame()
        card.setObjectName('storageUsageCard')
        column = QVBoxLayout(card)
        column.setContentsMargins(20, 18, 20, 16)
        column.setSpacing(0)
        top = QHBoxLayout()
        top.setSpacing(0)
        self.used_label = QLabel('—')
        self.used_label.setObjectName('storageUsedValue')
        top.addWidget(self.used_label, 0, Qt.AlignmentFlag.AlignBottom)
        top.addSpacing(10)
        self.used_text = ElidedLabel(mode=Qt.TextElideMode.ElideRight, minimum=40)
        self.used_text.setObjectName('storageUsedText')
        bind_text(self.used_text, '已用 · 磁盘还剩')
        self.free_label = QLabel('—')
        self.free_label.setObjectName('storageFreeValue')
        for label in (self.used_text, self.free_label):
            label.setContentsMargins(0, 0, 0, 4)       # on the big number's baseline
        top.addWidget(self.used_text, 0, Qt.AlignmentFlag.AlignBottom)
        top.addSpacing(5)
        top.addWidget(self.free_label, 0, Qt.AlignmentFlag.AlignBottom)
        top.addStretch(1)
        top.addSpacing(12)
        self.cleanup_button = QPushButton()
        self.cleanup_button.setObjectName('storageCleanup')
        self.cleanup_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cleanup_button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.cleanup_button.setIcon(qta.icon('fa5s.broom', color=theme.text_on_accent, color_disabled=theme.text_muted))
        self.cleanup_button.setIconSize(QSize(18, 18))
        _zoomed(self.cleanup_button, fixed_h=CLEANUP_HEIGHT)
        self.cleanup_button.clicked.connect(self._clean_up)
        top.addWidget(self.cleanup_button, 0, Qt.AlignmentFlag.AlignVCenter)
        column.addLayout(top)
        column.addSpacing(12)
        self.usage_bar = _SegmentBar(14)
        column.addWidget(self.usage_bar)
        column.addSpacing(9)
        legend = QHBoxLayout()
        legend.setSpacing(22)
        self.legend_labels: dict[str, QLabel] = {}
        for key in ('models', 'runtimes', 'leftovers'):
            pair = QHBoxLayout()
            pair.setSpacing(6)
            dot = QLabel()
            dot.setObjectName('storageDot')
            dot.setProperty('tone', key)
            _zoomed(dot, fixed_w=10, fixed_h=10)
            label = QLabel()
            label.setObjectName('storageLegend')
            pair.addWidget(dot, 0, Qt.AlignmentFlag.AlignVCenter)
            pair.addWidget(label)
            legend.addLayout(pair)
            self.legend_labels[key] = label
        legend.addStretch(1)
        column.addLayout(legend)
        return card

    def content_frame(self) -> QWidget:
        """The rounded window inside the shadow margin."""
        return self.chrome.root

    def listed_rows(self) -> list[_StorageRow]:
        return list(self._rows)

    def _change_model_root(self) -> None:
        current = str(get_runtime_paths().model_root)
        chosen = QFileDialog.getExistingDirectory(self, tr('选择模型存储位置'), current)
        if not chosen:
            return
        # Same validated save as 应用设置 (2026-10-15): the folder is created and
        # tested for writing now, and is not switched while a download runs,
        # instead of failing later inside the download script.
        from .model_root_settings import save_model_download_root
        owner = self.parentWidget().window() if self.parentWidget() else None
        try:
            save_model_download_root(chosen, owner=owner)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr('无法使用这个位置'), str(exc))
            return
        # Re-selecting a location is the explicit restore operation for models
        # previously detached from this exact external directory.
        from .model_associations import restore_model_association
        from ..runtime_paths import model_folder_name
        lock = json.loads((self.root / 'dependencies.lock.json').read_text('utf-8-sig'))
        for spec in lock.get('models', {}).values():
            restore_model_association(Path(chosen) / model_folder_name(str(spec.get('path', ''))))
        self.model_root_label.setText(str(get_runtime_paths().model_root))
        self.refresh()

    def _scan_existing_models(self) -> None:
        from ..app.path_recovery_dialog import choose_discovered_model_root
        from .model_associations import restore_model_association
        from .model_root_settings import save_model_download_root
        from ..runtime_paths import model_folder_name

        chosen = choose_discovered_model_root(self, install_root=self.root)
        if chosen is None:
            return
        owner = self.parentWidget().window() if self.parentWidget() else None
        try:
            save_model_download_root(str(chosen), owner=owner)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, tr('无法使用这个位置'), str(exc))
            return
        try:
            lock = json.loads((self.root / 'dependencies.lock.json').read_text('utf-8-sig'))
            for spec in lock.get('models', {}).values():
                restore_model_association(Path(chosen) / model_folder_name(str(spec.get('path', ''))))
        except (OSError, ValueError, TypeError):
            pass
        self.model_root_label.setText(str(get_runtime_paths().model_root))
        self.refresh()

    def refresh(self):
        # Whatever is still on its way belongs to the old picture: the old files are looked for again
        # (the button does not offer what a cleanup may already have removed).
        self._scan_token += 1
        self._leftovers = None
        if self._leftover_scan is not None:   # its result would be dropped: let it stop reading too
            self._leftover_scan.stop.set()
            self._leftover_scan = None
        self._update_usage()
        self._update_cleanup_button()
        if self._scanner is not None and self._scanner.isRunning():
            self._rescan = True          # scan again once this one is in
            return
        self._rescan = False
        self._clear_rows()
        self.list_card.hide()
        self.empty_label.hide()
        self.loading_label.show()
        bind_text(self.list_heading, '已安装')
        scanner = _StorageScanThread(self.root, self.models, self.current_keys(), self._scan_token)
        scanner.done.connect(self._scan_completed)
        self._scanner = scanner
        _start_scan(scanner)

    def _workshop_removal_finished(self, _payload=None):
        if self.isVisible() and not self._closed:
            self.refresh()

    def _clear_rows(self):
        for row in self._rows:
            row.hide()
            self.rows.removeWidget(row)
            row.deleteLater()
        self._rows = []

    def _scan_completed(self, token: int, payload: object):
        QTimer.singleShot(0, _reap_scans)
        if self._scanner is None or token != self._scanner.token:
            return                       # a scan this window no longer waits for
        self._scanner = None
        if self._closed:
            return
        if self._rescan:
            self.refresh()
            return
        if isinstance(payload, ScanFailed):
            self._entries, self._mfa_runtime, self._components = [], None, []
            self._scan_error = payload.reason
        else:
            entries, self._mfa_runtime, self._components = payload
            self._entries = list(entries)
            self._scan_error = ''
        self._render_entries()
        thread = _LeftoverScanThread(self.root, self._scan_token)
        thread.done.connect(self._leftovers_found)
        self._leftover_scan = thread
        _start_scan(thread)

    def _leftovers_found(self, token: int, found: object):
        QTimer.singleShot(0, _reap_scans)
        if token != self._scan_token or self._closed:
            return
        self._leftover_scan = None
        self._leftovers = found
        self._update_usage()
        self._update_cleanup_button()

    def _stop_scans(self):
        for thread in (self._scanner, self._leftover_scan):
            if thread is not None:
                thread.stop.set()

    def reject(self):
        # The scans only read: they are told to stop and their results are dropped. A deletion is
        # never cut off: the window hides and closes once it has ended (its result is still shown).
        self._closed = True
        if getattr(self, "_verify_stop", None):
            self._verify_stop.set()
        self._stop_scans()
        if self._action_worker is not None and self._action_worker.isRunning():
            self.hide()
            return
        super().reject()

    def _result_host(self):
        """Where a result opens: this window, or the one below it when this one was closed meanwhile."""
        return self if self.isVisible() else self.parentWidget()

    def _run_action(self, action, callback):
        worker = _ActionThread(action, self)
        self._action_worker = worker
        self._update_cleanup_button()
        def completed():
            payload = worker.result
            self._action_worker = None
            if self._quitting:            # the program is ending: nobody is left to tell
                return
            self._update_cleanup_button()
            callback(payload)
            if self._closed: QDialog.reject(self)
        worker.finished.connect(completed)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _wait_for_action(self):
        """On quit: a deletion is never cut off, and Qt aborts the whole program when a running QThread
        is destroyed (the worker is this window's child, and closing the window only hid it): wait
        until the action has ended. Its result is not shown any more."""
        self._quitting = True
        if getattr(self, "_verify_stop", None):
            self._verify_stop.set()
        worker = self._action_worker
        if worker is not None and worker.isRunning():
            _log.info('Waiting for a storage action to end before the program does')
            worker.wait()

    def _tell_busy(self):
        QMessageBox.information(self, tr('任务正在运行'), tr('请等待模型推理、下载、安装或修复结束。'))

    def _storage_busy(self):
        node = self.parentWidget()
        while node is not None:
            if getattr(node, '_run_in_progress', False): return True
            worker = getattr(node, 'worker', None)
            if worker is not None and worker.isRunning(): return True
            for dialog in getattr(node, '_download_dialogs', ()):
                if dialog.process.state().value != 0: return True
            node = node.parentWidget()
        return False

    # ------------------------------------------------------------ the numbers and the cleanup button

    def _free_bytes(self) -> int | None:
        for path in (get_runtime_paths().model_root, self.root):
            try:
                return shutil.disk_usage(path).free
            except OSError:
                continue
        return None

    def _unfinished_reasons(self) -> list[str]:
        reasons = [str(tr('没能读出装了哪些模型：{error}', error=self._scan_error))] if self._scan_error else []
        reasons.extend(str(tr('{name}：{error}', name=entry.name, error=entry.measurement_error))
                       for entry in self._entries if listed_entry(entry) and entry.measurement_error)
        from .storage_cleanup_dialog import kind_title
        reasons.extend(str(tr('{name}：{error}', name=kind_title(item.kind), error=item.error))
                       for item in (self._leftovers or {}).values() if item.error)
        return reasons

    def _update_usage(self):
        theme = theme_definition(theme_key())
        self.usage = usage = storage_usage(self._entries, self._mfa_runtime, self._components, self._leftovers,
                                           failed=bool(self._scan_error))
        if usage.incomplete:
            self.used_label.setText(tr('统计未完成（已知 {size}）', size=size_text(usage.total)))
        else:
            self.used_label.setText(size_text(usage.total))
        reasons = self._unfinished_reasons()
        self.used_label.setToolTip(str(tr('没统计完的原因：')) + '\n' + '\n'.join(reasons) if reasons else '')
        if bool(self.used_label.property('incomplete')) != usage.incomplete:
            self.used_label.setProperty('incomplete', usage.incomplete)
            _repolish(self.used_label)
        free = self._free_bytes()
        self.free_label.setText(size_text(free) if free is not None else '—')
        self.usage_bar.set_values([usage.models, usage.runtimes, usage.leftovers or 0],
                                  [theme.accent, theme.role_colors.get('primary', theme.info), theme.warning])
        self.legend_labels['models'].setText(tr('模型 {size}', size=size_text(usage.models)))
        self.legend_labels['runtimes'].setText(tr('运行环境 {size}', size=size_text(usage.runtimes)))
        if usage.leftovers is None:
            self.legend_labels['leftovers'].setText(tr('用不到的旧文件 · 正在统计'))
        elif any(item.error for item in self._leftovers.values()):
            self.legend_labels['leftovers'].setText(tr('用不到的旧文件 {size} · 有一项没查完', size=size_text(usage.leftovers)))
        else:
            self.legend_labels['leftovers'].setText(tr('用不到的旧文件 {size}', size=size_text(usage.leftovers)))

    def _update_cleanup_button(self):
        found = self._leftovers
        button = self.cleanup_button
        if found is None:
            button.setText(tr('正在看有没有用不到的旧文件…'))
            button.setEnabled(False)
        elif any(item.offered for item in found.values()):
            button.setText(tr('清理用不到的文件 · 可腾出 {size}', size=size_text(self.usage.leftovers or 0)))
            button.setEnabled(self._action_worker is None)
        elif any(item.error for item in found.values()):
            # Nothing found, but not everything was looked at: never 「没有用不到的旧文件」.
            button.setText(tr('有一项没查完'))
            button.setEnabled(False)
        else:
            button.setText(tr('没有用不到的旧文件'))
            button.setEnabled(False)
        errors = [item.error for item in (found or {}).values() if item.error]
        button.setToolTip(tr('有一项没查完：{error}', error='；'.join(errors)) if errors else '')

    def _clean_up(self):
        if self._action_worker is not None or self._leftovers is None:
            return
        if self._storage_busy():
            self._tell_busy(); return
        from . import storage_cleanup_dialog
        from .storage_leftovers import KINDS, remove_ticked
        found = self._leftovers
        chosen = storage_cleanup_dialog.ask_cleanup(self, [found[kind] for kind in KINDS if kind in found])
        if not chosen:
            return
        if self._storage_busy():         # a task may have started while the list was open
            self._tell_busy(); return
        picked = [found[kind] for kind in KINDS if kind in chosen]
        self._run_action(lambda: remove_ticked(picked, install_root=self.root, busy=self._storage_busy),
                         self._cleanup_completed)

    def _cleanup_completed(self, payload):
        outcomes, error = payload
        from . import storage_cleanup_dialog
        # Also when the window was closed while it ran: what stayed and what failed must be seen.
        storage_cleanup_dialog.show_cleanup_summary(self._result_host(), outcomes or [], error)
        if not self._closed:
            self.refresh()

    # ------------------------------------------------------------ the list

    def _render_entries(self):
        self._clear_rows()
        self.loading_label.hide()
        theme = theme_definition(theme_key())
        specs = [self._model_spec(entry) for entry in self._entries if listed_entry(entry)]
        if self._mfa_runtime is not None:
            specs.append(self._mfa_spec(self._mfa_runtime))
        specs.extend(self._component_spec(component) for component in self._components)
        # Largest first; one in use goes first only among equal sizes. An unknown size goes last.
        specs.sort(key=lambda spec: (-(spec['size'] if spec['size'] is not None else -1), not spec['current']))
        largest = max((spec['size'] for spec in specs if spec['size']), default=0)
        for index, spec in enumerate(specs):
            fraction = (spec['size'] or 0) / largest if largest else 0.0
            color = spec.pop('color', theme.accent)
            row = _StorageRow(fraction=fraction, color=color, **spec)
            row.setProperty('first', index == 0)
            self.rows.addWidget(row)
            self._rows.append(row)
        self.list_card.setVisible(bool(specs))
        self.empty_label.setVisible(not specs)
        if self._scan_error:
            self.empty_label.setText(tr('统计未完成：没能读出装了哪些模型。关掉窗口再打开可以再试一次。'))
            self.empty_label.setToolTip(self._scan_error)
            self.list_heading.setText(tr('已安装 · 统计未完成'))
        else:
            self.empty_label.setText(tr('还没有装任何模型。到模型工坊挑一个下载。'))
            self.empty_label.setToolTip('')
            self.list_heading.setText(tr('已安装（{count}）· 按大小排', count=len(specs)))
        self._update_usage()
        self._update_cleanup_button()

    def _open_folder(self, path: Path) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _model_spec(self, entry: StorageEntry) -> dict:
        role = {'primary': tr('主力转写'), 'timeline': tr('字幕时间轴'), 'review': tr('文字复核')}.get(entry.role, entry.role)
        current = entry.current
        if not entry.installed:
            # Something is on disk but it is not an installed model: no size, no 卸载 here.
            return dict(
                kind='model', key=entry.model_key, item=entry, icon='fa5s.database', name=entry.name,
                tag=tr('没装好'), tone='idle', line=role, size=None, current=current,
                action=tr('卸载'), action_enabled=False,
                action_tip=tr('这个模型没装好，这里不能卸载。到模型工坊重新下载或修复。'), on_action=None,
                menu_entries=[(tr('校验文件'), lambda item=entry: self._verify(item)),
                              (tr('打开文件夹'), lambda path=entry.path: self._open_folder(path))],
                tooltip=str(tr('统计未完成：{error}\n{path}', error=entry.measurement_error, path=entry.path)))
        expected = size_text(entry.expected_bytes) if entry.expected_bytes else tr('以仓库实际文件为准')
        actual = tr('统计未完成') if entry.measurement_error else (size_text(entry.actual_bytes) if entry.actual_bytes else '—')
        runtime = (f'{entry.environment_name} · {size_text(entry.environment_bytes)}' if entry.environment_bytes
                   else entry.environment_name)
        return dict(
            kind='model', key=entry.model_key, item=entry, icon='fa5s.database', name=entry.name,
            tag=tr('正在使用') if current else tr('没在用'), tone='use' if current else 'idle', line=role,
            size=None if entry.measurement_error else entry.actual_bytes, current=current,
            action=tr('使用中') if current else tr('卸载'), action_enabled=not current,
            action_tip=tr('正在用这个模型。要卸载，先到模型工坊给它的角色换一个模型。') if current else '',
            on_action=None if current else (lambda item=entry: self._uninstall(item)),
            menu_entries=[(tr('校验文件'), lambda item=entry: self._verify(item)),
                          (tr('打开文件夹'), lambda path=entry.path: self._open_folder(path))],
            tooltip=str(tr('预计下载 {expected}    模型文件 {actual}    运行环境 {runtime}\n{value3}',
                           expected=expected, actual=actual, runtime=runtime, value3=entry.path)))

    def _mfa_spec(self, plan) -> dict:
        """MFA's conda env (2026-10-19): no uv registry entry, so it is a row of its own with its own delete rules."""
        theme = theme_definition(theme_key())
        current = "mfa_aligner" in self.current_keys()
        removable = not plan.protected_reason and bool(plan.removals)
        if current:
            action_tip = tr('字幕时间轴正在用 MFA（实验）。请先在模型工坊为字幕时间轴选择其他模型，再删除它的运行环境。')
        else:
            action_tip = tr(plan.protected_reason) if plan.protected_reason else ''
        from .model_runtime_cleanup import mfa_installer
        tool = mfa_installer(plan)
        return dict(
            kind='mfa', key='mfa_runtime', item=plan, icon='fa5s.cubes', name=tr('MFA 运行环境（实验）'),
            tag=tr('正在使用') if current else (tr('没在用') if plan.ready else tr('没装完')),
            tone='use' if current else 'idle',
            line=tr(plan.protected_reason) if plan.protected_reason else tr('字幕时间轴 · MFA（实验）专用的运行环境'),
            size=plan.total_bytes, current=current, color=theme.role_colors.get('primary', theme.info),
            action=tr('使用中') if current else tr('卸载'), action_enabled=removable and not current, action_tip=action_tip,
            on_action=None if current or not removable else (lambda item=plan: self._delete_mfa_runtime(item)),
            menu_entries=[(tr('打开文件夹'), lambda path=plan.root: self._open_folder(path))] if plan.root.is_dir() else [],
            tooltip=str(tr('运行环境 {size}（{count} 个文件）    安装工具 {tool}\n{path}',
                           size=size_text(plan.logical_bytes), count=f"{plan.files:,}",
                           tool=size_text(tool.logical_bytes) if tool else "—", path=str(plan.root))))

    def _component_spec(self, component: ComponentStorageEntry) -> dict:
        folder = component.path
        return dict(
            kind='component', key=component.id, item=component, icon='fa5s.puzzle-piece', name=tr(component.title),
            tag=tr('扩展组件'), tone='ext', line=tr(component.summary) if component.summary else '',
            size=component.size_bytes, current=False,
            action=tr('卸载'), action_enabled=True, action_tip='',
            on_action=lambda item=component: self._remove_component(item),
            menu_entries=[(tr('打开文件夹'), lambda path=folder: self._open_folder(path))]
            if folder is not None and folder.is_dir() else [],
            tooltip=str(folder or ''))

    def _remove_component(self, component: ComponentStorageEntry):
        if self._action_worker is not None:
            return
        from .optional_components_ui import confirm_removal
        if not confirm_removal(self, component.title, component.size_bytes):
            return
        from . import optional_components

        def remove():
            """(bytes freed, '') or (None, ComponentError.code); the error's own message goes to the log."""
            try:
                return optional_components.remove(component.id), ''
            except optional_components.ComponentError as exc:
                _log.warning('Optional component %s was not removed (%s): %s', component.id, exc.code, exc)
                return None, exc.code
        self._run_action(remove, self._component_removed)

    def _component_removed(self, payload):
        result, error = payload
        code = result[1] if result else ''
        if error:                                         # not a ComponentError, e.g. an unreadable registry
            _log.warning('Optional component removal failed: %s', error)
            code = 'unknown'
        if code:
            from . import removal_prompts
            from .optional_components_ui import failure_text
            removal_prompts.ask(self._result_host(), removal_prompts.failure_notice(
                tr('卸载扩展组件'), tr('卸载失败'), failure_text(code, removal=True)))
        if not self._closed:
            self.refresh()

    def _delete_mfa_runtime(self, plan):
        if self._action_worker is not None:
            return
        if self._storage_busy():
            self._tell_busy(); return
        if "mfa_aligner" in self.current_keys():
            QMessageBox.information(self, tr('正在使用这个运行环境'),
                                    tr('字幕时间轴正在用 MFA（实验）。请先在模型工坊为字幕时间轴选择其他模型，再删除它的运行环境。'))
            return
        from . import removal_prompts
        if removal_prompts.ask(self, removal_prompts.mfa_runtime_question(plan)).choice != 'confirm':
            return
        from .model_runtime_cleanup import remove_mfa_runtime
        self._run_action(lambda: [remove_mfa_runtime(plan, busy=self._storage_busy)], self._runtime_removed)

    def _runtime_removed(self, payload):
        """What deleting MFA's runtime did: what went, what stayed, what failed (``removal_prompts``)."""
        results, error = payload
        from . import removal_prompts
        if error:
            words = removal_prompts.failure_notice(tr('卸载运行环境'), tr('MFA 运行环境没有卸载'), error)
        else:
            words = removal_prompts.runtime_result(results)
        removal_prompts.ask(self._result_host(), words)
        if not self._closed:
            self.refresh()

    def _verify(self, entry: StorageEntry):
        if self._action_worker is not None:
            return
        stop = self._verify_stop = threading.Event()
        self._run_action(lambda: verify_model_files(self.root, entry.key, cancelled=stop.is_set), self._verified)

    def _verified(self, payload):
        if self._closed:
            return
        result, error = payload
        ok, message = (False, error) if error else result
        box = QMessageBox.information if ok else QMessageBox.warning
        box(self, tr('校验通过') if ok else tr('校验失败'), message)
        self.refresh()

    def _uninstall(self, entry: StorageEntry):
        # The button of a model in use is off; this guard keeps it so when reached any other way.
        if entry.current or entry.model_key in self.current_keys():
            QMessageBox.information(self, tr('正在使用这个模型'), tr('请先为当前角色选择另一个模型，再卸载。'))
            return
        self.uninstall_callback(entry.model_key)
        self.refresh()


def _height(content: int) -> str:
    """A style sheet height wins over setFixedHeight, and the theme gives every QPushButton a
    min-height: so the buttons' heights are said here too (the content box, without borders)."""
    return f'min-height: {content}px; max-height: {content}px;'


@emphasized
def build_storage_qss() -> str:
    t = theme_definition(theme_key())
    root = 'QDialog#modelStorageDialog'
    accent_low = blend_hex(t.accent, '#000000', .22)
    danger_edge = blend_hex(t.danger, t.surface_elevated, .62)
    runtime = t.role_colors.get('primary', t.info)
    return build_candy_chrome_qss(root, t) + f"""
{root} QLabel {{ color: {t.text}; background: transparent; }}
{root} QLabel#candyTitle {{ font-size: 23px; font-weight: 800; }}
{root} QLabel#storageSubtitle {{ color: {t.text_muted}; font-size: 13px; }}
{root} QFrame#storageUsageCard, {root} QFrame#storageListCard {{
    background: {t.surface_elevated}; border: 1px solid {t.border}; border-radius: 16px; }}
{root} QLabel#storageUsedValue {{ font-size: 26px; font-weight: 800; }}
{root} QLabel#storageUsedValue[incomplete="true"] {{ font-size: 18px; }}
{root} QLabel#storageUsedText {{ color: {t.text_secondary}; font-size: 14px; }}
{root} QLabel#storageFreeValue {{ font-size: 14px; font-weight: 800; }}
{root} QLabel#storageLegend, {root} QLabel#storageRootPrefix {{ color: {t.text_secondary}; font-size: 13px; }}
{root} QLabel#storageDot {{ border-radius: 5px; }}
{root} QLabel#storageDot[tone="models"] {{ background: {t.accent}; }}
{root} QLabel#storageDot[tone="runtimes"] {{ background: {runtime}; }}
{root} QLabel#storageDot[tone="leftovers"] {{ background: {t.warning}; }}
{root} QPushButton#storageCleanup {{
    background: {t.accent}; color: {t.text_on_accent}; border: 1px solid {t.accent}; border-bottom: 4px solid {accent_low};
    border-radius: 14px; padding: 0 22px; font-size: 16px; font-weight: 800;
    {_height(CLEANUP_HEIGHT - 5)} }}
{root} QPushButton#storageCleanup:hover {{ background: {t.accent_hover}; border-color: {t.accent_hover}; border-bottom-color: {accent_low}; }}
{root} QPushButton#storageCleanup:pressed {{ background: {t.accent_pressed}; border-bottom-width: 2px; padding-top: 2px; }}
{root} QPushButton#storageCleanup:disabled {{
    background: {t.panel}; color: {t.text_muted}; border: 1px solid {t.border}; border-bottom: 4px solid {t.border}; }}
{root} QLabel#storageSectionTitle {{ font-size: 15px; font-weight: 800; }}
{root} QPushButton#storageLink {{ background: transparent; border: 0; color: {t.accent_text}; font-size: 13px;
    font-weight: 800; padding: 0 2px; min-height: 0; }}
{root} QPushButton#storageLink:hover {{ color: {t.text}; }}
{root} QFrame#storageRow {{ background: transparent; border: 0; border-top: 1px solid {t.border}; border-radius: 0; }}
{root} QFrame#storageRow[first="true"] {{ border-top: 0; }}
{root} QLabel#storageRowIcon {{ background: {t.accent_soft}; border-radius: 11px; }}
{root} QLabel#storageModelName {{ font-size: 15px; font-weight: 800; }}
{root} QLabel#storageRowLine {{ color: {t.text_muted}; font-size: 13px; }}
{root} QLabel#storageTag {{ border-radius: {TAG_HEIGHT // 2}px; padding: 0 9px; font-size: 12px; font-weight: 800; }}
{root} QLabel#storageTag[tone="use"] {{ background: {t.accent_soft}; color: {t.accent_text}; }}
{root} QLabel#storageTag[tone="idle"] {{ background: {t.warning_soft}; color: {t.warning}; }}
{root} QLabel#storageTag[tone="ext"] {{ background: {t.info_soft}; color: {t.info}; }}
{root} QLabel#storageRowSize {{ font-size: 16px; font-weight: 800; }}
{root} QLabel#storageRowSize[incomplete="true"] {{ color: {t.text_muted}; font-size: 13px; font-weight: 500; }}
{root} QPushButton#storageRowAction {{ background: transparent; color: {t.danger}; border: 1px solid {danger_edge};
    border-radius: 10px; padding: 0; font-size: 13px; font-weight: 800; {_height(BUTTON_HEIGHT - 2)} }}
{root} QPushButton#storageRowAction:hover {{ background: {t.danger_soft}; border-color: {t.danger}; }}
{root} QPushButton#storageRowAction:disabled {{ background: transparent; color: {t.disabled}; border-color: {t.border}; }}
{root} QPushButton#storageMore {{ background: transparent; border: 0; border-radius: 10px; padding: 0; {_height(BUTTON_HEIGHT)} }}
{root} QPushButton#storageMore:hover {{ background: {t.input_surface}; }}
{root} QLabel#storageRootPath {{ font-size: 13px; font-weight: 800; }}
{root} QPushButton#storageOutline {{ background: {t.surface_elevated}; color: {t.text}; border: 1px solid {t.border_strong};
    border-radius: 10px; padding: 0 12px; font-size: 13px; font-weight: 800; {_height(BUTTON_HEIGHT - 2)} }}
{root} QPushButton#storageOutline:hover {{ border-color: {t.accent}; }}
{root} QPushButton#storageGhost {{ background: transparent; color: {t.text_secondary}; border: 0; border-radius: 10px;
    padding: 0 8px; font-size: 13px; font-weight: 800; {_height(BUTTON_HEIGHT)} }}
{root} QPushButton#storageGhost:hover {{ color: {t.text}; background: {t.input_surface}; }}
{root} QLabel#storageEmpty {{ color: {t.text_muted}; font-size: 14px; }}
{root} QScrollArea#storageScroll, {root} QWidget#storageHost, {root} QWidget#qt_scrollarea_viewport {{
    background: transparent; border: 0; }}
{root} QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0 0 0 2px; }}
{root} QScrollBar::handle:vertical {{ background: {t.border_strong}; min-height: 24px; border-radius: 4px; }}
{root} QScrollBar::add-line:vertical, {root} QScrollBar::sub-line:vertical {{ height: 0; }}
{root} QScrollBar::add-page:vertical, {root} QScrollBar::sub-page:vertical {{ background: transparent; }}
"""


_STORAGE_QSS = build_storage_qss()
