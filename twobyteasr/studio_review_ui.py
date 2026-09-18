"""Review presentation behavior for Subtitle Studio."""

from __future__ import annotations

import difflib
import html
from datetime import datetime, timezone
from time import perf_counter

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtWidgets import QApplication, QLabel, QToolButton

from .studio_cards import ReviewCandidateCard
from .studio_commands import AdoptReviewCandidateCommand, ApplySafeFixesCommand
from .studio_project import StudioCue
from .studio_qc import QCResult, QCSeverity, build_safe_fix_plan, review_candidates
from .studio_review import (
    ReviewEvidenceAggregator,
    cached_qc_result,
    cached_review_risks,
    review_risks_from_qc,
)
from .studio_theme import create_studio_menu
from .design.components import format_model_evidence_coverage


class StudioReviewMixin:
    def _set_cue_filter(self, status: str) -> None:
        if status in {"priority", "critical"} and self.project:
            self._refresh_review_risks()
            self._show_teach_hint("priority_review")
        self.cue_model.set_filter(status)
        if hasattr(self, "review_summary_strip"):
            self.review_summary_strip.setVisible(self._review_mode)
            self._refresh_review_summary_strip()
        self._refresh_cue_list_summary()
        cue = self._cue_lookup.get(self.selected_cue_id)
        if cue is not None:
            self._refresh_current_review_context(cue)

    def _toggle_review_dock(self, collapsed: bool) -> None:
        for widget in (
            getattr(self, "review_dock_candidates", None),
            getattr(self, "review_legend", None),
        ):
            if widget is not None:
                widget.setVisible(not collapsed)
        button = self.findChild(QToolButton, "reviewCollapseButton")
        if button is not None:
            button.setText("⌄" if collapsed else "⌃")

    def _show_filter_menu(self) -> None:
        menu = create_studio_menu(self)
        for key, caption in (("all", "全部"), ("priority", "建议确认"), ("critical", "仅需要检查"), ("pending", "待确认"), ("issue", "有问题"), ("done", "已完成")):
            action = menu.addAction(caption)
            action.setCheckable(True)
            action.setChecked(self.cue_model.filter_status == key)
            action.triggered.connect(lambda _checked=False, value=key: self._activate_filter(value))
        button = getattr(self, "cue_filter_button", None)
        if button is None:
            menu.exec(self.cue_search.mapToGlobal(QPoint(0, self.cue_search.height())))
            return
        menu_size = menu.sizeHint()
        bottom_right = button.mapToGlobal(QPoint(button.width(), button.height()))
        top_left = QPoint(bottom_right.x() - menu_size.width(), bottom_right.y())
        screen = QApplication.screenAt(bottom_right) or QApplication.primaryScreen()
        if screen is not None:
            bounds = screen.availableGeometry()
            top_left.setX(max(bounds.left(), min(top_left.x(), bounds.right() - menu_size.width() + 1)))
            top_left.setY(max(bounds.top(), min(top_left.y(), bounds.bottom() - menu_size.height() + 1)))
        menu.exec(top_left)

    def _activate_filter(self, status: str) -> None:
        button = self.cue_filter_buttons.get(status)
        if button is not None:
            button.setChecked(True)
        self._set_cue_filter(status)

    def _jump_to_row(self) -> None:
        if not self.project or not self.project.cues:
            return
        row = min(len(self.project.cues), max(1, self.jump_spin.value())) - 1
        cue = self.project.cues[row]
        self.select_cue(cue.id)
        self._seek(cue.start_ms / 1000.0)

    def _step_cue(self, delta: int) -> None:
        if not self.project or not self.cue_model.rowCount():
            return
        index = self.cue_model.row_for_cue_id(self.selected_cue_id)
        index = 0 if index < 0 else index
        target = min(self.cue_model.rowCount() - 1, max(0, index + int(delta)))
        cue = self.cue_model.cue_at(target)
        self.select_cue(cue.id)
        self._seek(cue.start_ms / 1000.0)

    def _refresh_safe_fix_preview(self) -> None:
        if not hasattr(self, "safe_fix_card") or not self.project:
            return
        plan = self._safe_fix_plan
        total = int(getattr(plan, "total", 0) or 0)
        if total:
            counts = plan.counts
            self.safe_fix_summary.setText(
                f"安全修复 {total} 项\n"
                f"{counts['text_format']} 文本格式 · "
                f"{counts['timeline']} 时间轴 · "
                f"{counts['duplicate_fragment']} 重复/碎片"
            )
            self.safe_fix_button.setText(f"安全修复 {total} 项")
            self.safe_fix_button.setEnabled(True)
        else:
            self.safe_fix_summary.setText("当前没有可确定处理的问题")
            self.safe_fix_button.setText("安全修复")
            self.safe_fix_button.setEnabled(False)
        self.safe_fix_card.setVisible(bool(total or self.safe_fix_feedback.text()))

    def _focus_review_editor(self) -> None:
        if self.selected_cue_id:
            self._begin_canvas_inline_edit()

    def _refresh_current_review_context(self, cue: StudioCue) -> None:
        if not hasattr(self, "review_risk_label") or not self.project:
            return
        issues = cached_qc_result(self.project).for_cue(cue.id)
        risk = cached_review_risks(self.project).get(cue.id, {})
        review_items = risk.get("items", []) if isinstance(risk, dict) else []
        typed_severity = str(risk.get("severity") or "") if isinstance(risk, dict) else ""
        critical = typed_severity == "MUST_REVIEW" or any(issue.severity == QCSeverity.CRITICAL for issue in issues)
        warning = typed_severity == "SUGGEST_REVIEW" or any(issue.severity == QCSeverity.WARNING for issue in issues)
        level = "必须检查" if critical else "建议确认" if warning else "信息" if issues else "检查通过"
        self.review_risk_badge.setText(level)
        self.review_risk_badge.setObjectName(
            "checkBlocking" if critical else "checkWarning" if issues else "checkPass"
        )
        self.review_risk_badge.style().unpolish(self.review_risk_badge)
        self.review_risk_badge.style().polish(self.review_risk_badge)
        if review_items:
            lines = []
            tooltip = []
            for item in review_items[:3]:
                label = str(item.get("label") or item.get("reason_code") or "").strip()
                if label:
                    lines.append(label)
                speed = item.get("chars_per_sec") or item.get("reading_speed")
                if speed is not None:
                    lines.append(f"{float(speed):.1f} 字/秒")
                duration = item.get("duration_ms") or item.get("cue_duration_ms")
                if duration is not None:
                    lines.append(f"{int(duration)}ms")
                tooltip.append(f"[{item.get('reason_code')}] {item.get('description', '')}")
                models = [str(value) for value in item.get("models", []) if str(value)]
                if models:
                    tooltip.append("涉及模型：" + " / ".join(models))
                for evidence in item.get("evidence", []):
                    if not isinstance(evidence, dict):
                        continue
                    detail = str(evidence.get("text") or "")
                    confidence = evidence.get("confidence")
                    if confidence is not None:
                        detail = (detail + " · " if detail else "") + f"置信度 {float(confidence):.0%}"
                    if detail and detail not in lines:
                        lines.append(detail)
                    tooltip.append(f"{evidence.get('label', '证据')}：{detail or '有来源记录'}")
            self.review_risk_label.setText("\n".join(lines) if lines else "需要检查")
            self.review_risk_label.setToolTip("\n".join(tooltip))
        elif issues:
            self.review_risk_label.setText("\n".join(issue.label for issue in issues[:5]))
            self.review_risk_label.setToolTip("\n".join(issue.description for issue in issues))
        else:
            self.review_risk_label.setText("当前字幕未发现需要处理的问题")
            self.review_risk_label.setToolTip("")
        ordered = sorted(self.project.cues, key=lambda item: (item.start_ms, item.end_ms, item.id))
        try:
            index = ordered.index(cue)
        except ValueError:
            index = -1
        context = []
        if index > 0:
            context.append("上一条：" + ordered[index - 1].text)
        if 0 <= index < len(ordered) - 1:
            context.append("下一条：" + ordered[index + 1].text)
        self.review_context_label.setText("\n".join(context) if context else "无相邻字幕")
        self.review_current_label.setText("当前字幕\n" + cue.text)
        candidates = review_candidates(self.project, cue)
        from .caption_arbitration import project_arbitration
        decision = project_arbitration(self.project, cue)
        self._review_candidates = candidates
        aggregate = ReviewEvidenceAggregator().aggregate(self.project, cue)
        self._review_evidence_aggregate = aggregate
        if candidates:
            if aggregate.speaker_only:
                speaker_ids = sorted({
                    str(row.get("speaker_id") or row.get("speaker") or "").strip()
                    for row in aggregate.hypotheses
                    if str(row.get("speaker_id") or row.get("speaker") or "").strip()
                } | {str(cue.speaker_id or "").strip()})
                speaker_text = " / ".join(item for item in speaker_ids if item) or "未标注"
                chunks = [
                    f"<b>文本：{html.escape(cue.text)}</b><br>"
                    f"说话人候选：{html.escape(speaker_text)}"
                ]
            else:
                unique_texts = {candidate.text for candidate in candidates}
                if len(unique_texts) == 1:
                    chunks = [f"<b>文本一致 ✓</b><br>{html.escape(next(iter(unique_texts)))}"]
                    extras = []
                    if aggregate.boundary_only:
                        extras.append("Timing")
                    if aggregate.speaker_only:
                        extras.append("Speaker")
                    if extras:
                        chunks.append("Difference: " + " / ".join(extras))
                else:
                    chunks = [
                        f"<b>{index} {html.escape(candidate.text)}</b><br>"
                        f"{html.escape(' · '.join(candidate.sources))}"
                        for index, candidate in enumerate(candidates[:6], 1)
                    ]
            chunks.append("选择理由：" + html.escape(decision['reason']))
            if decision['accepted_spans'] and decision['reason'] != '用户手动确认':
                chunks.append("片段共识建议：" + html.escape(decision['selected_text']))
            self.review_evidence_label.setText("<br><br>".join(chunks))
            coverage = format_model_evidence_coverage(aggregate.hypotheses)
            if hasattr(self, "review_coverage_label"):
                self.review_coverage_label.setText(f"{coverage['display']}\n{coverage['headline']}")
            agreement = len(candidates) == 1 or aggregate.models_agree_text
            if aggregate.boundary_only and not aggregate.requires_review:
                badge_text = "✓ 文本一致 · 仅断句差异"
            elif aggregate.speaker_only:
                badge_text = "说话人候选不同"
            elif agreement and coverage["single_source"]:
                badge_text = "单来源 无冲突证据"
            elif agreement:
                badge_text = f"✓ {coverage['headline']}"
            else:
                badge_text = "多模型文本冲突"
            self.review_disagreement_badge.setText(badge_text)
            self.review_disagreement_badge.setObjectName(
                "checkPass" if agreement and not aggregate.requires_review else "checkWarning"
            )
        else:
            coverage = format_model_evidence_coverage(())
            if hasattr(self, "review_coverage_label"):
                self.review_coverage_label.setText(f"{coverage['display']}\n{coverage['headline']}")
            self.review_evidence_label.setText("当前没有需要展示的独立模型证据")
            self.review_disagreement_badge.setText("无模型对比")
            self.review_disagreement_badge.setObjectName("checkPass")
        self.review_disagreement_badge.style().unpolish(self.review_disagreement_badge)
        self.review_disagreement_badge.style().polish(self.review_disagreement_badge)
        while self.review_model_actions.count():
            item = self.review_model_actions.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self.review_model_actions_widget.hide()
        self._refresh_review_summary_strip()

    @staticmethod
    def _set_check_state(label: QLabel, state: str, text: str) -> None:
        icon = {"pass": "✓", "warning": "⚠", "blocking": "×"}[state]
        label.setText(f"{icon}  {text}")
        label.setObjectName(
            {"pass": "checkPass", "warning": "checkWarning", "blocking": "checkBlocking"}[state]
        )
        label.style().unpolish(label)
        label.style().polish(label)

    def _refresh_review_summary_strip(self) -> None:
        if not hasattr(self, "review_summary_text") or not self.project or not self.selected_cue_id:
            return
        cue = self._cue_lookup.get(self.selected_cue_id)
        if cue is None:
            return
        issues = cached_qc_result(self.project).for_cue(cue.id)
        candidates = review_candidates(self.project, cue)
        self._review_candidates = candidates
        severity_order = {QCSeverity.CRITICAL: 0, QCSeverity.WARNING: 1, QCSeverity.INFO: 2}
        ordered_issues = sorted(issues, key=lambda issue: severity_order.get(issue.severity, 9))
        aggregate = getattr(self, "_review_evidence_aggregate", None)
        if aggregate is None or getattr(aggregate, "cue_id", "") != cue.id:
            aggregate = ReviewEvidenceAggregator().aggregate(self.project, cue)
        self._review_evidence_aggregate = aggregate
        if aggregate.boundary_only and not aggregate.requires_review:
            self.review_summary_text.setText("✓ 文本一致 · 仅断句差异")
        elif aggregate.speaker_only:
            self.review_summary_text.setText("说话人候选不同")
        elif len(candidates) == 1 or aggregate.models_agree_text:
            coverage = format_model_evidence_coverage(aggregate.hypotheses)
            self.review_summary_text.setText(
                coverage["headline"] if coverage["single_source"] else f"✓ {coverage['headline']}"
            )
        elif ordered_issues:
            self.review_summary_text.setText("  ".join(
                ("⚠ " if issue.severity != QCSeverity.INFO else "● ") + issue.label
                for issue in ordered_issues[:3]
            ))
        else:
            self.review_summary_text.setText("⚠ 候选文本存在差异")

        session = getattr(self, "_review_session", None)
        row = self.cue_model.row_for_cue_id(cue.id)
        total = session.total if self._review_mode and session is not None else self.cue_model.rowCount()
        completed = session.completed if self._review_mode and session is not None else max(0, row)
        self.review_queue_label.setText(
            f"审核进度  {min(total, completed + 1) if total else 0} / {total}"
            if self._review_mode else "需要检查  - / -"
        )
        reason = ""
        if ordered_issues:
            issue = ordered_issues[0]
            if issue.issue_type == "model_disagreement" and len(candidates) > 1:
                left, right = candidates[0].text, candidates[1].text
                matcher = difflib.SequenceMatcher(None, left, right, autojunk=False)
                differences = []
                for tag, i1, i2, j1, j2 in matcher.get_opcodes():
                    if tag != "equal" and (left[i1:i2] or right[j1:j2]):
                        differences.append(f"{left[i1:i2] or '-'} / {right[j1:j2] or '-'}")
                reason = f"模型对「{'；'.join(differences[:2])}」存在分歧" if differences else issue.label
            elif "duplicate" in issue.issue_type or "repeat" in issue.issue_type:
                reason = "发现疑似重复内容"
            else:
                reason = (issue.description or issue.label).split("。")[0]
        elif aggregate.boundary_only and not aggregate.requires_review:
            reason = "文本一致，仅断句不同；无需进行文字二选一"
        elif aggregate.speaker_only:
            reason = "文本一致，请确认说话人候选"
        elif len(candidates) > 1:
            reason = "模型输出存在文本差异，请选择更可信的文本"
        else:
            reason = "当前没有需要人工处理的问题"
        self.review_reason_label.setText(reason)
        if hasattr(self, "review_dock_candidate_layout"):
            while self.review_dock_candidate_layout.count():
                item = self.review_dock_candidate_layout.takeAt(0)
                if item.widget() is not None:
                    item.widget().deleteLater()
            columns = 2 if max(self.width(), self.review_dock_candidates.width()) >= 900 else 1
            for column in range(columns):
                self.review_dock_candidate_layout.setColumnStretch(column, 1)

            speaker_only = bool(aggregate.speaker_only and aggregate.models_agree_text)
            if speaker_only:
                speaker_ids = sorted({
                    str(row.get("speaker_id") or row.get("speaker") or "").strip()
                    for row in aggregate.hypotheses
                    if str(row.get("speaker_id") or row.get("speaker") or "").strip()
                } | {str(cue.speaker_id or "").strip()})
                speaker_text = " / ".join(item for item in speaker_ids if item) or "未标注"
                speaker_banner = QLabel(
                    f"文本一致：{html.escape(cue.text)}<br>"
                    f"说话人候选：{html.escape(speaker_text)}"
                )
                speaker_banner.setTextFormat(Qt.TextFormat.RichText)
                speaker_banner.setObjectName("checkWarning")
                speaker_banner.setWordWrap(True)
                self.review_dock_candidate_layout.addWidget(
                    speaker_banner, 0, 0, 1, columns
                )
            elif len(candidates) > 1 and not (aggregate.boundary_only and not aggregate.requires_review):
                try:
                    from .studio_qc import normalize_candidate_text
                    current_text_norm = normalize_candidate_text(cue.text)
                except Exception:
                    normalize_candidate_text = None
                    current_text_norm = None

                for index, candidate in enumerate(candidates[:4]):
                    if normalize_candidate_text is not None and current_text_norm is not None:
                        is_cur = normalize_candidate_text(candidate.text) == current_text_norm
                    else:
                        is_cur = index == 0
                    card = ReviewCandidateCard(
                        index,
                        candidate,
                        is_current=is_cur,
                        current_text=cue.text,
                        parent=self,
                    )
                    card.clicked.connect(lambda row=index: self._adopt_review_candidate(row))
                    self.review_dock_candidate_layout.addWidget(
                        card, index // columns, index % columns
                    )
                if len(candidates) > 4:
                    more = QLabel("＋查看更多证据：右侧检查面板")
                    more.setObjectName("cardMeta")
                    self.review_dock_candidate_layout.addWidget(more, 2, 0, 1, columns)
            else:
                # Consistent banner
                coverage = format_model_evidence_coverage(aggregate.hypotheses)
                banner = QLabel(
                    f"{coverage['headline']} · 无需人工检查"
                    if coverage["single_source"]
                    else f"✓ {coverage['headline']} · 无需人工检查"
                )
                banner.setObjectName("checkPass")
                self.review_dock_candidate_layout.addWidget(banner, 0, 0, 1, columns)

    def _set_review_mode(self, enabled: bool) -> None:
        entering = bool(enabled) and not self._review_mode
        leaving = not bool(enabled) and self._review_mode
        if entering:
            from .studio_review import ReviewScopeSnapshot, ReviewSession

            visible_ids = tuple(
                self.cue_model.cue_at(row).id
                for row in range(self.cue_model.rowCount())
            )
            snapshot = ReviewScopeSnapshot(
                filter_mode=str(self.cue_model.filter_status),
                search_query=str(self.cue_model.query),
                speaker_filter="",
                review_severity=str(self.cue_model.filter_status),
                visible_cue_ids=visible_ids,
            )
            self._review_session = ReviewSession(snapshot)
            self.cue_model.set_scope_ids(visible_ids)
        self._review_mode = bool(enabled)
        self.review_mode_button.blockSignals(True)
        self.review_mode_button.setChecked(self._review_mode)
        self.review_mode_button.setText("退出审核模式" if self._review_mode else "进入审核模式")
        if hasattr(self, "review_entry_button"):
            self.review_entry_button.setText("■ 退出审核" if self._review_mode else "▶ 开始审核")
            self.review_entry_button.setToolTip("退出审核模式" if self._review_mode else "进入优先审核；快捷键 R")
        self.review_mode_button.blockSignals(False)
        self.review_summary_strip.setVisible(self._review_mode)
        if leaving:
            session = getattr(self, "_review_session", None)
            self.cue_model.set_scope_ids(None)
            if session is not None:
                self.cue_model.set_filter(session.scope.filter_mode)
                self.cue_model.set_query(session.scope.search_query)
            self._review_session = None
        if not self._review_mode:
            return
        if self.cue_model.rowCount():
            if self.cue_model.row_for_cue_id(self.selected_cue_id) < 0:
                self.select_cue(self.cue_model.cue_at(0).id)
            cue = self._cue_lookup.get(self.selected_cue_id)
            if cue is not None:
                self._seek(cue.start_ms / 1000.0)
        self.timeline.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self._refresh_review_summary_strip()

    def _refresh_review_risks(self, cue_ids: set[str] | None = None, *, sync: bool = False) -> None:
        if not self.project:
            return
        if cue_ids and hasattr(self.project, "_qc_result"):
            result = cached_qc_result(self.project)
            # analyze_incremental() falls back to a full analyze when given a
            # cue that no longer exists (undo of split, delete). Filter those
            # out and drop their stale issues instead, then rescan survivors.
            present = {
                cue_id for cue_id in cue_ids
                if cue_id in self._cue_lookup
            }
            stale = set(cue_ids) - present
            if stale:
                result = QCResult(
                    {
                        key: value
                        for key, value in result.issues_by_cue.items()
                        if key not in stale
                    }
                )
            for cue_id in present:
                result = self._qc_engine.analyze_incremental(
                    self.project,
                    cue_id,
                    result,
                    terminology=self._qc_terminology,
                )
            # Risks derive purely from each cue's own issues, so recompute
            # exactly the edited window instead of rebuilding the cached
            # dict for every cue in the project (measured ~150ms at 1k cues).
            changed_ids = set(cue_ids)
            delta_risks = review_risks_from_qc(
                QCResult(
                    {
                        cue_id: result.issues_by_cue.get(cue_id, ())
                        for cue_id in changed_ids
                    }
                )
            )
            risks_cache = dict(getattr(self.project, "_review_risks_cache", {}) or {})
            for cue_id in changed_ids:
                risks_cache.pop(cue_id, None)
            risks_cache.update(
                {cue_id: risk.to_dict() for cue_id, risk in delta_risks.items()}
            )
            setattr(self.project, "_qc_result", result)
            setattr(self.project, "_review_risks_cache", risks_cache)
        else:
            self._start_chunked_qc_scan(sync=bool(sync))
            return
        self._qc_full_scan_pending = False
        self._pending_qc_cue_ids.difference_update(cue_ids or set())
        if self.selected_cue_id:
            cue = self._cue_lookup.get(self.selected_cue_id)
            if cue is not None:
                self._refresh_current_review_context(cue)

    def _safe_fix_project_changed(self) -> None:
        self._changed()

    _QC_SCAN_CHUNK = 400

    def _start_chunked_qc_scan(self, *, sync: bool = False) -> None:
        """全量 QC 分片执行：每片 400 cue，QTimer 链让事件循环呼吸。

        2026-09-18 进入路径实测（3839 cue 真实工程）：同步全扫即使有
        纯函数缓存仍阻塞 GUI ~600-900ms，且发生在首帧就绪前——mpv 早已
        loadfile，首帧 IPC 事件却在等 GUI 线程释放。分片后无 >150ms 单段
        阻塞；编辑/切工程通过 token 失效让旧扫描作废重扫，语义与同步版
        一致（小编辑走增量路径不受影响）。
        """
        project = self.project
        if project is None:
            return
        self._qc_scan_token = getattr(self, "_qc_scan_token", 0) + 1
        token = self._qc_scan_token
        self._qc_scan_started_at = perf_counter()
        engine = self._qc_engine
        terminology = tuple(self._qc_terminology or ())
        context = engine.build_context(project, terminology=terminology)
        ordered = list(context.ordered)
        collected: dict[str, tuple] = {}
        cursor = 0
        timer = getattr(self, "_qc_scan_timer", None)
        if timer is None:
            timer = self._qc_scan_timer = QTimer(self)
            timer.setSingleShot(True)
        try:
            timer.timeout.disconnect()
        except (RuntimeError, TypeError):
            pass

        def step() -> None:
            nonlocal cursor
            if token != getattr(self, "_qc_scan_token", 0) or self.project is not project:
                return
            chunk = ordered[cursor:cursor + self._QC_SCAN_CHUNK]
            cursor += self._QC_SCAN_CHUNK
            collected.update(engine.evaluate_cues(context, chunk))
            if cursor < len(ordered):
                timer.start(0)
                return
            self._finish_chunked_qc_scan(project, QCResult(collected))

        timer.timeout.connect(step)
        if sync:
            # 同步模式（测试/需要立即可用的调用方）：直接跑完全部分片。
            # 末片之前的 step 会 arm 定时器，循环后必须停掉，避免额外一拍
            # 触发二次 finish。
            while (token == getattr(self, "_qc_scan_token", 0)
                   and self.project is project
                   and cursor < len(ordered)):
                step()
            timer.stop()
            return
        timer.start(0)

    def _finish_chunked_qc_scan(self, project, result: QCResult) -> None:
        risks = review_risks_from_qc(result)
        setattr(project, "_qc_result", result)
        setattr(
            project,
            "_review_risks_cache",
            {cue_id: risk.to_dict() for cue_id, risk in risks.items()},
        )
        self._safe_fix_plan = build_safe_fix_plan(project, self._qc_engine.config)
        self._refresh_safe_fix_preview()
        self._qc_full_scan_pending = False
        self._pending_qc_cue_ids.clear()
        self._studio_trace(
            "QC_SCAN_FINISHED",
            cues=len(result.issues_by_cue),
            elapsed_ms=round((perf_counter() - float(getattr(self, "_qc_scan_started_at", 0.0) or 0.0)) * 1000, 1),
        )
        if getattr(self.cue_model, "filter_status", "") in {"priority", "critical"}:
            self.cue_model.refresh()
        if self.selected_cue_id:
            cue = self._cue_lookup.get(self.selected_cue_id)
            if cue is not None:
                self._refresh_current_review_context(cue)

    def _apply_safe_fixes(self) -> None:
        if not self.project:
            return
        self._commit_manual_term_learning()
        plan = build_safe_fix_plan(self.project, self._qc_engine.config)
        if not plan.total:
            self._safe_fix_plan = plan
            self.safe_fix_feedback.setText("没有需要安全修复的项目")
            self._refresh_safe_fix_preview()
            return
        self.undo_stack.push(ApplySafeFixesCommand(self.project, plan, self._safe_fix_project_changed))
        counts = plan.counts
        self.safe_fix_feedback.setText(
            f"已安全修复 {plan.total} 项 · "
            f"{counts['text_format']} 文本格式 · "
            f"{counts['timeline']} 时间轴 · "
            f"{counts['duplicate_fragment']} 重复/碎片"
        )
        self.safe_fix_undo.show()
        self.safe_fix_card.show()

    def _undo_safe_fixes(self) -> None:
        if self.undo_stack.canUndo() and self.undo_stack.undoText().startswith("Safe Fix"):
            self.undo_stack.undo()
            self.safe_fix_feedback.setText("已撤销整批安全修复")
            self.safe_fix_undo.hide()
        else:
            self.safe_fix_feedback.setText("安全修复后已有其他编辑，请使用 Ctrl+Z 按顺序撤销")

    def _set_continuous_review(self, enabled: bool) -> None:
        if not self.project:
            return
        self.project.studio_state["continuous_review"] = bool(enabled)
        if enabled:
            self._activate_filter("priority")
            if self.cue_model.rowCount():
                self.select_cue(self.cue_model.cue_at(0).id)
                self._play_review_context()

    def _play_review_context(self) -> None:
        if not self.project or not self.selected_cue_id or not self.video.controller:
            return
        cue = self._cue_lookup.get(self.selected_cue_id)
        if cue is None:
            return
        try:
            playback = self.video.playback_position_snapshot()
            if not bool(playback.paused) or self._review_space_playing:
                # Space is a true play/pause toggle in Review as well. In
                # particular, a second press must not seek and restart the
                # context window while it is already playing.
                self.video.set_paused(True)
                self._sync_play_button(True)
                self._review_space_playing = False
                self._review_play_generation = getattr(self, "_review_play_generation", 0) + 1
                return
        except (RuntimeError, AttributeError):
            pass
        start = max(0, cue.start_ms - 250)
        duration = cue.end_ms - start + 300
        try:
            self.video.seek(start / 1000.0, accurate=True)
            self.video.set_paused(False)
            self._sync_play_button(False)
            self._review_space_playing = True
        except RuntimeError as exc:
            self._show_video_error(str(exc))
            return
        generation = getattr(self, "_review_play_generation", 0) + 1
        self._review_play_generation = generation
        QTimer.singleShot(duration, lambda token=generation: self._pause_review_context(token))

    def _pause_review_context(self, generation: int) -> None:
        if generation != getattr(self, "_review_play_generation", 0) or not self.video.controller:
            return
        try:
            self.video.set_paused(True)
            self._sync_play_button(True)
            self._review_space_playing = False
        except RuntimeError as exc:
            self._show_video_error(str(exc))

    def _confirm_current_review(self, play_next: bool = False) -> None:
        if not self.project or not self.selected_cue_id:
            return
        statuses = self.project.studio_state.setdefault("cue_statuses", {})
        confirmations = self.project.studio_state.setdefault("review_confirmations", {})
        if not isinstance(statuses, dict) or not isinstance(confirmations, dict):
            return
        previous_row = self.cue_model.row_for_cue_id(self.selected_cue_id)
        started=perf_counter()
        current_id=self.selected_cue_id
        statuses[self.selected_cue_id] = "done"
        confirmations[self.selected_cue_id] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.project.studio_state.setdefault('manual_caption_text', {})[current_id]=self._cue_lookup[current_id].text
        self.save_state.setText("未保存")
        self._schedule_autosave()
        self.cue_model.refresh_cue(current_id, (4,))
        if hasattr(self, "review_feedback"):
            self.review_feedback.setText("✓ 已确认 · 下一条优先字幕")
            QTimer.singleShot(700, lambda: self.review_feedback.clear())
        # Preserve the established Enter behavior: confirming a priority
        # review removes it from the queue and advances to the next item.
        # Ctrl+Enter follows this same path and additionally requests playback.
        session = getattr(self, "_review_session", None)
        if self._review_mode and session is not None:
            session.resolve(self.selected_cue_id)
            next_id = session.next_id(self.selected_cue_id)
            if next_id:
                self._select_review_cue_immediately(next_id,play=play_next)
            else:
                self.review_queue_label.setText(
                    f"审核完成  {session.completed} / {session.total}"
                )
            profile=getattr(self,'_review_enter_profile',[])
            profile.append({'cue_id':current_id,'next_id':next_id,'selection_ms':(perf_counter()-started)*1000,
                'autosave':'debounced','ass':'unchanged','waveform':'unchanged','thumbnail':'unchanged'})
            self._review_enter_profile=profile[-200:]
            return
        if self.cue_model.filter_status in {"priority", "critical"} and self.cue_model.rowCount():
            def advance() -> None:
                if self.cue_model.filter_status not in {"priority", "critical"} or not self.cue_model.rowCount():
                    return
                # The confirmed cue is removed from the filtered model. Its
                # former row index therefore points at the next chronological
                # visible item after refresh.
                next_row = max(0, min(self.cue_model.rowCount() - 1, previous_row))
                next_cue = self.cue_model.cue_at(next_row)
                self.select_cue(next_cue.id)
                if play_next or self.continuous_review_toggle.isChecked():
                    self._play_review_context()
            advance()

    def _select_review_cue_immediately(self,cue_id,*,play=False):
        """Commit selection now. Latest selection alone may seek/hydrate later."""
        project=self.project
        self._review_fast_select=True
        try:self.select_cue(cue_id,hydrate=False)
        finally:self._review_fast_select=False
        generation=getattr(self,'_review_selection_generation',0)+1
        self._review_selection_generation=generation
        if hasattr(self,'review_feedback'):self.review_feedback.setText('已切换 · 正在定位')
        def current():return self.project is project and self.selected_cue_id==cue_id and self._review_selection_generation==generation and not self._close_requested
        def locate():
            if not current():return
            cue=self._cue_lookup.get(cue_id)
            if cue:self._seek(cue.start_ms/1000)
        def hydrate():
            if not current():return
            self.cue_controller._select_cue_ui(cue_id,hydrate=True)
            self._refresh_cue_list_summary()
            if play or self.continuous_review_toggle.isChecked():self._play_review_context()
        QTimer.singleShot(0,locate)
        QTimer.singleShot(80,hydrate)

    def _mark_review_resolved(self, cue_id: str) -> None:
        if not self.project:
            return
        statuses = self.project.studio_state.setdefault("cue_statuses", {})
        confirmations = self.project.studio_state.setdefault("review_confirmations", {})
        if isinstance(statuses, dict) and isinstance(confirmations, dict):
            statuses[str(cue_id)] = "done"
            confirmations[str(cue_id)] = datetime.now(timezone.utc).isoformat(timespec="seconds")

    def _exit_review(self) -> None:
        if self._review_mode:
            self._set_review_mode(False)
            self.timeline.setFocus(Qt.FocusReason.ShortcutFocusReason)

    def _skip_current_review(self) -> None:
        if not self.project or not self.selected_cue_id:
            return
        session = getattr(self, "_review_session", None)
        if self._review_mode and session is not None:
            next_id = session.next_id(self.selected_cue_id, include_resolved=True)
            if next_id:
                self.select_cue(next_id)
            return
        if self.cue_model.filter_status not in {"priority", "critical"}:
            self._activate_filter("priority")
        rows = self.cue_model.rowCount()
        if rows <= 1:
            return
        current = self.cue_model.row_for_cue_id(self.selected_cue_id)
        next_row = (max(0, current) + 1) % rows
        self.select_cue(self.cue_model.cue_at(next_row).id)
        if self.continuous_review_toggle.isChecked():
            self._play_review_context()

    def _adopt_model_text(self, value: str, label: str) -> bool:
        if not self.project or not self.selected_cue_id:
            return False
        cue_id = self.selected_cue_id
        cue = self._cue_lookup.get(cue_id)
        value = str(value or "").strip()
        if cue is None or not value:
            return False
        if value != cue.text:
            self._commit_manual_term_learning(cue_id)

        def changed() -> None:
            current = self._cue_lookup.get(cue_id)
            if current is not None:
                self._manual_text_baselines[cue_id] = current.text
            self._cue_changed(cue_id, columns=(3, 4))

        self.undo_stack.push(
            AdoptReviewCandidateCommand(
                self.project,
                cue_id,
                value,
                datetime.now(timezone.utc).isoformat(timespec="seconds"),
                changed,
                text_applied=lambda text: self._manual_text_baselines.__setitem__(
                    cue_id, text
                ),
            )
        )
        self.review_feedback.setText(f"✓ 已采用 {label}")
        QTimer.singleShot(900, lambda: self.review_feedback.clear())
        return True

    def _adopt_review_candidate(self, index: int) -> None:
        candidates = getattr(self, "_review_candidates", ())
        if not 0 <= int(index) < len(candidates):
            return
        candidate = candidates[int(index)]
        if not self.project or not self.selected_cue_id:
            return
        cue = self._cue_lookup.get(self.selected_cue_id)
        if cue is None:
            return
        previous_row = self.cue_model.row_for_cue_id(cue.id)
        if self._adopt_model_text(candidate.text, " · ".join(candidate.sources)):
            self.review_feedback.setText(f"✓ 已采用候选 {int(index) + 1} · 下一条")
            self._advance_review_after_resolution(previous_row)

    def _advance_review_after_resolution(self, previous_row: int, *, play: bool = False) -> None:
        session = getattr(self, "_review_session", None)
        if self._review_mode and session is not None:
            current_id = self.selected_cue_id
            session.resolve(current_id)
            next_id = session.next_id(current_id)
            if next_id:
                self._select_review_cue_immediately(next_id,play=play)
            else:
                self.review_queue_label.setText(
                    f"审核完成  {session.completed} / {session.total}"
                )
            return
        if not self._review_mode or self.cue_model.filter_status not in {"priority", "critical"}:
            return
        self.cue_model.refresh()
        self._refresh_cue_list_summary()
        if not self.cue_model.rowCount():
            return
        next_row = max(0, min(self.cue_model.rowCount() - 1, previous_row))
        self.select_cue(self.cue_model.cue_at(next_row).id)
        if play or self.continuous_review_toggle.isChecked():
            self._play_review_context()
