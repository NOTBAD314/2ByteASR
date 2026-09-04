"""AI 字幕工坊：对话式二修 AI 特效字幕（2026-09-02 十八轮）.

与样式面板「文字工具」（字体/字号/颜色参数式控件）完全不同的编辑面：
大幅动画演示带（当前字幕真实文本、30fps 循环）+ 对话式修改（自然语言 →
refine_web_theme_design → 范围内自动重套）+ 恢复原始主题 + 档案导出/导入。

入口：①视频画布双击（播头所在 cue 是特效字幕时）②样式面板「特效字幕调整」
卡顶部按钮 ③AI 面板档案行按钮。
"""

from __future__ import annotations

import copy
import threading
from typing import Any, Mapping

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from .web_theme import export_theme_archive, import_theme_archive

# 演示带参数与 AI 面板一致（十七轮）：30fps 采样 2.4s，显示时裁掉上部空白。
_DEMO_SECONDS = 2.4
_DEMO_FPS = 30.0
_DEMO_BAND_KEEP = 0.68

_QUICK_ASKS = (
    "更醒目一点",
    "字再大一点",
    "换成像素字体",
    "红色泼溅再重一点",
    "出场再快一点",
    "对比度更强，保证任何背景下可读",
    "舞台背景改透明，露出视频画面",
)


class WebThemeWorkshopDialog(QDialog):
    """对话式精修一个 AI 特效字幕主题，并可按范围套用。"""

    # (generation, suggestion_or_exception, target_cue_ids) —— worker 线程回 GUI。
    _refine_finished = Signal(int, object, object)
    _stage_changed = Signal(int, str)

    def __init__(
        self,
        page,
        *,
        cue_id: str,
        theme: Mapping[str, Any],
        cue_text: str,
        speaker_name: str = "",
        parent=None,
        preview: bool = True,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("AI 字幕工坊 · 对话式精修")
        self.setMinimumSize(980, 660)
        self.page = page
        self.cue_id = str(cue_id)
        self.cue_text = str(cue_text or "这是字幕特效的动画演示")
        self.speaker_name = str(speaker_name or "")
        self.theme: dict[str, Any] = copy.deepcopy(dict(theme))
        self._original_theme: dict[str, Any] = copy.deepcopy(dict(theme))
        self._rounds = 0
        self._generation = 0
        self._refine_active = False
        self._frames: list[tuple[float, QPixmap]] = []
        self._cursor = 0
        self._timer: QTimer | None = None
        self._worker = None
        self._live_worker = None
        self._bridge = None
        self._refine_finished.connect(self._on_refine_finished)
        self._stage_changed.connect(self._on_stage_changed)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(8)

        header = QHBoxLayout()
        self._title = QLabel("")
        self._title.setStyleSheet("font-weight: 700; font-size: 15px;")
        header.addWidget(self._title, 1)
        self._status = QLabel("就绪")
        self._status.setObjectName("contextMeta")
        header.addWidget(self._status)
        root.addLayout(header)
        self._concept = QLabel("")
        self._concept.setObjectName("cardMeta")
        self._concept.setWordWrap(True)
        root.addWidget(self._concept)

        body = QHBoxLayout()
        body.setSpacing(10)

        # 左：大幅动画演示带（与 AI 面板同款循环，真实 HTML/CSS 帧）。
        left = QVBoxLayout()
        self._preview = QLabel("渲染中…")
        self._preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._preview.setMinimumSize(460, 258)
        self._preview.setStyleSheet("background: #101018; border-radius: 6px; color: #7f8aa0;")
        self._preview.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        left.addWidget(self._preview, 1)
        chips = QHBoxLayout()
        for ask in _QUICK_ASKS:
            chip = QPushButton(ask)
            chip.setObjectName("studioButton")
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            chip.clicked.connect(lambda _checked=False, text=ask: self._fill_ask(text))
            chips.addWidget(chip)
        chips.addStretch(1)
        left.addLayout(chips)
        body.addLayout(left, 1)

        # 右：对话历史 + 输入 + 发送。
        right = QVBoxLayout()
        self._chat = QTextBrowser()
        self._chat.setOpenExternalLinks(False)
        self._chat.setMinimumWidth(330)
        right.addWidget(self._chat, 1)
        self._input = QPlainTextEdit()
        self._input.setPlaceholderText(
            "对 AI 说修改要求，例如：框换成血红色、字带金属拉丝、粒子更多……"
        )
        self._input.setFixedHeight(74)
        right.addWidget(self._input)
        send_row = QHBoxLayout()
        self._send = QPushButton("发送给 AI")
        self._send.setObjectName("studioPrimary")
        self._send.clicked.connect(self._send_ask)
        send_row.addWidget(self._send, 1)
        right.addLayout(send_row)
        body.addLayout(right, 1)
        root.addLayout(body, 1)

        # 底：范围 + 套用/恢复/档案。
        bottom = QHBoxLayout()
        self._scope = QComboBox()
        self._scope.addItem("仅当前特效字幕", "current")
        self._scope.addItem("该说话人的特效字幕", "speaker")
        self._scope.addItem("全部特效字幕", "all")
        bottom.addWidget(QLabel("套用范围"))
        bottom.addWidget(self._scope, 1)
        self._apply_all = QPushButton("把当前主题套用到范围")
        self._apply_all.setObjectName("studioButton")
        self._apply_all.clicked.connect(self._apply_current_to_scope)
        bottom.addWidget(self._apply_all)
        self._restore = QPushButton("恢复原始主题")
        self._restore.setObjectName("studioButton")
        self._restore.clicked.connect(self._restore_original)
        bottom.addWidget(self._restore)
        self._export = QPushButton("导出档案")
        self._export.setObjectName("studioButton")
        self._export.clicked.connect(self._export_archive)
        bottom.addWidget(self._export)
        self._import = QPushButton("导入档案")
        self._import.setObjectName("studioButton")
        self._import.clicked.connect(self._import_archive)
        bottom.addWidget(self._import)
        root.addLayout(bottom)

        self._refresh_header()
        self._append_chat(
            "ai",
            "这里是 AI 字幕工坊：演示带是当前字幕的真实 HTML/CSS 渲染，"
            "直接用自然语言告诉我要怎么改（不支持参数微调，一切交给对话）。",
        )
        if preview:
            self._start_preview()

    # ------------------------------------------------------------------
    # header / chat
    # ------------------------------------------------------------------

    def _refresh_header(self) -> None:
        rounds = f" · 已修改 {self._rounds} 轮" if self._rounds else ""
        self._title.setText(f"{self.theme.get('name', '未命名主题')}{rounds}")
        self._concept.setText(str(self.theme.get("concept") or ""))

    def _append_chat(self, who: str, text: str) -> None:
        escaped = str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\n", "<br>")
        if who == "user":
            block = (
                '<div style="margin:6px 0 6px 18%; text-align:right;">'
                f'<span style="background:#3a3f4b; color:#f2f4f8; border-radius:8px;'
                f' padding:6px 10px; display:inline-block;">{escaped}</span></div>'
            )
        else:
            block = (
                '<div style="margin:6px 18% 6px 0;">'
                f'<span style="background:#22262f; color:#d6dbe6; border-radius:8px;'
                f' padding:6px 10px; display:inline-block;">{escaped}</span></div>'
            )
        self._chat.append(block)

    def _fill_ask(self, text: str) -> None:
        self._input.setPlainText(text)
        self._input.setFocus()

    def _on_stage_changed(self, generation: int, stage: str) -> None:
        if generation != self._generation:
            return
        self._status.setText(str(stage or ""))

    # ------------------------------------------------------------------
    # demo strip（与 AI 面板演示带同源：真实渲染帧循环）
    # ------------------------------------------------------------------

    def _start_preview(self) -> None:
        """演示带：十九轮优先实时 HTML 泵（首帧 <2s 循环动画），回退批量 still。"""
        self._stop_preview()
        self._frames = []
        self._cursor = 0
        self._preview.setText("渲染中…")
        self._preview.setPixmap(QPixmap())
        from .live_web_preview import LiveWebPreviewWorker, live_preview_enabled

        if live_preview_enabled():
            worker = LiveWebPreviewWorker(
                loop_seconds=_DEMO_SECONDS, name="web-theme-workshop-live",
            )
            worker.frame_ready.connect(self._on_preview_live_frame)
            worker.failed.connect(self._on_preview_live_failed)
            try:
                worker.configure(
                    theme=self.theme,
                    text=self.cue_text,
                    duration_seconds=_DEMO_SECONDS,
                )
                worker.start()
                self._live_worker = worker
                return
            except Exception:
                pass
        self._start_batch_preview()

    def _on_preview_live_frame(self, data, cue_ms: float, stage_ms: float) -> None:
        # 二十七轮：worker 发原始 PNG bytes（解码在消费方）；兼容历史
        # (QImage, bbox) 元组与 QImage 形态。
        image = data[0] if isinstance(data, tuple) else (
            data if isinstance(data, QImage) else QImage.fromData(data)
        )
        if image.isNull():
            return
        pixmap = QPixmap.fromImage(image)
        width, height = pixmap.width(), pixmap.height()
        band = max(1, int(height * _DEMO_BAND_KEEP))
        pixmap = pixmap.copy(0, height - band, width, band)
        self._preview.setPixmap(pixmap.scaled(
            self._preview.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        ))

    def _on_preview_live_failed(self, message: str) -> None:
        self._live_worker = None
        self._start_batch_preview()

    def _start_batch_preview(self) -> None:
        class _Bridge(QWidget):
            frame_ready = Signal(str, str)

        self._bridge = _Bridge()
        self._bridge.frame_ready.connect(self._on_preview_frame)
        from .studio_web_theme_browser import _PreviewWorkerThread

        step = 1.0 / _DEMO_FPS
        steps = int(round(_DEMO_SECONDS * _DEMO_FPS))
        jobs = [
            (f"demo@{index * step:.4f}", copy.deepcopy(self.theme), index * step, self.cue_text)
            for index in range(steps)
        ]
        self._worker = _PreviewWorkerThread(
            jobs,
            on_result=lambda key, path: self._bridge.frame_ready.emit(str(key), str(path)),
            on_done=lambda: None,
        )
        self._worker.start()

    def _stop_preview(self) -> None:
        if self._timer is not None:
            self._timer.stop()
            self._timer = None
        if self._worker is not None:
            self._worker.cancel()
            self._worker = None
        live = getattr(self, "_live_worker", None)
        if live is not None:
            live.stop()
        self._live_worker = None

    def _on_preview_frame(self, key: str, png_path: str) -> None:
        phase, _, seconds_text = key.partition("@")
        if phase != "demo":
            return
        pixmap = QPixmap(png_path)
        if pixmap.isNull():
            return
        try:
            order = float(seconds_text)
        except ValueError:
            order = 0.0
        width, height = pixmap.width(), pixmap.height()
        band = max(1, int(height * _DEMO_BAND_KEEP))
        pixmap = pixmap.copy(0, height - band, width, band)
        self._frames.append((order, pixmap))
        self._frames.sort(key=lambda item: item[0])
        if self._timer is None and self._frames:
            timer = QTimer(self)
            timer.setInterval(int(1000 / _DEMO_FPS))
            timer.timeout.connect(self._advance_preview)
            self._timer = timer
            timer.start()
            self._advance_preview()

    def _advance_preview(self) -> None:
        if not self._frames:
            return
        self._cursor = (self._cursor + 1) % len(self._frames)
        pixmap = self._frames[self._cursor][1]
        self._preview.setPixmap(pixmap.scaled(
            self._preview.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        ))

    # ------------------------------------------------------------------
    # refine（对话式二修）
    # ------------------------------------------------------------------

    def _send_ask(self) -> None:
        ask = self._input.toPlainText().strip()
        if not ask:
            return
        if self._refine_active:
            return
        targets = self._target_cue_ids()
        if not targets:
            self._append_chat("ai", "所选范围内没有 AI 特效字幕，先套用一个主题再来修改。")
            return
        self._append_chat("user", ask)
        self._input.clear()
        self._refine_active = True
        self._send.setEnabled(False)
        self._send.setText("AI 修改中…")
        self._status.setText("正在请求 AI…")
        self._generation += 1
        generation = self._generation
        theme_copy = copy.deepcopy(self.theme)
        cue_text = self.cue_text
        request = ask
        if len(targets) > 1:
            request += f"（该主题同时用于 {len(targets)} 条字幕，请保持整体风格统一）"

        def work() -> None:
            from .studio_ai import refine_web_theme_design
            from .provider_registry import GLOBAL_PROVIDER_REGISTRY

            try:
                suggestion = refine_web_theme_design(
                    theme_copy,
                    request,
                    cue_text=cue_text,
                    speaker_name=self.speaker_name,
                    runtime_settings=GLOBAL_PROVIDER_REGISTRY.settings(),
                    cancel_check=lambda: not self.isVisible(),
                    stage_callback=lambda stage: self._stage_changed.emit(generation, str(stage)),
                )
                self._refine_finished.emit(generation, suggestion, list(targets))
            except Exception as exc:  # noqa: BLE001 - 任何失败都回到对话里
                self._refine_finished.emit(generation, exc, list(targets))

        threading.Thread(target=work, daemon=True, name="web-theme-workshop-refine").start()

    def _on_refine_finished(self, generation: int, payload, target_ids) -> None:
        if generation != self._generation:
            return
        self._refine_active = False
        self._send.setEnabled(True)
        self._send.setText("发送给 AI")
        if isinstance(payload, Exception):
            self._status.setText("修改失败")
            self._append_chat("ai", f"修改未完成：{payload}\n原主题已保留，可换个说法再试。")
            return
        suggestion = payload
        if suggestion.source != "refined":
            self._status.setText("修改失败")
            self._append_chat(
                "ai", f"{suggestion.message or 'AI 修改失败'}\n原主题已保留，可继续提要求。"
            )
            return
        self.theme = dict(suggestion.theme or {})
        applied = 0
        apply_web = getattr(self.page, "_apply_web_theme", None)
        for cue_id in list(target_ids or []):
            if callable(apply_web) and apply_web(cue_id, copy.deepcopy(self.theme)):
                applied += 1
        self._rounds += 1
        self._refresh_header()
        self._start_preview()
        self._status.setText(f"已更新（{suggestion.elapsed_seconds:.0f}s）")
        self._append_chat(
            "ai",
            f"已按你的要求更新主题并套用到 {applied} 条字幕（{suggestion.elapsed_seconds:.0f}s）。"
            "不满意就继续说，我会基于最新版本再改。",
        )

    # ------------------------------------------------------------------
    # scope / apply / restore / archive
    # ------------------------------------------------------------------

    def _target_cue_ids(self) -> list[str]:
        session = getattr(self.page, "session", None)
        project = getattr(session, "project", None) if session is not None else None
        if project is None:
            return []
        scope = str(self._scope.currentData() or "current")
        current = next((cue for cue in project.cues if cue.id == self.cue_id), None)
        if scope == "all":
            candidates = list(project.cues)
        elif scope == "speaker" and current is not None:
            candidates = [cue for cue in project.cues if cue.speaker_id == current.speaker_id]
        else:
            candidates = [current] if current is not None else []
        return [
            cue.id for cue in candidates
            if isinstance(
                (project.style_recipes.get(cue.style_id, {}) or {}).get("webTheme"), Mapping
            )
        ]

    def _apply_current_to_scope(self) -> None:
        targets = self._target_cue_ids()
        if not targets:
            self._append_chat("ai", "所选范围内没有可套用的特效字幕。")
            return
        apply_web = getattr(self.page, "_apply_web_theme", None)
        applied = sum(
            1 for cue_id in targets
            if callable(apply_web) and apply_web(cue_id, copy.deepcopy(self.theme))
        )
        if applied:
            # 二十四轮：套用后排队条带预热，被套 cue 逐条有帧。
            warm = getattr(self.page, "_queue_web_strip_warm", None)
            if callable(warm):
                warm(targets)
        self._append_chat("ai", f"已把当前主题套用到 {applied} 条字幕。")

    def _restore_original(self) -> None:
        targets = self._target_cue_ids()
        apply_web = getattr(self.page, "_apply_web_theme", None)
        applied = 0
        for cue_id in targets or [self.cue_id]:
            if callable(apply_web) and apply_web(cue_id, copy.deepcopy(self._original_theme)):
                applied += 1
        self.theme = copy.deepcopy(self._original_theme)
        self._rounds = 0
        self._refresh_header()
        self._start_preview()
        self._append_chat("ai", f"已恢复本次进入工坊前的原始主题（套用 {applied} 条）。")

    def _export_archive(self) -> None:
        dest = QFileDialog.getExistingDirectory(
            self, "选择档案保存位置（将创建 <主题名>.2byte-theme 文件夹）"
        )
        if not dest:
            return
        try:
            folder = export_theme_archive(
                self.theme, dest, sample_text=self.cue_text, speaker=self.speaker_name,
            )
        except Exception as exc:  # noqa: BLE001
            self._append_chat("ai", f"导出失败：{exc}")
            return
        self._append_chat("ai", f"档案已导出：{folder}")

    def _import_archive(self) -> None:
        path, _filter = QFileDialog.getOpenFileName(
            self, "导入 .2byte-theme 档案", "", "2ByteASR 主题档案 (theme.html theme.json)"
        )
        if not path:
            return
        try:
            theme = import_theme_archive(path)
        except Exception as exc:  # noqa: BLE001
            self._append_chat("ai", f"导入失败：{exc}")
            return
        targets = self._target_cue_ids() or [self.cue_id]
        apply_web = getattr(self.page, "_apply_web_theme", None)
        applied = sum(
            1 for cue_id in targets
            if callable(apply_web) and apply_web(cue_id, copy.deepcopy(dict(theme)))
        )
        self.theme = dict(theme)
        self._refresh_header()
        self._start_preview()
        self._append_chat("ai", f"已导入主题「{theme.get('name', '')}」并套用到 {applied} 条字幕。")

    # ------------------------------------------------------------------
    # lifetime
    # ------------------------------------------------------------------

    def closeEvent(self, event) -> None:
        self._stop_preview()
        super().closeEvent(event)
