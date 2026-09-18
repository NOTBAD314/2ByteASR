"""Qt glue for the game-term search skill: workers, review dialog, batch queue."""

from __future__ import annotations

from typing import Any, Mapping

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .glossary_skill import (
    GlossarySearchError,
    apply_term_updates,
    detect_search_capability,
    load_update_sessions,
    run_term_search,
    settings_with_service_override,
    undo_update_session,
)
from .i18n import current_language
from .main_ui_branding import _icon
from .ui_theme import GREEN
from .ui_widgets import AnimatedButton


def list_ai_services(settings: Mapping[str, Any]) -> list[dict]:
    """Services usable for glossary updates: CLI transports or stored API keys."""
    from .llm_config import AI_SERVICE_SPECS, read_scoped_api_key

    settings_dict = dict(settings) if isinstance(settings, Mapping) else {}
    result = []
    for service_id, spec in AI_SERVICE_SPECS.items():
        if service_id == "custom":
            continue  # 无固定密钥语义，跟随全局即可
        transport = str(spec.get("transport") or "")
        has_key = False
        if not transport.endswith("_cli"):
            provider = str(spec.get("provider") or service_id)
            base_url = str(spec.get("base_url") or "")
            try:
                key, _source = read_scoped_api_key(provider, base_url)
            except Exception:
                key = ""
            has_key = bool(key)
        result.append(
            {
                "service": service_id,
                "label": str(spec.get("label") or service_id),
                "transport": transport,
                "search": transport in {"grok_cli", "antigravity_cli"}
                or str(spec.get("provider")) == "bailian",
                "ready": has_key or transport.endswith("_cli"),
            }
        )
    result.sort(key=lambda item: (not item["ready"], not item["search"]))
    return result


class GlossaryUpdateWorker(QThread):
    """One game: search → validate → diff. Heavy IO/AI runs off the GUI thread."""

    stage_changed = Signal(str, str)      # stage key, human note
    finished_diff = Signal(str, object)   # game, result dict
    failed = Signal(str, str, str)        # game, code, message

    def __init__(self, legacy, game_name: str, settings: Mapping[str, Any], parent=None):
        super().__init__(parent)
        self.legacy = legacy
        self.game_name = str(game_name)
        self.settings = dict(settings) if isinstance(settings, Mapping) else {}
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        try:
            result = run_term_search(
                self.legacy,
                self.game_name,
                self.settings,
                progress=lambda stage, note: self.stage_changed.emit(stage, note),
                cancel_check=lambda: self._cancelled,
            )
            if self._cancelled:
                self.failed.emit(self.game_name, "cancelled", "已取消。")
                return
            self.finished_diff.emit(self.game_name, result)
        except GlossarySearchError as exc:
            self.failed.emit(self.game_name, exc.code, exc.detail)
        except Exception as exc:  # noqa: BLE001 - worker must always report
            self.failed.emit(self.game_name, "unexpected", " ".join(str(exc).split())[:240])


class BatchGlossaryUpdateWorker(QThread):
    """Sequential queue over selected games (concurrency 1: never并行付费调用)."""

    game_started = Signal(str)
    game_stage = Signal(str, str, str)    # game, stage, note
    game_diff = Signal(str, object)       # game, result (auto-applied per policy)
    game_failed = Signal(str, str, str)   # game, code, message
    queue_finished = Signal(dict)         # {"done": n, "failed": n, "skipped": n}

    def __init__(self, legacy, games: list[str], settings: Mapping[str, Any], parent=None):
        super().__init__(parent)
        self.legacy = legacy
        self.games = [str(game) for game in games]
        self.settings = dict(settings) if isinstance(settings, Mapping) else {}
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        done = failed = skipped = 0
        for game in self.games:
            if self._cancelled:
                skipped += len(self.games) - (done + failed + skipped)
                break
            self.game_started.emit(game)
            try:
                result = run_term_search(
                    self.legacy,
                    game,
                    self.settings,
                    progress=lambda stage, note, _game=game: self.game_stage.emit(_game, stage, note),
                    cancel_check=lambda: self._cancelled,
                )
                if self._cancelled:
                    skipped += 1
                    continue
                # 批量模式：只自动应用默认勾选的安全项（core/recommended 新增+别名），
                # 冲突与不可核实项保留在结果里供用户逐条审阅，不自动入库。
                safe = [diff for diff in result["diffs"] if diff.checked_by_default]
                if safe:
                    session = apply_term_updates(
                        self.legacy,
                        game,
                        safe,
                        model_label=result.get("model", ""),
                        service_label=result.get("service", ""),
                    )
                    result["auto_session"] = session
                result["auto_applied"] = len(safe)
                self.game_diff.emit(game, result)
                done += 1
            except GlossarySearchError as exc:
                if exc.code == "cancelled":
                    skipped += 1
                    continue
                self.game_failed.emit(game, exc.code, exc.detail)
                failed += 1
            except Exception as exc:  # noqa: BLE001
                self.game_failed.emit(game, "unexpected", " ".join(str(exc).split())[:240])
                failed += 1
        self.queue_finished.emit({"done": done, "failed": failed, "skipped": skipped})


class GlossaryUpdateReviewDialog(QWidget):
    """Diff preview: 新增 / 别名补充 / 冲突 / 暂不能核实，勾选后应用。"""

    applied = Signal(str, int, int)  # game, added, duplicates

    CHANGE_GROUP_ORDER = (
        ("new", "新增词条"),
        ("alias_supplement", "别名补充"),
        ("conflict", "与已确认数据冲突"),
        ("unverifiable", "暂不能核实（无来源）"),
    )

    def __init__(self, owner, game_name: str, result: Mapping[str, Any], parent=None):
        super().__init__(parent or owner)
        self.owner = owner
        self.game_name = str(game_name)
        self.result = dict(result)
        self.diffs = list(result.get("diffs", ()))
        self.setObjectName("glossaryUpdateReview")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        head = QHBoxLayout()
        title = QLabel(f"更新预览｜{self.game_name}")
        title.setStyleSheet("font-weight:700; font-size:15px;")
        head.addWidget(title, 1)
        meta_bits = []
        if result.get("model"):
            meta_bits.append(f"模型：{result['model']}")
        if result.get("search_evidence"):
            meta_bits.append("已联网核实")
        elif result.get("searched"):
            meta_bits.append("资料整理（未声称联网）")
        if result.get("elapsed_seconds") is not None:
            meta_bits.append(f"耗时 {result['elapsed_seconds']}s")
        meta = QLabel(" · ".join(meta_bits))
        meta.setObjectName("muted")
        head.addWidget(meta, 0, Qt.AlignmentFlag.AlignRight)
        layout.addLayout(head)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["", "词条", "分类", "变化", "来源/依据"])
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0, 34)
        self.table.setMinimumHeight(320)
        layout.addWidget(self.table, 1)

        group_counts = {
            key: sum(1 for diff in self.diffs if diff.change_type == key)
            for key, _label in self.CHANGE_GROUP_ORDER
        }
        if not self.diffs:
            empty = QLabel(
                "本次未发现可添加更新——现有词库已覆盖检索到的术语。"
                if current_language() == "zh"
                else "No new terms found in this update."
            )
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setObjectName("muted")
            layout.addWidget(empty, 1)

        summary_bits = [f"候选 {result.get('candidate_count', 0)}"]
        summary_bits += [
            f"{label} {group_counts[key]}" for key, label in self.CHANGE_GROUP_ORDER
            if group_counts[key]
        ]
        summary = QLabel("；".join(summary_bits))
        summary.setObjectName("muted")
        summary.setWordWrap(True)
        layout.addWidget(summary)

        actions = QHBoxLayout()
        self.select_all = AnimatedButton("全选安全项")
        self.select_all.setObjectName("flat")
        self.select_all.clicked.connect(self._check_safe)
        actions.addWidget(self.select_all)
        self.select_none = AnimatedButton("全部取消")
        self.select_none.setObjectName("flat")
        self.select_none.clicked.connect(lambda: self._set_all(False))
        actions.addWidget(self.select_none)
        actions.addStretch(1)
        self.cancel_button = QPushButton("取消")
        self.cancel_button.setObjectName("workshopSecondary")
        self.cancel_button.clicked.connect(self._close)
        actions.addWidget(self.cancel_button)
        self.apply_button = QPushButton("应用所选")
        self.apply_button.setProperty("studioPrimary", True)
        self.apply_button.clicked.connect(self._apply)
        actions.addWidget(self.apply_button)
        if not self.diffs:
            self.apply_button.setEnabled(False)
            self.select_all.setEnabled(False)
            self.select_none.setEnabled(False)
        layout.addLayout(actions)
        self._populate()

    def _populate(self):
        self.table.setRowCount(0)
        self._rows: list[tuple[QCheckBox, object]] = []
        order = {key: index for index, (key, _label) in enumerate(self.CHANGE_GROUP_ORDER)}
        for diff in sorted(self.diffs, key=lambda d: (order.get(d.change_type, 9), d.term.term)):
            row = self.table.rowCount()
            self.table.insertRow(row)
            box = QCheckBox()
            box.setChecked(diff.checked_by_default)
            box_widget = QWidget()
            box_layout = QHBoxLayout(box_widget)
            box_layout.setContentsMargins(0, 0, 0, 0)
            box_layout.addWidget(box, 0, Qt.AlignmentFlag.AlignCenter)
            self.table.setCellWidget(row, 0, box_widget)
            term_text = diff.term.term
            if diff.term.aliases:
                term_text += f"（别名 {'、'.join(diff.term.aliases[:3])}）"
            self.table.setItem(row, 1, QTableWidgetItem(term_text))
            self.table.setItem(row, 2, QTableWidgetItem(diff.term.category))
            change_labels = dict(self.CHANGE_GROUP_ORDER)
            detail = f"{change_labels.get(diff.change_type, diff.change_type)}：{diff.detail}"
            self.table.setItem(row, 3, QTableWidgetItem(detail))
            source_bits = [diff.term.evidence] if diff.term.evidence else []
            source_bits.extend(diff.term.source_urls[:2])
            if diff.term.frequency_note:
                source_bits.append(f"频率：{diff.term.frequency_note}")
            if diff.term.version_note:
                source_bits.append(f"版本：{diff.term.version_note}")
            source_item = QTableWidgetItem("\n".join(part for part in source_bits if part))
            source_item.setToolTip("\n".join(diff.term.source_urls))
            self.table.setItem(row, 4, QTableWidgetItem(source_item))
            self._rows.append((box, diff))
        self.table.resizeRowsToContents()

    def _set_all(self, checked: bool):
        for box, _diff in self._rows:
            box.setChecked(checked)

    def _check_safe(self):
        for box, diff in self._rows:
            box.setChecked(diff.checked_by_default)

    def _apply(self):
        selected = [diff for box, diff in self._rows if box.isChecked()]
        if not selected:
            return
        session = apply_term_updates(
            self.owner.legacy,
            self.game_name,
            selected,
            model_label=self.result.get("model", ""),
            service_label=self.result.get("service", ""),
        )
        self.applied.emit(
            self.game_name,
            session.get("added", 0),
            session.get("duplicates", 0),
        )
        self._close()

    def _close(self):
        host = getattr(self.owner, "_modal_host", None)
        if host is not None:
            try:
                host.hide_content()
                return
            except Exception:
                pass
        self.hide()


class GlossaryUpdateHistoryDialog(QWidget):
    """更新会话回溯：查看每次合并的模型/来源，可撤销本次合并。"""

    def __init__(self, owner, game_name: str, parent=None):
        super().__init__(parent or owner)
        self.owner = owner
        self.game_name = str(game_name)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        title = QLabel(f"更新记录｜{self.game_name}")
        title.setStyleSheet("font-weight:700; font-size:15px;")
        layout.addWidget(title)
        self.list = QListWidget()
        self.list.setMinimumHeight(260)
        layout.addWidget(self.list, 1)
        actions = QHBoxLayout()
        actions.addStretch(1)
        self.undo_button = AnimatedButton("撤销所选合并")
        self.undo_button.setObjectName("outline")
        self.undo_button.setIcon(_icon("fa5s.undo", GREEN))
        self.undo_button.clicked.connect(self._undo_selected)
        actions.addWidget(self.undo_button)
        close = QPushButton("关闭")
        close.setObjectName("workshopSecondary")
        close.clicked.connect(self._close)
        actions.addWidget(close)
        layout.addLayout(actions)
        self._sessions: list[dict] = []
        self._reload()

    def _reload(self):
        self.list.clear()
        self._sessions = list(reversed(load_update_sessions(self.game_name)))
        for session in self._sessions:
            at = str(session.get("at", ""))[:19].replace("T", " ")
            item = QListWidgetItem(
                f"{at} · {session.get('service', '')} / {session.get('model', '')}"
                f" · 应用 {len(session.get('applied_keys', []))} 条映射"
            )
            item.setData(Qt.ItemDataRole.UserRole, session)
            self.list.addItem(item)
        if not self._sessions:
            self.list.addItem(QListWidgetItem("还没有联网更新记录。"))

    def _undo_selected(self):
        item = self.list.currentItem()
        session = item.data(Qt.ItemDataRole.UserRole) if item else None
        if not isinstance(session, dict) or not session.get("applied_keys"):
            return
        removed = undo_update_session(self.owner.legacy, session)
        self._reload()
        hint = getattr(self.owner, "term_hint", None)
        if hint is not None:
            hint.setText(f"已撤销本次合并中的 {removed} 条映射。")

    def _close(self):
        host = getattr(self.owner, "_modal_host", None)
        if host is not None:
            try:
                host.hide_content()
                return
            except Exception:
                pass
        self.hide()


class BatchUpdateDialog(QWidget):
    """选择多个游戏按队列检查更新；逐游戏结果与失败原因互不影响。"""

    batch_finished = Signal(dict)

    def __init__(self, owner, games: list[str], settings_factory, parent=None):
        super().__init__(parent or owner)
        self.owner = owner
        self.games = [str(game) for game in games]
        self.settings_factory = settings_factory
        self.worker: BatchGlossaryUpdateWorker | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)
        title = QLabel("批量检查更新")
        title.setStyleSheet("font-weight:700; font-size:15px;")
        layout.addWidget(title)
        hint = QLabel("按队列逐个游戏联网检查（不并行调用）；取消立即停止后续调度，已完成结果保留。")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.list = QListWidget()
        self.list.setMinimumHeight(280)
        for game in self.games:
            item = QListWidgetItem(game)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked)
            self.list.addItem(item)
        layout.addWidget(self.list, 1)
        self.progress = QProgressBar()
        self.progress.setRange(0, max(1, len(self.games)))
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.hide()
        layout.addWidget(self.progress)
        self.status = QLabel("")
        self.status.setObjectName("muted")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        actions = QHBoxLayout()
        self.start_button = QPushButton("开始批量更新")
        self.start_button.setProperty("studioPrimary", True)
        self.start_button.clicked.connect(self._start)
        self.cancel_button = QPushButton("取消")
        self.cancel_button.setObjectName("workshopSecondary")
        self.cancel_button.clicked.connect(self._cancel)
        self.cancel_button.setEnabled(False)
        actions.addStretch(1)
        actions.addWidget(self.cancel_button)
        actions.addWidget(self.start_button)
        layout.addLayout(actions)
        self._results: dict[str, str] = {}

    def _selected_games(self) -> list[str]:
        games = []
        for index in range(self.list.count()):
            item = self.list.item(index)
            if item.checkState() == Qt.CheckState.Checked:
                games.append(str(item.text()))
        return games

    def _start(self):
        games = self._selected_games()
        if not games:
            self.status.setText("请先勾选要更新的游戏。")
            return
        settings = self.settings_factory()
        self.worker = BatchGlossaryUpdateWorker(self.owner.legacy, games, settings, self)
        self.worker.game_started.connect(self._on_game_started)
        self.worker.game_stage.connect(self._on_game_stage)
        self.worker.game_diff.connect(self._on_game_diff)
        self.worker.game_failed.connect(self._on_game_failed)
        self.worker.queue_finished.connect(self._on_queue_finished)
        self.progress.setRange(0, len(games))
        self.progress.setValue(0)
        self.progress.show()
        self.start_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self._total = len(games)
        self._done = 0
        self.worker.start()

    def _cancel(self):
        if self.worker is not None:
            self.worker.cancel()
        self.status.setText("正在取消…后续游戏将跳过。")

    def _on_game_started(self, game: str):
        self.status.setText(f"[{game}] 检索来源…")

    def _on_game_stage(self, game: str, stage: str, note: str):
        stage_labels = {
            "检索来源": "检索来源", "提取候选": "提取候选", "去重/比较": "去重/比较",
        }
        self.status.setText(f"[{game}] {stage_labels.get(stage, stage)} {note}".rstrip())

    def _on_game_diff(self, game: str, result):
        self._done += 1
        self.progress.setValue(self._done)
        diffs = result.get("diffs", ())
        self._results[game] = (
            f"候选 {result.get('candidate_count', 0)} · 自动应用 {result.get('auto_applied', 0)}"
            f" · 待审阅 {max(0, len(diffs) - result.get('auto_applied', 0))}"
        )
        for index in range(self.list.count()):
            item = self.list.item(index)
            if item.text() == game:
                item.setText(f"{game}    ✓ {self._results[game]}")

    def _on_game_failed(self, game: str, code: str, message: str):
        self._done += 1
        self.progress.setValue(self._done)
        self._results[game] = f"失败（{code}）：{message}"
        for index in range(self.list.count()):
            item = self.list.item(index)
            if item.text() == game:
                item.setText(f"{game}    ✗ {self._results[game]}")

    def _on_queue_finished(self, summary: dict):
        self.start_button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        self.status.setText(
            f"批量完成：成功 {summary.get('done', 0)} · 失败 {summary.get('failed', 0)}"
            f" · 跳过 {summary.get('skipped', 0)}。已应用项已入库；待审阅项可重新单独更新查看。"
        )
        self.batch_finished.emit(summary)
