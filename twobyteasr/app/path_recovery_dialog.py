"""Interactive startup recovery and cross-drive model folder discovery dialogs."""

from __future__ import annotations

import os
import subprocess
import tempfile
import threading
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from ..i18n import tr
from ..runtime_paths import (
    CorruptRuntimePathsError,
    MissingModelRootError,
    RuntimePaths,
    RuntimePathsError,
    backup_and_rebuild_runtime_paths,
    bootstrap_runtime_paths,
    ensure_runtime_directories,
    find_relocated_model_roots,
    partial_model_count,
    recover_missing_model_root_to_default,
    reset_runtime_paths,
    scan_model_roots_deep,
    search_model_locations,
    set_model_root,
    user_data_root,
)


def _reveal_in_explorer(target: Path) -> None:
    path = Path(target)
    try:
        if os.name == "nt":
            if path.exists() and path.is_file():
                subprocess.Popen(["explorer", f"/select,{path}"])
                return
            folder = path if path.is_dir() else path.parent
            if folder.exists():
                os.startfile(str(folder))
                return
        folder = path if path.is_dir() else path.parent
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
    except Exception:
        pass


def _dialog_stylesheet() -> str:
    surface = "#1e222a"
    panel = "#252a34"
    border = "#3a4150"
    text = "#f3f5f8"
    muted = "#aeb6c4"
    accent = "#4f8cff"
    accent_hover = "#639aff"
    danger = "#e05d5d"
    try:
        from ..design.theme_manager import theme_key
        from ..design.ui_theme import theme_definition

        theme = theme_definition(theme_key())
        surface = theme.surface
        panel = theme.panel
        border = theme.border
        text = theme.text
        muted = theme.muted
        accent = theme.accent
        accent_hover = theme.accent_hover
        danger = theme.danger
    except Exception:
        pass
    return f"""
QDialog {{
    background-color: {surface};
    color: {text};
}}
QFrame#infoCard {{
    background-color: {panel};
    border: 1px solid {border};
    border-radius: 10px;
}}
QLabel#headingLabel {{
    font-size: 16px;
    font-weight: 700;
    color: {text};
}}
QLabel#leadLabel {{
    font-size: 13px;
    color: {text};
}}
QLabel#mutedLabel, QLabel#scanStatusLabel {{
    font-size: 12px;
    color: {muted};
}}
QLabel#errorDetailLabel {{
    font-size: 12px;
    color: {danger};
}}
QLineEdit {{
    background-color: {surface};
    color: {text};
    border: 1px solid {border};
    border-radius: 6px;
    padding: 6px 8px;
}}
QListWidget {{
    background-color: {surface};
    color: {text};
    border: 1px solid {border};
    border-radius: 8px;
    padding: 4px;
}}
QListWidget::item {{
    padding: 8px 10px;
    border-radius: 6px;
}}
QListWidget::item:selected {{
    background-color: {accent};
    color: #ffffff;
}}
QPushButton {{
    background-color: {panel};
    color: {text};
    border: 1px solid {border};
    border-radius: 7px;
    padding: 7px 14px;
    font-weight: 600;
}}
QPushButton:hover {{
    border-color: {accent};
}}
QPushButton:disabled {{
    color: {muted};
}}
QPushButton#primaryButton {{
    background-color: {accent};
    border-color: {accent};
    color: #ffffff;
}}
QPushButton#primaryButton:hover {{
    background-color: {accent_hover};
    border-color: {accent_hover};
}}
"""


_LEFT_RUNNING: list[QThread] = []


class _DeepScanThread(QThread):
    progress_text = Signal(str)
    scan_finished = Signal(list)

    def __init__(self, install_root: Path, data_root: Path, parent=None) -> None:
        super().__init__(parent)
        self.install_root = Path(install_root)
        self.data_root = Path(data_root)
        self._stop = threading.Event()

    def request_stop(self) -> None:
        self._stop.set()

    def run(self) -> None:
        rows = scan_model_roots_deep(
            self.install_root,
            self.data_root,
            max_depth=3,
            cancel=self._stop.is_set,
            progress=lambda text: self.progress_text.emit(str(text)),
        )
        self.scan_finished.emit([(str(path), complete, partial) for path, complete, partial in rows])


class _KnownPlacesThread(QThread):
    """The usual places on every disk. A sleeping disk takes seconds: never on the window's thread."""

    def __init__(self, install_root: Path, data_root: Path, parent=None) -> None:
        super().__init__(parent)
        self.install_root, self.data_root = Path(install_root), Path(data_root)
        self.rows: list[tuple[Path, int, int]] = []

    def run(self) -> None:
        try:
            search_model_locations(self.install_root, self.data_root)
            self.rows = [(path, count, partial_model_count(path, self.install_root))
                         for path, count in find_relocated_model_roots(self.install_root, self.data_root, drives=[])]
        except OSError:
            self.rows = []


def _format_candidate_row(path: Path, complete: int, partial: int = 0) -> str:
    if complete > 0 and partial > complete:
        badge = f"[{complete} 完整 / {partial - complete} 未完成]"
    elif complete > 0:
        badge = f"[已发现 {complete} 个完整模型]"
    else:
        badge = f"[发现 {partial} 个部分文件]"
    return f"{badge}  {path}"


def _probe_writable_dir(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryFile(dir=folder) as handle:
        handle.write(b"2byteasr-probe")
        handle.flush()


class PathRecoveryDialog(QDialog):
    """Top-most recovery dialog when runtime_paths.json is corrupt or missing its drive."""

    def __init__(self, error: RuntimePathsError, *, install_root: Path, parent=None) -> None:
        super().__init__(parent)
        self.error = error
        self.install_root = Path(install_root)
        self.recovered_paths: RuntimePaths | None = None
        self._scan_thread: _DeepScanThread | None = None

        self.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.WindowTitleHint
            | Qt.WindowType.WindowCloseButtonHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setModal(True)
        self.setMinimumWidth(700)
        self.setStyleSheet(_dialog_stylesheet())

        is_corrupt = isinstance(error, CorruptRuntimePathsError)
        self.setWindowTitle(tr("2ByteASR 路径登记恢复") if is_corrupt else tr("2ByteASR 模型目录恢复"))

        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 20, 22, 18)
        outer.setSpacing(14)

        heading = QLabel(
            tr("路径登记文件已损坏，无法自动读取")
            if is_corrupt
            else tr("原模型目录当前不可用，请选择恢复方式")
        )
        heading.setObjectName("headingLabel")
        outer.addWidget(heading)

        lead = QLabel(
            tr(
                "你可以一键备份损坏文件并重建路径登记，无需手动查找删除隐藏文件。"
                if is_corrupt
                else "为避免误将几十 GB 模型重下到系统盘，程序已暂停自动切换。你已下载的模型不会被删除。"
            )
        )
        lead.setObjectName("leadLabel")
        lead.setWordWrap(True)
        outer.addWidget(lead)

        card = QFrame(self)
        card.setObjectName("infoCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(14, 12, 14, 12)
        card_layout.setSpacing(8)

        cfg_label = QLabel(tr("路径登记文件（runtime_paths.json）"))
        cfg_label.setObjectName("mutedLabel")
        card_layout.addWidget(cfg_label)

        cfg_row = QHBoxLayout()
        self.config_path_edit = QLineEdit(str(error.config_path))
        self.config_path_edit.setObjectName("configPathEdit")
        self.config_path_edit.setReadOnly(True)
        self.config_path_edit.setCursorPosition(0)
        self.config_path_edit.setToolTip(str(error.config_path))
        cfg_row.addWidget(self.config_path_edit, 1)

        self.open_config_button = QPushButton(tr("打开所在文件夹"))
        self.open_config_button.setObjectName("openConfigFolderButton")
        self.open_config_button.clicked.connect(lambda: _reveal_in_explorer(error.config_path))
        cfg_row.addWidget(self.open_config_button)
        card_layout.addLayout(cfg_row)

        if error.registered_model_root is not None:
            missing_label = QLabel(tr("不可用的原模型目录"))
            missing_label.setObjectName("mutedLabel")
            card_layout.addWidget(missing_label)

            self.missing_path_edit = QLineEdit(str(error.registered_model_root))
            self.missing_path_edit.setObjectName("missingPathEdit")
            self.missing_path_edit.setReadOnly(True)
            self.missing_path_edit.setCursorPosition(0)
            self.missing_path_edit.setToolTip(str(error.registered_model_root))
            card_layout.addWidget(self.missing_path_edit)

        if is_corrupt:
            detail = QLabel(str(error))
            detail.setObjectName("errorDetailLabel")
            detail.setWordWrap(True)
            card_layout.addWidget(detail)

        outer.addWidget(card)

        if not is_corrupt:
            list_header = QHBoxLayout()
            list_title = QLabel(tr("本机已发现的模型目录"))
            list_title.setObjectName("leadLabel")
            list_header.addWidget(list_title, 1)

            self.scan_button = QPushButton(tr("扫描磁盘查找模型"))
            self.scan_button.setObjectName("scanDrivesButton")
            self.scan_button.clicked.connect(self._toggle_scan)
            list_header.addWidget(self.scan_button)
            outer.addLayout(list_header)

            self.candidate_list = QListWidget(self)
            self.candidate_list.setObjectName("candidateList")
            self.candidate_list.setMinimumHeight(140)
            self.candidate_list.setWordWrap(True)
            self.candidate_list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
            self.candidate_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.candidate_list.itemDoubleClicked.connect(lambda _item: self._use_selected_candidate())
            self.candidate_list.itemSelectionChanged.connect(self._sync_selection_state)
            outer.addWidget(self.candidate_list)

            self.scan_status_label = QLabel(tr("可点击「扫描磁盘查找模型」自动搜索各磁盘，或手动选择模型所在目录。"))
            self.scan_status_label.setObjectName("scanStatusLabel")
            self.scan_status_label.setWordWrap(True)
            outer.addWidget(self.scan_status_label)

            self._seed_initial_candidates()

            actions = QHBoxLayout()
            self.use_selected_button = QPushButton(tr("使用所选目录"))
            self.use_selected_button.setObjectName("primaryButton")
            self.use_selected_button.clicked.connect(self._use_selected_candidate)
            actions.addWidget(self.use_selected_button)

            self.browse_button = QPushButton(tr("手动选择目录…"))
            self.browse_button.setObjectName("browseDirButton")
            self.browse_button.clicked.connect(self._browse_directory)
            actions.addWidget(self.browse_button)

            self.fallback_button = QPushButton(tr("改用默认目录启动"))
            self.fallback_button.setObjectName("fallbackDefaultButton")
            self.fallback_button.clicked.connect(self._fallback_to_default)
            actions.addWidget(self.fallback_button)

            self.recheck_button = QPushButton(tr("重新检查"))
            self.recheck_button.setObjectName("recheckButton")
            self.recheck_button.clicked.connect(self._recheck_registered)
            actions.addWidget(self.recheck_button)

            actions.addStretch(1)
            self.quit_button = QPushButton(tr("退出"))
            self.quit_button.setObjectName("quitButton")
            self.quit_button.clicked.connect(self.reject)
            actions.addWidget(self.quit_button)
            outer.addLayout(actions)
            self._sync_selection_state()
        else:
            actions = QHBoxLayout()
            actions.addStretch(1)
            self.backup_rebuild_button = QPushButton(tr("备份原文件并自动重建"))
            self.backup_rebuild_button.setObjectName("primaryButton")
            self.backup_rebuild_button.clicked.connect(self._backup_and_rebuild)
            actions.addWidget(self.backup_rebuild_button)

            self.quit_button = QPushButton(tr("退出"))
            self.quit_button.setObjectName("quitButton")
            self.quit_button.clicked.connect(self.reject)
            actions.addWidget(self.quit_button)
            outer.addLayout(actions)

    def _seed_initial_candidates(self) -> None:
        rows: list[tuple[Path, int, int]] = []
        seen: set[str] = set()
        for path, count in self.error.discovered_candidates:
            key = os.path.normcase(str(path))
            if key not in seen:
                seen.add(key)
                rows.append((path, count, partial_model_count(path, self.install_root)))
        if not rows:
            for path, count in find_relocated_model_roots(
                self.install_root,
                user_data_root(),
                missing_root=self.error.registered_model_root,
            ):
                key = os.path.normcase(str(path))
                if key not in seen:
                    seen.add(key)
                    rows.append((path, count, partial_model_count(path, self.install_root)))
        self._populate_candidates(rows)

    def _populate_candidates(self, rows: list[tuple[Path, int, int]]) -> None:
        self.candidate_list.clear()
        for path, complete, partial in rows:
            item = QListWidgetItem(_format_candidate_row(path, complete, partial))
            item.setData(Qt.ItemDataRole.UserRole, str(path))
            item.setToolTip(str(path))
            self.candidate_list.addItem(item)
        if self.candidate_list.count() > 0:
            self.candidate_list.setCurrentRow(0)
            self.scan_status_label.setText(tr("找到 {count} 个候选目录，双击或点击「使用所选目录」即可恢复。").format(count=self.candidate_list.count()))
        self._sync_selection_state()

    def _sync_selection_state(self) -> None:
        if hasattr(self, "use_selected_button"):
            self.use_selected_button.setEnabled(self.candidate_list.currentItem() is not None)

    def _toggle_scan(self) -> None:
        if self._scan_thread is not None and self._scan_thread.isRunning():
            self._scan_thread.request_stop()
            self.scan_button.setEnabled(False)
            self.scan_status_label.setText(tr("正在停止扫描…"))
            return
        self.scan_button.setText(tr("停止扫描"))
        self.scan_status_label.setText(tr("正在扫描本机磁盘查找模型目录…"))
        thread = _DeepScanThread(self.install_root, user_data_root(), self)
        thread.progress_text.connect(self._on_scan_progress)
        thread.scan_finished.connect(self._on_scan_finished)
        self._scan_thread = thread
        thread.start()

    def _on_scan_progress(self, path_text: str) -> None:
        self.scan_status_label.setText(tr("正在扫描：{path}").format(path=path_text))

    def _on_scan_finished(self, raw_rows: list) -> None:
        self.scan_button.setEnabled(True)
        self.scan_button.setText(tr("扫描磁盘查找模型"))
        rows = [(Path(path), int(complete), int(partial)) for path, complete, partial in raw_rows]
        self._populate_candidates(rows)
        if not rows:
            self.scan_status_label.setText(
                tr("未在其他位置发现完整或部分模型。你可以插回原磁盘后点「重新检查」，手动选择目录，或改用默认目录启动。")
            )

    def _apply_chosen_directory(self, folder: Path) -> None:
        try:
            _probe_writable_dir(folder)
            paths = set_model_root(folder, persist=True, source="user_selected", install_root=self.install_root)
            ensure_runtime_directories(paths)
            self.recovered_paths = paths
        except Exception as exc:
            QMessageBox.warning(self, tr("无法使用该目录"), str(exc))
            return
        self.accept()

    def _use_selected_candidate(self) -> None:
        item = self.candidate_list.currentItem()
        if item is None:
            return
        chosen = item.data(Qt.ItemDataRole.UserRole)
        if chosen:
            self._apply_chosen_directory(Path(str(chosen)))

    def _browse_directory(self) -> None:
        start_dir = str(self.install_root)
        chosen = QFileDialog.getExistingDirectory(self, tr("选择模型目录"), start_dir)
        if chosen:
            self._apply_chosen_directory(Path(chosen))

    def _fallback_to_default(self) -> None:
        try:
            self.recovered_paths = recover_missing_model_root_to_default(
                install_root=self.install_root,
                persist=True,
            )
        except Exception as exc:
            QMessageBox.warning(self, tr("切换默认目录失败"), str(exc))
            return
        self.accept()

    def _recheck_registered(self) -> None:
        target = self.error.registered_model_root
        if target is not None and not target.is_dir():
            QMessageBox.information(
                self,
                tr("仍未检测到目录"),
                tr("目录仍不可用：{path}\n\n请确认磁盘已连接，或选择其他目录。").format(path=target),
            )
            return
        try:
            reset_runtime_paths()
            self.recovered_paths = bootstrap_runtime_paths(install_root=self.install_root, persist=True)
        except Exception as exc:
            QMessageBox.warning(self, tr("检查失败"), str(exc))
            return
        self.accept()

    def _backup_and_rebuild(self) -> None:
        try:
            paths, backup = backup_and_rebuild_runtime_paths(
                install_root=self.install_root,
                persist=True,
            )
            self.recovered_paths = paths
            if backup is not None:
                QMessageBox.information(
                    self,
                    tr("已重建路径登记"),
                    tr("原文件已备份至：\n{backup}\n\n软件将继续正常启动。").format(backup=backup),
                )
        except Exception as exc:
            QMessageBox.warning(self, tr("重建失败"), str(exc))
            return
        self.accept()

    def _stop_scan_thread(self) -> None:
        if self._scan_thread is not None and self._scan_thread.isRunning():
            self._scan_thread.request_stop()
            self._scan_thread.wait(2000)

    def accept(self) -> None:
        self._stop_scan_thread()
        super().accept()

    def reject(self) -> None:
        self._stop_scan_thread()
        super().reject()

    def closeEvent(self, event) -> None:
        self._stop_scan_thread()
        super().closeEvent(event)


def recover_runtime_paths_interactively(
    error: RuntimePathsError,
    *,
    install_root: Path,
) -> RuntimePaths | None:
    """Present the top-most recovery dialog and return resolved RuntimePaths or None."""
    dialog = PathRecoveryDialog(error, install_root=Path(install_root))
    dialog.show()
    dialog.raise_()
    dialog.activateWindow()
    if dialog.exec() == QDialog.DialogCode.Accepted:
        return dialog.recovered_paths
    return None


class ModelRootScanDialog(QDialog):
    """Reusable dialog to find existing model folders across drives."""

    def __init__(self, parent=None, *, install_root: Path) -> None:
        super().__init__(parent)
        self.install_root = Path(install_root)
        self.selected_path: Path | None = None
        self._seed_thread: _KnownPlacesThread | None = None
        self._scan_thread: _DeepScanThread | None = None

        self.setWindowTitle(tr("自动查找本机模型目录"))
        self.setModal(True)
        self.setMinimumWidth(660)
        self.setStyleSheet(_dialog_stylesheet())

        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 18, 20, 16)
        outer.setSpacing(12)

        heading = QLabel(tr("自动查找已下载的模型"))
        heading.setObjectName("headingLabel")
        outer.addWidget(heading)

        lead = QLabel(tr("先列出了常见位置的模型目录；如果模型放在自定义文件夹或新盘符中，可点击「深度扫描各磁盘」。"))
        lead.setObjectName("leadLabel")
        lead.setWordWrap(True)
        outer.addWidget(lead)

        top_row = QHBoxLayout()
        self.scan_status_label = QLabel("")
        self.scan_status_label.setObjectName("scanStatusLabel")
        self.scan_status_label.setWordWrap(True)
        top_row.addWidget(self.scan_status_label, 1)

        self.scan_button = QPushButton(tr("深度扫描各磁盘"))
        self.scan_button.setObjectName("scanDrivesButton")
        self.scan_button.clicked.connect(self._toggle_scan)
        top_row.addWidget(self.scan_button)
        outer.addLayout(top_row)

        self.candidate_list = QListWidget(self)
        self.candidate_list.setObjectName("candidateList")
        self.candidate_list.setMinimumHeight(170)
        self.candidate_list.setWordWrap(True)
        self.candidate_list.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.candidate_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.candidate_list.itemDoubleClicked.connect(lambda _item: self._accept_selected())
        self.candidate_list.itemSelectionChanged.connect(self._sync_selection_state)
        outer.addWidget(self.candidate_list)

        footer = QHBoxLayout()
        self.browse_button = QPushButton(tr("手动选择目录…"))
        self.browse_button.setObjectName("browseDirButton")
        self.browse_button.clicked.connect(self._browse_directory)
        footer.addWidget(self.browse_button)

        footer.addStretch(1)
        self.use_selected_button = QPushButton(tr("使用所选目录"))
        self.use_selected_button.setObjectName("primaryButton")
        self.use_selected_button.clicked.connect(self._accept_selected)
        footer.addWidget(self.use_selected_button)

        self.cancel_button = QPushButton(tr("取消"))
        self.cancel_button.setObjectName("cancelButton")
        self.cancel_button.clicked.connect(self.reject)
        footer.addWidget(self.cancel_button)
        outer.addLayout(footer)

        self._seed_fast_candidates()

    def _seed_fast_candidates(self) -> None:
        self.scan_status_label.setText(tr("正在各磁盘的常见位置查找…"))
        self._seed_thread = thread = _KnownPlacesThread(self.install_root, user_data_root(), self)
        thread.finished.connect(self._seed_finished)
        thread.start()
        if thread.wait(300):           # awake disks: the list is there when the window opens
            self._seed_finished()

    def _seed_finished(self) -> None:
        thread, self._seed_thread = self._seed_thread, None
        if thread is None or (self._scan_thread is not None and self._scan_thread.isRunning()):
            return
        rows = thread.rows
        self._populate(rows)
        if not rows:
            self.scan_status_label.setText(tr("常见位置未发现完整模型，可点击「深度扫描各磁盘」继续查找。"))

    def _populate(self, rows: list[tuple[Path, int, int]]) -> None:
        self.candidate_list.clear()
        for path, complete, partial in rows:
            item = QListWidgetItem(_format_candidate_row(path, complete, partial))
            item.setData(Qt.ItemDataRole.UserRole, str(path))
            item.setToolTip(str(path))
            self.candidate_list.addItem(item)
        if self.candidate_list.count() > 0:
            self.candidate_list.setCurrentRow(0)
            self.scan_status_label.setText(tr("共发现 {count} 个可用模型目录。").format(count=self.candidate_list.count()))
        self._sync_selection_state()

    def _sync_selection_state(self) -> None:
        self.use_selected_button.setEnabled(self.candidate_list.currentItem() is not None)

    def _toggle_scan(self) -> None:
        if self._scan_thread is not None and self._scan_thread.isRunning():
            self._scan_thread.request_stop()
            self.scan_button.setEnabled(False)
            self.scan_status_label.setText(tr("正在停止扫描…"))
            return
        self.scan_button.setText(tr("停止扫描"))
        self.scan_status_label.setText(tr("正在扫描本机磁盘…"))
        thread = _DeepScanThread(self.install_root, user_data_root(), self)
        thread.progress_text.connect(lambda text: self.scan_status_label.setText(tr("正在扫描：{path}").format(path=text)))
        thread.scan_finished.connect(self._on_scan_finished)
        self._scan_thread = thread
        thread.start()

    def _on_scan_finished(self, raw_rows: list) -> None:
        self.scan_button.setEnabled(True)
        self.scan_button.setText(tr("深度扫描各磁盘"))
        rows = [(Path(path), int(complete), int(partial)) for path, complete, partial in raw_rows]
        # Their models can be used from now on, whether one of them becomes the download folder or not.
        from ..local_models import model_locations
        model_locations.add(user_data_root(), [path for path, _complete, _partial in rows])
        self._populate(rows)
        if not rows:
            self.scan_status_label.setText(tr("未扫描到已下载的模型目录，请尝试「手动选择目录…」。"))

    def _accept_selected(self) -> None:
        item = self.candidate_list.currentItem()
        if item is None:
            return
        chosen = item.data(Qt.ItemDataRole.UserRole)
        if chosen:
            self.selected_path = Path(str(chosen))
            self.accept()

    def _browse_directory(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, tr("选择模型目录"), str(self.install_root))
        if chosen:
            self.selected_path = Path(chosen)
            self.accept()

    def _stop_scan_thread(self) -> None:
        seed, self._seed_thread = self._seed_thread, None
        if seed is not None and seed.isRunning():
            # A disk that does not answer cannot be interrupted; the thread outlives the window.
            seed.setParent(None)
            _LEFT_RUNNING.append(seed)
        if self._scan_thread is not None and self._scan_thread.isRunning():
            self._scan_thread.request_stop()
            self._scan_thread.wait(2000)

    def accept(self) -> None:
        self._stop_scan_thread()
        super().accept()

    def reject(self) -> None:
        self._stop_scan_thread()
        super().reject()

    def closeEvent(self, event) -> None:
        self._stop_scan_thread()
        super().closeEvent(event)


def choose_discovered_model_root(parent=None, *, install_root: Path) -> Path | None:
    """Show ModelRootScanDialog and return the user-selected folder or None."""
    dialog = ModelRootScanDialog(parent, install_root=Path(install_root))
    if dialog.exec() == QDialog.DialogCode.Accepted:
        return dialog.selected_path
    return None
