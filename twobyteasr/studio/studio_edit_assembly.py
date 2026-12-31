"""Edit assembly flow: mark in/out, IO candidates, timeline markers,
highlight generation, and danmaku binding for Subtitle Studio."""

from __future__ import annotations

import copy
from pathlib import Path
from PySide6.QtWidgets import (QMessageBox)
from ..timeline.studio_edit_commands import (add_marker_command, generate_edit_command, replace_candidates_command, restore_full_sequence_command)
from ..timeline.studio_edit_sequence import (HighlightCandidate, TimelineMarker, sequence_of)
from .studio_highlight_ui import HighlightAnalyzeWorker
from ..timeline.studio_sequence_mapper import (source_to_timeline, timeline_to_source)
from ..design.studio_theme import studio_message_box
from .studio_analysis_request import begin_request, current_request, cancel_request, retain_worker

from ..i18n import bind_text

from ..i18n import tr

def _clock(ms: int) -> str:
    total = max(0, int(ms)) // 1000
    hours, rest = divmod(total, 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes:02d}:{seconds:02d}"


class StudioEditAssemblyMixin:
    """Feature-domain mixin; host class provides widgets and state."""

    def _save_current_frame(self):
        self.frame_capture.save()

    def _mark_in(self) -> None:
        self._mark_range_point(0)

    def _mark_out(self) -> None:
        self._mark_range_point(1)

    def _mark_range_point(self, index: int) -> None:
        """I / O at the playhead; the same key again at the same place clears
        that point (2026-10-09, M16, user). One undo step either way."""
        project = self.project
        if project is None:
            return
        editor = getattr(self, '_highlight_range_editor', None)
        if editor is not None and editor.isVisible():
            editor.mark_point(index)
            return
        from ..projects.project_range import set_range, range_points, text_input_focused, clock_text, RANGE_TOGGLE_MS
        if text_input_focused(): return
        points = list(range_points(project))
        here = int(self.timeline.playhead_ms)
        cleared = points[index] is not None and abs(points[index] - here) <= RANGE_TOGGLE_MS
        points[index] = None if cleared else here
        if not cleared:
            from ..timeline.media_edit_time import range_point
            from ..timeline.studio_edit_sequence import timeline_duration_ms
            points = range_point(points, index, here, timeline_duration_ms(project))
        set_range(project, points[0], points[1], self.undo_stack)
        name = '入点' if index == 0 else '出点'
        key = 'I' if index == 0 else 'O'
        if cleared:
            bind_text(self.save_state, '已取消{name}', name=tr(name))
        else:
            bind_text(self.save_state, '{name} {time} · 同一位置再按 {key} 取消', name=tr(name), time=clock_text(points[index]), key=key)
        self.timeline.update()

    def _clear_range(self) -> None:
        project = self.project
        if project is None:
            return
        from ..projects.project_range import set_range
        set_range(project, None, None, self.undo_stack)
        bind_text(self.save_state, '已清除入出点范围')
        self.timeline.update()

    def _add_io_candidate(self) -> None:
        project = self.project
        if project is None:
            return
        sequence = sequence_of(project)
        start = sequence.in_point_ms
        end = sequence.out_point_ms
        if start is None or end is None or end - start < 40:
            return
        from ..timeline.studio_edit_sequence import recording_sequence
        mapping_sequence = recording_sequence(project)[1]
        mapped_in = timeline_to_source(mapping_sequence, start)
        mapped_out = timeline_to_source(mapping_sequence, max(start + 1, end - 1))
        if mapped_in is None or mapped_out is None:
            return
        from ..media.danmaku_binding import normalized_source
        from .highlight_workflow import timeline_range
        tail=next(s for s in mapping_sequence.segments if s.id==mapped_out.segment_id)
        source_out=tail.source_in_ms+round((end-tail.timeline_in_ms)*tail.source_duration_ms/max(1,tail.duration_ms))
        if (normalized_source(mapped_in.source_path)!=normalized_source(mapped_out.source_path)
                or timeline_range(project,mapped_in.source_path,mapped_in.source_ms,source_out)!=(start,end)):
            self.highlight_panel.show_edit_result(tr('选区跨越不同素材或已删除内容，请分别设置起止。'),ok=False)
            return
        asset=next((a for a in project.media_pool if normalized_source(a.canonical_source)==normalized_source(mapped_in.source_path)),None)
        from .highlight_evidence import stable_id
        candidate_id='manual-'+stable_id(mapped_in.source_path,mapped_in.source_ms,source_out)[3:]
        existing=next((c for c in sequence.clip_candidates if c.id==candidate_id or
                       (c.status=='accepted' and c.clip_range==(mapped_in.source_ms,source_out)
                        and normalized_source(c.source_path or project.media.path)==normalized_source(mapped_in.source_path))),None)
        if existing is not None:
            self._set_candidate_status(existing.id,'accepted')
            return
        candidate = HighlightCandidate(
            id=candidate_id,
            title="手动选取的片段",
            source_in_ms=mapped_in.source_ms,
            source_out_ms=source_out,
            source_path=mapped_in.source_path,
            source_duration_ms=asset.duration_ms if asset else 0,
            range_status='manual',
            user_adjusted=True,
            score=1.0,
            reason="I / O",
            status="accepted",
            origin="manual",
        )
        candidates = list(sequence.clip_candidates) + [candidate]
        self.undo_stack.push(replace_candidates_command(project, candidates, "加入剪辑候选", self._sequence_changed))
        from .studio_analysis_request import highlight_surface
        panel = highlight_surface(self)
        if panel is not None:
            panel.set_project_status(project, sequence.danmaku_path)

    def _add_timeline_marker(self) -> None:
        project = self.project
        if project is None:
            return
        marker = TimelineMarker(
            id=f"mk-{self.timeline.playhead_ms}",
            time_ms=int(self.timeline.playhead_ms),
            label="标记",
            kind="note",
        )
        self.undo_stack.push(add_marker_command(project, marker, self._sequence_changed))

    def _on_candidate_clicked(self, candidate_id: str, play: bool = False) -> None:
        from .highlight_workflow import preview
        preview(self, candidate_id, play=play)

    def _highlight_context(self, candidate_id: str) -> None:
        from .highlight_workflow import preview
        preview(self, candidate_id, play=True, context=True)

    def _edit_highlight_range(self, candidate_id: str) -> None:
        from .highlight_workflow import edit_range
        edit_range(self, candidate_id)

    def _change_highlight_source(self, source: str) -> None:
        project=self.project
        if project is None or not source:return
        from ..media.danmaku_binding import primary_source, normalized_source, analysis_sources
        if normalized_source(primary_source(project))==normalized_source(source):return
        if not any(normalized_source(a.canonical_source)==normalized_source(source) for a in analysis_sources(project)):return
        self._cancel_highlight_analysis()
        project.studio_state['highlight_source_path']=source
        self._schedule_danmaku_discovery()
        self._refresh_danmaku_status()

    def _set_candidate_status(self, candidate_id: str, status: str) -> None:
        project = self.project
        if project is None:
            return
        sequence = sequence_of(project)
        target=next((item for item in sequence.clip_candidates if item.id==candidate_id),None)
        if target is None or target.status==status:return
        if status=='accepted' and not target.clip_range:
            self._edit_highlight_range(candidate_id)
            return
        shown = target
        if status in ("accepted", "ignored") and hasattr(self.highlight_panel, "displayed_candidate"):
            shown = self.highlight_panel.displayed_candidate(project, target)
            if shown is None:
                return
        candidates = []
        for item in sequence.clip_candidates:
            clone = copy.deepcopy(item)
            if item.id == candidate_id:
                if status == "accepted" and shown.clip_range != target.clip_range:
                    clone = copy.deepcopy(shown)
                    clone.user_adjusted = True
                clone.status = status
            candidates.append(clone)
        self.undo_stack.push(replace_candidates_command(project, candidates, "更新剪辑候选", self._sequence_changed))
        self.highlight_panel.set_project_status(project, sequence.danmaku_path)
        if hasattr(self.highlight_panel, "offer_taste"):
            self.highlight_panel.offer_taste(project, candidate_id,
                                             {"accepted": "accept", "ignored": "dislike"}.get(status),
                                             self.undo_stack, target)
        if status=='accepted':
            self.highlight_panel.show_edit_result(tr('已加入待生成清单；点击「生成清单中的剪辑」后会出现在时间轴。'))
        self.timeline.update()

    def _remove_candidate_from_bin(self, candidate_id: str) -> None:
        self._set_candidate_status(candidate_id, "suggested")

    def _clear_candidate_bin(self) -> None:
        project = self.project
        if project is None:
            return
        sequence = sequence_of(project)
        candidates = []
        for item in sequence.clip_candidates:
            clone = copy.deepcopy(item)
            if clone.status == "accepted":
                clone.status = "suggested"
            candidates.append(clone)
        self.undo_stack.push(
            replace_candidates_command(
                project,
                candidates,
                "清空剪辑候选",
                self._sequence_changed,
            )
        )

    def _move_candidate_in_bin(self, candidate_id: str, direction: int) -> None:
        project = self.project
        if project is None:
            return
        sequence = sequence_of(project)
        candidates = [copy.deepcopy(item) for item in sequence.clip_candidates]
        accepted_positions = [
            index for index, item in enumerate(candidates) if item.status == "accepted"
        ]
        current = next(
            (index for index, position in enumerate(accepted_positions) if candidates[position].id == candidate_id),
            -1,
        )
        target = current + (-1 if int(direction) < 0 else 1)
        if current < 0 or not 0 <= target < len(accepted_positions):
            return
        left = accepted_positions[current]
        right = accepted_positions[target]
        candidates[left], candidates[right] = candidates[right], candidates[left]
        self.undo_stack.push(
            replace_candidates_command(
                project,
                candidates,
                "调整剪辑候选顺序",
                self._sequence_changed,
            )
        )

    def _generate_highlight_edit(self) -> None:
        self._apply_highlight_plan(None)

    def _apply_highlight_plan(self, candidates):
        project = self.project
        if project is None:
            return
        from ..timeline.studio_edit_sequence import timeline_duration_ms
        panel = self.highlight_panel
        from ..media.danmaku_binding import analysis_media
        full_ms = int(analysis_media(project).duration_ms or 0)
        try:
            if candidates is None:
                from .highlight_links import event_trace
                if any(c.status=="accepted" and event_trace(c) for c in sequence_of(project).clip_candidates):
                    from .highlight_story import arrange
                    candidates = arrange(project).candidates()
            command = generate_edit_command(project, candidates=candidates, changed=self._sequence_changed, page=self,
                                            locked_speakers=self.timeline.locked_speakers)
        except ValueError as exc:
            panel.show_edit_result(tr(str(exc)), ok=False)
            self.save_state.setText(tr(str(exc)))
            return
        if command is not None:
            self.undo_stack.push(command)
            self._reload_edit_playback()
        # The result is the whole new timeline: show it from its first frame.
        self._present_whole_timeline(0)
        sequence = sequence_of(project)
        duration = timeline_duration_ms(project)
        left_out = getattr(command, 'left_out_captions', 0) if command is not None else 0
        panel.show_edit_result(tr(
            '已生成剪辑：{count} 段，共 {duration}（完整录播 {full}）。Ctrl+Z 撤销，「返回完整录播」可恢复。'
            if command is not None else '时间轴已是候选箱的剪辑结果：{count} 段，共 {duration}（完整录播 {full}）。',
            count=len(sequence.segments), duration=_clock(duration), full=_clock(full_ms))
            + (tr('{count} 条字幕不在保留区间，返回完整录播可恢复。', count=left_out) if left_out else ''), ok=True)
        from .studio_highlight_ui import _duration_label
        # Independent tracks can extend past the last generated picture.
        # Never imply those tracks were trimmed with the primary source.
        span = _duration_label(sequence.timeline_duration_ms)
        if duration > sequence.timeline_duration_ms:
            span = tr('主画面 {picture} · 工程 {total}', picture=span, total=_duration_label(duration))
        bind_text(self.save_state, '已生成剪辑 · {count} 段 · {duration}', count=len(sequence.segments),
                  duration=span)
        details = panel.edit_result.text()
        panel.show_edit_result(tr('已生成 {count} 段 · {duration}。Ctrl+Z 可撤销。',
                                  count=len(sequence.segments), duration=span))
        panel.edit_result.setToolTip(details)
        return True

    def _restore_full_sequence(self) -> None:
        project = self.project
        if project is None:
            return
        panel = self.highlight_panel
        try:
            command = restore_full_sequence_command(project, self._sequence_changed, page=self,
                                                    locked_speakers=self.timeline.locked_speakers)
        except ValueError as exc:
            panel.show_edit_result(tr(str(exc)), ok=False)
            self.save_state.setText(tr(str(exc)))
            return
        if command is not None:
            self.undo_stack.push(command)
            self._reload_edit_playback()
        self._present_whole_timeline(None)
        from ..timeline.studio_edit_sequence import timeline_duration_ms
        panel.show_edit_result(tr('已返回完整录播（{duration}）。', duration=_clock(timeline_duration_ms(project))), ok=True)

    def _present_whole_timeline(self, playhead_ms) -> None:
        """Fit the edited timeline in view and hold the player on one frame."""
        try:
            if self.video.controller and not bool(self.video.playback_position_snapshot().paused):
                self.video.set_paused(True)
                self._sync_play_button(True)
        except (RuntimeError, AttributeError):
            pass
        self._fit_timeline()
        if playhead_ms is not None:
            self.timeline.set_playhead(int(playhead_ms))
            self._seek(int(playhead_ms) / 1000.0)

    def _refresh_danmaku_status(self) -> None:
        from .studio_analysis_request import highlight_surface
        panel = highlight_surface(self)
        if panel is not None:
            from ..media.danmaku_binding import effective_path, primary_source, normalized_source
            panel.set_project_status(self.project, effective_path(self.project) if self.project else "")
            if hasattr(panel, 'story_requested') and not getattr(panel, '_story_bound', False):
                from .highlight_story import open_planner
                panel.story_requested.connect(lambda: open_planner(self))
                if hasattr(panel, 'storyline_requested'):
                    panel.storyline_requested.connect(lambda: open_planner(self, story=True))
                panel._story_bound = True
            source = normalized_source(primary_source(self.project))
            if source != getattr(self, '_highlight_bound_source', ''):
                self._highlight_bound_source = source
                if source:
                    self._schedule_danmaku_discovery()

    def _schedule_danmaku_discovery(self, manual_path: str = "") -> None:
        """Find/validate the same-name XML beside the ORIGINAL source, off the GUI thread.

        ``manual_path`` validates a file the user chose (or dropped) instead.
        Results are applied only to the project and source they were made for.
        """
        import threading
        from ..media.danmaku_binding import (
            DanmakuDiscovery, binding_of, discover_for_source, inspect_xml,
            needs_discovery, normalized_source, primary_source)
        project = self.project
        if project is None:
            self._refresh_danmaku_status()
            return
        legacy = "" if binding_of(project) else str(sequence_of(project).danmaku_path or "")
        if normalized_source(primary_source(project))!=normalized_source(project.media.path):
            legacy=""
        manual = str(manual_path or legacy)
        if not manual and not needs_discovery(project):
            self._refresh_danmaku_status()
            return
        project_id, source = project.project_id, primary_source(project)
        self._danmaku_generation = generation = getattr(self, "_danmaku_generation", 0) + 1
        owner_identity = id(project)
        explicit = bool(manual_path)

        def work() -> None:
            if manual:
                count, duration, error = inspect_xml(manual)
                result = DanmakuDiscovery(normalized_source(source), "manual" if explicit else "legacy_manual",
                                          path=str(Path(manual).resolve()), count=count,
                                          duration_ms=duration, error=error)
            else:
                result = discover_for_source(source)
            try:
                self.danmaku_discovery_signal.emit(project_id, (generation, owner_identity, result))
            except RuntimeError:
                pass

        threading.Thread(target=work, daemon=True, name="studio-danmaku-discovery").start()
        if not manual:
            self._refresh_danmaku_status()

    def _danmaku_discovery_ready(self, project_id: str, discovery) -> None:
        project = self.project
        if isinstance(discovery, tuple):
            generation, owner_identity, discovery = discovery
            if generation != getattr(self, '_danmaku_generation', 0) or id(project) != owner_identity:return
        if project is None or project.project_id != project_id:
            return  # a late result for another project is discarded
        from ..media.danmaku_binding import apply_discovery, bind_manual, normalized_source, primary_source
        from ..projects.studio_runtime_state import DirtyDomain, state_for
        if discovery.source_path != normalized_source(primary_source(project)):
            return  # the source changed while searching
        from .danmaku_transaction import submit
        if submit(self,discovery):
            self._refresh_danmaku_status()
            return
        manual = discovery.status in {"manual", "legacy_manual"}
        # A user choice is an edit (saved); an automatic match is re-found on
        # open and saved with the next edit, without forcing an autosave.
        dirty = DirtyDomain.CLIP_STATUS
        if discovery.status == "manual":
            dirty |= DirtyDomain.AUTOSAVE
        with state_for(project).transaction(project, action_id="danmaku_binding", dirty=dirty,
                studio_state_keys=("danmaku_binding","media_xml_candidates","media_xml_match")):
            if manual:
                bind_manual(project, discovery.path, discovery.count, discovery.duration_ms, discovery.error)
            else:
                apply_discovery(project, discovery)
        self._refresh_danmaku_status()

    def _import_danmaku_xml(self, path: str) -> None:
        if self.project is None or not path:
            return
        self._schedule_danmaku_discovery(manual_path=str(path))

    def _unbind_danmaku_xml(self) -> None:
        project = self.project
        if project is None:
            return
        from ..media.danmaku_binding import unbind
        from .danmaku_transaction import submit
        if submit(self,None):
            self._refresh_danmaku_status()
            return
        from ..projects.studio_runtime_state import DirtyDomain, state_for

        with state_for(project).transaction(
            project,
            action_id="unbind_danmaku_xml",
            dirty=(
                DirtyDomain.PROJECT_METADATA
                | DirtyDomain.CLIP_STATUS
                | DirtyDomain.AUTOSAVE
            ),
        ):
            unbind(project)
        self._refresh_danmaku_status()

    def _analyze_highlights(self, options: dict) -> None:
        project = self.project
        if project is None:
            self.highlight_panel.analysis_finished()
            return
        from ..media.danmaku_binding import effective_path
        payload = {
            "danmaku_path": effective_path(project),
            "mode": options.get("mode") or "subtitles_xml",
            "target_count": int(options.get("target_count") or 20),
            "min_seconds": int(options.get("min_seconds") or 30),
            "max_seconds": int(options.get("max_seconds") or 180),
            "ai_service": str(options.get("ai_service") or ""),
            "model": str(options.get("model") or ""),
            "danmaku_offset_ms": int(options.get("danmaku_offset_ms") or 0),
            "runtime_settings": self.runtime_settings,
        }
        request = begin_request(self, "highlight")
        request.analysis_input = {"danmaku_path": payload["danmaku_path"], "mode": payload["mode"]}
        from .highlight_evidence import worker_snapshot
        snapshot = worker_snapshot(project)
        options = copy.deepcopy(payload)
        lookup = getattr(self.timeline, 'waveform_cache_for_source', None)
        if lookup and options['mode'] != 'xml':
            cache = lookup(snapshot.media.path, 0)
            if cache is not None:
                from .highlight_signals import waveform_snapshot
                options['waveform'] = waveform_snapshot(cache)
        self._highlight_worker = HighlightAnalyzeWorker(snapshot, options)
        self._highlight_worker.finished_ok.connect(lambda result: self._highlights_ready(result, request))
        self._highlight_worker.failed.connect(lambda message: self._highlights_failed(message, request))
        self._highlight_worker.progress.connect(lambda label,percent:
            self.highlight_panel.set_progress(label,percent) if current_request(self,'highlight',request) else None)
        retain_worker(self, self._highlight_worker)
        self._highlight_worker.start()

    def _cancel_highlight_analysis(self) -> None:
        cancel_request(self, "highlight")
        self.highlight_panel.analysis_finished()
        bind_text(self.highlight_panel.status, '分析已取消')

    def _highlights_ready(self, result: dict, request=None) -> None:
        if not current_request(self, "highlight", request):
            self._finish_stale_highlights(request)
            return
        self._highlight_request = None
        self.highlight_panel.analysis_finished()
        project = self.project
        if project is None:
            return
        candidates = list(result.get("candidates") or [])
        self.highlight_panel.set_analysis_note(
            str(result.get("llm_status") or ""),
            str(result.get("llm_error") or ""),
        )
        from ..projects.studio_runtime_state import DirtyDomain, state_for
        # Provenance of these candidates: which XML (and how many comments)
        # really went into the analysis.
        provenance = {key: result.get(key) for key in (
            "danmaku_count", "danmaku_duration_ms", "local_count", "llm_status", "llm_error", "ai_service", "model",
            "source_path", "source_duration_ms", "danmaku_offset_ms", "signals", "signal_summary")}
        provenance.update(getattr(request, "analysis_input", {}) or {}, candidates=len(candidates))
        with state_for(project).transaction(project, action_id="highlight_provenance",
                                            dirty=DirtyDomain.PROJECT_METADATA):
            project.studio_state["highlight_analysis"] = provenance
        self.undo_stack.push(replace_candidates_command(project, candidates, "更新剪辑建议", self._sequence_changed,
                                                        preserve_decisions=True))
        self._refresh_danmaku_status()
        if candidates:
            self.highlight_panel.show_candidates_stage()
        self.timeline.update()

    def _highlights_failed(self, message: str, request=None) -> None:
        if not current_request(self, "highlight", request):
            self._finish_stale_highlights(request)
            return
        self._highlight_request = None
        self.highlight_panel.analysis_finished()
        studio_message_box(self, QMessageBox.Icon.Warning, tr('剪辑助手'), str(message))

    def _finish_stale_highlights(self, request) -> None:
        if request is not None and getattr(self, "_highlight_request", None) is request:
            self._highlight_request = None
            if self.project is request.project and not getattr(self, "_close_requested", False):
                self.highlight_panel.analysis_finished()
                bind_text(self.highlight_panel.status, '工程已修改，已丢弃过期分析，请重新分析。')
