"""Video track editing, transform panel, multitrack preview, and mpv
compositor sync for Subtitle Studio."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
import os
import time as _time
from PySide6.QtCore import QThread
from PySide6.QtCore import Signal
from PySide6.QtGui import QColor, QCursor, QPixmap
from PySide6.QtWidgets import (QInputDialog)
from ..diagnostics.playback_probe import measured
from ..media.animated_gif import is_one_picture
from ..playback.audio_playback_graph import solo_track_ids, tracks_with_solo
from ..timeline.studio_edit_commands import (delete_video_segments_command, razor_video_command, set_video_lock_command)
from ..timeline.studio_clip_edit import video_track_locked
from ..timeline.studio_edit_sequence import (sequence_of, timeline_duration_ms)
from ..projects.studio_project import SubtitleProject
from ..timeline.clip_time_mapper import preview_source_seconds
from ..timeline.studio_sequence_mapper import timeline_to_source
from ..design.studio_theme import create_studio_menu
from .studio_widgets import _icon
from ..playback.transport_coordinator import Forwarded, TransportCoordinator, clock_domain_of, transport_of
from ..rendering.visual_runtime import VisualOwner
from .studio_analysis_request import begin_request, current_request, retain_worker
from .studio_rough_cut_marks import edit_marks

from ..i18n import bind_text

from ..i18n import tr

def _primary_clock_matches_timeline(sequence):
    """Only identity timing can publish primary decoder PTS as project time."""
    # Contiguous coverage also holds for an entire recording played at 2x.
    # Check every boundary: rates can cancel out over the whole recording.
    return sequence.is_linear_source() and all(
        piece.source_out_ms == piece.timeline_out_ms for piece in sequence.segments
    )


def cached_composition_binding(cached, generation, scene, rate, decision, overlay_epoch):
    return (cached["clip_id"], generation, scene.size(), scene.geometry(), scene.devicePixelRatioF(),
            rate, decision, scene._preview_scale, overlay_epoch, scene._render_model_epoch) if cached else None


class StudioVideoFlowMixin:
    """Feature-domain mixin; host class provides widgets and state."""

    @property
    def undo_stack(self):
        """Standalone hosts only. Studio overrides this with the session stack."""
        try:
            return vars(self)["undo_stack"]
        except KeyError:
            raise AttributeError("undo_stack") from None

    @undo_stack.setter
    def undo_stack(self, stack):
        from .studio_rough_cut_marks import protect_standalone_stack
        protect_standalone_stack(stack)
        vars(self)["undo_stack"] = stack

    def _commit_clip_edit(self, track_id, action, **values):
        from ..timeline.studio_clip_edit import clip_edit_command
        if self.project is None:
            return False
        try:
            from .native_intent import clip
            if clip(self,track_id,action,values):
                self._last_clip_edit_skipped_captions=False
                return True
            command = clip_edit_command(self.project, track_id, action, page=self, **values)
        except (ValueError, KeyError) as exc:
            self.save_state.setText(str(exc))
            self.save_state.setToolTip(str(exc))
            return False
        self.undo_stack.push(command)
        self._last_clip_edit_skipped_captions=bool(getattr(command,"skipped_caption_speakers",()))
        return True

    def _razor_video_at(self, milliseconds: int) -> None:
        """Legacy callers use the active video lane; mouse supplies exact hit."""
        if self.project is None:
            return
        from ..timeline.studio_media_pool import primary_video_track_id
        track_id = self.timeline.selected_video_track_id or primary_video_track_id(self.project)
        track = next((t for t in self.project.video_tracks if t.id == track_id), None)
        clip = next((c for c in track.clips if c.timeline_in_ms < milliseconds < c.timeline_out_ms), None) if track else None
        if clip is None:
            bind_text(self.save_state, '播放头不在视频片段内部，未分割')
            return
        self._razor_video_clip_at(track_id, clip.id, milliseconds)

    def _razor_video_clip_at(self, track_id, clip_id, milliseconds):
        self._commit_clip_edit(track_id, 'split', clip_id=clip_id, time_ms=milliseconds)

    def _razor_audio_clip_at(self, track_id, clip_id, milliseconds):
        if self.project is None:
            return
        from ..timeline.studio_clip_edit import split_audio_command
        try:
            command = split_audio_command(self.project, track_id, clip_id, milliseconds, page=self)
        except (ValueError, KeyError, StopIteration) as exc:
            self.save_state.setText(str(exc))
            return
        self.undo_stack.push(command)

    def _split_video_at_playhead(self) -> None:
        if not self._commit_playhead_edit('split'):
            return
        if not getattr(self, '_cut_tutorial_queued', False):
            from PySide6.QtCore import QTimer
            from ..app.newbie_tasks import mark, _practising
            if not _practising():
                self._cut_tutorial_queued = True
                QTimer.singleShot(0, self, lambda: mark('cut_video'))

    def _freeze_frame_at_playhead(self) -> bool:
        """Hold the picture under the playhead as its own clip on a track above (2026-12-08, user).

        The new clip is selected, so the object mask tool works on that one frame at once.
        """
        if self.project is None:
            return False
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        from ..timeline.freeze_frame import freeze_at
        masks = getattr(self.video, 'object_masks', None)
        if masks and masks.opened and (masks.current() or masks.selection_waiting()):
            return masks.freeze_selection()
        self.video.set_paused(True)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            command = freeze_at(self.project, int(self.timeline.playhead_ms),
                                getattr(self.timeline, 'selected_video_clip_id', None))
        except (ValueError, KeyError, StopIteration, RuntimeError, OSError) as exc:
            self.save_state.setText(str(exc))
            return False
        finally:
            QApplication.restoreOverrideCursor()
        self.undo_stack.push(command)
        self._video_clip_selected(command.track_id, command.clip_id)
        masks = getattr(self.video, 'object_masks', None)
        if masks is not None and getattr(masks, 'opened', False):
            masks.refresh()                    # mask editing goes on, on the frozen picture
        text = str(tr('已在播放头生成 {seconds} 秒静止帧（{track}）。拖片段的左右边缘可以改长短，右键「持续时间」可以填准确的秒数；用对象蒙版工具（P）可以直接抠这一帧。',
                      seconds=f'{command.duration_ms / 1000:g}', track=command.track_id))
        self.save_state.setText(text)
        hint = getattr(self, '_show_studio_hint', None)
        if callable(hint):
            hint(text)
        return True

    def _commit_playhead_edit(self, action):
        if self.project is None:
            return
        from ..timeline.studio_clip_edit import push_playhead_edit
        try:
            push_playhead_edit(self.undo_stack, self.project, action, self.timeline.playhead_ms, page=self)
        except (ValueError, KeyError) as exc:
            self.save_state.setText(str(exc))
            return False
        return True

    def _ripple_video_to_playhead(self, edge):
        """Q / W on the film. What happened goes into the diagnostics by name (2026-12-23)."""
        if self.project is None:
            return False
        from ..diagnostics.studio_events import note_result
        from ..timeline.studio_clip_edit import push_playhead_edit
        kept = dict(caption_selected=bool(self.selected_cue_id), manual_caption=bool(self._manual_selection_hold))
        canvas = getattr(self, 'video', None)
        frames = getattr(getattr(canvas, 'controller', None), 'owned_frames', None)
        cut_ms = self.timeline.playhead_ms
        fenced = frames is not None and edge == 'end'
        previous_index = self.undo_stack.index() if fenced else None
        if fenced:
            cut_ms = frames.cut_point(self, cut_ms)
            # One project coordinate for the Rust proposal and the cursor
            # that maps the retained timeline on undo, redo and resume.
            if cut_ms != self.timeline.playhead_ms:
                self.timeline.set_playhead(cut_ms)
            frames.retain(True)
        try:
            push_playhead_edit(self.undo_stack, self.project, 'ripple_start' if edge == 'start' else 'ripple_end',
                               cut_ms, page=self)
        except (ValueError, KeyError) as exc:
            note_result(getattr(exc, 'reason', 'edit_failed'), exception_type=type(exc).__name__, **kept)
            self.save_state.setText(str(exc.args[0] if exc.args else exc))
            return False
        finally:
            if fenced and self.undo_stack.index() == previous_index:
                frames.retain(False)
        note_result('film_rippled', **kept)
        return True

    def _delete_timeline_gap(self):
        gap = self.timeline.selected_gap
        if gap and self._commit_clip_edit(gap[0], 'gap', start=gap[1], end=gap[2]):
            if not getattr(self,'_last_clip_edit_skipped_captions',False):
                bind_text(self.save_state, '已闭合空白，参与波纹的轨道与字幕已同步')

    # -------------------------------------------- 自动剪口播气口（四十四轮）

    def _detect_autocut_silence(self, min_silence_s: float, padding_s: float) -> None:
        """Analyze a detached, edited audio graph; applying is a separate action."""
        project = self.project
        panel = getattr(self, "highlight_panel", None)
        if project is None or panel is None:
            return
        player = getattr(self, '_autocut_player', None)
        if player is not None:player.stop()
        import copy, tempfile
        snapshot = copy.deepcopy(project)
        mode = panel.autocut_mode.currentData()
        audio_track = panel.autocut_audio_track.currentData()
        host_reference = dict(getattr(panel, "autocut_reference", {}))
        # Don't share a mutable cache with an in-flight or cancelled analysis.
        previous_cache = getattr(self, "_autocut_cache", {})
        work = Path(tempfile.mkdtemp(prefix='2byte-autocut-'))
        request = begin_request(self, "autocut")
        self._autocut_preview_request = None
        self._autocut_preview_ranges = ()
        panel.show_autocut_result("正在检测…")
        panel.set_autocut_busy(True, "准备分析当前时间轴音频…")

        class _AutocutWorker(QThread):
            finished_ok = Signal(object)
            failed = Signal(str)
            progress = Signal(str, float, float)

            def run(self):
                try:
                    from .studio_speech_cut import analyze_speech_pauses
                    self.cache = copy.deepcopy(previous_cache)
                    ranges = analyze_speech_pauses(snapshot, work, mode=mode,
                        host_reference=host_reference, audio_cache=self.cache, locked_auditions=True,
                        minimum_s=min_silence_s,padding_s=padding_s,audio_track_id=audio_track,
                        request=request,progress=self.progress.emit)
                    if not request.is_cancelled:
                        self.finished_ok.emit(ranges)
                except Exception as exc:  # noqa: BLE001 - 线程必须回报可读错误
                    self.failed.emit(" ".join(str(exc).split())[:200])

        worker = _AutocutWorker()

        def _accepted():
            if current_request(self, "autocut", request):
                return True
            if getattr(self, "_autocut_request", None) is request:
                self._autocut_request = None
                if self.project is request.project and not getattr(self, "_close_requested", False):
                    panel.set_autocut_busy(False)
                    panel.show_autocut_result("工程已修改，已丢弃过期检测，请重新检测。")
            return False

        def _ok(analysis):
            if not _accepted():
                return
            timeline_ranges = [(c['start_ms'],c['end_ms']) for c in analysis['candidates']]
            self._autocut_preview_request = request
            self._autocut_cache = worker.cache
            self._autocut_preview_ranges = tuple(r for r,c in zip(timeline_ranges,analysis["candidates"])
                                                  if not c.get("readonly"))
            total = sum(b - a for a, b in timeline_ranges)
            self._autocut_analysis = analysis
            panel.set_autocut_busy(False)
            panel.show_autocut_preview(timeline_ranges, total, analysis['duration_ms'],analysis=analysis)

        def _fail(message):
            if not _accepted():
                return
            self._autocut_request = None
            panel.show_autocut_result(f"检测失败：{message}")
            panel.set_autocut_busy(False)

        worker.finished_ok.connect(_ok)
        worker.failed.connect(_fail)
        worker.progress.connect(lambda stage,done,total: panel.set_autocut_busy(True,
            f'{stage} · {done:.1f} / {total:.1f} 秒 · 可取消') if current_request(self,'autocut',request) else None)
        self._autocut_worker = worker
        retain_worker(self, worker)
        worker.start()

    def _apply_autocut(self, timeline_ranges) -> None:
        """应用气口剪切（波纹删除+字幕位移，可撤销）。"""
        project = self.project
        panel = getattr(self, "highlight_panel", None)
        if project is None or panel is None:
            return
        request = getattr(self, "_autocut_preview_request", None)
        if not current_request(self, "autocut", request):
            panel.show_autocut_result("检测已过期，请在当前工程重新检测。")
            return
        ranges = [(int(a), int(b)) for a, b in (timeline_ranges or []) if int(b) > int(a)]
        if not ranges or not set(ranges) <= set(getattr(self, "_autocut_preview_ranges", ())):
            return
        from ..timeline.studio_clip_edit import ripple_ranges_command

        if (getattr(self, "_rough_cut_seam_session", None) or {}).get("gap"):
            self._stop_rough_cut_seam_preview()
        count = len(ranges)
        try:
            command = ripple_ranges_command(project, ranges, page=self)
        except (ValueError,KeyError) as exc:
            panel.autocut_status.setText(str(exc))
            return
        before = timeline_duration_ms(project)
        self._autocut_preview_request = self._autocut_request = None
        self.undo_stack.push(command)
        after = timeline_duration_ms(project)
        panel.show_autocut_result(
            f"已应用 {count} 处停顿，剪辑区间共 {sum(b-a for a,b in ranges)/1000:.2f} 秒；"
            f"工程实际缩短 {(before-after)/1000:.2f} 秒，当前 {after/1000:.2f} 秒。Ctrl+Z 一次撤销整批。"
        )

    def _cancel_autocut(self):
        if (getattr(self, "_rough_cut_seam_session", None) or {}).get("gap"):
            self._stop_rough_cut_seam_preview()
        player = getattr(self, '_autocut_player', None)
        if player is not None:player.stop()
        from .studio_analysis_request import cancel_request
        cancel_request(self,'autocut')
        self._autocut_preview_request = None
        self._autocut_preview_ranges = ()
        self.highlight_panel.set_autocut_busy(False)
        self.highlight_panel.show_autocut_result('检测已取消，时间轴未修改。')

    def _preview_autocut_seam(self, start, end):
        """Audition original and post-cut PCM, without changing project transport."""
        if not current_request(self, 'autocut', getattr(self, '_autocut_preview_request', None)):
            bind_text(self.highlight_panel.autocut_status, '检测已过期，请重新检测后试听。')
            return
        if self._autocut_analysis.get("mode") == "gaps":
            session = getattr(self, "_rough_cut_seam_session", None)
            if session and session.get("gap"):
                self._stop_rough_cut_seam_preview()
                bind_text(self.highlight_panel.autocut_status, "已停止原片试听。")
            else:
                self._toggle_rough_cut_seam_preview(True, (start,end), gap=True)
                bind_text(self.highlight_panel.autocut_status, "正在查看原片空白区间，再按试听可停止。")
            return
        from .studio_speech_cut import make_seam_preview
        from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
        from PySide6.QtCore import QUrl
        try:
            path = make_seam_preview(self._autocut_analysis['audio_path'],start,end)
        except (OSError,ValueError,KeyError) as exc:
            bind_text(self.highlight_panel.autocut_status, '试听不可用：{exc}', exc=exc)
            return
        self.video.set_paused(True)
        if not hasattr(self,'_autocut_player'):
            self._autocut_player=QMediaPlayer(self)
            self._autocut_audio=QAudioOutput(self)
            self._autocut_player.setAudioOutput(self._autocut_audio)
        self._autocut_player.setSource(QUrl.fromLocalFile(str(path)))
        self._autocut_player.play()
        bind_text(self.highlight_panel.autocut_status, '正在试听：原剪口两侧 → 短间隔 → 压缩后剪口。时间轴未应用。再次检测或切换工程会停止试听。')

    # -------------------------------------------- AI 文稿粗剪（任务包 4）

    def _rough_cut_bar(self):
        from .studio_analysis_request import highlight_surface
        panel = highlight_surface(self)
        return getattr(panel, "rough_cut_bar", None) if panel is not None else None

    def _refresh_rough_cut_ui(self, cue_ids=None) -> None:
        self._rough_cut_ranges_cache = None
        bar = self._rough_cut_bar()
        from .studio_cut_flow import panel_of, refresh as refresh_cut_panel
        ranges = None
        if panel_of(self) is not None:
            # 剪掉多余的 shows the marks now: one plan serves it and the timeline, the old bar waits unseen.
            from .studio_cut_flow import display_plan
            plan = display_plan(self.project)
            ranges = tuple(plan.cut_ranges)
            refresh_cut_panel(self, plan)
        if bar is not None and (ranges is None or bar.isVisible()):
            bar.refresh_from_project(self.project)
            ranges = bar.cut_ranges
        elif bar is not None:
            bar._deferred = True
        if ranges is not None and hasattr(self, "timeline"):
            self.timeline._rough_ranges = ranges
            self.timeline.update()
        cue_model = getattr(self, "cue_model", None)
        if cue_model is not None:
            if cue_ids:
                cue_model.refresh_cues(list(cue_ids))
            elif cue_model.rowCount():
                cue_model.dataChanged.emit(
                    cue_model.index(0, 0),
                    cue_model.index(cue_model.rowCount() - 1, cue_model.columnCount() - 1),
                )
        cue_table = getattr(self, "cue_table", None)
        if cue_table is not None:
            cue_table.viewport().update()

    def _on_rough_cut_linked_toggled(self, enabled: bool) -> None:
        project = self.project
        if project is None:
            return
        from .ai_rough_cut import set_linked_video_cut_enabled

        set_linked_video_cut_enabled(project, bool(enabled))
        bar = self._rough_cut_bar()
        if bar is not None:
            bar.set_note("")
            bar.refresh_from_project(project)

    def _toggle_rough_cut_cue(self, cue_id: str, reason: str = "手动划除") -> None:
        project = self.project
        if project is None or not cue_id:
            return
        from .ai_rough_cut import toggle_cue_cut_mark

        edit_marks(self, project, toggle_cue_cut_mark, str(cue_id), reason=reason, refresh_ids=[str(cue_id)])

    def _run_ai_rough_cut(self, tightness: str = "tight") -> None:
        from ..projects.version_service import snapshot
        snapshot(self, "AI 粗剪前")
        project = self.project
        bar = self._rough_cut_bar()
        if project is None or bar is None:
            return
        from .ai_rough_cut import (
            HIGHLIGHT_PAD_MS, analyze_cues_with_ai, compute_speaker_cut_marks, has_text_ai_key, merge_analysis_result,
        )
        from .rough_cut_timeline import capture
        from .studio_analysis_request import cancel_request, connect_result

        if tightness == "cancel":
            cancel_request(self, "rough_cut")
            bar.set_busy(False, tr("已取消，保留之前的标记。"))
            return

        settings = dict(getattr(self, "runtime_settings", {}) or {})
        if not has_text_ai_key(settings):
            bar.set_note(
                tr("未配置文字 AI 密钥，请先在设置中填写；本地静音、只留高光和手动划除可直接用。"),
                warn=True,
            )
            return

        from .rough_cut_timeline import INTERVALS
        retry = None
        if tightness == "retry":
            retry = getattr(bar, "retry_data", None) or project.studio_state.get(INTERVALS)
            if not retry or not retry.get("failed"):
                return
            tightness = retry.get("mode", bar._tightness)
        from .rough_paragraphs import model_settings
        paragraph_mode = "paragraphs" in retry if retry else bar.analysis_level.currentIndex() == 1
        try:
            settings = model_settings(settings,bar.model_choice.currentData())
        except ValueError as exc:
            bar.set_note(str(exc),warn=True)
            return
        if paragraph_mode and not retry and bar.card_hl.picked:
            tightness = "highlights"
        highlights_only = bool(retry.get("pad")) if retry else bar.card_hl.picked
        background_enabled = bar.card_bg.picked
        background_ids = ()
        if bar.card_bg.picked:
            background_ids = tuple(compute_speaker_cut_marks(project, [bar._bg_target] if bar._bg_target else None))
        pauses = None
        if current_request(self, "autocut", getattr(self, "_autocut_preview_request", None)):
            pauses = self._autocut_analysis
        caches = getattr(self.timeline, "waveform_caches", {}).values()
        snapshot = capture(project, highlight_pad=HIGHLIGHT_PAD_MS if highlights_only else 0, caches=caches)
        request = begin_request(self, "rough_cut")
        bar.set_busy(True, tr("正在分析字幕和无字幕片段…"))

        class _RoughCutWorker(QThread):
            finished_ok = Signal(object)
            failed = Signal(str)
            progress = Signal(str, int)

            def run(self):
                try:
                    result = analyze_cues_with_ai(
                        snapshot,
                        runtime_settings=settings,
                        pause_analysis=pauses,
                        highlights_only=highlights_only,
                        background_ids=background_ids,
                        background_enabled=background_enabled,
                        retry_intervals=retry,
                        paragraph_mode=paragraph_mode,
                        tightness=tightness,
                        cancel_check=lambda: request.is_cancelled,
                        progress=self.progress.emit,
                    )
                    if not request.is_cancelled:
                        self.finished_ok.emit(result)
                except Exception as exc:  # noqa: BLE001
                    self.failed.emit(" ".join(str(exc).split())[:180])

        worker = _RoughCutWorker()

        def _finish():
            if getattr(self, "_rough_cut_request", None) is not request:
                return False
            valid = current_request(self, "rough_cut", request)
            self._rough_cut_request = None
            bar.set_busy(False)
            if not valid:
                bar.set_note(tr("工程已变化，未采用旧分析。请重新标记。"), warn=True)
            return valid

        def _done(result) -> None:
            if not _finish():
                return
            bar.retry_data = None
            if not result.ok and result.intervals and result.intervals.get("failed"):
                bar.retry_data = result.intervals
                bar.review.show()
                bar.review.retry.show()
            if result.ok and result.intervals:
                self._stop_rough_cut_seam_preview()
                edit_marks(self, project, merge_analysis_result, result)
            bar.set_note(result.message, warn=bool(result.warnings or not result.ok))

        def _fail(message: str) -> None:
            if _finish():
                bar.set_note(tr("AI 分析失败：{msg}", msg=message), warn=True)

        connect_result(self, worker, worker.finished_ok, _done, owner=bar)
        connect_result(self, worker, worker.failed, _fail, owner=bar)
        connect_result(self, worker, worker.progress,
                       lambda stage, pct: bar.set_note(f"{stage} ({pct}%)")
                       if current_request(self, "rough_cut", request) else None, owner=bar)
        self._rough_cut_worker = worker
        retain_worker(self, worker)
        worker.start()

    def _rough_cut_keep_highlights(self) -> None:
        project = self.project
        bar = self._rough_cut_bar()
        if project is None:
            return
        from .ai_rough_cut import compute_keep_highlights_marks, merge_suggested_marks

        cuts, keep_ranges = compute_keep_highlights_marks(project)
        if not keep_ranges:
            if bar is not None:
                bar.set_note(tr("尚未检出高光段，可先在下方点「分析录播」或手动 I/O 选段"), warn=True)
            return
        edit_marks(self, project, merge_suggested_marks, cuts)
        if bar is not None:
            bar.set_note(
                tr("保留 {k} 段高光（前后各留 2 秒），标灰 {n} 句待剪", k=len(keep_ranges), n=len(cuts))
            )

    def _rough_cut_background_speaker(self, speaker_id: str = "") -> None:
        project = self.project
        bar = self._rough_cut_bar()
        if project is None:
            return
        from .ai_rough_cut import compute_speaker_cut_marks, merge_suggested_marks

        targets = [speaker_id] if str(speaker_id or "").strip() else None
        cuts = compute_speaker_cut_marks(project, targets)
        if bar is not None and bar.card_hl.picked and not bar.card_ai.picked and bar.card_bg.picked:
            from .ai_rough_cut import compute_keep_highlights_marks
            outside, protected = compute_keep_highlights_marks(project)
            if protected:
                cuts = {cid: reason for cid, reason in cuts.items() if cid in outside}
        from .rough_cut_timeline import INTERVALS, analyze_background, capture, merge_background_result
        old = project.studio_state.get(INTERVALS, {})
        pauses = None
        if current_request(self, "autocut", getattr(self, "_autocut_preview_request", None)):
            pauses = self._autocut_analysis
        snapshot = capture(project, highlight_pad=old.get("pad", 0))
        if old and old.get("stamp") != snapshot.stamp:
            if bar:
                bar.set_note(tr("已有粗剪标记已过期，请先重新分析或清除标记。"), warn=True)
            return
        result = analyze_background(snapshot, set(cuts), pause_analysis=pauses)
        if result.ok:
            self._stop_rough_cut_seam_preview()
            edit_marks(self, project, merge_background_result, result)
        if bar is not None:
            note = f"背景字幕建议 {len(result.suggestions)} 条。无字幕人声请试听确认，勾选会剪掉整段画面。"
            if not pauses:
                note += "先做口播检测可定位无字幕人声。"
            bar.set_note(note if result.ok else result.message, warn=not result.ok)

    def _change_rough_selection(self, changes):
        from .rough_review import change_selection
        from .rough_cut_timeline import INTERVALS, capture
        project = self.project
        if project is None:
            return
        data = project.studio_state.get(INTERVALS, {})
        if data.get("stamp") != capture(project, highlight_pad=data.get("pad", 0)).stamp:
            self._refresh_rough_cut_ui()
            return
        if getattr(self, "_rough_cut_seam_session", None):
            self._stop_rough_cut_seam_preview()
        ids = [r["cue_id"] for r in data.get("records", ()) if r["id"] in changes and r.get("cue_id")]
        edit_marks(self, project, change_selection, changes, refresh_ids=ids)

    def _stop_rough_cut_seam_preview(self) -> None:
        session = getattr(self, "_rough_cut_seam_session", None)
        self._rough_cut_seam_session = None
        bar = self._rough_cut_bar()
        if bar is not None:
            bar.set_seam_preview_active(False)
            bar.review.pause.setText("暂停")
        if session is not None and session.get("tell"):
            session["tell"](None)
        if session is not None and hasattr(self, "timeline"):
            self.timeline._rough_audition = None
            self.timeline.update()
            if session["project"] is self.project:
                self.video.set_paused(True)
                self._seek(session["origin"] / 1000)
                self.video.set_paused(session["paused"])

    def _audition_rough_row(self, action):
        bar = self._rough_cut_bar()
        if bar is None or self.project is None:
            return
        review = bar.review
        if action == "pause":
            if getattr(self, "_rough_cut_seam_session", None):
                paused = not self.video._paused
                self.video.set_paused(paused)
                review.pause.setText("继续" if paused else "暂停")
            return
        if action in ("prev", "next"):
            view = review.list
            i = view.currentIndex().row() + (1 if action == "next" else -1)
            if not 0 <= i < review.model.rowCount():
                return
            view.setCurrentIndex(review.model.index(i))
        row = review.current()
        if row:
            self._toggle_rough_cut_seam_preview(True, (row["start_ms"], row["end_ms"]))

    def _toggle_rough_cut_seam_preview(self, active: bool, single=None, *, gap=False) -> None:
        project = self.project
        bar = self._rough_cut_bar()
        if not active or project is None or bar is None:
            self._stop_rough_cut_seam_preview()
            return
        from .ai_rough_cut import build_seam_preview_steps, plan_project_rough_cut
        plan = plan_project_rough_cut(project)
        duration = timeline_duration_ms(project)
        ranges = [single] if single else plan.cut_ranges
        if single and not gap and bar.review.mode.currentIndex() in (0,1):
            # For an already checked row use the actual guarded cut, including margins.
            current = bar.review.current()
            if current and any(r["id"] in bar.review.model.selected for r in current.get("members",[current])) and (
                    bar.review.mode.currentIndex()==0 or current.get("paragraph")):
                ranges = [(a,b) for a,b in plan.cut_ranges if a < single[1] and b > single[0]]
                if bar.review.mode.currentIndex()==1:
                    ranges = [(max(a,single[0]),min(b,single[1])) for a,b in ranges]
        steps = build_seam_preview_steps(ranges, window_ms=round(bar.review.pad.value()*1000),
                                         timeline_duration_ms=duration)
        if not steps or (not gap and plan.stale):
            self._stop_rough_cut_seam_preview()
            bar.set_note(tr("没有可试听的有效区间"), warn=True)
            return
        old = getattr(self, "_rough_cut_seam_session", None)
        if old and old["project"] is not project:
            old = None
        self._rough_cut_seam_session = {
            "steps": steps, "project": project, "mode": 2 if gap else bar.review.mode.currentIndex(), "gap": gap,
            "origin": old["origin"] if old else self.timeline.playhead_ms,
            "paused": old["paused"] if old else self.video._paused,
        }
        bar.set_seam_preview_active(True)
        bar.review.pause.setText("暂停")
        self._start_rough_step(0)

    def _start_rough_step(self, index):
        session = self._rough_cut_seam_session
        step = session["steps"][index]
        mode = session["mode"]
        start = step.cut_start_ms if mode == 1 else step.pre_start_ms
        phase = "pre" if mode == 0 else "post"
        if mode == 0 and not step.cut_start_ms:
            phase, start = "post", step.cut_end_ms
        session.update(index=index, phase=phase, last_seek_ms=start, seeking_since=_time.monotonic())
        self.timeline._rough_audition = (step.cut_start_ms, step.cut_end_ms)
        self.timeline.update()
        bar = self._rough_cut_bar()
        if bar:
            bar.review.highlight(step.cut_start_ms, step.cut_end_ms)
            bar.set_note(f"试听 {index+1}/{len(session['steps'])}")
        if session.get("tell"):
            session["tell"](step)
        self._seek(start / 1000)
        self.video.set_paused(False)

    def _pending_rough_cut_ranges_cached(self) -> tuple[tuple[int, int], ...]:
        project = self.project
        if project is None:
            return ()
        from ..projects.studio_runtime_state import state_for
        from .rough_cut_timeline import INTERVALS
        marks = project.studio_state.get("rough_cut_marks")
        if not marks and not project.studio_state.get(INTERVALS):
            self._rough_cut_ranges_cache = None
            return ()
        sig = (id(project), state_for(project).revision)
        cached = getattr(self, "_rough_cut_ranges_cache", None)
        if cached is not None and cached[0] == sig:
            return cached[1]
        from .ai_rough_cut import plan_project_rough_cut

        ranges = tuple(plan_project_rough_cut(project).cut_ranges)
        self._rough_cut_ranges_cache = (sig, ranges)
        return ranges

    def _rough_cut_playback_tick(self, milliseconds: int) -> bool:
        """Auto-skip pending cuts or advance the temporary audition."""
        session = getattr(self, "_rough_cut_seam_session", None)
        if session and session["project"] is not self.project:
            self._stop_rough_cut_seam_preview()
            return False
        if self.project is None or bool(getattr(getattr(self, "video", None), "_paused", True)):
            return False
        pos = int(milliseconds)
        if session is not None:
            # Queued observations from the previous seek can arrive after
            # switching rows. Wait for the new anchor before advancing.
            if "seeking_since" in session:
                if not -100 <= pos - session["last_seek_ms"] <= 400:
                    if _time.monotonic() - session["seeking_since"] > 3:
                        self._stop_rough_cut_seam_preview()
                        bar = self._rough_cut_bar()
                        if bar:
                            bar.set_note(tr("试听定位超时，已返回原位。"), warn=True)
                    return True
                session.pop("seeking_since")
            steps = session["steps"]
            idx = int(session["index"])
            if not 0 <= idx < len(steps):
                self._stop_rough_cut_seam_preview()
                return False
            step = steps[idx]
            if session["phase"] == "pre" and pos >= step.cut_start_ms - 25:
                session["phase"] = "post"
                session["last_seek_ms"] = step.cut_end_ms
                if step.cut_end_ms < step.post_end_ms:
                    session["seeking_since"] = _time.monotonic()
                    self._seek(step.cut_end_ms / 1000.0)
                    return True
                # A tail cut has no post-roll; there may be no more ticks at EOF.
                pos = step.post_end_ms
            end = step.cut_end_ms if session["mode"] == 1 else step.post_end_ms
            if session["phase"] == "post" and pos >= end - 25:
                next_idx = idx + 1
                if next_idx >= len(steps):
                    bar = self._rough_cut_bar()
                    self._stop_rough_cut_seam_preview()
                    if bar is not None:
                        bar.set_note(tr("已连播完 {total} 处剪口", total=len(steps)))
                    return True
                self._start_rough_step(next_idx)
                return True
            return False

        cut_ranges = self._pending_rough_cut_ranges_cached()
        if not cut_ranges:
            return False
        from .ai_rough_cut import next_skip_target_ms

        target = next_skip_target_ms(pos, cut_ranges)
        if target is None:
            self._rough_cut_last_skip = None
            return False
        last = getattr(self, "_rough_cut_last_skip", None)
        now = _time.monotonic()
        if last is not None and last[0] == target and now - last[1] < 0.25:
            return False
        self._rough_cut_last_skip = (target, now)
        self._seek(target / 1000.0)
        return True

    def _apply_rough_cut(self) -> None:
        from ..projects.version_service import snapshot
        snapshot(self, "应用粗剪前")
        project = self.project
        bar = self._rough_cut_bar()
        if project is None:
            return
        self._stop_rough_cut_seam_preview()
        from .ai_rough_cut import plan_project_rough_cut
        from .studio_autocut import rough_cut_apply_command

        plan = plan_project_rough_cut(project)
        if not plan.cut_ranges:
            if bar is not None:
                bar.set_note(tr("当前没有可裁剪的有效区间（可能已受呼吸余量保护）"), warn=True)
            return
        try:
            cmd = rough_cut_apply_command(
                project, plan.cut_ranges, cue_ids=plan.marked_cue_ids, page=self,
                changed=getattr(self, "_sequence_changed", None),
            )
        except (ValueError, KeyError) as exc:
            if bar is not None:
                bar.set_note(str(exc), warn=True)
            return
        before = timeline_duration_ms(project)
        self.undo_stack.push(cmd)
        self._refresh_rough_cut_ui()
        if hasattr(self, "timeline"):
            self.timeline.update()
        if bar is not None:
            bar.set_note(
                tr("已剪 {n} 处 · 实际缩短 {s:.1f} 秒 · Ctrl+Z 撤销", n=len(plan.cut_ranges),
                   s=(before-timeline_duration_ms(project))/1000)
            )

    def _clear_rough_cut_marks(self) -> None:
        project = self.project
        if project is None:
            return
        self._stop_rough_cut_seam_preview()
        from .ai_rough_cut import clear_rough_cut_marks

        edit_marks(self, project, clear_rough_cut_marks)
        bar = self._rough_cut_bar()
        if bar is not None:
            bar.set_note("")

    def _show_rough_cut_cue(self, cue_id: str) -> None:
        """Go to a marked caption. Paused: playing would jump over it, as it does over everything marked."""
        from ..timeline.studio_edit_sequence import projected_cues
        cue = next((row for row in projected_cues(self.project) if row.id == cue_id), None) if self.project else None
        if cue is None:
            return
        self._stop_rough_cut_seam_preview()
        self.video.set_paused(True)
        self.select_cue(cue.id)
        self._seek(cue.start_ms / 1000.0)

    def _keep_rough_cut_cues(self, cue_ids) -> None:
        """「保留」 of the reminders: these captions are not cut after all."""
        if self.project is None:
            return
        from .ai_rough_cut import set_cues_cut_marks
        self._stop_rough_cut_seam_preview()
        kept = edit_marks(self, self.project, set_cues_cut_marks, cue_ids, marked=False, refresh_ids=cue_ids)
        bar = self._rough_cut_bar()
        if bar is not None and kept:
            bar.set_note(tr("已保留 {n} 句 · Ctrl+Z 撤销", n=kept))

    def _toggle_rough_cut_gap(self, gap_id, marked):
        if self.project is None:
            return
        from .ai_rough_cut import set_gap_cut
        self._stop_rough_cut_seam_preview()
        edit_marks(self, self.project, set_gap_cut, gap_id, marked)

    def _toggle_rough_cut_reason(self, reason: str, enabled: bool) -> None:
        """2026-11-26 (draft A): a reason chip holds that kind of cut back for now, or brings it back."""
        project = self.project
        if project is None:
            return
        self._stop_rough_cut_seam_preview()
        from .ai_rough_cut import set_reason_enabled

        edit_marks(self, project, set_reason_enabled, reason, bool(enabled))
    def _append_rough_cut_context_actions(self, menu, cue_id: str) -> None:
        project = self.project
        if project is None or not cue_id:
            return
        cue = next((item for item in project.cues if item.id == cue_id), None)
        if cue is None:
            from ..timeline.studio_edit_sequence import projected_cues
            cue = next((item for item in projected_cues(project, domain="timeline") if item.id == cue_id), None)
        if cue is None:
            return
        from .ai_rough_cut import (
            REASON_MANUAL,
            active_cut_cue_ids,
            is_cue_marked_for_cut,
            set_cues_cut_marks,
        )

        selected_ids = list(self.cue_controller.selected_cue_ids()) if hasattr(self, "cue_controller") else []
        targets = selected_ids if cue.id in selected_ids and len(selected_ids) > 1 else [cue.id]
        all_marked = all(is_cue_marked_for_cut(project, cid) for cid in targets)

        if menu.actions():
            menu.addSeparator()
        if all_marked:
            menu.addAction(
                tr("恢复保留"),
                lambda: edit_marks(self, project, set_cues_cut_marks, targets, marked=False, refresh_ids=targets),
            )
        else:
            menu.addAction(
                tr("标为待剪"),
                lambda: edit_marks(self, project, set_cues_cut_marks, targets, marked=True,
                                   reason=REASON_MANUAL, refresh_ids=targets),
            )
        menu.addAction(
            tr("剪此说话人"),
            lambda spk=cue.speaker_id: self._rough_cut_background_speaker(spk),
        )
        if active_cut_cue_ids(project):
            menu.addSeparator()
            from .studio_cut_flow import apply as cut_now, listen
            menu.addAction(tr("连播剪口"), lambda: listen(self, None, "after"))
            menu.addAction(tr("应用裁剪"), lambda: cut_now(self))
            menu.addAction(tr("清空标记"), self._clear_rough_cut_marks)

    def _show_cue_table_context_menu(self, pos) -> None:
        from .studio_translation_edit import show_cue_list_context_menu
        show_cue_list_context_menu(self, pos)

    def _toggle_video_lock(self) -> None:
        project = self.project
        if project is None:
            return
        sequence = sequence_of(project)
        with self._interaction_runtime_audit.measure("Lock"):
            self.undo_stack.push(
                set_video_lock_command(project, not sequence.video_track_locked, self._sequence_changed)
            )
            self.timeline.update()

    def _selected_video_clip(self):
        project = self.project
        if project is None:
            return None, None
        track_id = str(self.timeline.selected_video_track_id or "")
        clip_id = str(self.timeline.selected_video_clip_id or "")
        track = next((item for item in project.video_tracks if item.id == track_id), None)
        if track is None or not clip_id:
            return track, None
        # Many property panels ask for this same selection during one frame.
        # Retain only an offset, never a clip or a miss. Splices, undo and
        # project switches can replace the list or its items under the same ID.
        clips = track.clips
        hint = getattr(self, "_selected_video_offset", 0)
        if hint < len(clips) and clips[hint].id == clip_id:
            return track, clips[hint]
        for index, item in enumerate(clips):
            if item.id == clip_id:
                self._selected_video_offset = index
                return track, item
        return track, None

    def _unlock_selected_video_track(self):
        track, clip = self._selected_video_clip()
        if track is None or clip is None:
            return
        # Same scalar switch as the track header. Deep-copying studio_state
        # here used to expand every undo node before the next ripple edit.
        from ..timeline.studio_media_commands import TrackStateCommand
        from ..timeline.studio_media_pool import set_video_track_state
        self.undo_stack.push(TrackStateCommand(self.project, '解锁视频轨',
            lambda working: set_video_track_state(working, track.id, locked=False)))
        self._refresh_video_transform_panel()

    def _video_clip_move_committed(self, track_id: str, clip_id: str, timeline_in_ms: int) -> None:
        self._commit_clip_edit(track_id, 'move', clip_id=clip_id, start=int(timeline_in_ms),
                               clip_ids=self.timeline.selected_segment_ids)

    def _video_clip_reassign_committed(
        self, source_track_id: str, target_track_id: str, clip_id: str, timeline_in_ms: int
    ) -> None:
        project = self.project
        if project is None:
            return
        from ..timeline.studio_clip_edit import reassign_clips_command
        ids = self.timeline.selected_segment_ids | {clip_id}
        source = next(t for t in project.video_tracks if t.id == source_track_id)
        ids &= {c.id for c in source.clips}
        anchor = next(c for c in source.clips if c.id == clip_id)
        earliest = min(c.timeline_in_ms for c in source.clips if c.id in ids)
        # "new:<index>": the drag asked for a track of its own at that place (2026-12-09).
        made = int(target_track_id[4:]) if target_track_id.startswith('new:') else None
        try:
            command = reassign_clips_command(project, source_track_id, '' if made is not None else target_track_id, ids,
                start=int(timeline_in_ms) - (anchor.timeline_in_ms - earliest), page=self, new_track_index=made)
            self.undo_stack.push(command)
        except (ValueError, KeyError) as exc:
            bind_text(self.save_state, '换轨未完成：{exc}', exc=exc)
            self.save_state.setToolTip(str(exc))
            return
        if made is not None:
            self._ensure_timeline_lane_space()
            landed = next((t.id for t in project.video_tracks if any(c.id == clip_id for c in t.clips)), '')
            if landed and hasattr(self, "timeline"):
                self.timeline.selected_video_track_id = landed
                self.timeline.selected_video_clip_id = clip_id
        if hasattr(self, "timeline"):
            self.timeline.refresh_media_graph()
            self._sync_multitrack_preview_at(int(self.timeline.playhead_ms))

    def _append_video_clips_to_primary(self, source_track_id, clip_id):
        from ..timeline.studio_clip_edit import reassign_clips_command
        from ..timeline.studio_media_pool import primary_video_track_id, track_by_id
        ids = (self.timeline.selected_segment_ids | {clip_id}) & {
            c.id for c in track_by_id(self.project, source_track_id).clips}
        try:
            self.undo_stack.push(reassign_clips_command(self.project, source_track_id,
                primary_video_track_id(self.project), ids, append=True, page=self))
        except (ValueError, KeyError) as exc:
            self.save_state.setText(str(exc))

    def _video_track_swap_requested(self, source_track_id: str, target_track_id: str) -> None:
        """四十八轮：拖片段到主轨泳道松手 = 两条轨层级对调。

        复用四十六轮的轨道换序命令（z_index+泳道同步、可撤销）。用户语义
        （agy 判定）：要的是"谁当主画面/谁盖谁"的层级支配权，不是把片段
        嵌进主轨剪辑时间轴。
        """

        self._video_track_reorder_to(source_track_id, target_track_id)
        if hasattr(self, "save_state"):
            bind_text(self.save_state, '已交换 {source_track_id}/{target_track_id} 层级（可撤销）', source_track_id=source_track_id, target_track_id=target_track_id)

    def _video_segment_lift_requested(self, segment_id: str, target_track_id: str) -> None:
        """主轨 segment 纵向拖上叠加轨：提取为独立片段（序列 ripple 删除原段）。

        2026-09-06（四图反馈·图二）：EditSequence 是连续时间轴（无空洞），
        提取后主轨尾部左移补位（与既有波纹删除语义一致）；新片段落在叠加轨
        的原时间位。单命令可撤销。
        """

        project = self.project
        if project is None:
            return
        from ..timeline.studio_edit_commands import EditSequenceCommand
        from ..timeline.studio_edit_sequence import delete_segments, remap_cues, sequence_of
        from ..timeline.studio_media_commands import CompositeMediaCommand, media_graph_command
        from ..timeline.studio_media_pool import add_video_clip, linked_sound_locked, primary_video_track_id, track_by_id

        before_sequence = sequence_of(project)
        if before_sequence.video_track_locked:
            bind_text(self.save_state, '上移未完成：主轨已锁定')
            return
        if linked_sound_locked(project, primary_video_track_id(project)):
            bind_text(self.save_state, '音轨或关联视频轨已锁定，请先解锁')
            return
        segment = next(
            (item for item in before_sequence.segments if item.id == str(segment_id)),
            None,
        )
        if segment is None:
            return
        try:
            track_by_id(project, target_track_id)
        except KeyError:
            return
        source = str(segment.source_path or "")
        asset = next(
            (
                item for item in project.media_pool
                if (os.path.normcase(os.path.abspath(item.canonical_source)) if item.canonical_source else "")
                == (os.path.normcase(os.path.abspath(source)) if source else "")
            ),
            None,
        )
        if asset is None:
            bind_text(self.save_state, '上移未完成：该段素材不在媒体池')
            self.save_state.setToolTip(source)
            return
        after_sequence = delete_segments(before_sequence, [str(segment_id)])
        # 2026-09-19 P0：非破坏式——上移叠加轨不改写字幕全集（投影视图
        # 随序列自动正确）。
        timeline_in = int(segment.timeline_in_ms)

        def mutate(working):
            target = track_by_id(working, target_track_id)
            if target.locked:
                raise ValueError(f"track {target_track_id} is locked")
            duration = int(segment.source_out_ms) - int(segment.source_in_ms)
            overlaps = [
                item for item in target.clips
                if int(item.timeline_in_ms) < timeline_in + duration
                and int(item.timeline_out_ms) > timeline_in
            ]
            if overlaps:
                raise ValueError(
                    f"target track {target_track_id} already contains a clip at {timeline_in}..{timeline_in + duration}"
                )
            add_video_clip(
                working,
                target_track_id,
                asset.asset_id,
                timeline_in_ms=timeline_in,
                source_in_ms=int(segment.source_in_ms),
                source_out_ms=int(segment.source_out_ms),
            )

        try:
            graph_command = media_graph_command(project, "片段上移到叠加轨", mutate)
        except ValueError as exc:
            bind_text(self.save_state, '上移未完成：{exc}', exc=exc)
            self.save_state.setToolTip(str(exc))
            return
        sequence_command = EditSequenceCommand(
            project, after_sequence, None, "片段上移到叠加轨", self._sequence_changed
        )
        self.undo_stack.push(
            CompositeMediaCommand("片段上移到叠加轨", [graph_command, sequence_command])
        )
        if hasattr(self, "timeline"):
            self.timeline.refresh_media_graph()
            self.timeline.selected_video_clip_id = ""
            self._sync_multitrack_preview_at(int(self.timeline.playhead_ms))

    def _video_clip_trim_committed(
        self,
        track_id: str,
        clip_id: str,
        timeline_in_ms: int,
        timeline_out_ms: int,
    ) -> None:
        self._commit_clip_edit(track_id, 'trim', clip_id=clip_id,
                               start=int(timeline_in_ms), end=int(timeline_out_ms))

    def _audio_clip_trim_committed(self, _track_id: str, clip_id: str, start: int, end: int) -> None:
        self._push_audio_trim({clip_id: (int(start), int(end))})

    def _push_audio_trim(self, edits) -> bool:
        from ..timeline.audio_clip_trim import trim_command
        try:
            command = trim_command(self.project, edits, page=self)
        except (ValueError, KeyError) as exc:
            self.save_state.setText(str(exc))
            self.save_state.setToolTip(str(exc))
            return False
        self.undo_stack.push(command)
        return True

    def _trim_audio_to_playhead(self, edge: str) -> bool:
        """Q / W with a sound chosen under the playhead: its start / end goes there and nothing else moves.

        True when the key was for a sound (2026-12-17, user: it used to ripple-cut the video track).
        Chosen: sound clips standing on their own, or the one of a chosen A track. One chosen elsewhere
        does not count (user, 2026-12-23), as with pictures."""
        from ..timeline.audio_clip_trim import owner, to_playhead
        timeline, project = self.timeline, self.project
        point = int(timeline.playhead_ms)
        header = timeline.selected_track_header
        if header and header[0] == 'audio':
            chosen = {clip.id for track in project.audio_tracks if track.id == header[1] for clip in track.clips}
        elif timeline.selected_segment_ids or timeline.selected_video_clip_id:
            return False
        else:
            chosen = set(timeline.selected_audio_clip_ids)
        edits = to_playhead(project, {key for key in chosen if not owner(project, key)}, edge, point)
        if edits:
            self._push_audio_trim(edits)
        return bool(edits)

    def _video_clip_selected(self, track_id: str, clip_id: str) -> None:
        self.timeline.selected_gap = None
        self.timeline.selected_video_track_id = str(track_id)
        self.timeline.selected_video_clip_id = str(clip_id)
        if self.project:
            self.project.studio_state["selected_video_track_id"] = str(track_id)
        self.select_cue("")
        self.cue_controller.clear_clock_selection_for_video(editor_cleared=True)
        if hasattr(self, "video_compositor"):
            self.video_compositor.set_selected_clip(str(clip_id))
            # 五十轮：选中主轨片段时 compositor 可能处于 suspend（无叠加层时
            # 整体隐藏）——重发一次合成，让主轨变换框出现/消失即时生效。
            self._sync_multitrack_preview_at(int(self.timeline.playhead_ms))
        self._video_effects_preview_overrides.pop(str(clip_id), None)
        self._refresh_video_transform_panel()
        # A clip brings its own page up only until the user has picked one: 2026-12-23, user, "I switched
        # to another panel and it went back to 视频 by itself". Browsing the footage is no reason either.
        from .tool_panel_pages import library_in_front
        if (hasattr(self, "video_transform_tab_index") and getattr(self, '_picked_tool_page', None) is None
                and self.context_drawer.currentIndex() != getattr(self, "highlight_tab_index", -1)
                and not library_in_front(self)):      # 动效 › 画面效果 follows the clip instead
            index = getattr(self, '_video_context_index', self.video_transform_tab_index)
            self.context_drawer.setCurrentIndex(index if self.context_drawer.isTabVisible(index)
                                                else self.video_transform_tab_index)

    def _video_transform_boxes(self) -> dict[str, tuple[object, float]]:
        """Each transform value's number box, and how many of its units make one."""
        return {
            "position_x": (self.video_position_x, 100.0), "position_y": (self.video_position_y, 100.0),
            "scale_x": (self.video_scale_x, 100.0), "scale_y": (self.video_scale_y, 100.0),
            "rotation": (self.video_rotation, 1.0), "opacity": (self.video_opacity, 100.0),
            "anchor_x": (self.video_anchor_x, 100.0), "anchor_y": (self.video_anchor_y, 100.0),
        }

    def _video_transform_values_from_controls(self) -> dict[str, object]:
        # A box shows a rounded number (scale: one decimal of a percent). Reading that back as an
        # edit wrote a scale keyframe nobody asked for when only the rotation changed, so a box
        # that still shows what was put in it stands for the exact value behind it.
        from .video_property_keys import shown_transform
        shown = getattr(self, "_video_transform_shown", {})
        _track, clip = self._selected_video_clip()
        now = shown_transform(self, clip) if clip is not None else {}   # the playhead may have moved on since the boxes were filled
        values: dict[str, object] = {}
        for key, (box, unit) in self._video_transform_boxes().items():
            number, exact = shown.get(key, (None, 0.0))
            values[key] = float(now.get(key, exact)) if box.value() == number else box.value() / unit
        values["fit_mode"] = str(self.video_fit_mode.currentData() or "contain")
        return values

    def _set_video_transform_controls(self, values: Mapping[str, object]) -> None:
        self._updating_video_transform_ui = True
        controls = [
            self.video_position_x, self.video_position_y, self.video_scale_x,
            self.video_scale_y, self.video_rotation, self.video_opacity,
            self.video_anchor_x, self.video_anchor_y, self.video_fit_mode,
        ]
        for control in controls:
            control.blockSignals(True)
        try:
            rest = {"scale_x": 1.0, "scale_y": 1.0, "rotation": 0.0, "opacity": 1.0}
            self._video_transform_shown = {}
            for key, (box, unit) in self._video_transform_boxes().items():
                exact = float(values.get(key, rest.get(key, 0.5)))
                box.setValue(exact * unit)
                if box.minimum() <= exact * unit <= box.maximum():
                    self._video_transform_shown[key] = (box.value(), exact)
            index = self.video_fit_mode.findData(str(values.get("fit_mode") or "contain"))
            self.video_fit_mode.setCurrentIndex(max(0, index))
        finally:
            for control in controls:
                control.blockSignals(False)
            self._updating_video_transform_ui = False
        self._video_scale_previous = (self.video_scale_x.value(), self.video_scale_y.value())
        pixels = getattr(self, "video_pixel_position", None)
        if pixels is not None:
            pixels.sync()  # the 960 540 boxes follow the percent values set above
        ease = getattr(self, "video_ease_editor", None)
        if ease is not None and not getattr(self.video, "playback_intended", False):
            ease.refresh()  # anchor read-out and grid

    # ------------------------------------- 素材效果（ADR-0005，四十五轮）

    def _video_effects_values_from_controls(self) -> dict[str, object]:
        from ..projects.studio_project import normalize_clip_effects

        return normalize_clip_effects({
            "blendMode": str(self.video_blend_mode.currentData() or "normal"),
            "chromaKey": {
                "enabled": self.video_key_enabled.isChecked(),
                "color": str(self.video_key_color_hex.text() or "#00FF00"),
                "similarity": self.video_key_similarity.value() / 100.0,
                "smoothness": self.video_key_smoothness.value() / 100.0,
                "spillSuppression": self.video_key_spill.isChecked(),
            },
        })

    def _set_video_effects_controls(self, effects: Mapping[str, object]) -> None:
        self._updating_video_transform_ui = True
        controls = [
            self.video_blend_mode, self.video_key_enabled, self.video_key_similarity,
            self.video_key_smoothness, self.video_key_spill,
        ]
        for control in controls:
            control.blockSignals(True)
        try:
            chroma = effects.get("chromaKey") if isinstance(effects, Mapping) else {}
            chroma = chroma if isinstance(chroma, Mapping) else {}
            index = self.video_blend_mode.findData(str(effects.get("blendMode") or "normal") if isinstance(effects, Mapping) else "normal")
            self.video_blend_mode.setCurrentIndex(max(0, index))
            self.video_key_enabled.setChecked(bool(chroma.get("enabled")))
            color = QColor(str(chroma.get("color") or "#00FF00"))
            if not color.isValid():
                color = QColor("#00FF00")
            self.video_key_pick.set_colour(color)
            self.video_key_similarity.setValue(round(float(chroma.get("similarity", 0.32) or 0.0) * 100))
            self.video_key_smoothness.setValue(round(float(chroma.get("smoothness", 0.10) or 0.0) * 100))
            self.video_key_spill.setChecked(bool(chroma.get("spillSuppression", True)))
        finally:
            for control in controls:
                control.blockSignals(False)
            self._updating_video_transform_ui = False

    def _video_effects_control_preview(self, *_args) -> None:
        if getattr(self, "_updating_video_transform_ui", False):
            return
        _track, clip = self._selected_video_clip()
        if clip is None or video_track_locked(self.project, _track):
            self._video_effects_preview_overrides.clear()
            self._refresh_video_transform_panel()
            return
        from ..timeline.studio_media_pool import merged_clip_effects
        # Keep keys the panel does not own (redaction boxes) in the preview.
        self._video_effects_preview_overrides[clip.id] = merged_clip_effects(
            clip.effects, self._video_effects_values_from_controls())
        self._sync_video_compositor(int(self.timeline.playhead_ms))

    def _video_effects_control_committed(self, *_args) -> None:
        if getattr(self, "_updating_video_transform_ui", False):
            return
        track, clip = self._selected_video_clip()
        if track is None or clip is None:
            return
        if video_track_locked(self.project, track):
            bind_text(self.save_state, '轨道已锁定，请先解锁')
            return
        effects = self._video_effects_values_from_controls()
        from ..timeline.studio_media_commands import media_graph_command
        from ..timeline.studio_media_pool import merged_clip_effects, set_video_clip_effects

        stored = merged_clip_effects(clip.effects, {})
        for name in ("similarity", "smoothness"):               # the boxes show whole percents
            if round(stored["chromaKey"][name] * 100) == round(effects["chromaKey"][name] * 100):
                effects["chromaKey"][name] = stored["chromaKey"][name]
        self._video_effects_preview_overrides.pop(clip.id, None)
        # A number box reports Enter and once more when the caret leaves it, changed or not. A step without a change
        # would make the next Ctrl+Z do nothing and throw away what can be done again.
        if merged_clip_effects(clip.effects, effects) != stored:
            self.undo_stack.push(
                media_graph_command(
                    self.project,
                    "调整素材效果",
                    lambda working: set_video_clip_effects(working, track.id, clip.id, effects),
                )
            )
        self._refresh_video_transform_panel()
        self._sync_video_compositor(int(self.timeline.playhead_ms))

    def _video_key_color_clicked(self) -> None:
        from ..caption_style.studio_fill_editors import pick_colour

        current = QColor(str(self.video_key_color_hex.text() or "#00FF00"))
        if not current.isValid():
            current = QColor("#00FF00")
        color = pick_colour(self, current, "要抠掉的颜色", "绿幕抠像 · 画面里这种颜色会变透明")
        if color is None:
            return
        self._set_video_key_color(color)
        self._video_effects_control_committed()

    def _set_video_key_color(self, color) -> None:
        """Show ``color`` on the swatch and its hex; the caller commits."""
        self.video_key_pick.set_colour(color)

    def _refresh_video_transform_panel(self) -> None:
        backdrop = getattr(self, 'canvas_background', None)
        if backdrop is not None and getattr(self, '_canvas_background_project', None) is not self.project:
            self._canvas_background_project = self.project
            backdrop.dragging = None
            backdrop.refresh()
        chapters = getattr(self, 'chapter_bar', None)
        if chapters is not None and getattr(self, '_chapter_bar_project', None) is not self.project:
            self._chapter_bar_project = self.project
            chapters.project_changed()
        if getattr(self,"_transition_defaults_project",None) is not self.project:
            self._transition_defaults_project=self.project
            for media,fallback in (("video",500),("audio",300)):
                spin=getattr(self,"default_"+media+"_transition_duration",None)
                if spin is not None:
                    spin.setValue(int(self.project.studio_state.get("default_"+media+"_transition_ms",fallback)) if self.project else fallback)
            from .studio_transition_ui import refresh_defaults
            refresh_defaults(self)
        if not hasattr(self, "video_audio_enabled"):
            return
        track, clip = self._selected_video_clip()
        locked = bool(track is not None and video_track_locked(self.project, track))
        enabled = clip is not None and not locked
        for control in [
            *self.video_transform_controls, self.video_fit_mode, self.video_audio_enabled,
            self.video_blend_mode, self.video_key_enabled, self.video_key_color,
            self.video_key_similarity, self.video_key_smoothness, self.video_key_spill,
        ]:
            control.setEnabled(enabled)
            control.setToolTip(tr('轨道已锁定，点击上方「解锁轨道」后可调整。') if locked else '')
        self.video_scale_link.setEnabled(enabled)
        self.video_transform_reset.setEnabled(enabled)
        if getattr(self, "video_blend_chip", None) is not None:
            self.video_blend_chip.setEnabled(enabled)
        self.video_unlock_button.setVisible(locked)
        self.video_lock_notice.setVisible(locked)
        self.video_audio_solo.setEnabled(track is not None)
        # 四十五轮（agy 评审）：选中标签显示素材文件名与时间范围，不裸露
        # 内部 clip hash（用户无从核对）。
        if track is not None and clip is not None:
            asset_name = ""
            if self.project:
                from ..timeline.studio_media_pool import asset_by_id

                try:
                    asset = asset_by_id(self.project, clip.asset_id)
                    from ..playback.adjustment_transform import layer_title
                    from ..timeline import code_clips
                    metadata = asset.video_metadata or {}
                    if metadata.get("generator"):
                        asset_name = layer_title(clip.effects, asset.display_name)
                    elif metadata.get("puppet"):    # its still is a file named after its content
                        from .puppet_entry import picture_name
                        asset_name = picture_name(asset)
                    elif code_clips.record_of(self.project, asset.asset_id):    # so is the film of a code clip
                        asset_name = asset.display_name
                    else:
                        asset_name = Path(str(asset.canonical_source)).stem
                except (KeyError, OSError, ValueError):
                    asset_name = ""
            bind_text(self.video_transform_selection_label, f"{track.id} · {asset_name or '素材'} · {clip.timeline_in_ms / 1000:.1f}s–{clip.timeline_out_ms / 1000:.1f}s")
        elif (getattr(self.timeline, 'selected_audio_clip_ids', None)
              and not self.timeline.selected_segment_ids and not self.selected_cue_id):
            # Media commits and history navigation refresh the inspector
            # without necessarily emitting another selection signal.
            bind_text(self.video_transform_selection_label, '已选 {n} 段音频',
                      n=len(self.timeline.selected_audio_clip_ids))
        else:
            bind_text(self.video_transform_selection_label, '在时间线选择视频片段或字幕')
        self._show_video_transform_placeholders(clip is None)
        if clip is not None:
            # Keyed values show what the picture shows at the playhead (2026-12-04).
            from .video_property_keys import shown_transform
            values = shown_transform(self, clip)
            values.update(self._video_transform_preview_overrides.get(clip.id, {}))
            self._set_video_transform_controls(values)
            self._video_keyed_shown = self._video_keyed_values = None
            effects = dict(getattr(clip, "effects", {}) or {})
            effects.update(self._video_effects_preview_overrides.get(clip.id, {}))
            self._set_video_effects_controls(effects)
            self.video_audio_enabled.blockSignals(True)
            self.video_audio_enabled.setChecked(bool(clip.audio_enabled))
            self.video_audio_enabled.blockSignals(False)
        self.video_audio_solo.blockSignals(True)
        self.video_audio_solo.setChecked(track is not None and track.id in tracks_with_solo(self.project))
        self.video_audio_solo.blockSignals(False)
        self.video_audio_master.blockSignals(True)
        self.video_audio_mode.blockSignals(True)
        # A selection changes the active clip, usually not the available
        # tracks. Rebuilding this combo also relayouts the inspector.
        options = [(f"{item.id} · {item.name}", item.id) for item in self.project.video_tracks] if self.project else []
        master = self.video_audio_master
        if master.count() != len(options) or any(
                (master.itemText(i), master.itemData(i)) != option for i, option in enumerate(options)):
            master.clear()
            for text, key in options:
                master.addItem(text, key)
        if self.project:
            from ..timeline.studio_media_pool import audio_master_mode, audio_master_track_id

            master_id = audio_master_track_id(self.project)
            mode = audio_master_mode(self.project)
            mode_index = self.video_audio_mode.findData(mode)
            self.video_audio_mode.setCurrentIndex(max(0, mode_index))
            index = self.video_audio_master.findData(master_id)
            self.video_audio_master.setCurrentIndex(max(0, index))
            self.video_audio_master.setEnabled(mode == "manual" and bool(self.project.video_tracks))
            self.video_audio_mode.setEnabled(bool(self.project.video_tracks))
            master = next((item for item in self.project.video_tracks if item.id == master_id), None)
            from ..playback.audio_playback_graph import solo_track_ids
            solos = solo_track_ids(self.project)
            if solos:
                from ..playback.audio_graph import capture_audio_graph, preview_audio_layers
                audible = preview_audio_layers(capture_audio_graph(self.project), int(self.timeline.playhead_ms))
                bind_text(self.video_audio_owner_label, 'Solo / 独听：{value0}{value1}', value0=', '.join(sorted(solos)), value1=tr(' · 当前无可用声音，请检查脱机、静音或片段范围') if not audible else tr(' · Mute优先'))
            elif mode == "mix_all":
                bind_text(self.video_audio_owner_label, '当前声音：所有可用、未静音音轨混音')
            else:
                bind_text(self.video_audio_owner_label, '旧工程指定声音：{value0}（兼容保留）；选择全轨混音可取消，S独听优先。', value0=master_id or '-')
        else:
            self.video_audio_master.setEnabled(False)
            self.video_audio_mode.setEnabled(False)
        self.video_audio_master.blockSignals(False)
        self.video_audio_mode.blockSignals(False)
        redaction = getattr(self, "_redaction", None)
        if redaction is not None:
            redaction.refresh(sync=False)
        pixels = getattr(self, "video_pixel_position", None)
        if pixels is not None:
            pixels.sync()
        self._sync_video_tab_selection(controls_current=True)
        # Include the refreshed 3D orientation in the same card update.
        refresh_summaries = getattr(self, "_refresh_video_summaries", None)
        if callable(refresh_summaries):
            refresh_summaries()

    def _sync_video_tab_selection(self, *, controls_current=False) -> None:
        """The 视频 tab edits what the timeline selected (2026-10-24, user).

        A video clip shows the clip cards; otherwise a selected caption shows
        its 位置与变换 card (``caption_transform_panel``) and the chip names
        the caption; with neither, the clip cards' empty state stays.
        """
        panel = getattr(self, "caption_transform_panel", None)
        host = getattr(self, "video_clip_controls", None)
        if panel is None or host is None:
            return
        _track, clip = self._selected_video_clip()
        caption = clip is None and bool(self.project and self.selected_cue_id)
        if panel.isHidden() == caption:
            panel.setVisible(caption)
            host.setVisible(not caption)
            if not caption and not controls_current:
                # Called directly by the caption inspector. Refresh the clip
                # side once and let that call sync the cards and icon below.
                self._refresh_video_transform_panel()
                return
        parent_card = getattr(self, "parent_card", None)
        if parent_card is not None:
            parent_card.refresh()
        for name in ("camera_card", "space_rows", "matte_card"):
            card = getattr(self, name, None)
            if card is not None and name == "space_rows" and controls_current:
                card.refresh(summaries=False)
            elif card is not None:
                card.refresh()
        from .object_mask_ui import sync_mask_card
        sync_mask_card(self)                # 对象蒙版 only for a clip with masks or while the tool is used
        icon = "fa5s.closed-captioning" if caption else "fa5s.film"
        if getattr(self, "_video_chip_icon", "") != icon:
            self._video_chip_icon = icon
            self.video_clip_icon.setPixmap(_icon(icon, "#ffffff").pixmap(15, 15))
        if not caption:
            return
        if not panel.isVisible():
            panel._needs_refresh = True
            return
        from .presentation_scope import capture_scope
        ids = capture_scope(self).cue_ids
        layer = tr("译文" if panel.language.currentData() == "translation" else "原文")
        if len(ids) > 1:
            bind_text(self.video_transform_selection_label, '{layer} · {count} 条字幕', layer=layer, count=len(ids))
            return
        cue = getattr(self, "_cue_lookup", {}).get(ids[0] if ids else self.selected_cue_id)
        shown = cue
        if cue is not None and panel.language.currentData() == "translation":
            # Only the translation needs the bilingual layout (refresh runs
            # on every drag step; the original is the cue itself).
            from ..caption_style.caption_layer_transform import displayed_layer
            shown = displayed_layer(self.project, cue, "translation") or cue
        text = " ".join(str(getattr(shown, "text", "") or "").split())
        if len(text) > 18:
            text = text[:17] + "…"
        # layer stays a tr() value, so a language switch re-renders it.
        bind_text(self.video_transform_selection_label, '{layer} · {text}' if text else '{layer}', layer=layer, text=text)

    def _video_transform_control_preview(self, *_args) -> None:
        if getattr(self, "_updating_video_transform_ui", False):
            return
        _track, clip = self._selected_video_clip()
        if clip is None or video_track_locked(self.project, _track):
            self._video_transform_preview_overrides.clear()
            self._refresh_video_transform_panel()
            return
        # Synchronize both axes before publishing the preview. The old second
        # valueChanged slot updated Y only after a frame with stale Y was sent.
        sender = self.sender()
        previous = getattr(self, '_video_scale_previous', (100., 100.))
        if self.video_scale_link.isChecked() and sender in (self.video_scale_x, self.video_scale_y):
            index = 0 if sender is self.video_scale_x else 1
            target = self.video_scale_y if index == 0 else self.video_scale_x
            # The proportion of the values these boxes were filled with: "150" is typed as 1, 15, 150, and scaling from
            # key to key lost it as soon as one axis reached its lowest value on the way.
            filled = [getattr(self, '_video_transform_shown', {}).get(name) for name in ('scale_x', 'scale_y')]
            if all(filled) and filled[index][1] > 0:
                previous = [exact * 100. for _number, exact in filled]
            target.blockSignals(True)
            target.setValue(previous[1-index] * sender.value() / max(.01, previous[index]))
            target.blockSignals(False)
        self._video_scale_previous = (self.video_scale_x.value(), self.video_scale_y.value())
        self._video_transform_preview_overrides[clip.id] = self._video_transform_values_from_controls()
        self._sync_video_compositor(int(self.timeline.playhead_ms))
        self._carried_captions_moved()

    def _show_video_transform_placeholders(self, empty: bool) -> None:
        """No selected clip: blank fields instead of misleading 1% / 0% values.

        QDoubleSpinBox clamps its initial 0 to each range's minimum, so an
        empty panel used to read "缩放 1.00%" and "不透明度 0.00%" (or keep the
        last clip's numbers). Nothing is written to any clip here.
        """
        spins = [*getattr(self, "video_transform_controls", ()),
                 getattr(self, "video_key_similarity", None), getattr(self, "video_key_smoothness", None)]
        combos = [getattr(self, "video_fit_mode", None), getattr(self, "video_blend_mode", None)]
        self._updating_video_transform_ui = True
        try:
            for control in [*spins, *combos]:
                if control is not None:
                    control.blockSignals(True)
            for control in spins:
                if control is None:
                    continue
                control.setSpecialValueText("—" if empty else "")
                if empty:
                    control.setValue(control.minimum())
            if empty:
                for combo in combos:
                    if combo is not None:
                        combo.setCurrentIndex(-1)
        finally:
            for control in [*spins, *combos]:
                if control is not None:
                    control.blockSignals(False)
            self._updating_video_transform_ui = False

    def _video_transform_control_committed(self, *_args) -> None:
        if getattr(self, "_updating_video_transform_ui", False):
            return
        track, clip = self._selected_video_clip()
        if track is None or clip is None:
            return
        values = self._video_transform_values_from_controls()
        from .video_property_keys import shown_transform
        current = shown_transform(self, clip)  # keyed values compare with the value at the playhead
        # Fields show two decimals (percent / degrees): an untouched field
        # differs from the stored value by at most half a display step.
        unchanged = all(
            abs(float(values[key]) - float(current.get(key, values[key])))
            <= (0.0051 if key == "rotation" else 0.000051)
            for key in values if key != "fit_mode"
        ) and values.get("fit_mode") == current.get("fit_mode", values.get("fit_mode"))
        if unchanged:
            # editingFinished also fires on focus-out without an edit: drop the
            # preview override, but never push an empty undo step.
            if self._video_transform_preview_overrides.pop(str(clip.id), None) is not None:
                self._sync_video_compositor(int(self.timeline.playhead_ms))
                self._carried_captions_moved()
            return
        self._video_transform_committed(track.id, clip.id, values)

    def _video_fit_mode_committed(self, *_args) -> None:
        """Apply fit as a canvas preset, even after a manual resize/move."""
        if getattr(self, "_updating_video_transform_ui", False):
            return
        track, clip = self._selected_video_clip()
        if track is None or clip is None or video_track_locked(self.project, track):
            return
        values = self._video_transform_values_from_controls()
        from .video_property_keys import resting_transform
        rest = resting_transform(self, clip, values.get('fit_mode') or 'contain')
        values.update({key: value for key, value in rest.items() if key != 'opacity'})
        self._video_transform_committed(track.id, clip.id, values)
        self._sync_video_compositor(int(self.timeline.playhead_ms))

    def _video_transform_previewed(
        self, track_id: str, clip_id: str, values: Mapping[str, object]
    ) -> None:
        if self.project is None or any(video_track_locked(self.project,t) for t in self.project.video_tracks if t.id == track_id):
            return
        self._video_transform_preview_overrides[str(clip_id)] = dict(values)
        if str(clip_id) == str(self.timeline.selected_video_clip_id):
            self._set_video_transform_controls(values)
        mpv_shows = getattr(self.video_compositor, 'mpv_shows', None)
        if callable(mpv_shows) and mpv_shows(str(clip_id)):
            # 2026-12-10 (user: "after a keyframe the clip cannot be moved"): mpv draws V1 itself
            # (at rest, or with position / scale keys mpv plays, mpv_motion.steady), so the drag
            # only moved its box. A new composition sends mpv the dragged values, or paints V1
            # here once they leave the default, as the number boxes already did.
            self._sync_video_compositor(int(self.timeline.playhead_ms))
            self._carried_captions_moved()
            return
        self._redraw_children(str(clip_id))

    def _redraw_children(self, clip_id: str) -> None:
        """Draw the captions and layers carried by a clip that is being dragged on the canvas."""
        self._carried_captions_moved()
        from ..timeline import camera3d
        family = self._layer_family()
        moved = family.clips.get(clip_id)
        seen_through = moved is not None and camera3d.enabled(moved.effects)       # a camera moves every 3D layer
        if not seen_through and not family.children_of(clip_id):
            return
        stamp = int(self.timeline.playhead_ms)
        layers = self._multitrack_preview_layers(stamp)
        if not self.video_compositor.retransform(layers):
            self._sync_video_compositor(stamp, layers=layers)

    def _video_transform_committed(
        self, track_id: str, clip_id: str, values: Mapping[str, object]
    ) -> None:
        project = self.project
        if project is None:
            return
        from ..timeline.studio_media_commands import media_graph_command
        from ..timeline.studio_media_pool import update_video_clip_transform

        if any(video_track_locked(project,t) for t in project.video_tracks if t.id == track_id):
            bind_text(self.save_state, '轨道已锁定，请先解锁')
            self._video_transform_preview_overrides.pop(str(clip_id), None)
            self._refresh_video_transform_panel()
            return

        # 2026-12-04 (user): a value that already has keyframes records the edit as a key at the
        # playhead (one undo step with the rest of the transform), instead of changing a base
        # value the animation hides.
        from .video_property_keys import split_keyed
        from .video_keyframe_editor import MOTION
        live = next((clip for track in project.video_tracks if track.id == str(track_id)
                     for clip in track.clips if clip.id == str(clip_id)), None)
        plain, curves = split_keyed(self, live, values) if live is not None else (dict(values), None)

        def mutate(working):
            update_video_clip_transform(working, str(track_id), str(clip_id), plain)
            if curves is not None:
                target = next(clip for track in working.video_tracks if track.id == str(track_id)
                              for clip in track.clips if clip.id == str(clip_id))
                target.effects = dict(target.effects or {}, **{MOTION: curves})

        self._video_transform_preview_overrides.pop(str(clip_id), None)
        self.undo_stack.push(media_graph_command(
            project, "记入视频关键帧" if curves is not None else "调整视频 Transform", mutate))
        self._refresh_video_transform_panel()
        if curves is not None:
            self._sync_video_compositor(int(self.timeline.playhead_ms))

    def _video_clip_audio_toggled(self, enabled: bool) -> None:
        if getattr(self, "_updating_video_transform_ui", False):
            return
        project = self.project
        track, clip = self._selected_video_clip()
        if project is None or track is None or clip is None:
            return
        from ..timeline.studio_media_pool import linked_sound_locked, set_video_clip_audio_enabled
        if track.locked or linked_sound_locked(project, track.id):
            bind_text(self.save_state, '轨道已锁定，请先解锁')
            self._refresh_video_transform_panel()       # the switch goes back to what the clip has
            return
        from ..timeline.studio_media_commands import media_graph_command

        self.undo_stack.push(
            media_graph_command(
                project,
                "切换片段音频",
                lambda working: set_video_clip_audio_enabled(
                    working, track.id, clip.id, bool(enabled)
                ),
            )
        )

    def _video_audio_master_changed(self, *_args) -> None:
        if not self.project:
            return
        track_id = str(self.video_audio_master.currentData() or "")
        if not track_id:
            return
        from ..timeline.studio_media_commands import AudioMasterCommand

        self.undo_stack.push(AudioMasterCommand(self.project, track_id))
        self._refresh_video_transform_panel()

    def _video_audio_mode_changed(self, *_args) -> None:
        if not self.project:
            return
        from .project_defaults import submit_defaults

        mode = str(self.video_audio_mode.currentData() or "follow_active_video")
        if submit_defaults(self, {"audio_master_mode": mode}, '声音来源'):
            self._changed()
        self._refresh_video_transform_panel()
        self._sync_video_compositor(int(self.timeline.playhead_ms))

    def _video_audio_solo_toggled(self, enabled: bool) -> None:
        track, _clip = self._selected_video_clip()
        if track is None or (track.id in tracks_with_solo(self.project)) == bool(enabled):
            return
        self._video_track_action(track.id, "solo")

    def _ensure_timeline_lane_space(self) -> None:
        timeline = getattr(self, "timeline", None)
        if timeline is None:
            return
        runtime = getattr(self.project, '_studio_state_runtime', None)
        if runtime is None or getattr(self, '_media_graph_refreshed', None) != (id(self.project), runtime.revision):
            timeline.refresh_media_graph()
            timeline.update()
        needed_widget = int(timeline.minimumHeight())
        host = timeline.parentWidget()
        needed_host = needed_widget + 48
        if host is not None and host.layout() is not None:
            # 2026-10-22: the host's layout (SetMinimumSize) already sums the
            # toolbar and the timeline; a fixed 260 px floor only pinned the
            # workspace divider on 1080p screens.
            host.layout().invalidate()
            needed_host = max(needed_widget, host.layout().totalMinimumSize().height())
        splitter = getattr(self, "workspace_splitter", None)
        if splitter is None:
            return
        sizes = list(splitter.sizes())
        if len(sizes) < 2:
            return
        if sizes[1] < needed_host:
            extra = needed_host - sizes[1]
            sizes[0] = max(240, sizes[0] - extra)
            sizes[1] = needed_host
            splitter.setSizes(sizes)

    def _add_video_track(self) -> None:
        project = self.project
        if project is None:
            return
        from ..timeline.studio_media_commands import media_graph_command
        from ..timeline.studio_media_pool import create_video_track

        self.undo_stack.push(
            media_graph_command(
                project,
                "新建视频轨",
                lambda working: create_video_track(working),
            )
        )
        self._ensure_timeline_lane_space()
        if hasattr(self, "media_pool_panel"):
            self.media_pool_panel.refresh(project)
        self._refresh_edit_playback_state()
        self._sync_multitrack_preview_at(int(self.timeline.playhead_ms))
        if project.video_tracks:
            self._video_track_action(project.video_tracks[-1].id, "select")

    def _video_track_action(self, track_id: str, action: str) -> None:
        project = self.project
        if project is None:
            return
        from ..timeline.studio_media_commands import TrackStateCommand
        from ..timeline.studio_media_pool import (
            rename_video_track,
            set_video_track_state,
            track_by_id,
        )

        try:
            track = track_by_id(project, track_id)
        except KeyError:
            return
        if action == "select":
            changed = project.studio_state.get("selected_video_track_id") != track_id
            project.studio_state["selected_video_track_id"] = track_id
            self.timeline.selected_video_track_id = track_id
            if hasattr(self, "media_pool_panel"):
                self.media_pool_panel.select_track(track_id)
            if changed:
                self.timeline.update(self.timeline._video_tracks_rect().toAlignedRect())
            return
        if action == "more":
            self._show_video_track_menu(track_id, "", QCursor.pos())
            return
        from ..timeline.studio_clip_edit import video_track_locked
        if action != 'locked' and video_track_locked(project, track):
            bind_text(self.save_state, '{value0} 轨道已锁定，请先解锁', value0=track.name or track.id)
            return
        if action == "rename":
            name, accepted = QInputDialog.getText(
                self,
                tr('重命名视频轨'),
                tr('轨道名称'),
                text=track.name,
            )
            if not accepted or not name.strip() or name.strip() == track.name:
                return
            mutate = lambda working: rename_video_track(working, track_id, name)
            label = "重命名视频轨"
        elif action == "enabled":
            mutate = lambda working: set_video_track_state(
                working, track_id, enabled=not track.enabled
            )
            label = "启用视频轨" if not track.enabled else "停用视频轨"
        elif action == "muted":
            mutate = lambda working: set_video_track_state(
                working, track_id, muted=not track.muted
            )
            label = "恢复视频轨声音" if track.muted else "静音视频轨"
        elif action == "solo":
            soloed = track_id in tracks_with_solo(project)
            mutate = lambda working: set_video_track_state(
                working, track_id, soloed=not soloed
            )
            label = "取消独奏视频轨" if soloed else "独奏视频轨"
        elif action == "locked":
            mutate = lambda working: set_video_track_state(
                working, track_id, locked=not track.locked
            )
            label = "解锁视频轨" if track.locked else "锁定视频轨"
        else:
            return
        self.undo_stack.push(TrackStateCommand(project, label, mutate))
        if hasattr(self,'media_availability'):self.media_availability.refresh()

    def _audio_track_action(self, audio_track_id: str, action: str) -> None:
        project = self.project
        if project is None:
            return
        from ..timeline.studio_clip_edit import video_track_locked
        from ..timeline.studio_track_gain import audio_track_locked, linked_video_track, lock_words, toggle_lock_command
        video = linked_video_track(project, audio_track_id)
        follows = video is not None and video_track_locked(project, video)
        if action == 'locked':
            if follows:         # its picture's lock holds it: that one is opened, not this one
                words, values = lock_words(project, audio_track_id)
                bind_text(self.save_state, words, **values)
                return
            self.undo_stack.push(toggle_lock_command(project, audio_track_id))
            return
        # A sound track's own lock keeps its clips and its volume; it can still be muted and heard alone.
        if follows or action not in {'muted', 'solo'} and audio_track_locked(project, audio_track_id):
            bind_text(self.save_state, '音轨或关联视频轨已锁定，请先解锁')
            return
        if action == "gain":
            self._show_track_gain(audio_track_id)
            return
        group = next(
            (
                item for item in project.av_track_groups
                if item.audio_track_id == str(audio_track_id)
            ),
            None,
        )
        video_track_id = str(getattr(group, "video_track_id", "") or "")
        if action in {'muted', 'solo'}:
            if video_track_id and group.linked:
                self._video_track_action(video_track_id, action)
            else:
                from ..timeline.studio_media_commands import TrackStateCommand
                track = next((t for t in project.audio_tracks if t.id == audio_track_id), None)
                if track is None:return
                field = 'soloed' if action == 'solo' else 'muted'
                value = audio_track_id not in tracks_with_solo(project) if action == 'solo' else not track.muted
                def mutate(working):
                    target = next(t for t in working.audio_tracks if t.id == audio_track_id)
                    setattr(target, field, value)
                    if action == 'solo':
                        working.studio_state['audio_solo_track_ids'] = [key for key in (working.studio_state.get('audio_solo_track_ids') or []) if key != audio_track_id]
                self.undo_stack.push(TrackStateCommand(project, 'Solo / 独听音轨' if action == 'solo' else '音轨静音', mutate))
                if hasattr(self,'media_availability'):self.media_availability.refresh()

    def _show_track_gain(self, track_id="") -> None:
        from ..timeline.studio_track_gain import show_track_gain
        show_track_gain(self, track_id)

    def _frame_hold(self, kind) -> bool:
        from .frame_hold_menu import run
        return run(self, kind)

    def _paste_attributes(self) -> bool:
        from .clip_attributes_ui import paste
        return paste(self)

    def _show_gain(self) -> None:
        """G (2026-12-16, user): the volume of the chosen clips, or the track mixer when none is chosen."""
        from .clip_gain_popup import open_clip_gain
        if not open_clip_gain(self):
            self._show_track_gain()

    def _video_track_reorder_to(self, track_id: str, target_track_id: str) -> None:
        """四十六轮：拖轨道头换序——把 track 移到 target 的位置（整轨对调泳道
        与渲染层级，可撤销）。"""
        project = self.project
        if project is None or not track_id or not target_track_id or track_id == target_track_id:
            return
        from ..timeline.studio_media_commands import media_graph_command
        from ..timeline.studio_media_pool import reorder_video_track, track_by_id

        try:
            target_index = [item.id for item in project.video_tracks].index(target_track_id)
        except ValueError:
            return
        try:
            track_by_id(project, track_id)
        except KeyError:
            return
        try:
            self.undo_stack.push(media_graph_command(project, '视频轨换序',
                lambda working: reorder_video_track(working, track_id, target_index)))
        except ValueError as exc:
            self.save_state.setText(str(exc))
            return
        self.timeline.refresh_media_graph()
        self.timeline.update()
        self._sync_multitrack_preview_at(int(self.timeline.playhead_ms))

    def _show_video_track_menu(
        self,
        track_id: str,
        clip_id: str,
        global_pos,
    ) -> None:
        project = self.project
        if project is None:
            return
        from ..timeline.studio_media_commands import media_graph_command
        from ..timeline.studio_media_pool import (
            linked_sound_locked,
            move_video_clip,
            primary_video_track_id,
            remove_video_clip,
            reorder_video_track,
            set_video_clip_enabled,
            track_by_id,
        )

        try:
            track = track_by_id(project, track_id)
        except KeyError:
            return
        menu = create_studio_menu(self)
        if self.timeline._puppets_open:
            self.timeline.puppet_rows.add_to_menu(menu)
        gap=self.timeline.selected_gap
        if not clip_id and gap and gap[0]==track_id:
            menu.addAction('波纹删除空隙',self._delete_timeline_gap).setEnabled(not track.locked)
            menu.addSeparator()
        from ..timeline.studio_track_delete import delete_track, delete_clips, delete_label
        menu.addAction(tr(delete_label(project,'video',track_id))+"    Delete",lambda:delete_track(self,'video',track_id)).setEnabled(not track.locked)
        primary_id = primary_video_track_id(project)
        if clip_id:
            clip = next((item for item in track.clips if item.id == clip_id), None)
            if clip is not None:
                from .nested_sequence_ui import add_nest_actions, selection_for
                chosen = selection_for(self, clip_id)       # before the menu selects the clicked clip alone
                append_action = menu.addAction('移到 V1 并接在末尾')
                append_action.setEnabled(not track.locked)
                append_action.triggered.connect(lambda: self._append_video_clips_to_primary(track_id, clip_id))
                from . import clip_attributes_ui, clip_length_menu, frame_hold_menu
                from .palette_places import open_clip_retime
                retime = menu.addAction(tr('片段变速与音高…'))
                retime.triggered.connect(lambda: open_clip_retime(self))
                clip_length_menu.add_menu(self, menu, track, clip)                   # a picture's 持续时间 (2026-12-23)
                frame_hold_menu.add_menu(self, menu, track_id, clip, global_pos)     # 静止帧, as in Premiere (2026-12-16)
                clip_attributes_ui.add_clip_menu(self, menu, clip_id, chosen)        # 复制 / 粘贴属性 (2026-12-16)
                if any(sound.linked_video_clip_id == clip_id for lane in project.audio_tracks for sound in lane.clips):
                    menu.addAction(tr('片段音量…    {key}', key=self._shortcut_key_text('track_gain')), self._show_gain)
                asset = next((a for a in project.media_pool if a.asset_id == clip.asset_id), None)
                if asset is not None and asset.offline:
                    menu.addAction('重新链接素材…',
                        lambda asset_id=asset.asset_id: self.media_availability.choose_relink(asset_id))
                    menu.addSeparator()
                if track_id == primary_id:
                    remove = menu.addAction(
                        _icon("fa5s.trash-alt"), "删除主轨片段"
                    )
                    remove.setEnabled(not sequence_of(project).video_track_locked)
                    remove.triggered.connect(
                        lambda: delete_clips(self, track_id, [clip_id])
                    )
                else:
                    toggle_clip = menu.addAction(
                        _icon("fa5s.eye" if not clip.enabled else "fa5s.eye-slash"),
                        "启用片段" if not clip.enabled else "停用片段",
                    )
                    toggle_clip.setEnabled(not track.locked and not linked_sound_locked(project, track_id, clip_id))
                    toggle_clip.triggered.connect(
                        lambda: self.undo_stack.push(
                            media_graph_command(
                                project,
                                "切换视频片段状态",
                                lambda working: set_video_clip_enabled(
                                    working, track_id, clip_id, not clip.enabled
                                ),
                            )
                        )
                    )
                    move_here = menu.addAction(_icon("fa5s.play"), "移动片段到播放头")
                    move_here.setEnabled(not track.locked)
                    move_here.triggered.connect(
                        lambda: self._commit_clip_edit(track_id, 'move', clip_id=clip_id,
                            start=int(self.timeline.playhead_ms))
                    )
                    trim = menu.addAction(_icon("fa5s.crop-alt"), "设置源片段入点/出点…")
                    trim.setEnabled(not track.locked)
                    trim.triggered.connect(
                        lambda: self._trim_video_clip_dialog(track_id, clip_id)
                    )
                    remove = menu.addAction(_icon("fa5s.trash-alt"), "删除视频片段")
                    remove.setEnabled(not track.locked)
                    remove.triggered.connect(
                        lambda: delete_clips(self, track_id, [clip_id])
                    )
                if (track_id, clip_id) != (self.timeline.selected_video_track_id, self.timeline.selected_video_clip_id):
                    self._video_clip_selected(track_id, clip_id)
                self.parent_card.add_menu(menu)
                self.matte_card.add_menu(menu, clip_id)                        # 用上面的图层当遮罩 (2026-12-11)
                from . import space_ui
                space_ui.add_menu(self, menu, track, clip)                     # the 3D switch
                add_nest_actions(self, menu, track_id, clip_id, chosen)        # 嵌套 / 预合成 (2026-12-09)
                from .lottie_actions import add_export_action
                add_export_action(self, menu, clip_id, chosen)                 # only on what Lottie can hold (2026-12-11)
                if asset is not None and not (asset.video_metadata or {}).get("generator"):
                    from . import puppet_entry     # 2026-12-10: only while the puppet core pack can be downloaded
                    puppet_entry.add_menu(self, menu, track, clip, asset)
                # 2026-10-25: picture and sound become two clips that move on their own.
                from ..timeline.studio_media_pool import can_detach_clip_audio, detach_clip_audio, linked_audio_clip
                if linked_audio_clip(project, track_id, clip_id) is not None:
                    why = can_detach_clip_audio(project, track_id, clip_id)
                    detach = menu.addAction(_icon("fa5s.unlink"), tr("分离音频（{reason}）", reason=tr(why)) if why else "分离音频")
                    detach.setEnabled(not why)
                    detach.triggered.connect(lambda: self.undo_stack.push(media_graph_command(
                        project, tr("分离音频"), lambda working: detach_clip_audio(working, track_id, clip_id))))
                menu.addSeparator()
        rename = menu.addAction(_icon("fa5s.edit"), "重命名轨道")
        rename.setEnabled(not track.locked)
        rename.triggered.connect(lambda: self._video_track_action(track_id, "rename"))
        enabled = menu.addAction(
            _icon("fa5s.eye" if track.enabled else "fa5s.eye-slash"),
            "停用轨道" if track.enabled else "启用轨道",
        )
        enabled.triggered.connect(lambda: self._video_track_action(track_id, "enabled"))
        enabled.setEnabled(not track.locked)
        locked = menu.addAction(
            _icon("fa5s.unlock" if track.locked else "fa5s.lock"),
            "解锁轨道" if track.locked else "锁定轨道",
        )
        locked.triggered.connect(lambda: self._video_track_action(track_id, "locked"))
        menu.addSeparator()
        index = project.video_tracks.index(track)
        move_up = menu.addAction(_icon("fa5s.arrow-up"), "轨道上移")
        move_down = menu.addAction(_icon("fa5s.arrow-down"), "轨道下移")
        move_up.setEnabled(index > 0 and not track.locked and not project.video_tracks[index-1].locked)
        move_down.setEnabled(index + 1 < len(project.video_tracks) and not track.locked
                             and not project.video_tracks[index+1].locked)
        move_up.triggered.connect(
            lambda: self._video_track_reorder_to(track_id, project.video_tracks[max(0,index-1)].id)
        )
        move_down.triggered.connect(
            lambda: self._video_track_reorder_to(track_id, project.video_tracks[min(len(project.video_tracks)-1,index+1)].id)
        )
        menu.addSeparator()
        menu.addAction(_icon("fa5s.plus"), "新建视频轨", self._add_video_track)
        from . import puppet_entry         # 2026-12-12: a layered character, also where there is no picture yet
        puppet_entry.add_import(self, menu)
        if track_id == primary_id and str(project.media.path or "").lower().endswith(".flv"):
            menu.addAction(_icon("fa5s.sliders-h"), "音画同步校正…", self._av_sync_manual_correction)
        menu.exec(global_pos)

    def _trim_video_clip_dialog(self, track_id: str, clip_id: str) -> None:
        project = self.project
        if project is None:
            return
        from ..timeline.studio_media_commands import media_graph_command
        from ..timeline.studio_media_pool import track_by_id, trim_video_clip

        try:
            from ..timeline.studio_clip_edit import _editable
            _editable(project, track_id)
            track = track_by_id(project, track_id)
            clip = next(item for item in track.clips if item.id == clip_id)
        except (KeyError, StopIteration):
            return
        except ValueError as exc:
            self.save_state.setText(str(exc))
            return
        source_in, accepted = QInputDialog.getInt(
            self,
            "设置源片段范围",
            "源入点 (ms)",
            clip.source_in_ms,
            0,
            max(0, clip.source_out_ms - 1),
        )
        if not accepted:
            return
        source_out, accepted = QInputDialog.getInt(
            self,
            "设置源片段范围",
            "源出点 (ms)",
            clip.source_out_ms,
            source_in + 1,
            2_147_483_647,
        )
        if not accepted:
            return
        self.undo_stack.push(
            media_graph_command(
                project,
                "修剪视频片段",
                lambda working: trim_video_clip(
                    working,
                    track_id,
                    clip_id,
                    source_in_ms=source_in,
                    source_out_ms=source_out,
                ),
            )
        )

    def _refresh_edit_playback_state(self) -> None:
        """Update timeline duration/mapping without loading media or EDL."""
        project = self.project
        if project is None:
            self.timeline.reindex_project()
            return
        rolling = os.name == 'nt' and os.environ.get('TWOBYTEASR_ROLLING_PREVIEW') == '1'
        cut_setting = os.environ.get('TWOBYTEASR_CUT_PREVIEW')
        # A pinned diagnostic decoder accepts only its original file, never
        # an mpv EDL or a generated proxy. Keep using the source-time mapping.
        fixture = (os.environ.get('TWOBYTEASR_DIAGNOSTIC_NO_PLAYER') == '1'
                   and bool(os.environ.get('TWOBYTEASR_AV_PREVIEW_SHA256')))
        if not fixture and (rolling or cut_setting == '1' or (os.name == 'nt' and cut_setting != '0')):
            cut = getattr(self, '_cut_preview', None)
            if cut is None:
                if rolling:
                    from .studio_rolling_preview import StudioRollingPreview
                    cut = self._cut_preview = StudioRollingPreview(self)
                else:
                    from .studio_cut_preview import StudioCutPreview
                    cut = self._cut_preview = StudioCutPreview(self, automatic=cut_setting != '1')
            cut.refresh(project)
            current = cut.current()
            if current is not None:
                self.video._duration_override = self.video._duration = current[1].duration_ms/1000
                transport_of(self).enter_cut_preview()
                return
        scene = getattr(self, 'video_compositor', None)
        sequence = sequence_of(project)
        from ..timeline.studio_media_pool import media_graph_duration_ms
        runtime = getattr(project, '_studio_state_runtime', None)
        plan = getattr(runtime, '_playback_plan', None)
        linked = (getattr(plan, 'linked_preview', None) if plan is not None
                  and plan.revision == runtime.playback_revision and plan.project_identity == id(project) else None)
        if callable(getattr(scene, 'retain_clip_ids', None)):
            if linked is not None and linked.aligned:
                scene.retain_clip_ids(project._edit_sequence_runtime.segment_by_id)
            else:
                scene.retain_clip_ids(c.id for t in project.video_tracks for c in t.clips)
        graph_duration = plan.graph_duration_ms if linked is not None else media_graph_duration_ms(project)
        # A reachable media file means the timeline contract is merely broken
        # (zero-duration legacy graph), not intentionally empty; clearing the
        # media here would black out a project the open path just attached.
        empty_timeline = bool(
            sequence.empty_timeline
            and not sequence.segments
            and graph_duration <= 0
            and not (project.media.path and Path(project.media.path).is_file())
        )
        if empty_timeline:
            self._enter_empty_playback_state()
        else:
            self._restore_nonempty_playback_state()
        duration = max(0.0, (plan.duration_ms if linked is not None else timeline_duration_ms(project)) / 1000.0)
        linear = _primary_clock_matches_timeline(sequence)
        if linear:
            # Source mode: timeline == source, so the timeline total is also
            # the mpv media duration used by clamp/EOF.
            self.video._duration_override = duration
            self.video._duration = duration
        else:
            # Mapped sequence: the mpv canvas clock, seeks and EOF judgement
            # stay in SOURCE time (project_time_mapping is only enabled for
            # secondary-track playback). Overriding the canvas duration with
            # the timeline total would clamp every seek into a retained tail
            # segment down to the timeline length, stranding mpv inside the
            # deleted head and raising false EOF flags.
            self.video._duration_override = 0.0
            if int(sequence.source_duration_ms) > 0:
                self.video._duration = int(sequence.source_duration_ms) / 1000.0
        # 2026-12-06 cut/undo loop: an edit refresh used to force "mapped"
        # even while the canvas still published PROJECT time for a
        # multitrack/imported clip. The mode is now derived from the canvas'
        # own clock domain, and a project-time canvas keeps its timeline
        # duration (a source duration here clamped seeks into the tail).
        mode = transport_of(self).refresh_after_edit(linear=linear, domain=clock_domain_of(self.video))
        if mode == "multitrack" and not linear:
            self.video._duration_override = duration
            self.video._duration = duration

    def _multitrack_preview_target(self, timeline_ms: int, *, layers=None, audio_layers=None) -> dict[str, object] | None:
        """Resolve the bottom composition layer used as the mpv clock/base."""

        if layers is None:
            layers = self._multitrack_preview_layers(timeline_ms)
        if layers:
            base = layers[0]
            if len(layers) > 1 and base.get('transition_active'):
                # A handle extends the raster only. At the authored edit the
                # incoming clip owns the decoder, even during a dissolve.
                from ..playback.playback_plan import playback_plan
                plan = playback_plan(self.project)
                for layer in layers:
                    if layer['track_id'] != base['track_id']:
                        break
                    original = plan.edit_clips.get((layer['track_id'], layer['clip_id']))
                    if original and original.timeline_in_ms <= timeline_ms < original.timeline_out_ms:
                        return dict(layer, source_in_ms=original.source_in_ms, source_out_ms=original.source_out_ms,
                                    timeline_in_ms=original.timeline_in_ms, timeline_out_ms=original.timeline_out_ms)
            return base
        # Audio-only projects may retain a disabled legacy V1 clip after a
        # project is migrated from the recognition flow. Treat both that
        # linked A/V audio layer and a standalone A-track as a first-class
        # ProjectClock source; otherwise the graph reports no audible owner
        # and a valid 20-minute audio project is suspended at open.
        if audio_layers is None:
            audio_layers = self._multitrack_audio_layers(timeline_ms)
        # Prefer an explicit standalone A-track when a migrated project also
        # carries a disabled linked V1 copy of the same asset.
        audio_layer = next(
            (layer for layer in audio_layers if layer.get("audio_only_source")),
            None,
        ) or next(
            (layer for layer in audio_layers if layer.get("audio_only")),
            None,
        )
        if audio_layer is not None:
            return {
                "key": f"audio-only:{audio_layer.get('clip_id') or audio_layer.get('track_id')}",
                "track_id": str(audio_layer.get("track_id") or ""),
                "track_name": str(audio_layer.get("track_name") or "Audio"),
                "clip_id": str(audio_layer.get("clip_id") or ""),
                "asset_id": str(audio_layer.get("asset_id") or ""),
                "source_path": str(audio_layer.get("source_path") or ""),
                "source_ms": int(audio_layer.get("source_ms") or 0),
                "source_in_ms": int(audio_layer.get("source_in_ms") or 0),
                "timeline_in_ms": int(audio_layer.get("timeline_in_ms") or 0),
                "timeline_out_ms": int(audio_layer.get("timeline_out_ms") or 0),
                "mode": "audio_only",
                "playback_rate": float(audio_layer.get('playback_rate') or 1.0),
                "audio_enabled": bool(audio_layer.get("audio_enabled", True)),
                "track_muted": bool(audio_layer.get("track_muted", False)),
                "audio_only_source": True,
            }
        return None

    def _degenerate_primary_layer(
        self,
        project: SubtitleProject,
        timeline_ms: int,
    ) -> dict[str, object] | None:
        """Single-source fallback when the video graph can never resolve.

        A recognition-era project whose probe failed everywhere keeps a
        zero-duration graph. Suspending on the first tick would stop mpv and
        black out both the video and the subtitles. Keep mpv on the primary
        source instead — the same single-video path a healthy V1 uses.
        """

        from ..timeline.studio_media_pool import (
            asset_has_video,
            media_graph_duration_ms,
            primary_video_track_id,
        )

        if not project.media.path or not Path(project.media.path).is_file():
            return None
        if not project.video_tracks:
            return None
        if media_graph_duration_ms(project) > 0:
            # A healthy graph may legitimately have a gap at this playhead.
            return None
        try:
            source_path = os.path.abspath(project.media.path)
        except (OSError, ValueError):
            source_path = str(project.media.path)
        track_id = primary_video_track_id(project)
        track = next(
            (item for item in project.video_tracks if item.id == track_id),
            None,
        )
        clip = track.clips[0] if track and track.clips else None
        if clip is not None:
            asset = next((item for item in project.media_pool if item.asset_id == clip.asset_id), None)
            if asset is not None and not asset_has_video(asset):
                return None
        return {
            "key": "primary-salvage",
            "track_id": track_id,
            "track_name": track.name if track is not None else track_id,
            "clip_id": clip.id if clip is not None else "",
            "asset_id": clip.asset_id if clip is not None else "",
            "source_path": source_path,
            "source_ms": max(0, int(timeline_ms)),
            "source_in_ms": 0,
            "timeline_in_ms": 0,
            "timeline_out_ms": 0,
            "mode": "source",
            "transform": {
                "position_x": 0.5,
                "position_y": 0.5,
                "scale_x": 1.0,
                "scale_y": 1.0,
                "rotation": 0.0,
                "opacity": 1.0,
                "anchor_x": 0.5,
                "anchor_y": 0.5,
                "fit_mode": "contain",
            },
            "effects": {},
            "audio_enabled": True if clip is None else bool(clip.audio_enabled),
            "track_muted": bool(track.muted) if track is not None else False,
        }

    def _overlay_playback_path(self, source_path: str, *, asset=None, force: bool = False) -> str:
        """ffmpeg accepts the original codec/container; proxy creation is optional."""
        return source_path

    def _schedule_overlay_proxy_resync(self) -> None:
        """代理生成期间每 3s 重发一次合成同步，就绪即切代理（上限 ~60s）。"""

        state = getattr(self, "_overlay_proxy_resync", None)
        if state is None:
            state = {"timer": None, "count": 0}
            self._overlay_proxy_resync = state
        if state["count"] >= 20:
            return
        timer = state["timer"]
        if timer is not None and timer.isActive():
            return
        if timer is None:
            from PySide6.QtCore import QTimer

            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._overlay_proxy_resync_fire)
            state["timer"] = timer
        state["count"] += 1
        timer.start(3000)

    def _overlay_proxy_resync_fire(self) -> None:
        if getattr(self, "project", None) is None:
            return
        playhead = getattr(getattr(self, "timeline", None), "playhead_ms", 0)
        try:
            # 重建合成层（_sync_multitrack_preview_at 只管 mpv seek，不会重建
            # layers——代理切换需要走 _sync_video_compositor）。
            self._sync_video_compositor(int(playhead))
        except Exception:
            pass

    def _preview_media_path(self, path: str) -> str:
        """Resolve source identity once per project/path, never per video frame.

        Windows resolve() opens every path component. On a recording drive it
        can consume the whole frame budget even though the path never changes.
        Relinks use a new key; reopening a project discards the cache.
        """
        if getattr(self, "_preview_path_project", None) is not self.project:
            self._preview_path_project = self.project
            self._preview_resolved_paths = {}
            self._preview_indexed_paths = {}
            self._preview_source_kinds = {}
            self._preview_playback_memo = {}
        cache = getattr(self, "_preview_resolved_paths", None)
        if cache is None:
            cache = self._preview_resolved_paths = {}
        key = str(path)
        if key not in cache:
            try:
                cache[key] = os.path.abspath(key)
            except (OSError, ValueError):
                cache[key] = key
        resolved = cache[key]
        if not resolved.lower().endswith(".flv"):
            return resolved
        from ..media.indexed_media import GLOBAL_INDEXED_MEDIA
        # Qt selections have one freshness clock, owned by indexed media.
        # Do not memoize pending or positive paths again in the workbench.
        memo = getattr(self, "_preview_playback_memo", None)
        if memo is None:
            memo = self._preview_playback_memo = {}
        remembered = memo.get(resolved)
        video = getattr(self, "video", None)
        clock = getattr(video, "_playback_clock", None)
        paused = bool(getattr(video, "_paused", True))
        exact_seek = bool(getattr(clock, "exact_seek_pending", False))
        transport = (paused, exact_seek, getattr(getattr(self, "timeline", None), "playhead_ms", None) if paused or exact_seek else None)
        if remembered is None or remembered[0] != transport:
            GLOBAL_INDEXED_MEDIA.renew_preview(resolved)
        generation = GLOBAL_INDEXED_MEDIA.preview_generation(resolved)
        revoked = remembered is not None and remembered[-1] != generation
        playback, kind = GLOBAL_INDEXED_MEDIA.playback_source(resolved)
        indexed = str(playback) if playback is not None else resolved
        if generation != GLOBAL_INDEXED_MEDIA.preview_generation(resolved):
            playback, kind, indexed, revoked = None, 'original', resolved, True
        memo[resolved] = (transport, generation)
        if kind == "original":
            indexed = resolved
        active = getattr(self, "_preview_indexed_paths", None)
        if active is None:
            active = self._preview_indexed_paths = {}
        kinds = getattr(self, "_preview_source_kinds", None)
        if kinds is None:
            kinds = self._preview_source_kinds = {}
        # Adopt a completed cache at a transport boundary, never interrupt
        # uninterrupted playback just because a background copy has finished.
        # A continuous proxy may also be adopted just before a known joint-gap
        # boundary — playback would freeze there on the gappy copy anyway, so
        # the switch replaces a multi-second stall with one boundary hop.
        near_gap = False
        if active.get(resolved) != indexed and not paused and not exact_seek:
            playhead_ms = int(getattr(getattr(self, "timeline", None), "playhead_ms", 0) or 0)
            near_gap = GLOBAL_INDEXED_MEDIA.next_gap_after(resolved, playhead_ms, window_ms=2500) is not None
        if revoked or resolved not in active or paused or exact_seek or near_gap or (
            kind == "proxy" and kinds.get(resolved) != "proxy"
        ):
            if active.get(resolved) != indexed or kinds.get(resolved) != kind:
                self._studio_trace(
                    "StudioPlaybackSource",
                    original=resolved,
                    optimized=str(playback) if playback is not None else "",
                    optimized_ready=playback is not None,
                    active_source=indexed,
                    kind=kind,
                    reason=("proxy_ready" if kind == "proxy" and kinds.get(resolved) != "proxy" else
                            "near_gap_boundary" if near_gap else
                            "exact_seek" if exact_seek else
                            "paused" if paused else "first_resolve"),
                )
            active[resolved] = indexed
            kinds[resolved] = kind
        video = getattr(self, "video", None)
        if video is not None:
            # §6：original/optimized=源时间域（观测/seek 过 AVSyncMap）；
            # continuous proxy=内容时间域（恒等，绝不过洞映射=防双映射）。
            video._set_playback_time_domain(
                "content" if kinds.get(resolved) == "proxy" else "source"
            )
        return active.get(resolved, resolved)

    def _active_playback_kind(self, path: str) -> str:
        resolved = str(path)
        try:
            resolved = os.path.abspath(path)
        except (OSError, ValueError):
            pass
        if not resolved.lower().endswith(".flv"):
            return "original"
        return str(getattr(self, "_preview_source_kinds", {}).get(resolved, "original"))

    def _multitrack_preview_layers(self, timeline_ms: int) -> list[dict[str, object]]:
        """Resolve all active clips in stable V1 -> Vn paint order."""

        project = self.project
        if project is None:
            return []
        from ..playback import adjustment_transform, layer_shutter
        from ..playback.playback_plan import playback_plan
        from ..timeline.studio_media_pool import asset_has_video
        from ..timeline import camera3d, clip_matte, layer3d, parenting
        from ..timeline.studio_transitions import transition_effect, transition_fx_active
        plan = playback_plan(project)
        cache=getattr(self,'_playhead_layer_cache',None)
        if self._video_transform_preview_overrides or self._video_effects_preview_overrides:
            cache=None
        if cache is not None:
            runtime=vars(project).get('_studio_state_runtime')
            key=id(plan),plan.revision,getattr(runtime,'revision',None),timeline_ms
            def copy_layers(rows):
                return [dict(layer,transform=dict(layer.get('transform') or {}),effects=dict(layer.get('effects') or {}),
                             transition_fx=dict(layer['transition_fx']) if layer.get('transition_fx') else None) for layer in rows]
            if key in cache:
                return copy_layers(cache[key])
        family = None
        cameras = []            # camera layers of this moment, topmost first
        windows = plan.windows
        primary_id = plan.primary_track_id
        primary_path = self._preview_media_path(project.media.path)
        layers: list[dict[str, object]] = []
        for track, clip in plan.video_at(timeline_ms):
            asset = plan.assets.get(clip.asset_id)
            if asset is None:
                continue
            # An enabled V1 clip can be the legacy projection of an audio
            # source. It must not become a visual mpv layer or clock owner.
            if not asset_has_video(asset):
                continue
            from ..timeline.clip_time_mapper import record_clip_time_trace, ClipTimeTrace

            source_ms = plan.video_source_ms(track, clip, timeline_ms)
            # One record when a clip comes under the playhead (or on a seek),
            # not one dataclass per layer per 60 Hz frame (2026-12-06).
            traced = getattr(self, '_clip_time_traced', None)
            if traced is None:
                traced = self._clip_time_traced = {}
            if traced.get(track.id) != clip.id or getattr(self, '_explicit_project_seek', False):
                traced[track.id] = clip.id
                record_clip_time_trace(
                    ClipTimeTrace(
                        project_target_ms=int(timeline_ms),
                        clip_id=clip.id,
                        track_id=track.id,
                        timeline_in_ms=int(clip.timeline_in_ms),
                        source_in_ms=int(clip.source_in_ms),
                        playback_rate=float(getattr(clip, "playback_rate", 1.0) or 1.0),
                        computed_source_ms=int(source_ms),
                        decoder_requested_ms=int(source_ms),
                        decoder_reported_ms=None,
                        frame_pts_ms=None,
                        presentation_ms=int(timeline_ms),
                        reason="preview_layer",
                    )
                )
            source_path = self._preview_media_path(asset.canonical_source)
            # Case/separator differences (Z:\a.FLV vs z:/a.flv) must not
            # demote the primary source to a project-time multitrack route.
            primary_route = track.id == primary_id and (
                source_path == primary_path
                or os.path.normcase(source_path) == os.path.normcase(primary_path))
            if not primary_route:
                # 与主画面同源的叠加层强制走代理（force），否则 compositor 按
                # "mpv 已服务"跳过该层——V1/V2 放同一个文件时 V2 不显示。
                source_path = self._overlay_playback_path(
                    source_path,
                    asset=asset,
                    force=False,
                )
            if primary_route and (track.id,clip.id) not in windows:
                mapped = timeline_to_source(sequence_of(project), int(timeline_ms))
                if mapped is not None and mapped.source_ms != source_ms:
                    source_ms = mapped.source_ms
            if self._past_verified_source_end(asset, source_ms):
                if getattr(self, '_explicit_project_seek', False):
                    self._studio_trace('STUDIO_SOURCE_TAIL_UNAVAILABLE', project_ms=int(timeline_ms),
                                       source_ms=int(source_ms), asset_id=asset.asset_id)
                    self._show_studio_hint('此位置已超出素材实际存在的画面范围。')
                continue
            transform = dict(vars(clip.transform))
            transform.update(
                self._video_transform_preview_overrides.get(clip.id, {})
            )
            envelopes = windows.get((track.id,clip.id),windows.get(clip.id, {})).get("envelopes", [])
            transition_active = any(e["start_ms"] <= timeline_ms < e["end_ms"] for e in envelopes)
            transition_fx = transition_effect(envelopes, timeline_ms)
            transform["opacity"] = float(transform.get("opacity", 1.)) * transition_fx["opacity"]
            effects = dict(getattr(clip, "effects", {}) or {})
            effects.update(self._video_effects_preview_overrides.get(clip.id, {}))
            if effects.get("contentLayer"):
                from ..playback import content_layer, paint_sources
                if content_layer.live is None:
                    effects = paint_sources.bound_effects(
                        effects, plan.assets, health=getattr(project, "_media_availability", {}))
            if clip_matte.any_in(effects):      # 轨道遮罩: what the painters have to know, no more
                effects = clip_matte.marked(plan.mattes, clip.id, effects)
            if adjustment_transform.is_control(effects):
                # A control layer (null) draws nothing; _selected_control_layer gives the canvas its box.
                if camera3d.enabled(effects):
                    pose = transform
                    if effects.get(parenting.KEY):
                        family = family or self._layer_family()
                        pose = parenting.carried(transform, family.rig(effects[parenting.KEY]), timeline_ms)
                    raw=effects[camera3d.KEY]
                    bank=getattr(plan,'_camera_inputs',None)
                    if bank is None:bank=plan._camera_inputs={}
                    revision=getattr(vars(project).get('_studio_state_runtime'),'revision',None)
                    held=bank.get(clip.id)
                    if held is None or held[0] is not raw or held[1]!=revision or self._video_effects_preview_overrides:
                        held=bank[clip.id]=raw,revision,camera3d.cleaned(raw)
                    cameras.insert(0,camera3d.link(pose,effects,clip.timeline_in_ms,clip.timeline_out_ms,
                                                  clip.source_in_ms,getattr(clip,'playback_rate',1.),normalized=held[2]))
                continue
            if effects.get(parenting.KEY):
                family = family or self._layer_family()
                transform = parenting.carried(transform, family.rig(effects[parenting.KEY]), timeline_ms)
            shutter = (adjustment_transform.settings(effects)["shutter_angle"] if adjustment_transform.is_adjustment(effects)
                       else layer_shutter.angle_of(effects)) > 0
            layers.append({
                **(dict(frame_ms=plan.frame_ms, canvas_aspect=self._canvas_aspect()) if shutter else {}),
                # A picture, like a matte, has one frame for its whole clip: its time comes from the
                # playhead, not from a decoded frame (2026-12-09: pictures stood still while playing).
                **(dict(one_frame=True) if (asset.video_metadata or {}).get("generator") or is_one_picture(
                    asset.canonical_source, asset.duration_ms, (asset.video_metadata or {}).get("fps")) else {}),
                "key": "primary" if primary_route else f"{track.id}:{clip.id}",
                "track_id": track.id,
                "track_name": track.name,
                "track_locked": video_track_locked(project, track),
                "clip_id": clip.id,
                # The playback path may be a continuous proxy, so it cannot
                # identify the original asset or restore its source duration.
                "asset_id": clip.asset_id,
                "source_path": source_path,
                "source_ms": int(source_ms),
                "source_in_ms": int(clip.source_in_ms),
                "source_out_ms": int(clip.source_out_ms),
                "timeline_in_ms": int(clip.timeline_in_ms),
                "timeline_out_ms": int(clip.timeline_out_ms),
                "playback_rate": float(getattr(clip, "playback_rate", 1.0) or 1.0),
                "fps": float((asset.video_metadata or {}).get("fps") or 0.0),
                "source_w": float((asset.video_metadata or {}).get("width") or 0.0),
                "source_h": float((asset.video_metadata or {}).get("height") or 0.0),
                "mode": "primary" if primary_route else "multitrack",
                "primary_media": bool(primary_route),
                "transform": transform,
                "effects": effects,
                "transition_active": transition_active,
                "transition_fx": transition_fx if transition_fx_active(transition_fx) else None,
                "audio_enabled": bool(clip.audio_enabled),
                "track_muted": bool(track.muted),
            })
        if cameras:
            for layer in layers:
                if layer3d.enabled(layer["effects"]):
                    layer["transform"] = camera3d.seen_through(layer["transform"], cameras, timeline_ms)
        if not layers:
            salvage = self._degenerate_primary_layer(project, int(timeline_ms))
            if salvage is not None:
                layers.append(salvage)
        if cache is not None:
            cache[key]=copy_layers(layers)
        return layers

    def _carried_captions_moved(self, *_args) -> None:
        """A layer may have moved: draw the captions again if one under the playhead has a parent."""
        if self.project is None:
            return
        from ..caption_style.caption_parents import ref_of
        from ..rendering.caption_scene import active_cues
        if any(ref_of(self.project, cue.id) for cue in active_cues(self, self._caption_sample_ms())):
            self._caption_transform_preview_serial = getattr(self, "_caption_transform_preview_serial", 0) + 1
            self._present_caption_scene()

    def _layer_family(self):
        """Parents and children as shown now, with values that are still being dragged."""
        from ..timeline.parenting import Family
        from ..playback.playback_plan import playback_plan
        plan = playback_plan(self.project)
        family = getattr(plan, '_studio_family', None)
        if (family is None or getattr(family,'revision',None) != plan.revision or family.live is not self._video_transform_preview_overrides or
                family.live_effects is not self._video_effects_preview_overrides):
            family = Family.of(self.project)
            family.live = self._video_transform_preview_overrides
            family.live_effects = self._video_effects_preview_overrides
            family.indexed = True
            family.revision = plan.revision
            plan._studio_family = family
        revision=getattr(vars(self.project).get('_studio_state_runtime'),'revision',None)
        if not hasattr(family,'rigs') or family.rig_revision!=revision:
            family.rig_revision, family.rigs = revision,{}
        return family

    def _canvas_aspect(self) -> float:
        media = self.project.media
        return float(media.width or 1920) / float(media.height or 1080)

    def _selected_control_layer(self, timeline_ms: int) -> dict[str, object] | None:
        """The selected control layer under the playhead: no picture, only its box on the canvas."""
        from ..playback import adjustment_transform
        from ..timeline.clip_time_mapper import map_project_time
        from ..timeline import parenting
        from ..timeline.video_keyframes import sampled_transform
        track, clip = self._selected_video_clip()
        if clip is None or not track.enabled or not clip.enabled:
            return None
        effects = dict(clip.effects or {})
        effects.update(self._video_effects_preview_overrides.get(clip.id, {}))
        if not adjustment_transform.is_control(effects):
            return None
        mapped = map_project_time(clip, int(timeline_ms))
        if not mapped.active:
            return None
        live = self._video_transform_preview_overrides.get(clip.id, {})
        transform = dict(sampled_transform(dict(vars(clip.transform)), effects, mapped.source_ms), **live)
        if effects.get(parenting.KEY):
            transform = parenting.carried(transform, self._layer_family().rig(effects[parenting.KEY]), timeline_ms)
        return dict(track_id=track.id, clip_id=clip.id, track_locked=video_track_locked(self.project, track),
                    transform=transform, effects=effects)

    def _past_verified_source_end(self, asset, source_ms):
        source = str(asset.canonical_source or '')
        if not source.lower().endswith('.flv'):
            return False
        from ..media.indexed_media import GLOBAL_INDEXED_MEDIA
        resolved = getattr(self, '_preview_resolved_paths', {}).get(source, source)
        duration = GLOBAL_INDEXED_MEDIA.verified_duration_ms(resolved)
        # Small clock differences near a valid file's final frame still use
        # the ordinary EOF handling. Only materially stale imports create a
        # timeline gap, while all authored clip/caption edits remain intact.
        return bool(duration and asset.duration_ms > duration + 1000 and source_ms >= duration)

    def _multitrack_audio_layers(self, timeline_ms: int) -> list[dict[str, object]]:
        from ..playback.playback_plan import playback_plan
        if self.project is None:
            return []
        plan = playback_plan(self.project)
        layers = plan.audio_at(timeline_ms,decoder_spans=True)
        assets = plan.assets
        layers = [layer for layer in layers
                  if (layer.get('asset_id') not in assets
                      or not self._past_verified_source_end(assets[layer['asset_id']], layer.get('source_ms', 0)))]
        overrides = getattr(self, '_gain_preview_values', None) or {}
        # Reuse only the lossless index already selected by this project's
        # video preview. Audio never creates an index or changes the graph.
        resolved_paths = {}
        indexed_paths = {}
        if getattr(self, '_preview_path_project', None) is self.project:
            resolved_paths = getattr(self, '_preview_resolved_paths', {})
            indexed_paths = getattr(self, '_preview_indexed_paths', {})
        for layer in layers:
            source = str(layer.get('source_path') or '')
            resolved = resolved_paths.get(source)
            if resolved and resolved.lower().endswith('.flv'):
                indexed = indexed_paths.get(resolved)
                if indexed and indexed != resolved:
                    layer['source_path'] = indexed
            if layer['audio_track_id'] in overrides:
                from ..timeline.studio_track_gain import track_gain_db
                layer['gain_db'] += overrides[layer['audio_track_id']] - track_gain_db(self.project, layer['audio_track_id'])
            layer['gain_db'] += (getattr(self, '_clip_gain_preview', None) or {}).get(layer.get('audio_clip_id'), 0.)
            layer['gain_db'] += float(getattr(self, '_project_gain_preview', None)
                if getattr(self, '_project_gain_preview', None) is not None else layer.get('project_gain_db', 0.))
        return layers

    def _refresh_audio_mix_only(self):
        if self.project is None:
            return
        from .timeline_track_gain import show_previews
        show_previews(self.timeline, getattr(self, '_gain_preview_values', None))
        cut = getattr(self, '_cut_preview', None)
        if cut is not None and cut.bound is not None:
            cut.abandon()
            self._seek(self.timeline.playhead_ms / 1000)
            return
        layers = self._multitrack_audio_layers(int(self.timeline.playhead_ms))
        args = dict(paused=self.video._paused, transport_rate=float(getattr(self, '_shuttle_speed', 1.) or 1.),
                    volume=self.volume_slider.value()/100.)
        if self.audio_engine._last_payload.get('mix_layers') is not None:
            self.audio_engine.synchronize_mix(layers, **args)
        else:
            self.audio_engine.synchronize(layers[0] if layers else None, audible=bool(layers), **args)

    def _composition_now(self, timeline_ms):
        """Which picture the compositor is asked for: equal means the same layers and sound; None while a drag previews."""
        runtime = getattr(self.project, '_studio_state_runtime', None)
        if runtime is None or getattr(self, '_video_transform_preview_overrides', None):
            return None
        return id(self.project), runtime.composition_revision, int(timeline_ms)

    @measured('sync_video_compositor')
    def _sync_video_compositor(self, timeline_ms: int, *, layers=None, audio_layers=None) -> None:
        self._composition_owed = False
        if getattr(self, '_closing_project', False):
            return
        self._composition_asked = self._composition_now(timeline_ms)
        from . import project_canvas
        project_canvas.refresh(self)            # an undo or a new main film may have changed it
        scene = getattr(self, "video_compositor", None)
        if scene is not None and self.project is not None:
            from ..playback.playback_plan import playback_plan
            plan = playback_plan(self.project)
            if not getattr(plan, 'fonts_asked', False):
                plan.fonts_asked = True
                from ..playback import text_fonts
                text_fonts.read_ahead(clip.effects for track in self.project.video_tracks for clip in track.clips)
            warm = []
            for _, track, clip, asset in plan.prewarm_at(timeline_ms):
                warm.append({'clip_id': clip.id, 'source_ms': max(0, clip.source_in_ms), 'track_id': track.id,
                    'timeline_in_ms': clip.timeline_in_ms,
                    'source_path': self._overlay_playback_path(self._preview_media_path(asset.canonical_source), asset=asset),
                    'seek_token':self.video.playback_position_snapshot().playback_generation})
            area=getattr(self,'_render_work_area',None)
            edge=area.upcoming_handoff(timeline_ms) if area is not None and not self.video._paused else None
            if edge is not None:
                from ..timeline.clip_time_mapper import project_to_source
                from ..timeline.studio_media_pool import asset_has_video
                from ..playback.adjustment_transform import is_control
                stamp,prepared=edge
                token=self.video.playback_position_snapshot().playback_generation
                if prepared:
                    warm.insert(0,dict(prepared,seek_token=token))
                else:
                    upcoming=[]
                    for track,clip in plan.video_at(stamp):
                        asset=plan.assets.get(clip.asset_id)
                        source_ms=project_to_source(clip,stamp)
                        if asset and asset_has_video(asset) and source_ms is not None and not is_control(clip.effects):
                            upcoming.append(dict(track_id=track.id,clip_id=clip.id,source_ms=source_ms,
                                timeline_in_ms=clip.timeline_in_ms,seek_token=token,
                                source_path=self._overlay_playback_path(self._preview_media_path(asset.canonical_source),asset=asset)))
                    warm=upcoming+warm
            scene.prewarm(warm)
        if audio_layers is None:
            audio_layers = self._multitrack_audio_layers(timeline_ms)
        if layers is None:
            layers = self._multitrack_preview_layers(timeline_ms)
        picture_ms = timeline_ms
        # The parked cursor can equal the exclusive end. Look up only its
        # last visible picture inside the project, keeping sound at EOF.
        if (not layers and scene is not None and self.project is not None
                and timeline_ms > 0 and timeline_ms == plan.duration_ms):
            picture_ms = timeline_ms - 1
            layers = self._multitrack_preview_layers(picture_ms)
            # A retained final exposure may occupy only part of this ms.
            # The worker samples immediately before the exclusive edge.
            layers = [dict(row, final_source_edge_ms=row['source_out_ms'])
                      if (row.get('timeline_out_ms') == timeline_ms and row.get('source_out_ms')
                          and not any(row.get(k) for k in ('one_frame', 'hold_tail', 'transition_active')))
                      else row for row in layers]
        cut = getattr(self, '_cut_preview', None)
        prepared = cut.current() if cut is not None else None
        from ..playback.project_edl import EditList
        edl = prepared is not None and isinstance(prepared[1], EditList)
        if prepared is not None:
            if edl:
                # The EDL owns only mpv's clock/base. Transition and effect
                # followers must decode the original paths at source time.
                if (prepared[1].sound is not None
                        and not getattr(self, '_gain_preview_values', None)
                        and not getattr(self, '_clip_gain_preview', None)
                        and getattr(self, '_project_gain_preview', None) is None
                        and getattr(cut, 'refused_audio_path', None) != prepared[2]
                        and os.environ.get('TWOBYTEASR_AUDIO_PYAV') != '0'):
                    audio_layers = cut.audio_layers(timeline_ms)
                layers = [dict(layer, cut_preview=True, edl_base=layer['track_id'] == prepared[1].track_id)
                          for layer in layers]
            else:
                audio_layers = cut.audio_layers(timeline_ms)
                layers = [dict(layer, source_path=prepared[2], source_ms=timeline_ms, cut_preview=True) for layer in layers]
        stream_audio = bool(prepared is not None and hasattr(cut, 'request_play') and audio_layers)
        redaction = getattr(self, "_redaction", None)
        if redaction is not None:
            # 2026-11-30: outlines and the mpv source filter follow the playhead.
            redaction.sync_playback(int(timeline_ms), layers, prepared)
        # During a non-contiguous cut, resolving the next clip precedes
        # video.seek's generation change. Submitting it now starts audible
        # PCM against the old video generation. The normal seek hold and
        # subsequent playhead update submit the actual paused/new route.
        # The paused preflight of a live edit still owns the old clock.
        # _seek_immediate publishes these layers again with the new generation.
        # Sending both makes the endpoint discard the first new PCM buffer.
        # A seek that went out first already owns the new clock: its sound is asked for now.
        old_epoch = (getattr(self, '_explicit_project_seek', False)
                     and getattr(self.video, '_seek_hold_active', False)
                     and not getattr(getattr(self, '_cut_preview', None), 'seek_sent', False))
        sync_pcm = (hasattr(self, "audio_engine") and not old_epoch
                    and not getattr(self, '_cut_audio_preflight', False))
        if layers and hasattr(self,'media_availability'):
            self.media_availability.clear_gap()
        self._multitrack_composition_active = False
        if scene is None or not layers:
            if scene is not None:
                scene.suspend()
            decision = self._audio_playback_graph.consume_resolved(audio_layers)
            self._audio_playback_decision = decision
            snapshot = self.video.playback_position_snapshot()
            if sync_pcm:
                if decision.mix_mode:
                    self.audio_engine.synchronize_mix(decision.secondary_layers,
                        paused=bool(snapshot.paused),
                        transport_rate=float(getattr(self, "_shuttle_speed", 1.0) or 1.0),
                        volume=float(self.volume_slider.value()) / 100.0)
                else:
                    layer = next((x for x in audio_layers if x['track_id'] == decision.audible_track_id), None)
                    self.audio_engine.synchronize(layer, audible=decision.has_owner,
                        paused=bool(snapshot.paused),
                        transport_rate=float(getattr(self, "_shuttle_speed", 1.0) or 1.0),
                        volume=float(self.volume_slider.value()) / 100.0)
            self._silence_mix_audio_engines()
            if hasattr(self, 'media_availability'):
                self.media_availability.show_gap(timeline_ms)
            return
        if hasattr(self, "position_overlay"):
            scene.set_video_size(self.position_overlay.video_width, self.position_overlay.video_height)
        base_track_id = str(layers[0].get("track_id") or "")
        # Consume the same resolved graph as export. Re-selecting a master
        # from selected_video_clip_id here disagreed with the persisted track
        # selection and silenced the only surviving input when V2 was selected.
        solos = ()
        decision = self._audio_playback_graph.consume_resolved(audio_layers, base_track_id=base_track_id)
        if stream_audio:
            from dataclasses import replace
            decision = replace(decision, mpv_output_enabled=True)
        master_track_id = decision.master_track_id
        self._audio_playback_decision = decision
        snapshot = self.video.playback_position_snapshot()
        paused = bool(snapshot.paused)
        rate = float(getattr(self, "_shuttle_speed", 1.0) or 1.0)
        scene.set_selected_clip(self.timeline.selected_video_clip_id)
        controller = getattr(self.video, 'controller', None)
        binding = ('', '', '')
        # A Qt surface has no mpv subtitle binding. Treating its already
        # decoded base as a second layer puts a rounded follower picture
        # over the precise paused image, and needlessly opens a decoder.
        owns = getattr(controller, 'owns_video_picture', None)
        if (prepared is not None or getattr(controller, '_subtitle_media_ready', False)
                or (callable(owns) and owns(getattr(self.video, '_media_path', '')))):
            binding = (str(self._active_video_preview_track_id or ''),
                       str(self._active_video_preview_clip_id or ''),
                       prepared[2] if prepared else str(self._active_video_preview_source_path or ''))
        backdrop = getattr(self, 'canvas_background', None)
        scene.set_control_layer(self._selected_control_layer(timeline_ms))
        scene.set_canvas_background(backdrop.current() if backdrop is not None
                                    else self.project.studio_state.get('canvas_background'))
        chapters = getattr(self, 'chapter_bar', None)
        scene.set_chapter_bar(chapters.current() if chapters is not None
                              else self.project.studio_state.get('chapter_bar'))
        area = getattr(self, '_render_work_area', None)
        cached = None
        if area is not None and not paused:
            if area.running:
                area.cancel.set()
            if (edl or prepared is None) and not snapshot.seeking and not snapshot.exact_seek_pending:
                cached = area.layer(timeline_ms)
        if area is not None:
            candidate=area.layer(timeline_ms) if paused and (edl or prepared is None) else cached
            cached=area.handoff.stage(scene,candidate,snapshot.playback_generation,paused,rate,
                                      float(getattr(area,'fps',60)))
        if cached is not None:
            # This silent follower draws the whole picture under the existing caption surfaces.
            # The existing controller and mix decision keep the original sources and clock.
            scene.set_canvas_background(None)
            scene.set_chapter_bar(None)
        scene._verify_block = area.verification_block(timeline_ms) if area is not None and not paused else None
        scene._render_model_epoch = area.retire if area is not None else None
        scene._still_clock = None
        scene._replay_epoch = None
        from ..playback.render_cache_settings import options as cache_options
        if (not paused and not cached and prepared is None and cache_options()[0] and self._playback_mode=='source'
                and not snapshot.seeking and not snapshot.exact_seek_pending and layers
                and layers[0].get('primary_media') and layers[0].get('playback_rate',1)==1
                and layers[0].get('timeline_in_ms')==layers[0].get('source_in_ms')):
            clock = getattr(self.video,'_playback_clock',None)
            if clock is not None and layers[0].get('fps',0)>0:
                scene._still_clock = clock,clock.generation,float(layers[0]['fps']),plan.next_video_boundary(timeline_ms)
                if (area is not None and not getattr(self,'_video_transform_preview_overrides',None)
                        and not getattr(self,'_video_effects_preview_overrides',None)):
                    scene._replay_epoch = area.retire
        cache_binding = cached_composition_binding(cached, snapshot.playback_generation, scene, rate,
                                                   decision, getattr(self.video, '_video_overlay_epoch', None))
        prior = getattr(scene, '_render_run_binding', None)
        scene._render_run_binding = cache_binding
        worker = getattr(scene,'_async_compositor',None) if cached else None
        streaming = bool(worker and (worker.state or {}).get('layers') and worker.latest_frame(cached['clip_id']))
        if not streaming or cache_binding != prior or not scene.has_video_overlays:
            scene.set_composition(
                [cached] if cached is not None else layers,
                paused=paused,
                rate=rate,
                audio_master_track_id=master_track_id,
                base_track_id=base_track_id,
                volume=float(self.volume_slider.value()) / 100.0,
                solo_track_ids=solos,
                audio_decision=decision,
                audio_layers=audio_layers,
                seeking=bool(snapshot.seeking or snapshot.exact_seek_pending),
                seek_generation=snapshot.playback_generation,
                project_ms=int(picture_ms),
                mpv_path=str(getattr(self.video, "_media_path", "") or ""),
                mpv_binding=binding,
            )
            if cached and (renderer:=getattr(scene,'_async_compositor',None)) is not None:
                runtime=scene._players.get(cached['clip_id'])
                if runtime is not None and runtime.last_frame is not None:
                    renderer.receive(cached['clip_id'],runtime.last_frame)
        self._multitrack_composition_active = scene.has_video_overlays
        master_layer = next(
            (
                layer for layer in audio_layers
                if str(layer.get("track_id") or "") == decision.audible_track_id
            ),
            None,
        )
        if sync_pcm:
            if decision.mix_mode:
                # One mixed PCM stream and one WASAPI session for every lane.
                self.audio_engine.synchronize_mix(
                    decision.secondary_layers,
                    paused=paused,
                    transport_rate=rate,
                    volume=float(self.volume_slider.value()) / 100.0,
                )
                self._silence_mix_audio_engines()
            else:
                self.audio_engine.synchronize(
                    master_layer,
                    audible=decision.has_owner and not decision.mpv_output_enabled,
                    paused=paused,
                    transport_rate=rate,
                    volume=float(self.volume_slider.value()) / 100.0,
                )
                self._silence_mix_audio_engines()
        # Restack the native overlay windows above the video only when the
        # stack can have changed. Every playback tick used to issue three
        # SetWindowPos calls next to mpv's cross-process video window.
        advanced = getattr(self, "advanced_cue_overlay", None)
        position = getattr(self, "position_overlay", None)
        stack_key = (id(scene), bool(scene.isVisible()),
                     bool(advanced is not None and advanced.isVisible()),
                     bool(position is not None and position.isVisible()),
                     tuple(str(layer.get("clip_id") or "") for layer in layers))
        now = _time.monotonic()
        if stack_key != getattr(self, "_overlay_stack_key", None) or now - getattr(self, "_overlay_stack_at", 0.0) > 2.0:
            self._overlay_stack_key, self._overlay_stack_at = stack_key, now
            scene.raise_()
            if advanced is not None and advanced.isVisible():
                advanced.raise_()
            if position is not None and position.isVisible():
                position.raise_()
        redaction = getattr(self, "_redaction", None)
        if redaction is not None:
            # The 打码 editor takes presses over its boxes (or all, while
            # drawing), so it stays above the editors restacked here.
            redaction.canvas._stay_on_top()

    def _resync_compositor_after_keep(self, timeline_ms: int) -> None:
        """keep-mpv 早退路径仍要让合成器退役已结束的叠加层。

        播放头越过 graph 尾部（V3 的 clip 排最尾）时层列表已经为空，但传输层
        保持挂载（EOF 黑屏恢复链）。此前这里直接 return None 跳过了
        `_sync_video_compositor`——合成器 `_layers` 永不刷新，mpv 里最后一次
        发布的 VIDEO_OVERLAY 位图（已结束 clip 的最后一帧）永久残留，用户
        实录"V3 播完后画面钉死，跳转几次才消失"。按 tick 去重：离开 tail/degenerate
        状态（正常 target / gap / 工程会话关闭）后自动复位。
        """
        if getattr(self, "_composition_keep_resynced", False):
            return
        self._composition_keep_resynced = True
        try:
            self._sync_video_compositor(int(timeline_ms))
        except Exception:  # noqa: BLE001 - keep-mpv 兜底路径绝不向上抛
            pass

    @measured('activate_multitrack_preview')
    def _activate_multitrack_preview(
        self,
        timeline_ms: int,
    ) -> tuple[dict[str, object], bool] | None:
        if self.project is None or getattr(self,'_closing_project',False):
            return None
        result = self._resolve_multitrack_preview(timeline_ms)
        self._sync_decoder_cut_stop(timeline_ms, result[0] if result else None)
        return result

    def _sync_decoder_cut_stop(self, timeline_ms, target):
        controller = getattr(self.video, 'controller', None)
        set_end = getattr(controller, 'post_source_out', None)
        if not callable(set_end):
            return
        if getattr(self,'_next_decoder_cut_stop',None) and not getattr(self,'_cut_audio_preflight',False):
            return  # A clock observer can reenter while the seek is being queued.
        last = getattr(self, '_decoder_cut_stop', None)
        if (target is None and last and getattr(self,'_playback_mode',None)=='mapped'
                and timeline_ms==last[3] and last[3]==timeline_duration_ms(self.project)):
            return  # The EOF hold must retain its last included frame.
        bound = None
        if target is not None and getattr(self,'_playback_mode',None) == 'mapped' and getattr(self.video,'_startup_state',None) == 'READY':
            # A proxy, composite or audio-only route has its own clock.
            stop = self._cut_stop_after(timeline_ms, controller.observed_property('path', '') or '', target.get('track_id'))
            if stop:
                bound = (id(self.project), id(controller), *stop)
        elif self.project is not None and getattr(self,'_playback_mode',None) == 'cut_preview':
            # An older list goes on with what the film no longer has.
            cut = getattr(self, '_cut_preview', None)
            kept = getattr(cut, 'map', None)
            if kept is not None and kept.until + kept.shift < cut.bound[1].duration_ms:
                bound = (id(self.project), id(controller), kept.until + kept.shift, kept.until)
        if getattr(self, '_cut_audio_preflight',False):
            # Raising the old limit before the cut seek lets mpv play the
            # excluded frames while the two IPC requests are in transit.
            self._next_decoder_cut_stop = (controller,bound)
            return
        self._decoder_cut_stop = bound if set_end(bound[2] if bound else None) else None

    def _cut_stop_after(self, timeline_ms, playing, track_id):
        """(place in the recording, place in the film) where the piece that plays here ends, if ``playing`` is that recording."""
        if self.project is None or getattr(self,'_playback_mode',None) != 'mapped':
            return None
        from bisect import bisect_right
        from ..playback.playback_plan import playback_plan
        plan = playback_plan(self.project)
        stops = plan.decoder_cut_stops(self.project)
        if stops:
            path, project_stops, source_stops = stops
            index = min(bisect_right(project_stops, timeline_ms), len(project_stops)-1)
            end = path, source_stops[index], project_stops[index]
        else:
            end = plan.piece_end(track_id, timeline_ms)
        if end is None or os.path.normcase(str(playing)) != os.path.normcase(end[0]):
            return None
        return end[1:]

    def _resolve_multitrack_preview(
        self,
        timeline_ms: int,
    ) -> tuple[dict[str, object], bool] | None:
        if self.project is None or getattr(self, '_closing_project', False):
            return None  # A queued playback callback may arrive after returning to Library.
        # One resolved sample is shared by route selection and composition.
        # Continuous transforms/envelopes are still sampled at this exact time.
        layers = self._multitrack_preview_layers(timeline_ms)
        audio_layers = self._multitrack_audio_layers(timeline_ms)
        target = self._multitrack_preview_target(timeline_ms, layers=layers, audio_layers=audio_layers)
        cut = getattr(self, '_cut_preview', None)
        if cut is not None and cut.bound is not None:
            place = getattr(cut, 'place', None)
            placed = place(int(timeline_ms)) if callable(place) else 'here' if cut.current() is not None else ''
            if (placed in ('here', 'seek') and callable(place) and getattr(cut, 'automatic', False)
                    and getattr(self, '_explicit_project_seek', False) and not getattr(self, '_cut_audio_preflight', False)):
                cut.seek_first(int(timeline_ms))
            if placed:
                if target is not None:
                    self._active_video_preview_key = str(target['key'])
                    self._active_video_preview_track_id = str(target['track_id'])
                    self._active_video_preview_clip_id = str(target['clip_id'])
                    self._active_video_preview_source_path = str(target['source_path'])
                    self._active_video_preview_source_in_ms = int(target['source_in_ms'])
                    self._active_video_preview_timeline_in_ms = int(target['timeline_in_ms'])
                note = getattr(cut, 'note_clip', None)
                if callable(note):
                    note(timeline_ms)
                if placed != 'here':
                    # Another place of the list, or another list: the caller sends the seek the load did not.
                    target = dict(target or dict(key='', mode='cut_preview'), source_ms=int(timeline_ms) + cut.shift,
                                  switch_seek_posted=placed == 'load')
                self._sync_video_compositor(timeline_ms, layers=layers, audio_layers=audio_layers)
                return (target, placed != 'here') if target is not None else None
            cut.abandon()
        settle = getattr(cut, 'settle', None)
        if callable(settle):
            settle()                       # the original shows this place now; the list is loaded once it stands
        from ..media.animated_gif import is_frame_image
        if target is not None and (target.get('one_frame') or is_frame_image(target.get('source_path', ''))):
            # A GIF has no transport/audio clock. Its base and overlay frames
            # follow the existing unattached ProjectClock, just like a gap.
            # So does a made picture (2026-12-15): hiding the film left the player holding the empty
            # file behind a text layer, shown as a white picture without the text.
            key = str(target.get('key') or target['clip_id'])
            switched = key != self._active_video_preview_key or not self.video._clock_only
            self._active_video_preview_key = key
            self._active_video_preview_track_id = str(target['track_id'])
            self._active_video_preview_clip_id = str(target['clip_id'])
            self._active_video_preview_source_path = str(target['source_path'])
            self._active_video_preview_source_in_ms = 0
            self._active_video_preview_timeline_in_ms = 0
            transport_of(self).enter_project_time()
            self._audio_only_subtitle_active = False
            self.video.set_project_time_mapping(enabled=False)
            self.video.set_external_clock_enabled(False)
            self.video.enter_timeline_gap(int(timeline_ms), timeline_duration_ms(self.project))
            self.video._duration = self.video._duration_override = timeline_duration_ms(self.project)/1000
            self._sync_video_compositor(timeline_ms, layers=layers, audio_layers=audio_layers)
            return dict(target, source_ms=int(timeline_ms), mode='multitrack'), switched
        if target is None:
            from ..timeline.studio_media_pool import media_graph_duration_ms
            graph_end_ms=media_graph_duration_ms(self.project) if self.project else 0
            if self.project and timeline_ms >= graph_end_ms > 0 and bool(getattr(self.video, "_media_attached", False)):
                if not getattr(self, "_composition_keep_resynced", False):
                    self._sync_video_compositor(timeline_ms)
                    self._composition_keep_resynced = True
                return None
            self._audio_only_subtitle_active = True
            self.video.set_external_clock_enabled(False)
            self.video.set_project_time_mapping(enabled=False)
            self.video.set_source_rate_multiplier(1.0)
            scene = getattr(self, "video_compositor", None)
            if scene is not None:
                scene.suspend()
            self._silence_mix_audio_engines()
            if hasattr(self, "audio_engine"):
                self.audio_engine.synchronize(
                    None,
                    audible=False,
                    paused=True,
                    transport_rate=1.0,
                    volume=0.0,
                )
            media_path = str(self.project.media.path or "") if self.project else ""
            from ..media.media_availability import media_available
            degenerate = self.project is not None and graph_end_ms<=0
            # A reachable primary source must never be cleared just because the
            # graph is a 0→0 Recognition migration artifact. Genuine timeline
            # gaps after a healthy graph still suspend.
            if degenerate and media_available(self.project,media_path):
                self._studio_trace(
                    "P74C_PREVIEW_DEGENERATE_KEEP_MPV",
                    media_path=media_path,
                    playhead_ms=int(timeline_ms),
                )
                self._resync_compositor_after_keep(timeline_ms)
                return None
            # Natural EOF / playhead past the graph tail: the clip lookup is
            # half-open ([in, out)), so t == timeline_out_ms resolves to "gap"
            # and used to stop mpv outright — black video, dead audio, and
            # every later seek hit an idle player (2026-09-02 EOF 黑屏根因).
            # Keep the transport attached so the last frame stays visible and
            # seeks keep working; only true mid-timeline gaps suspend.
            if (
                graph_end_ms > 0
                and int(timeline_ms) >= graph_end_ms - 1
                and bool(getattr(self.video, "_media_attached", False))
            ):
                self._studio_trace(
                    "P74C_PREVIEW_TAIL_KEEP_MPV",
                    graph_end_ms=int(graph_end_ms),
                    playhead_ms=int(timeline_ms),
                )
                self._resync_compositor_after_keep(timeline_ms)
                return None
            seam_ms = self._subframe_seam_target(int(timeline_ms))
            if seam_ms is not None:
                return self._resolve_multitrack_preview(seam_ms)
            if self._active_video_preview_key != "__gap__":
                self._composition_keep_resynced = False
                previous_key = self._active_video_preview_key
                self._playhead_ui_pending = None
                transport_of(self).enter_gap()
                self._active_video_preview_key = "__gap__"
                self._active_video_preview_track_id = ""
                self._active_video_preview_clip_id = ""
                self._active_video_preview_source_path = ""
                self._active_video_preview_volume = None
                self.video.enter_timeline_gap(timeline_ms, timeline_duration_ms(self.project))
                self._studio_trace('TIMELINE_GAP_ENTER', project_ms=int(timeline_ms),
                    previous_key=previous_key, generation=self.video._playback_clock.generation,
                    paused=self.video._paused, reason='no_active_media_layer')
                if hasattr(self, 'media_availability'):
                    self.media_availability.show_gap(timeline_ms)
                if hasattr(self, "media_pool_panel"):
                    bind_text(self.media_pool_panel.preview_contract, '预览：当前位置没有可用的启用片段')
            self._prepare_gap_exit(int(timeline_ms))
            return None
        key = str(target["key"])
        source_path = str(target["source_path"])
        token = getattr(self, '_owned_audio_tail', None)
        tail = bool(token is not None and token.project_identity == id(self.project)
            and token.preview_key == key and token.clip_id == str(target['clip_id'])
            and token.generation == self.video._playback_clock.generation)
        if token is not None and not tail:
            self._invalidate_audio_tail()
        visual_tail = tail or (key == str(self._active_video_preview_key)
            and source_path == str(self._active_video_preview_source_path)
            and str(target['clip_id']) == str(self._active_video_preview_clip_id)
            and self._audio_tail_visual_active())
        self._audio_only_subtitle_active = target.get("mode") == "audio_only" or visual_tail
        # mpv supplies video observations. All audible lanes belong to the
        # existing PCM sink; a source with no video must not load into aid=no.
        mapping = dict(getattr(self.project, "studio_state", {}).get("media_time_mapping", {}))
        from ..playback.playback_plan import playback_plan
        asset = playback_plan(self.project).assets.get(str(target.get('asset_id') or ''))
        if asset is not None:
            video_meta = dict(getattr(asset, "video_metadata", {}) or {})
            audio_meta = dict(getattr(asset, "audio_metadata", {}) or {})
            mapping.update({
                "source_start_ms": video_meta.get(
                    "source_start_ms",
                    audio_meta.get("source_start_ms", mapping.get("source_start_ms", 0.0)),
                ),
                "video_start_ms": video_meta.get("start_time_ms", mapping.get("video_start_ms", 0.0)),
                "audio_start_ms": audio_meta.get("start_time_ms", mapping.get("audio_start_ms", 0.0)),
                "video_timebase": video_meta.get("timebase", mapping.get("video_timebase", "")),
                "audio_timebase": audio_meta.get("timebase", mapping.get("audio_timebase", "")),
                "sample_rate": audio_meta.get("sample_rate", mapping.get("sample_rate", 0)),
                "sample_timeline_origin_ms": audio_meta.get("sample_timeline_origin_ms", mapping.get("sample_timeline_origin_ms", 0.0)),
            })
        self.video.set_media_time_mapping(
            mapping,
            has_video=target.get("mode") != "audio_only",
        )
        self.video.set_external_clock_enabled(target.get("mode") == "audio_only" or tail)
        self.video.set_project_time_mapping(
            enabled=target.get("mode") in {"multitrack", "audio_only"},
            timeline_in_ms=int(target.get("timeline_in_ms") or 0),
            source_in_ms=int(target.get("source_in_ms") or 0),
            playback_rate=float(target.get("playback_rate") or 1.0),
        )
        self.video.set_source_rate_multiplier(
            float(target.get("playback_rate") or 1.0) if target.get("mode") == "primary" else 1.0)
        if target.get('mode') != 'primary':
            self.video._duration_override = timeline_duration_ms(self.project) / 1000.0
            self.video._duration = self.video._duration_override
        else:
            # Primary clock is source time; another source's short duration
            # must not clamp a retained deep source range after a handoff.
            self.video._duration_override = 0.0
            if asset is not None:
                self.video._duration = asset.duration_ms / 1000.0
        switched = key != self._active_video_preview_key or source_path != self._active_video_preview_source_path
        if (switched and not getattr(self, '_explicit_project_seek', False)
                and source_path == self._active_video_preview_source_path
                and getattr(self.video, '_media_attached', False)
                and self._active_video_preview_track_id == target['track_id']
                and getattr(self, '_last_decoder_exit', None) == (
                    self._active_video_preview_clip_id, target['timeline_in_ms'], target['source_in_ms'],
                    target.get('playback_rate', 1.), target.get('mode'))):
            switched = False
            self._active_video_preview_key = key
        self._last_decoder_exit = (target['clip_id'], target.get('timeline_out_ms'), target.get('source_out_ms'),
                                   target.get('playback_rate', 1.), target.get('mode'))
        # The page mode follows the mapping set above on EVERY resolve, before
        # any early return: a cut/undo refresh between two frames of the same
        # clip used to leave "mapped" on a project-time canvas (2026-12-06).
        if target.get("mode") == "multitrack":
            transport_of(self).enter_project_time()
        elif target.get("mode") != "audio_only":
            transport_of(self).enter_primary(
                linear=_primary_clock_matches_timeline(sequence_of(self.project)), switched=switched)
        if target.get('mode') == 'audio_only':
            # Publish ownership before position_changed can reenter this route.
            self._active_video_preview_key = key
            self._active_video_preview_track_id = str(target['track_id'])
            self._active_video_preview_clip_id = str(target['clip_id'])
            self._active_video_preview_source_path = source_path
            self._active_video_preview_source_in_ms = int(target['source_in_ms'])
            self._active_video_preview_timeline_in_ms = int(target['timeline_in_ms'])
            transport_of(self).enter_project_time()  # canvas publishes project time
            if switched or not self.video._clock_only:
                self.video.enter_audio_only_source(int(timeline_ms), timeline_duration_ms(self.project))
            self._sync_video_compositor(timeline_ms, layers=layers, audio_layers=audio_layers)
            return target, switched
        switch_seek_posted = False
        if switched:
            # 2026-09-18：精确 seek 挂起时，本函数拿到的 timeline_ms 可能是跟随
            # 定时器尚未传播的旧播放头——用它换绑 loadfile 会吞掉刚发出的 seek
            # （真机复现：开工程首 seek 5872s 落回恢复播放头 7061s）。换绑目标
            # 必须采纳时钟的乐观 seek 位置。
            pending_clock = getattr(self.video, "_playback_clock", None)
            if (pending_clock is not None and bool(getattr(pending_clock, "exact_seek_pending", False))
                    and not getattr(self, '_explicit_project_seek', False)):
                # pending 目标以 seek trace 为准；画布尚未绑媒时 visual_position
                # 仍是 0（真机二次复现：采纳 visual 位置把首 seek 换绑到了 0s）。
                pending_trace = getattr(self.video, "_active_seek_trace", None)
                # target_seconds uses the canvas clock domain, which is SOURCE
                # time on V1. Only an explicit project coordinate is safe here.
                pending_s = float(pending_trace.get('requested_project_ms', -1000)) / 1000 if isinstance(pending_trace, dict) else -1.0
                optimistic_ms = int(pending_s * 1000) if pending_s >= 0 else int(timeline_ms)
                if pending_s >= 0 and abs(optimistic_ms - int(timeline_ms)) > 250:
                    remapped = timeline_to_source(sequence_of(self.project), optimistic_ms)
                    adopted = remapped.source_ms if remapped is not None else int(target["source_ms"])
                    self._studio_trace(
                        "VIDEO_REBIND_ADOPTED_PENDING_SEEK",
                        stale_timeline_ms=int(timeline_ms),
                        adopted_project_ms=optimistic_ms,
                        adopted_source_ms=int(adopted),
                    )
                    target["source_ms"] = int(adopted)
                    timeline_ms = optimistic_ms
                    layers = self._multitrack_preview_layers(timeline_ms)
                    audio_layers = self._multitrack_audio_layers(timeline_ms)
            self._studio_trace('VIDEO_PREVIEW_REBIND',previous_key=self._active_video_preview_key,
                preview_key=key,source_path=source_path,project_ms=int(timeline_ms),
                playback_generation=self.video.playback_position_snapshot().playback_generation)
            current_path = str(getattr(self.video, "_media_path", "") or "")
            try:
                same_path = os.path.normcase(os.path.abspath(current_path)) == os.path.normcase(os.path.abspath(source_path))
            except (OSError, ValueError):
                same_path = current_path == source_path
            # Same path is not enough after a gap suspend: mpv was ``stop``-ed
            # into idle, holds no file, and silently rejects every seek. Rebind
            # through loadfile whenever the canvas believes no media is
            # attached, path change or not (EOF/黑屏恢复链).
            if not same_path or not bool(getattr(self.video, "_media_attached", True)):
                # 换绑风暴门（2026-09-20 黑屏根因）：mpv 正在加载当前文件时，
                # 立刻 replace 成新源（原片→seek代理→continuous代理的连环
                # 切换）会把每次加载都打断，mpv 永远出不了第一帧（用户日志
                # 实录 18s+ 黑屏、observed_media_ms 恒 0）。加载期只登记，
                # 等画布 READY 后由 _retry_deferred_source_rebind 补切；
                # 换切时的 position/pause/rate 继承由 switch_media_at_async
                # 既有逻辑保证。gap/EOF 恢复（_media_attached=False）不走门。
                startup = str(getattr(self.video, "_startup_state", "READY"))
                loading_real_file = (
                    startup == "MEDIA_OPENING"
                    and bool(getattr(self.video, "_startup_play_requested", False))
                    and str(getattr(self.video, "_media_path", "") or "") != ""
                    and not same_path
                )
                if loading_real_file:
                    self._deferred_source_rebind = True
                    self._studio_trace(
                        "VIDEO_REBIND_DEFERRED",
                        desired_source=source_path,
                        current_source=current_path,
                        project_ms=int(timeline_ms),
                        startup=startup,
                    )
                    target["switch_seek_posted"] = False
                    return target, False
                switch_at = getattr(self.video, "switch_media_at_async", None)
                if callable(switch_at):
                    switch_seek_posted = bool(switch_at(
                        source_path,
                        str(self._preview_path or ""),
                        source_seconds=preview_source_seconds(target, int(timeline_ms)),
                        project_ms=int(timeline_ms),
                    ))
                if not switch_seek_posted:
                    switch = getattr(self.video, "switch_media_async", None)
                    if not callable(switch) or not switch(
                        source_path,
                        str(self._preview_path or ""),
                    ):
                        return None
                self._deferred_source_rebind = False
            elif not getattr(self, '_explicit_project_seek', False):
                # load(start=...) already positioned this source for the
                # initial graph bind. A redundant seek can reach mpv before
                # file-loaded, fail, and strand readiness on a newer epoch.
                consume_load = getattr(self.video, 'consume_initial_load_position', None)
                if callable(consume_load):
                    switch_seek_posted = consume_load(
                        source_path, preview_source_seconds(target, int(timeline_ms)),
                        project_ms=int(timeline_ms))
            self._active_video_preview_key = key
            self._active_video_preview_track_id = str(target["track_id"])
            self._active_video_preview_clip_id = str(target["clip_id"])
            self._active_video_preview_source_path = source_path
            self._active_video_preview_source_in_ms = int(target["source_in_ms"])
            self._active_video_preview_timeline_in_ms = int(target["timeline_in_ms"])
            if hasattr(self, "media_pool_panel"):
                from ..timeline.studio_media_pool import audio_master_track_id

                master_id = audio_master_track_id(self.project)
                bind_text(self.media_pool_panel.preview_contract, '预览：{value0} {value1} · 多轨合成 · 当前声音 {master_id}', value0=target['track_id'], value1=target['track_name'], master_id=master_id)
        # Several edits on V1 share the "primary" transport key. Keep the
        # instance identity current even when no media reload is needed.
        self._active_video_preview_clip_id = str(target["clip_id"])
        self._active_video_preview_source_in_ms = int(target["source_in_ms"])
        self._active_video_preview_timeline_in_ms = int(target["timeline_in_ms"])
        target["switch_seek_posted"] = switch_seek_posted
        self._composition_keep_resynced = False
        if getattr(self, '_explicit_project_seek', False) and self.video._paused and not switched:
            # A paused seek composes this time again as soon as the player has its new position. This first
            # picture would belong to the position being left, and nothing is painted in between.
            self._composition_owed = True
        else:
            self._sync_video_compositor(timeline_ms, layers=layers, audio_layers=audio_layers)
        self._apply_active_video_track_volume(str(target["track_id"]))
        return target, switched

    _gap_exit_prepared = Forwarded('transport', 'gap_exit', TransportCoordinator)

    def _prepare_gap_exit(self, timeline_ms: int) -> None:
        """Have the clip after this gap decoded before the playhead arrives.

        Runs on every frame inside a gap; does work once per (edit, next clip).
        """
        from ..playback.playback_plan import playback_plan
        plan = playback_plan(self.project)
        start = plan.next_video_start(timeline_ms)
        wanted = (id(plan), plan.revision, start)
        if start is None or not transport_of(self).want_gap_exit(wanted):
            return
        target = self._multitrack_preview_target(start)
        prepare = getattr(self.video, 'prepare_gap_exit', None)
        if target is not None and target.get('mode') != 'audio_only' and callable(prepare):
            prepare(str(target['source_path']), preview_source_seconds(target, start))

    def _subframe_seam_target(self, timeline_ms: int) -> int | None:
        """A seam narrower than one frame between clips is not a gap.

        2026-12-06 (user screenshot, playhead on a cut at 00:00:06.535): grid
        rounding leaves 1-30 ms between two pieces. The half-open lookup saw
        "no clip", entered a timeline gap, unloaded mpv and the preview went
        gray. Like the export (``snap_subframe_gap``) the seam shows the next
        clip's first frame: return that clip's in-point to resolve instead.
        """
        from ..timeline.caption_frame_time import project_frame_rate
        from ..timeline.clip_time_mapper import frame_tolerance_ms
        try:
            frame_ms = frame_tolerance_ms(project_frame_rate(self.project))
        except (AttributeError, TypeError, ValueError):
            frame_ms = 42
        following = self._multitrack_preview_target(int(timeline_ms) + frame_ms)
        if following is None:
            return None
        start = int(following.get('timeline_in_ms') or 0)
        # Nothing covers ``timeline_ms`` itself, so the next clip starts after it.
        return start if int(timeline_ms) < start <= int(timeline_ms) + frame_ms else None

    def _silence_mix_audio_engines(self) -> None:
        pool = getattr(self, "_mix_audio_engines", None)
        if not pool:
            return
        for engine in pool.values():
            engine.unload()
            engine.request_shutdown()
        pool.clear()

    def _apply_active_video_track_volume(self, track_id: str) -> None:
        del track_id
        from ..timeline.studio_media_pool import audio_master_track_id

        master_id = audio_master_track_id(self.project) if self.project else ""
        decision = self._audio_playback_decision
        base_owns_audio = bool(decision.mpv_output_enabled)
        desired = float(self.volume_slider.value()) if base_owns_audio else 0.0
        if self._active_video_preview_volume == desired:
            volume_current = True
        else:
            volume_current = False
        controller = getattr(self.video, "controller", None)
        post_audio = getattr(controller, "post_set_audio_enabled", None)
        if self._active_mpv_audio_enabled != base_owns_audio:
            if callable(post_audio) and post_audio(base_owns_audio):
                self._active_mpv_audio_enabled = base_owns_audio
        post_volume = getattr(controller, "post_set_volume", None)
        if not volume_current and callable(post_volume) and post_volume(desired):
            self._active_video_preview_volume = desired
        if hasattr(self, "video_audio_owner_label"):
            if decision.mix_mode and decision.mix_track_ids:
                names = "+".join(decision.mix_track_ids)
                telemetry = self.audio_engine.telemetry_snapshot() if hasattr(self, "audio_engine") else {}
                bind_text(self.video_audio_owner_label, '当前声音：{names} · 混音 · {value1}', names=names, value1=telemetry.get('state', 'IDLE'))
                return
            master = next(
                (item for item in self.project.video_tracks if item.id == master_id),
                None,
            ) if self.project else None
            state = "启用" if decision.has_owner else "静音"
            telemetry = self.audio_engine.telemetry_snapshot() if hasattr(self, "audio_engine") else {}
            bind_text(self.video_audio_owner_label, '当前声音：{value0} · {state} · 单一引擎 · {value2}', value0=decision.audible_track_id or master_id or '-', state=state, value2=telemetry.get('state', 'IDLE'))

    def _maybe_apply_av_sync_map(self) -> None:
        """Adopt the AV sync map once the background scan has produced it.

        The project timeline runs in audio-content time regardless; the map
        only translates mpv seeks/observations and the audio engine's input
        seeks. Identity maps (healthy media) never change behaviour.
        """
        project = getattr(self, "project", None)
        if project is None:
            return
        source = str(project.media.path or "")
        if not source.lower().endswith(".flv"):
            return
        from ..media.indexed_media import GLOBAL_INDEXED_MEDIA

        auto = GLOBAL_INDEXED_MEDIA.sync_map(source)
        if auto is None:
            return
        from ..playback.avsync import AVSyncMap, SyncOverride

        overrides = [
            SyncOverride(
                at_ms=int(item.get("at_ms", 0) or 0),
                offset_ms=int(item.get("offset_ms", 0) or 0),
            )
            for item in (project.studio_state.get("av_sync_overrides") or [])
            if isinstance(item, dict)
        ]
        # When preview consumers are bound to the continuous proxy, its
        # timestamps already ARE the audio content clock: fold the gap map
        # away (manual corrections still apply on top).
        playback, kind = GLOBAL_INDEXED_MEDIA.playback_source(source)
        if kind == "proxy":
            effective = AVSyncMap(
                (),
                source_duration_ms=int(
                    auto.content_duration_ms or auto.source_duration_ms or 0
                ),
                overrides=overrides,
            )
        else:
            effective = auto.with_overrides(overrides) if overrides else auto
        video = getattr(self, "video", None)
        if video is not None:
            # §6：域与映射同源设置——proxy=内容域（恒等），其余=源域。
            video._set_playback_time_domain(
                "content" if kind == "proxy" else "source"
            )
        identity = effective.to_dict()
        if getattr(self, "_applied_av_sync_map", None) == identity:
            return
        self._applied_av_sync_map = identity
        self.video.set_av_sync_map(effective)
        engine = getattr(self, "audio_engine", None)
        if engine is not None:
            # Manual corrections move only the picture. Audio follows the gap map.
            engine.set_av_sync_map(effective.with_overrides(()) if overrides else effective)
        content_ms = int(effective.content_duration_ms or 0)
        # A preview clock cannot rewrite the bound document's source durations.
        from ..projects.unified_document import attached
        if 0 < content_ms < int(project.media.duration_ms or 0) and attached(project) is None:
            project.media.duration_ms = content_ms
            for asset in project.media_pool:
                try:
                    same = os.path.normcase(os.path.abspath(asset.canonical_source)) == os.path.normcase(os.path.abspath(source))
                except (OSError, ValueError):
                    same = False
                if same:
                    asset.duration_ms = content_ms
            timeline = getattr(self, "timeline", None)
            if timeline is not None:
                if project.render_settings.get('_cue_domain')=='timeline' and getattr(timeline,'project',None) is project:
                    timeline._refresh_project_extent()
                else:
                    timeline._rebuild_cue_index()
                timeline._sync_scrollbars()
                timeline.update()
        self._studio_trace(
            "AVSyncMap",
            applied=True,
            gaps=len(effective.gaps),
            total_gap_ms=effective.total_gap_ms,
            content_duration_ms=content_ms,
            overrides=len(overrides),
        )

    def _reset_av_sync_map(self) -> None:
        self._applied_av_sync_map = None
        video = getattr(self, "video", None)
        if video is not None:
            video.set_av_sync_map(None)
        engine = getattr(self, "audio_engine", None)
        if engine is not None:
            engine.set_av_sync_map(None)

    def _av_sync_manual_correction(self) -> None:
        """Manual piecewise correction: shift video from the playhead on.

        Entering 0 clears every manual correction. Corrections apply on top
        of the automatic gap map and persist with the project.
        """
        project = getattr(self, "project", None)
        if project is None:
            return
        from PySide6.QtWidgets import QInputDialog

        playhead_ms = int(getattr(self.timeline, "playhead_ms", 0) or 0)
        existing = [
            f"{item.get('at_ms', 0) / 1000:.1f}s {item.get('offset_ms', 0):+d}ms"
            for item in (project.studio_state.get("av_sync_overrides") or [])
            if isinstance(item, dict)
        ]
        hint = "；".join(existing[-3:]) if existing else "无"
        text, ok = QInputDialog.getText(
            self,
            tr('音画同步校正'),
            tr('偏移毫秒数（正值：画面延后；负值：画面提前）。\n从当前播放头 {value0:.1f}s 起生效；输入 0 清除全部手动校正。\n已有校正：{value1}', value0=playhead_ms / 1000, value1=hint)
            + '\n\n' + tr('只校正预览。导出的成片还是原来的画面和声音，不会跟着改。'),
        )
        if not ok:
            return
        try:
            value = int(round(float(str(text).strip())))
        except ValueError:
            return
        from .project_defaults import submit_defaults
        held = list(project.studio_state.get("av_sync_overrides") or []) if value else []
        rows = [*held, {"at_ms": playhead_ms, "offset_ms": value}] if value else held
        from ..projects.studio_runtime_state import DirtyDomain
        if not submit_defaults(self, {"av_sync_overrides": rows}, '音画同步校正', DirtyDomain.PROJECT_METADATA):
            return
        from ..projects.unified_document import attached
        if attached(project) is None:
            self._applied_av_sync_map = None
            self._maybe_apply_av_sync_map()
            self._changed_outside_undo()
            changed = getattr(self, "_changed", None)
            if callable(changed):
                changed()
        self._studio_trace(
            "AVSyncMap",
            manual_correction=True,
            at_ms=playhead_ms,
            offset_ms=value,
            overrides=len(project.studio_state.get("av_sync_overrides") or []),
        )

    def _retry_deferred_source_rebind(self) -> None:
        """画布就绪后补一次被换绑风暴门延迟的源切换。"""
        if not getattr(self, "_deferred_source_rebind", False):
            return
        self._deferred_source_rebind = False
        self._studio_trace(
            "VIDEO_REBIND_RETRY_AFTER_READY",
            project_ms=int(self.timeline.playhead_ms),
        )
        self._sync_multitrack_preview_at(int(self.timeline.playhead_ms))

    def _sync_retained_video_partition(self, timeline_ms, track_id, clip_ids):
        previous = None
        if (getattr(self,'_active_video_preview_track_id','')==track_id
                and getattr(self,'_active_video_preview_clip_id','') in clip_ids
                and getattr(self.video,'_media_attached',False)
                and getattr(self.video,'_startup_state',None)=='READY'
                and not self.video._playback_clock.exact_seek_pending):
            source_ms = self._active_video_preview_source_in_ms + timeline_ms - self._active_video_preview_timeline_in_ms
            if (self._active_video_preview_key == 'primary' and len(self.project.video_tracks) == 1
                    and self._active_video_preview_source_path == self.video._media_path
                    and not getattr(self, '_owned_audio_tail', None)):
                track = self.project.video_tracks[0]
                target = next((c for c in track.clips if c.id in clip_ids
                               and c.timeline_in_ms <= timeline_ms < c.timeline_out_ms), None)
                if target and target.source_in_ms + timeline_ms - target.timeline_in_ms == source_ms:
                    self._active_video_preview_clip_id = target.id
                    self._active_video_preview_source_in_ms = target.source_in_ms
                    self._active_video_preview_timeline_in_ms = target.timeline_in_ms
                    return
            previous = (track_id, clip_ids, self._active_video_preview_source_path, source_ms,
                        self.video._media_path, self.video.controller,self.video._playback_clock.generation)
        self._sync_multitrack_preview_at(timeline_ms, retained_sample=previous)

    def _sync_multitrack_preview_at(self, timeline_ms: int, *, retained_sample=None) -> None:
        if (getattr(self, '_closing_project', False)
                or getattr(self.video, '_recovery_request', None) is not None
                or getattr(self.video, '_recovery_installing', False)):
            return
        self._maybe_apply_av_sync_map()
        intended = getattr(self.video, 'playback_intended', None)
        if intended is None:
            intended = not self.video._paused or bool(getattr(self.video, '_buffered_play_pending', False))
        paused = not intended
        if getattr(self.video, '_startup_state', 'READY') != 'READY' and getattr(self.video, '_startup_play_requested', False):
            paused = False
        preview = self._activate_multitrack_preview(timeline_ms)
        if preview is None:
            return
        target, switched = preview
        if not switched:
            return
        if retained_sample is not None:
            track, family, path, source_ms, attached, controller, epoch = retained_sample
            if (target.get('track_id')==track and target.get('clip_id') in family
                    and self._active_video_preview_source_path==path and self.video._media_path==attached
                    and self.video.controller is controller and self.video._playback_clock.generation==epoch
                    and target.get('source_ms')==source_ms):
                return  # Only the owning clip ID changed. Its exact sample is already displayed.
        try:
            if not bool(target.get("switch_seek_posted")):
                self.video.seek(
                    preview_source_seconds(target, int(timeline_ms)),
                    accurate=True,
                    project_ms=int(timeline_ms),
                )
            self.video.set_paused(paused)
        except RuntimeError:
            return

    def _enter_empty_playback_state(self) -> None:
        if getattr(self, "_empty_playback_state", False):
            self._sync_video_empty_state()
            return
        self._empty_playback_state = True
        self.video.enter_empty_playback_state()
        self._advanced_preview_state.generation += 1
        self._advanced_preview_state.identity = None
        self._advanced_preview_state.fallback()
        self._advanced_preview_expected_key = ""
        self._advanced_preview_snapshot = None
        self._advanced_preview_pending_payload: dict[str, object] | None = None
        self._advanced_preview_pending_force = False
        self._advanced_cue_pixmap = QPixmap()
        self._visual_ownership.commit(VisualOwner.NONE)
        self.video.set_native_subtitle_visible(False)
        if hasattr(self, "advanced_cue_overlay"):
            self.advanced_cue_overlay.hide()
        if hasattr(self, "position_overlay"):
            self.position_overlay.hide()
        if hasattr(self, "play_button"):
            self.play_button.setEnabled(False)
            self._sync_play_button(True)
        self._sync_video_empty_state()

    def _restore_nonempty_playback_state(self) -> None:
        was_empty = bool(getattr(self, "_empty_playback_state", False))
        self._empty_playback_state = False
        if was_empty and self.project:
            self.video.restore_after_empty(
                self.project.media.path,
                str(self._preview_path or ""),
            )
        if hasattr(self, "play_button"):
            self.play_button.setEnabled(bool(self.video.controller))
        self._sync_video_empty_state()

    def _reload_edit_playback(self) -> None:
        """Compatibility wrapper retained for callers; deliberately process-free."""
        self._refresh_edit_playback_state()
