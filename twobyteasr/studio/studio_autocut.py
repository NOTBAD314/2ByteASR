"""自动剪口播气口（四十四轮）：能量 VAD 检出长静音 → 时间轴波纹删除。

检测 deliberately 免模型免 torch（Studio GUI/frozen 进程可用）：帧 RMS +
自适应阈值得到语音掩码，互补区间里 ≥ 阈值的静音段（两侧各留缓冲）即气口。
静音区间在**源时间域**计算，经 EditSequence 映射到当前时间轴后再删——
已经剪掉的区域不会被重复处理。应用走 EditSequenceCommand（可撤销，
字幕通过现有投影同步，原始字幕不变）。
"""

from __future__ import annotations

from typing import Iterable, Sequence

import numpy as np


def compute_silence_ranges_ms(
    audio: np.ndarray,
    sample_rate: int,
    *,
    min_silence_s: float = 5.0,
    padding_s: float = 0.35,
) -> list[tuple[int, int]]:
    """从 16k 单声道 float32 PCM 检出静音气口（源时间域毫秒）。

    与管线的轻量 VAD 同思路但方向相反：这里要的是"足够长的安静区间"。
    padding_s 是每个气口两侧保留的呼吸余量（避免切到换气尾音）。
    """
    samples = np.asarray(audio, dtype=np.float32).reshape(-1)
    if samples.size < max(1, sample_rate):
        return []
    frame = max(1, int(round(sample_rate * 0.030)))
    hop = max(1, int(round(sample_rate * 0.010)))
    from ..recognition.vad import bounded_rms
    rms = bounded_rms(samples, frame, hop)
    return _silence_ranges(rms, len(samples), sample_rate, min_silence_s, padding_s)


def compute_silence_ranges_wav(path, *, min_silence_s=5.0, padding_s=.35, check=lambda: None):
    from ..recognition.vad import wav_rms
    rms, samples = wav_rms(path, check=check)
    if samples < 16000:
        return []
    return _silence_ranges(rms, samples, 16000, min_silence_s, padding_s)


def _silence_ranges(rms, sample_count, sample_rate, min_silence_s, padding_s):
    duration_s = sample_count/float(sample_rate)
    frame = max(1, int(round(sample_rate*.030)))
    hop = max(1, int(round(sample_rate*.010)))
    peak = float(np.max(rms))
    floor = float(np.percentile(rms, 30))
    threshold = max(1e-4, floor * 2.2, peak * 0.025)
    active = rms >= threshold
    if not np.any(active):
        # Constant game ambience/music is not silence just because an
        # adaptive threshold sits above every frame. Honor the same guards.
        if peak > .003 or duration_s < max(.5,float(min_silence_s)):
            return []
        lo,hi=round(padding_s*1000),round((duration_s-padding_s)*1000)
        return [(lo,hi)] if hi-lo >= 250 else []

    # 语音掩码两侧各补 ~0.18s，避免把词间短停顿当成气口起点。
    pad_frames = max(1, int(round(0.18 / (hop / sample_rate))))
    active_indices = np.flatnonzero(active)
    padded = np.zeros_like(active, dtype=bool)
    for index in active_indices:
        padded[max(0, index - pad_frames): min(len(padded), index + pad_frames + 1)] = True

    # 互补静音段（帧边界换算回秒，最后一帧到结尾也算）。
    silences: list[tuple[float, float]] = []
    start = None
    for index, is_active in enumerate(np.append(padded, True)):
        if not is_active and start is None:
            start = index
        elif is_active and start is not None:
            begin = start * hop / sample_rate
            end = min(duration_s, (index * hop + frame) / sample_rate)
            if end - begin > 0:
                silences.append((begin, end))
            start = None
    ranges: list[tuple[int, int]] = []
    for begin, end in silences:
        if end - begin < max(0.5, float(min_silence_s)):
            continue
        lo = max(0.0, begin + padding_s)
        hi = min(duration_s, end - padding_s)
        if hi - lo >= 0.25:
            ranges.append((int(round(lo * 1000)), int(round(hi * 1000))))
    # 收缩后可能首尾相接，合并相邻区间。
    merged: list[tuple[int, int]] = []
    for lo, hi in ranges:
        if merged and lo <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], hi))
        else:
            merged.append((lo, hi))
    return merged


def source_ranges_to_timeline(sequence, ranges_ms: Sequence[tuple[int, int]]) -> list[tuple[int, int]]:
    """把源时间域静音区间映射到当前时间轴（只保留落在保留段内的部分）。"""
    out: list[tuple[int, int]] = []
    for segment in sequence.segments:
        source_lo = int(segment.source_in_ms)
        source_hi = int(segment.source_out_ms)
        for lo, hi in ranges_ms:
            clip_lo = max(int(lo), source_lo)
            clip_hi = min(int(hi), source_hi)
            if clip_hi - clip_lo <= 0:
                continue
            rate = segment.source_duration_ms / max(1, segment.duration_ms)
            out.append((round(segment.timeline_in_ms + (clip_lo - source_lo) / rate),
                        round(segment.timeline_in_ms + (clip_hi - source_lo) / rate)))
    return sorted(out)


def auto_cut_silence_command(project, timeline_ranges: Iterable[tuple[int, int]], changed=None):
    """按时间轴区间逐段波纹删除（可撤销；字幕同步位移）。

    区间必须按时间升序传入（source_ranges_to_timeline 的输出即是）。
    每删一段，后续区间按已删除总量左移——与用户手动 Q/W 波纹修剪同构。
    """
    from ..timeline.studio_edit_commands import EditSequenceCommand
    from ..timeline.studio_edit_sequence import delete_timeline_range, sequence_of

    sequence = sequence_of(project)
    applied = 0
    removed_total = 0
    shift = 0
    for raw_start, raw_end in sorted((int(a), int(b)) for a, b in timeline_ranges):
        start = raw_start - shift
        end = raw_end - shift
        if end - start <= 0:
            continue
        candidate = delete_timeline_range(sequence, start, end)
        removed = sequence.timeline_duration_ms - candidate.timeline_duration_ms
        if removed <= 0:
            continue
        sequence = candidate
        shift += removed
        removed_total += removed
        applied += 1
    label = f"自动剪口播气口（{applied} 段，共 {removed_total / 1000:.1f} 秒）"
    return EditSequenceCommand(project, sequence, None, label, changed)


def _rough_cut_audio(command, project, cuts):
    """Add unlinked clips to this ripple only, before the undo command is published.

    Linked audio is already materialized from the new video clips. Remap every
    independent clip once from its original clock to avoid rounding drift.
    """
    from bisect import bisect_right
    from dataclasses import replace
    from fractions import Fraction
    from uuid import uuid4
    from ..timeline.studio_clip_edit import _TrackEdit
    from .ai_rough_cut import _subtract_intervals

    first = cuts[0][0]
    detached = {g.audio_track_id for g in project.av_track_groups if not g.linked}
    if not any((lane.id in detached or not c.linked_video_clip_id) and c.timeline_out_ms > first
               for lane in project.audio_tracks for c in lane.clips):
        return
    ends = [b for _,b in cuts]
    shifts = [0]
    for a,b in cuts:
        shifts.append(shifts[-1]+b-a)
    videos, audios, groups, sequence = command._after
    tracks = audios.resolve(project.audio_tracks)
    for lane in tracks:
        moved = []
        for clip in lane.clips:
            start, end = clip.timeline_in_ms, clip.timeline_out_ms
            if (clip.linked_video_clip_id and lane.id not in detached) or end <= first:
                moved.append(clip)
                continue
            if end <= start:
                raise ValueError(f"音轨 {lane.name} 含无效片段，未执行粗剪")
            scale = Fraction(clip.source_out_ms-clip.source_in_ms, end-start)
            for i,(a,b) in enumerate(_subtract_intervals([(start,end)], cuts)):
                shift = shifts[bisect_right(ends,a)]
                lo = clip.source_in_ms + round((a-start)*scale)
                hi = clip.source_in_ms + round((b-start)*scale)
                piece = replace(clip, id=clip.id if not i else "audio-"+uuid4().hex[:12],
                                linked_video_clip_id=clip.linked_video_clip_id if not i else "",
                                source_in_ms=lo, source_out_ms=hi,
                                timeline_in_ms=a-shift, timeline_out_ms=b-shift)
                piece.validate()
                if hi <= lo or piece.timeline_out_ms != b-shift:
                    raise ValueError(f"音轨 {lane.name} 的变速切点无法精确对齐，未执行粗剪")
                moved.append(piece)
        lane.clips = sorted(moved, key=lambda c: (c.timeline_in_ms,c.timeline_out_ms,c.id))
    before_audio, after_audio = _TrackEdit.pair(project.audio_tracks, tracks)
    before = command._before
    command._before = (before[0], before_audio, before[2], before[3])
    command._after = (videos, after_audio, groups, sequence)


def check_rough_cut(project, timeline_ranges, page=None):
    """Use the same lock and whole-document rules in the list and at commit."""
    from ..timeline.studio_caption_timeline import DISABLED_KEY, locked_caption_speakers
    from ..timeline.studio_clip_edit import merge_ranges, video_track_locked
    from ..timeline.studio_edit_sequence import timeline_duration_ms, projected_cues
    from .rough_cut_timeline import locked_until

    duration = timeline_duration_ms(project)
    ordered = merge_ranges((int(a), min(duration, int(b))) for a,b in timeline_ranges)
    if not ordered:
        raise ValueError("没有可剪区间")
    if ordered == [(0, duration)]:
        raise ValueError("粗剪会删掉整片，请先还原需要保留的片段。")
    first = ordered[0][0]
    if first < locked_until(project, projected_cues(project)):
        raise ValueError("粗剪会移动或删除已锁定的字幕，未执行。")
    if (not any(lane.clips for lane in project.video_tracks)
            and any(lane.clips for lane in project.audio_tracks)):
        raise ValueError("当前只有音频片段，文稿粗剪需要视频轨。未修改音轨和字幕。")
    for lane in project.audio_tracks:
        if lane.locked and any(c.timeline_out_ms > first for c in lane.clips):
            raise ValueError(f"音轨 {lane.name or lane.id} 已锁定，无法同步粗剪。请先解锁。")
    locked = locked_caption_speakers(project, page) | set(project.studio_state.get(DISABLED_KEY, ()))
    if locked and any(c.speaker_id in locked and c.end_ms > first for c in projected_cues(project)):
        raise ValueError("受影响的字幕轨已锁定或关闭波纹同步，未剪动画面")
    for lane in project.video_tracks:
        if video_track_locked(project, lane) and any(c.timeline_out_ms > first for c in lane.clips):
            raise ValueError("受影响的视频轨已锁定，无法同步粗剪")
    return ordered


def rough_cut_apply_command(
    project,
    timeline_ranges: Iterable[tuple[int, int]],
    *,
    cue_ids: Iterable[str] | None = None,
    label: str | None = None,
    changed=None,
    page=None,
    detached_check=None,
    pinned_captions=None,
):
    """One standard multitrack ripple, including pending marks in its transaction.

    Old sequence-only projects without materialized lanes use EditSequenceCommand.
    """
    import copy
    from types import SimpleNamespace
    from ..projects.studio_runtime_state import encode_snapshot
    from ..timeline.studio_clip_edit import ripple_ranges_command
    from ..timeline.studio_edit_commands import EditSequenceCommand
    from ..timeline.studio_edit_sequence import delete_timeline_range, sequence_of, timeline_duration_ms, projected_cues
    from .ai_rough_cut import ROUGH_CUT_MARKS_KEY, ROUGH_CUT_REASONS_OFF_KEY, clear_rough_cut_marks
    from .rough_cut_timeline import INTERVALS

    ordered = check_rough_cut(project, timeline_ranges, page)
    keys = (ROUGH_CUT_MARKS_KEY, ROUGH_CUT_REASONS_OFF_KEY, INTERVALS)
    before = {k: copy.deepcopy(project.studio_state[k]) for k in keys if k in project.studio_state}
    after = {key:copy.deepcopy(value) for key,value in before.items() if key != INTERVALS}
    if cue_ids is not None and before.get(INTERVALS):
        # A tick that did not count goes with its list. Left behind it would be a plain mark, and the next cut takes those.
        from .ai_rough_cut import _lookup_mark, get_rough_cut_marks
        from .cut_safety import unsettled
        cue_ids = {*cue_ids, *unsettled(before[INTERVALS], get_rough_cut_marks(project), _lookup_mark)[1]}
    clear_rough_cut_marks(SimpleNamespace(studio_state=after), cue_ids=cue_ids)
    after.pop(INTERVALS, None)
    removed = sum(b-a for a,b in ordered)
    command_label = label or f"文稿粗剪（{len(ordered)} 段，共 {removed / 1000:.1f} 秒）"

    def remap_markers(sequence):
        for marker in sequence.markers:
            marker.time_ms -= sum(max(0, min(marker.time_ms,b)-a) for a,b in ordered)

    if project.video_tracks:
        # _rough_cut_audio below owns all unlinked sounds, including the
        # sounds left by nests. Apply their cuts once on the original clock.
        command = ripple_ranges_command(project, ordered, page=page, label=command_label, separate_audio_pass=True,
                                        detached_check=detached_check, pinned_captions=pinned_captions)
        command.changed = changed
        _rough_cut_audio(command, project, ordered)
        # The primary-track ripple already moved markers, including ones inside a cut.
        for key in keys:
            if key not in before:
                continue
            command.state_keys.add(key)
            command.before_state[key] = encode_snapshot(before[key])
            if key in after:
                command.after_state[key] = encode_snapshot(after[key])
            else:
                command.after_state.pop(key, None)
        return command

    sequence = sequence_of(project)
    if sequence.video_track_locked:
        raise ValueError("视频轨已锁定，无法粗剪")
    for a,b in reversed(ordered):
        sequence = delete_timeline_range(sequence, a, b)
    remap_markers(sequence)
    after_cues = None
    if project.render_settings.get("_cue_domain") == "timeline":
        from ..timeline.studio_caption_timeline import ripple_caption_range

        working = copy.copy(project)
        working.cues = copy.deepcopy(project.cues)
        working.studio_state = copy.deepcopy(project.studio_state)
        for a, b in reversed(ordered):
            ripple_caption_range(working, a, b, locked=())
        after_cues = working.cues

    class RoughCutApplyCommand(EditSequenceCommand):
        def _marks(self, values):
            for key in keys:
                if key in values:
                    self.project.studio_state[key] = copy.deepcopy(values[key])
                else:
                    self.project.studio_state.pop(key, None)

        def redo(self):
            self._marks(after)
            try:
                super().redo()
            except Exception:
                self._marks(before)
                raise

        def undo(self):
            self._marks(before)
            try:
                super().undo()
            except Exception:
                self._marks(after)
                raise

    return RoughCutApplyCommand(project, sequence, after_cues, command_label, changed)
