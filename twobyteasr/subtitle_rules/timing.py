"""timing stage implementation extracted from subtitle_core."""

from twobyteasr.recognition.pipeline_defaults import (
    BOUNDARY_VAD_LOOKBACK_SECONDS, BOUNDARY_VAD_MIN_GAP_SECONDS,
    BOUNDARY_VAD_SHORT_GAP_ONSET_LEAD_SECONDS, COMPLETE_PHRASE_SOFT_MAX_CHARS,
    FIRERED_EFFECTIVE_TOKEN_OUTSIDE_TOLERANCE_SECONDS, ISOLATED_CUE_TAIL_SECONDS, MAX_SUBTITLE_SECONDS,
    MIN_SUBTITLE_SECONDS, NORMALIZE_MAX_CHARS_PER_SECOND, REVIEW_FAST_CHARS_PER_SECOND,
    REVIEW_LOW_CONFIDENCE, REVIEW_TIMING_DIFFERENCE_SECONDS, SHORT_DISPLAY_GAP_BRIDGE_SECONDS,
    TIMELINE_FPS, VAD_ONSET_CONTAINMENT_PAD_SECONDS, VAD_ONSET_SNAP_MAX_LEAD_SECONDS,
    VAD_ONSET_SNAP_MIN_LEAD_SECONDS,
)
from twobyteasr.recognition.review_items import add_review_item
from twobyteasr.recognition.transcript_data import SubtitleCue, WordUnit
from twobyteasr.recognition.cache import record_run_event
from twobyteasr.subtitle_rules.text_rules import (
    clean_subtitle_text, content_exact, content_only, display_length,
)
from statistics import median
from difflib import SequenceMatcher
from ..recognition.pipeline_compat import legacy_attribute as __getattr__
from twobyteasr.recognition.run_context import get_runtime_context
from twobyteasr.subtitle_rules.language_rules import finished_cue_limits
from twobyteasr.subtitle_rules.text_similarity import phonetic_text

__all__ = [
    'normalize_cue_times',
    'repair_overlong_cues_from_source',
    'build_local_source_cues',
    'snap_cue_starts_to_vad_onsets',
    'extend_cue_tails_by_speaker',
    'bridge_short_display_gaps',
    'lock_cue_endpoints_to_frames',
    'relock_display_timing',
    'firered_anchor_coverage',
    'collect_review_items',
]


def _max_cue_seconds():
    """Longest finished subtitle: 5 s Chinese, 7 s Japanese (two lines, 2026-10-21)."""
    return finished_cue_limits(COMPLETE_PHRASE_SOFT_MAX_CHARS, MAX_SUBTITLE_SECONDS)[1]


def repair_overlong_cues_from_source(cues, segments, firered_tokens=()):
    """Restore source boundaries when a grouped cue violates final hard limits.

    Grouping is only allowed to change boundaries, never source text.  Therefore an
    invalid long cue can be repaired deterministically by matching its text to the
    original same-speaker segments and restoring those segment boundaries.  This
    also makes old bad grouping caches recoverable without another cloud request.
    """
    if not cues:
        return cues

    from ..recognition.caption_arbitration import placeholder_transcript
    if any(placeholder_transcript(row.text) for row in segments):
        from .cue_cleanup import drop_placeholder_source_rows, prepare_effective_sources
        cues, segments = list(cues), list(segments)
        drop_placeholder_source_rows(cues, segments)
        segments = prepare_effective_sources(segments)
    if any(placeholder_transcript(cue.text) for cue in cues):
        raise ValueError('占位字幕缺少可证明的有效来源；保留结果，停止逐字时间修复。')

    ordered_segments = sorted(
        segments,
        key=lambda item: (item.start, item.end, item.segment_id),
    )
    repaired = []
    repaired_count = 0
    tolerance = 0.06
    # Japanese subtitles hold two lines since 2026-10-21; Chinese keeps 16 / 5 s.
    max_chars, max_seconds = finished_cue_limits(COMPLETE_PHRASE_SOFT_MAX_CHARS, MAX_SUBTITLE_SECONDS)
    for cue in sorted(
        cues,
        key=lambda item: (item.start, item.end, item.speaker or "S00", item.cue_id),
    ):
        duration = cue.end - cue.start
        if (
            display_length(cue.text) <= max_chars
            and duration <= max_seconds + 0.05
            and cue.end > cue.start
        ):
            repaired.append(cue)
            continue

        speaker = cue.speaker or "S00"
        candidates = [
            segment
            for segment in ordered_segments
            if (segment.speaker or "S00") == speaker
            and segment.start >= cue.start - tolerance
            and segment.end <= cue.end + tolerance
            and segment.end > segment.start
        ]
        source_text = content_only("".join(segment.text for segment in candidates))
        cue_text = content_only(cue.text)
        if not candidates or source_text != cue_text:
            repaired.extend(_repair_cue_on_own_timeline(cue))
            repaired_count += 1
            continue

        for segment in candidates:
            segment_duration = segment.end - segment.start
            if (
                display_length(segment.text) <= max_chars
                and segment_duration <= max_seconds + 0.05
            ):
                pieces = [
                    SubtitleCue(
                        cue_id=0,
                        start=float(segment.start),
                        end=float(segment.end),
                        text=clean_subtitle_text(segment.text),
                    )
                ]
            else:
                units = _segment_content_timeline(segment, firered_tokens)
                pieces = _locally_repair_resegmented_cue(segment.text, units)
            for piece in pieces:
                piece.timing_locked = bool(
                    cue.timing_locked or segment.timing_locked
                )
                piece.speaker = speaker
            from types import SimpleNamespace
            parent=SimpleNamespace(text=segment.text,start=segment.start,end=segment.end,cue_id=cue.cue_id,
                source_spans=[dict(source_id=segment.segment_id,char_start=0,char_end=len(segment.text),
                    raw_text=segment.text,source_time=[segment.start,segment.end])],
                segmentation_language=getattr(cue,'segmentation_language',''),
                timing_basis=getattr(cue,'timing_basis','source_envelope_and_existing_word_evidence'))
            _inherit_repaired_source_spans(parent,pieces)
            repaired.extend(pieces)
        repaired_count += 1

    repaired.sort(
        key=lambda item: (item.start, item.end, item.speaker or "S00", item.cue_id)
    )
    for cue_id, cue in enumerate(repaired, 1):
        cue.cue_id = cue_id
    if repaired_count:
        print(
            f"   [时间轴自愈] {repaired_count} 条超限字幕已按原始同主播语音段恢复，"
            "无需重新请求云端模型。"
        )
        record_run_event(
            "overlong_cue_source_repair",
            repaired=repaired_count,
            cue_total=len(repaired),
        )
    return repaired


def _inherit_repaired_source_spans(parent,pieces):
    """Copy exact parent character ownership through a local split, atomically."""
    import copy
    parts=getattr(parent,'source_spans',None)
    if not parts:return False
    stream=[];characters={};times={}
    for part in parts:
        key=part.get('source_id');start=part.get('char_start');raw=part.get('raw_text')
        if key is None or type(start) is not int or not isinstance(raw,str):return False
        table=characters.setdefault(key,{})
        times[key]=copy.deepcopy(part.get('source_time',[parent.start,parent.end]))
        for offset,char in enumerate(raw):
            table[start+offset]=char
            if not char.isspace():stream.append((key,start+offset,char))
    compact=lambda value:''.join(c for c in value if not c.isspace())
    if ''.join(c for key,pos,c in stream)!=compact(parent.text):return False
    cursor=0;assignments=[]
    for piece in pieces:
        body=compact(piece.text);hits=stream[cursor:cursor+len(body)]
        if not body or ''.join(c for key,pos,c in hits)!=body:return False
        output=[]
        for key,pos,char in hits:
            if not output or output[-1]['source_id']!=key:
                output.append(dict(source_id=key,char_start=pos,char_end=pos+1,raw_text='',
                    index_unit='python_unicode_codepoint',source_time=times[key],audible=True))
            else:output[-1]['char_end']=pos+1
        for part in output:
            table=characters[part['source_id']]
            if any(i not in table for i in range(part['char_start'],part['char_end'])):return False
            part['raw_text']=''.join(table[i] for i in range(part['char_start'],part['char_end']))
        assignments.append((piece,output));cursor+=len(body)
    if cursor!=len(stream):return False
    for piece,output in assignments:
        piece.source_spans=output
        piece.segmentation_language=getattr(parent,'segmentation_language','')
        piece.timing_basis=getattr(parent,'timing_basis','retained_parent_source_spans')
        piece.grouping_origin='local_overlong_source_repair'
        piece.grouping_boundary_receipt=dict(origin='local_overlong_source_repair',parent_cue_ids=[getattr(parent,'cue_id',None)])
    return True


def _repair_cue_on_own_timeline(cue):
    pieces=_repair_cue_on_own_timeline_unmapped(cue)
    _inherit_repaired_source_spans(cue,pieces)
    return pieces


def _repair_cue_on_own_timeline_unmapped(cue):
    """Last-resort split that conserves a cue's text when source matching fails."""
    chars = content_exact(cue.text)
    count = len(chars)
    if count <= 0 or cue.end <= cue.start:
        return [cue]
    if count == 1:
        return [
            SubtitleCue(
                cue_id=0,
                start=float(cue.start),
                end=min(float(cue.end), float(cue.start) + MAX_SUBTITLE_SECONDS),
                text=clean_subtitle_text(cue.text),
                timing_locked=bool(cue.timing_locked),
                speaker=cue.speaker or "S00",
            )
        ]
    duration = max(MIN_SUBTITLE_SECONDS, float(cue.end) - float(cue.start))
    step = duration / count
    units = [
        WordUnit(
            float(cue.start) + step * index,
            float(cue.start) + step * (index + 1),
            char,
            0.0,
        )
        for index, char in enumerate(chars)
    ]
    try:
        pieces = _locally_repair_resegmented_cue(cue.text, units)
    except ValueError:
        # Extremely sparse ASR output can assign more than five seconds to a
        # single character. Preserve every character and cap only display time.
        pieces = []
        for index, char in enumerate(chars):
            start = float(cue.start) + step * index
            pieces.append(
                SubtitleCue(0, start, min(start + MAX_SUBTITLE_SECONDS, start + step), char)
            )
    for piece in pieces:
        piece.speaker = cue.speaker or "S00"
        piece.timing_locked = bool(cue.timing_locked)
    return pieces


def _segment_content_timeline(*args, **kwargs):
    from twobyteasr.subtitle_rules.segmentation_alignment import segment_content_timeline

    return segment_content_timeline(*args, **kwargs)


def _locally_repair_resegmented_cue(*args, **kwargs):
    from twobyteasr.subtitle_rules.segmentation import locally_repair_resegmented_cue

    return locally_repair_resegmented_cue(*args, **kwargs)


def build_local_source_cues(segments, firered_tokens=()):
    """Rebuild a conservative cue list from source segments with no cloud output."""
    from .cue_cleanup import prepare_effective_sources
    segments = prepare_effective_sources(segments)
    cues = []
    ordered = sorted(
        segments,
        key=lambda item: (item.start, item.end, item.segment_id),
    )
    max_chars, max_seconds = finished_cue_limits(COMPLETE_PHRASE_SOFT_MAX_CHARS, MAX_SUBTITLE_SECONDS)
    for segment in ordered:
        duration = float(segment.end) - float(segment.start)
        if (
            display_length(segment.text) <= max_chars
            and duration <= max_seconds + 0.05
            and segment.end > segment.start
        ):
            pieces = [
                SubtitleCue(
                    cue_id=0,
                    start=float(segment.start),
                    end=float(segment.end),
                    text=clean_subtitle_text(segment.text),
                )
            ]
        else:
            units = _segment_content_timeline(segment, firered_tokens)
            pieces = _locally_repair_resegmented_cue(segment.text, units)
        for piece in pieces:
            piece.speaker = segment.speaker or "S00"
            piece.timing_locked = bool(segment.timing_locked)
            cues.append(piece)
    for cue_id, cue in enumerate(cues, 1):
        cue.cue_id = cue_id
    return cues

def _last_display_frame(audio_seconds, fps):
    from math import ceil
    # A fractional sample beyond the last whole millisecond must not create
    # a frame whose start and end are identical in the saved project.
    limit = min(audio_seconds, round(audio_seconds * 1000) / 1000)
    return max(0, ceil(limit * fps - 1e-7) - 1) / fps


def reserve_last_display_frame(cues, audio_seconds, fps):
    """Keep a sub-frame last reply on screen without creating an overlap."""
    if not audio_seconds:
        return
    last = _last_display_frame(audio_seconds, fps)
    onset = min((c.start for c in cues if last < c.start < audio_seconds), default=None)
    if onset is None:
        return
    for cue in cues:
        if last < cue.start < audio_seconds:
            cue.start = last
        elif cue.start < last < cue.end <= onset:
            # Only move an adjacent end. Actual overlapping speech stays.
            cue.end = last


def normalize_cue_times(cues, timeline_fps=TIMELINE_FPS, audio_seconds=None):
    reserve_last_display_frame(cues, audio_seconds, timeline_fps)
    minimum_frames = max(1, int(round(MIN_SUBTITLE_SECONDS * timeline_fps)))
    max_duration_frames = max(1, int(round(_max_cue_seconds() * timeline_fps)))
    from .segmentation_profiles import current_profile
    from .english_refine_constraints import effective_language
    language = current_profile().code

    def budgeted_minimum_frames(cue):
        # 碰撞推挤/量化可能把多条字幕压成 0.35s 阶梯串（23~43 字/秒闪现）。
        # 每条至少要拿到“字数/阅读率”的时长，上限仍守 5 秒。
        # Apply Studio's existing English-island rule only to a whole
        # utterance. A short game label inside a CJK line keeps its budget.
        if (language in ("zh", "ja") and len(cue.text) >= 20
                and effective_language((cue.text,), language) == "en"):
            from .english_text import RULES, display_length as english_length
            floor = max(RULES.min_seconds, english_length(cue.text) / RULES.warning_cps)
            reading_frames = ceil(floor * timeline_fps - 1e-7)
        else:
            length = display_length(cue.text)
            if length <= 0:
                return minimum_frames
            reading_frames = int(round(length / NORMALIZE_MAX_CHARS_PER_SECOND * timeline_fps))
        return max(
            minimum_frames,
            min(max_duration_frames, reading_frames),
        )

    # Reading-time compensation may use silence, never another turn's onset.
    # Keep the input speech endpoints and do not push a following cue later.
    from bisect import bisect_right
    from math import ceil
    starts = sorted({max(0, ceil(c.start * timeline_fps-1e-7)) for c in cues})
    for cue in cues:
        start_frame = max(0, ceil(max(0., cue.start) * timeline_fps-1e-7))
        speech_end = max(start_frame + 1, ceil(cue.end * timeline_fps-1e-7))
        target = speech_end if getattr(cue, 'timing_locked', False) else max(speech_end, start_frame + budgeted_minimum_frames(cue))
        next_index = bisect_right(starts, start_frame)
        if next_index < len(starts):
            target = max(speech_end, min(target, starts[next_index]))
        cue.start = start_frame / timeline_fps
        cue.end = target / timeline_fps
        if audio_seconds and cue.start < audio_seconds:
            cue.end = min(cue.end, audio_seconds)
    return cues


def snap_cue_starts_to_vad_onsets(
    cues,
    speech_regions,
    timeline_fps=TIMELINE_FPS,
):
    """句首在明确静音区时向后贴到下一次起音（静音区的字幕绝不提前）；
    仅在有独立人声证据且句级起点明显滞后时微调。"""
    if not cues or not speech_regions:
        return cues
    regions = sorted(
        (
            max(0.0, float(item["start"])),
            max(0.0, float(item["end"])),
        )
        for item in speech_regions
        if float(item["end"]) > float(item["start"])
    )
    changed = 0
    shifts = []
    for cue in cues:
        if cue.timing_locked:
            continue
        start = float(cue.start)
        inside_speech = any(
            region_start - VAD_ONSET_CONTAINMENT_PAD_SECONDS
            <= start
            <= region_end + VAD_ONSET_CONTAINMENT_PAD_SECONDS
            for region_start, region_end in regions
        )
        if inside_speech:
            continue
        next_start = next(
            (region_start for region_start, _ in regions if region_start > start),
            None,
        )
        if next_start is None:
            continue
        lead = next_start - start
        if not (
            VAD_ONSET_SNAP_MIN_LEAD_SECONDS
            <= lead
            <= VAD_ONSET_SNAP_MAX_LEAD_SECONDS
        ):
            continue
        snapped_frame = int(round(next_start * timeline_fps))
        snapped_start = snapped_frame / timeline_fps
        if cue.end - snapped_start < MIN_SUBTITLE_SECONDS:
            continue
        cue.start = snapped_start
        changed += 1
        shifts.append(lead)
        add_review_item(
            cue.start,
            "句首VAD校准",
            f"字幕原句首位于静音区，向后校准 {lead * 1000:.0f}ms",
            cue.text,
            priority=1,
        )
    if changed:
        print(
            f"   [句首时间校准] {changed}/{len(cues)} 条从静音区向后贴到实际起音；"
            f"最大校准 {max(shifts) * 1000:.0f}ms，不会把任何字幕提前。"
        )
        record_run_event(
            "vad_onset_snap",
            changed=changed,
            total=len(cues),
            maximum_shift_ms=round(max(shifts) * 1000),
        )
    return pull_late_starts_to_vad_onsets(cues, speech_regions, timeline_fps)


# 2026-11-22 (user, 4 h stream, Qwen Audio 3.1 primary): subtitle starts sat a
# median 230 ms after the FireRedVAD onset, whose regions open 80 ms (8 padding
# frames) before the detected voice, so lines appeared ~150 ms after the voice;
# 540 of the 628 "边界待看" items were these. The upload is plain PCM WAV, so
# this is the online model's sentence start, not a container delay; its ends
# run later still (median 340 ms past the region end).
FIRERED_ONSET_PADDING = 0.08
LATE_START_MIN_SECONDS = 0.10
MAX_ONSET_CORRECTION = 0.05
LATE_START_MAX_SECONDS = 0.45


def pull_late_starts_to_vad_onsets(cues, speech_regions, timeline_fps=TIMELINE_FPS):
    """Only adjust sentence starts with corroborated speech, never measured edges."""
    from bisect import bisect_left, bisect_right
    from math import ceil
    from ..recognition.speech_coverage import automatic_speech

    regions = sorted((float(r["start"]), float(r["end"])) for r in speech_regions or ()
                     if r.get("detector") == "firered_vad" and automatic_speech(r)
                     and float(r["end"]) > float(r["start"]))
    if not cues or not regions:
        return cues
    region_starts = [a for a, _ in regions]
    ordered = sorted(cues, key=lambda c: (float(c.start), float(c.end)))
    cue_starts = [float(c.start) for c in ordered]
    limit = _max_cue_seconds()
    pulls = []
    by_speaker = {}
    for cue in ordered:
        previous = dict(by_speaker)
        by_speaker[cue.speaker] = max(by_speaker.get(cue.speaker,0),cue.end)
        if (getattr(cue, "timing_locked", False)
                # Unknown provenance may hide word timing in older snapshots.
                or getattr(cue, "start_timing_basis", None) != "source_segment"
                or any(label != cue.speaker and end >= cue.start-LATE_START_MAX_SECONDS
                       for label,end in previous.items())):
            continue
        start = float(cue.start)
        index = bisect_right(region_starts, start) - 1
        if index < 0:
            continue
        onset, region_end = regions[index]
        voice_start = onset + FIRERED_ONSET_PADDING
        if (start > region_end or start - onset > LATE_START_MAX_SECONDS
                or start - voice_start < LATE_START_MIN_SECONDS):
            continue
        earliest = max(voice_start, start - MAX_ONSET_CORRECTION, float(cue.end) - limit)
        target = ceil(earliest * timeline_fps - 1e-7) / timeline_fps
        if target >= start - 1e-7:
            continue
        low, high = bisect_left(cue_starts, onset - .02), bisect_right(cue_starts, start)
        if high - low > 1:
            continue   # An earlier or simultaneous line already claims the onset.
        showing = [other for other in ordered[:low]
                   if other.speaker == cue.speaker and float(other.end) > target]
        if any(getattr(other, "timing_locked", False) or target - float(other.start) < MIN_SUBTITLE_SECONDS
               for other in showing):
            continue
        for other in showing:
            other.end = target
        cue.start = target
        pulls.append(start - target)
    if pulls:
        pulls.sort()
        print(f"   [句首起音校准] {len(pulls)}/{len(cues)} 条句级起点经人声佐证后微调；"
              f"中位 {pulls[len(pulls)//2] * 1000:.0f}ms，最大 {pulls[-1] * 1000:.0f}ms。")
        record_run_event("vad_onset_pull", changed=len(pulls), total=len(cues),
                         median_shift_ms=round(pulls[len(pulls)//2] * 1000),
                         maximum_shift_ms=round(pulls[-1] * 1000))
    return cues


def extend_cue_tails_by_speaker(
    cues,
    audio_seconds,
    timeline_fps=TIMELINE_FPS,
):
    """最多延长200ms；任何说话人的开口都不能被新增的阅读尾部盖住。"""
    if not cues:
        return cues
    tail_frames = max(1, int(round(ISOLATED_CUE_TAIL_SECONDS * timeline_fps)))
    audio_end_frame = max(0, int(round(float(audio_seconds) * timeline_fps)))
    max_duration_frames = max(1, int(round(_max_cue_seconds() * timeline_fps)))
    speaker_rows = {}
    for cue in cues:
        speaker_rows.setdefault(cue.speaker or "S00", []).append(cue)
    # Freeze pre-extension intervals: another speaker's added reading tail is
    # not speech evidence, and iteration order must not change the result.
    from bisect import bisect_right
    bases = {id(c): (getattr(c, '_display_tail_input', c.end)
                    if abs(c.end-getattr(c, '_display_tail_output', c.end+1)) < 1e-7 else c.end)
             for c in cues}
    speech_index = {}
    for speaker, rows in speaker_rows.items():
        intervals = sorted((int(round(c.start * timeline_fps)),
                            int(round(bases[id(c)] * timeline_fps))) for c in rows)
        starts, prefix_ends, farthest = [], [], -1
        for start, end in intervals:
            starts.append(start); farthest = max(farthest, end); prefix_ends.append(farthest)
        speech_index[speaker] = starts, prefix_ends
    changed = 0
    largest_added_frames = 0
    for rows in speaker_rows.values():
        rows.sort(key=lambda cue: (cue.start, cue.end, cue.cue_id))
        for index, current in enumerate(rows):
            receipt = getattr(current, "display_timing_receipt", {})
            if (getattr(current, 'timing_locked', False) or receipt.get("measured_pause_after_ms")
                    or getattr(current,'end_timing_basis','') in {'provider_words','aligner_words'}):
                continue
            start_frame = int(round(current.start * timeline_fps))
            end_frame = int(round(bases[id(current)] * timeline_fps))
            next_start_frame = (
                int(round(rows[index + 1].start * timeline_fps))
                if index + 1 < len(rows)
                else audio_end_frame
            )
            target_end_frame = min(
                end_frame + tail_frames,
                next_start_frame,
                audio_end_frame,
                start_frame + max_duration_frames,
            )
            for speaker, (starts, prefix_ends) in speech_index.items():
                if speaker == (current.speaker or "S00"):
                    continue
                index_at_end = bisect_right(starts, end_frame)
                if index_at_end and prefix_ends[index_at_end-1] > end_frame:
                    target_end_frame = end_frame
                    break
                if index_at_end < len(starts):
                    target_end_frame = min(target_end_frame, starts[index_at_end])
            if target_end_frame <= int(round(current.end * timeline_fps)):
                continue
            added_frames = target_end_frame - end_frame
            if added_frames > tail_frames:
                raise RuntimeError("字幕尾帧延长超过 200ms 护栏，已停止写入。")
            current._display_tail_input = bases[id(current)]
            current.end = target_end_frame / timeline_fps
            current._display_tail_output = current.end
            largest_added_frames = max(largest_added_frames, added_frames)
            changed += 1
    if changed:
        print(
            f"   [完成] 分轨字幕尾帧：{changed}/{len(cues)} 条延长最多 "
            f"{ISOLATED_CUE_TAIL_SECONDS * 1000:.0f}ms；其他字幕开口时不再追加拖尾。"
        )
        record_run_event(
            "cue_tail_extension",
            changed=changed,
            total=len(cues),
            maximum_added_ms=round(largest_added_frames / timeline_fps * 1000),
        )
    return cues


def bridge_short_display_gaps(
    cues,
    audio_seconds,
    timeline_fps=TIMELINE_FPS,
    *,
    full_track=True,
):
    """补齐不足 500ms 的空白（全轨空白，以及同一说话人在别人字幕仍在时的
    短暂消失），不移动下一条句首。"""
    if len(cues) < 2:
        return cues
    rows = sorted(cues, key=lambda cue: (cue.start, cue.end, cue.speaker, cue.cue_id))
    bridge_frames = max(
        1,
        int(round(SHORT_DISPLAY_GAP_BRIDGE_SECONDS * timeline_fps)),
    )
    audio_end_frame = max(0, int(round(float(audio_seconds) * timeline_fps)))
    # Reading-duration caps belong to line breaking and tail allocation. A
    # short display handoff only extends an existing end by <= 500ms; applying
    # the Chinese five-second cap here left every long English/Korean/European
    # subtitle unable to meet its next line. Use the same rule as Studio.
    from .display_timing import short_gap_bridges
    frames = [
        (index, cue.speaker or "S00", int(round(cue.start * timeline_fps)), int(round(cue.end * timeline_fps)))
        for index, cue in enumerate(rows)
    ]
    changed = 0
    largest_gap_frames = 0
    from .display_continuity import VERSION, MICRO_GAP_MS, boundary_blocked
    blocked = set()
    for index, cue in enumerate(rows):
        receipt = getattr(cue, "display_timing_receipt", {}) or {}
        transform = getattr(cue, "transform", {}) or {}
        if boundary_blocked(cue, receipt) or receipt.get("measured_pause_after_ms") or (
                receipt.get("protected_start") or transform.get("protected_start")):
            blocked.add(index)
    continuous = set()
    previous = {}
    for index,cue in enumerate(rows):
        prior = previous.get(cue.speaker)
        if prior is not None:
            left = getattr(rows[prior],'source_spans',[]) or []
            right = getattr(cue,'source_spans',[]) or []
            if left and right and left[-1].get('source_id') == right[0].get('source_id') and left[-1].get('char_end') == right[0].get('char_start'):
                continuous.add((prior,index))
        previous[cue.speaker] = index
    from .segmentation_profiles import current_profile
    maximum = current_profile().max_seconds * timeline_fps
    from .display_continuity import AUTO_GAP_MS
    frame_speakers = {}
    for _, speaker, start, _ in frames:
        frame_speakers.setdefault(start,set()).add(speaker)
    for index, end_frame in short_gap_bridges(frames, min(bridge_frames, int(AUTO_GAP_MS*timeline_fps/1000)), full_track=full_track,
            blocked=blocked, continuous=continuous,
            micro_threshold=MICRO_GAP_MS*timeline_fps/1000, max_duration=maximum).items():
        cue = rows[index]
        if frame_speakers.get(end_frame) != {cue.speaker or "S00"}: continue
        receipt = getattr(cue, "display_timing_receipt", {})
        cap = ((receipt["pre_display_ms"][1] + 500) * timeline_fps / 1000
               if receipt else audio_end_frame)
        if end_frame <= min(audio_end_frame, cap):
            before = [round(cue.start*1000),round(cue.end*1000)]
            largest_gap_frames = max(largest_gap_frames, end_frame - frames[index][3])
            cue.end = end_frame / timeline_fps
            after = [round(cue.start*1000),round(cue.end*1000)]
            cue.display_handoff = dict(version=VERSION,base_display_interval_ms=before,
                display_interval_ms=after,reason='bounded_display_continuation',speech_evidence_changed=False)
            record_run_event('display_handoff_change', before=before,after=after,
                reason='bounded_display_continuation',stage='final_frame_handoff',speaker=cue.speaker,
                cue_id=cue.cue_id)
            changed += 1

    if changed:
        maximum_gap_ms = round(largest_gap_frames / timeline_fps * 1000)
        print(
            f"   [短间隙衔接] 补齐 {changed} 处小于等于 "
            f"{SHORT_DISPLAY_GAP_BRIDGE_SECONDS * 1000:.0f}ms 的全轨空白；"
            f"最大 {maximum_gap_ms}ms，不移动下一条句首。"
        )
        record_run_event(
            "short_display_gap_bridge",
            changed=changed,
            maximum_gap_ms=maximum_gap_ms,
            threshold_ms=round(SHORT_DISPLAY_GAP_BRIDGE_SECONDS * 1000),
        )
    return cues


def lock_cue_endpoints_to_frames(cues, timeline_fps=TIMELINE_FPS, *, preserve_locked=False):
    """Put every endpoint on the frame grid; endpoints that were equal stay equal.

    Returns how many cues moved. A cue never ends before its start frame + 1.
    """
    fps = float(timeline_fps or TIMELINE_FPS)
    from math import ceil
    moved = 0
    for cue in cues:
        if preserve_locked and getattr(cue, "timing_locked", False):
            continue
        start_frame = max(0, ceil(float(cue.start) * fps-1e-7))
        end_frame = max(start_frame + 1, ceil(float(cue.end) * fps-1e-7))
        start, end = start_frame / fps, end_frame / fps
        if abs(start - float(cue.start)) > 5e-7 or abs(end - float(cue.end)) > 5e-7:
            moved += 1
        cue.start, cue.end = start, end
    return moved


def finish_display_handoffs(cues, *, stage="", moved_to_frame_grid=0, protected_boundaries=(),
                            natural_pause_boundaries=(), protected_voice_onsets=(),
                            preserve_overlaps=False):
    """Close display-only gaps after the last operation that can move a caption."""
    from math import isfinite
    from bisect import bisect_left
    from .display_continuity import (MAX_GAP_MS, FINAL_HANDOFF_VERSION, display_gap_plan,
                                     display_boundary_reason, display_sequence_key)

    if any(not isfinite(c.start) or not isfinite(c.end) or c.start < 0 or c.end <= c.start
           for c in cues):
        raise ValueError("最终字幕显示时间非法。")
    cuts = sorted(protected_boundaries)
    pauses = sorted(round(t) for t in natural_pause_boundaries)
    voices = sorted(round(t) for t in protected_voice_onsets)

    def protection(left, right, end, start):
        from .display_continuity import AUTO_GAP_MS
        # A change of speaker is not a boundary (2026-12-07): the earlier caption
        # holds until the next one starts, whoever speaks next. be0262ed3c kept
        # the gap there and captions 50 ms apart blinked.
        pause = bisect_left(pauses, end)
        if start-end > AUTO_GAP_MS or pause < len(pauses) and pauses[pause] <= start:
            return "audible_pause"
        for cue, edge in ((cues[left], "end"), (cues[right], "start")):
            if preserve_overlaps and getattr(cue, "preserve_overlap", False):
                return "protected_overlap"
            reason = display_boundary_reason(cue, edge, getattr(cue, "display_timing_receipt", {}))
            if reason:
                return reason
        cut = bisect_left(cuts, end)
        if cut < len(cuts) and cuts[cut] <= start:
            return "protected_clip_boundary"
        voice = bisect_left(voices, end)
        return "protected_hidden_voice" if voice < len(voices) and voices[voice] < start else ""

    def visible(cue):
        transform = getattr(cue, "transform", {}) or {}
        return not getattr(cue, "hidden", False) and not transform.get("hidden") and transform.get("visible", True)

    def plan():
        return display_gap_plan(((index, display_sequence_key(cue), round(cue.start*1000), round(cue.end*1000))
                                 for index, cue in enumerate(cues) if visible(cue)), protection=protection)

    decisions = plan()
    for decision in decisions:
        left, right = (cues[decision[key]] for key in ("cue_id", "successor_id"))
        decision.update(cue_id=left.cue_id, successor_id=right.cue_id)
        if not decision["bridged"]:
            continue
        before = [round(left.start * 1000), round(left.end * 1000)]
        left.end = right.start
        after = [before[0], round(left.end * 1000)]
        left.display_handoff = dict(version=FINAL_HANDOFF_VERSION,
            base_display_interval_ms=before, display_interval_ms=after,
            successor_id=right.cue_id, successor_speaker=right.speaker,
            reason="bounded_display_continuation", speech_evidence_changed=False)
    remaining = plan()
    unresolved = sum(decision["bridged"] for decision in remaining)
    bridged = [decision["gap_ms"] for decision in decisions if decision["bridged"]]
    if bridged:
        record_run_event("short_display_gap_bridge", changed=len(bridged), maximum_gap_ms=max(bridged),
                         threshold_ms=MAX_GAP_MS)
    if decisions or moved_to_frame_grid or stage == "delivery":
        record_run_event("display_frame_relock", stage=stage, moved_to_frame_grid=moved_to_frame_grid,
                         short_gaps_before=len(decisions), short_gaps_after=len(remaining),
                         short_gaps_eligible=len(bridged), short_gaps_bridged=len(bridged),
                         short_gaps_protected=len(remaining)-unresolved, short_gaps_unresolved=unresolved,
                         bridge_threshold_ms=MAX_GAP_MS, bridge_decisions=decisions)
    if unresolved:
        raise ValueError(f"最终字幕仍有 {unresolved} 处可衔接短空隙。")
    return cues


def relock_display_timing(cues, audio_seconds, timeline_fps=TIMELINE_FPS, *, stage="", bridge=True):
    """Quantize display endpoints and restore measured English cuts before gap closure."""
    from .language_rules import active_task_language
    moved = lock_cue_endpoints_to_frames(cues, timeline_fps,
                                         preserve_locked=active_task_language() == "zh")
    for cue in cues:
        receipt = (getattr(cue, "grouping_boundary_receipt", None) or {}).get("measured_english_break")
        if not receipt:
            continue
        start = receipt["start_ms"] / 1000 if "start_ms" in receipt else cue.start
        end = receipt["end_ms"] / 1000 if "end_ms" in receipt else cue.end
        if end <= start:
            first, last = receipt["source_interval_ms"]
            start, end = first / 1000, last / 1000
        if end > start:
            cue.start, cue.end = start, end
    if audio_seconds:
        # FFmpeg samples the final frame at its truncated millisecond PTS.
        # Round a shared cut down on both sides or the last line can vanish.
        from math import floor
        last_frame = _last_display_frame(audio_seconds, float(timeline_fps or TIMELINE_FPS))
        cut = floor(last_frame * 1000 + 1e-7) / 1000
        has_reply = any(abs(c.start - last_frame) < 1e-7 for c in cues)
        for cue in cues:
            if has_reply and abs(cue.start - last_frame) < 1e-7:
                cue.start = cut
            if has_reply and abs(cue.end - last_frame) < 1e-7 and cue.start < cut:
                cue.end = cut
            if cue.start < audio_seconds < cue.end:
                cue.end = audio_seconds
    if bridge:
        finish_display_handoffs(cues, stage=stage, moved_to_frame_grid=moved)
        # Standalone callers also use the existing per-speaker reading hold
        # when another speaker already covers the display interval.
        bridge_short_display_gaps(cues, audio_seconds, timeline_fps, full_track=False)
    return cues


def _firered_token_start(token):
    from twobyteasr.subtitle_rules.segmentation_alignment import firered_token_start

    return firered_token_start(token)


def firered_anchor_coverage(segment, firered_tokens=()):
    target = [phonetic_text(char) or char.lower() for char in content_only(segment.text)]
    candidates = []
    for token in firered_tokens or ():
        start = _firered_token_start(token)
        end = max(start + 0.001, float(token["end"]))
        if (
            start > segment.end + FIRERED_EFFECTIVE_TOKEN_OUTSIDE_TOLERANCE_SECONDS
            or end < segment.start - FIRERED_EFFECTIVE_TOKEN_OUTSIDE_TOLERANCE_SECONDS
        ):
            continue
        for char in content_only(token.get("text", "")):
            candidates.append(phonetic_text(char) or char.lower())
    if not target or not candidates:
        return {
            "coverage": 0.0,
            "largest": 0.0,
            "missing_prefix": len(target),
            "missing_suffix": len(target),
        }
    matcher = SequenceMatcher(None, candidates, target, autojunk=False)
    blocks = [block for block in matcher.get_matching_blocks() if block.size]
    matched = sum(block.size for block in blocks)
    largest = max((block.size for block in blocks), default=0)
    first = blocks[0] if blocks else None
    last = blocks[-1] if blocks else None
    return {
        "coverage": matched / len(target),
        "largest": largest / len(target),
        "missing_prefix": first.b if first else len(target),
        "missing_suffix": len(target) - (last.b + last.size) if last else len(target),
    }


def refresh_final_cue_reviews(cues, segments=(), *, legacy=None, audio_seconds=None):
    """Replace cue-dependent notices after every final mutation, including cache replay."""
    import math
    import bisect
    if legacy is None:
        import subtitle_core as legacy
    categories={'显示过短','阅读较快','字幕语义碎片','字幕时间异常'}
    items=get_runtime_context().review_items
    items[:]=[item for item in items if item.get('category') not in categories]
    source_starts={}
    for segment in segments:
        source_starts.setdefault((segment.speaker,segment.text.strip()),[]).append(segment.start)
    for starts in source_starts.values():
        starts.sort()
    short=0
    for cue in cues:
        duration=cue.end-cue.start
        if not math.isfinite(cue.start+cue.end) or cue.start<0 or duration<=0:
            raise ValueError('最终字幕时间非法，不能保存。')
        metadata=dict(cue_id=cue.cue_id, speaker=cue.speaker,
            start_ms=round(cue.start*1000),end_ms=round(cue.end*1000),
            actual_duration_ms=round(duration*1000),review_basis='final_saved_cues')
        if audio_seconds and (cue.start>audio_seconds or cue.end>audio_seconds+.05):
            legacy.add_review_item(cue.start,'字幕时间异常','字幕超出媒体范围，需核对。',cue.text,
                                   priority=3,**metadata)
        if duration < .45-1e-6:
            short+=1
            starts=source_starts.get((cue.speaker,cue.text.strip()),[])
            at=bisect.bisect_left(starts,cue.start-.05)
            independent=at<len(starts) and abs(starts[at]-cue.start)<.05
            legacy.add_review_item(cue.start,'显示过短',f'只显示 {duration:.2f} 秒',cue.text,
                priority=2,short_reason='independent_source_utterance' if independent else 'limited_final_time',**metadata)
        length=display_length(cue.text)
        if length>=8 and length/max(.001,duration)>REVIEW_FAST_CHARS_PER_SECOND:
            legacy.add_review_item(cue.start,'阅读较快',f'约 {length/duration:.1f} 字/秒',cue.text,
                                   priority=1,**metadata)
    from .text_rules import content_exact
    speakers={s.speaker for s in segments}|{c.speaker for c in cues}
    coverage={speaker:(''.join(content_exact(s.text) for s in segments if s.speaker==speaker)
                       ==''.join(content_exact(c.text) for c in cues if c.speaker==speaker))
              for speaker in sorted(speakers)}
    # The tail-protection ledger describes changes to an earlier snapshot.
    # Count the actual held intervals in the exact cue version being saved.
    from .display_timing import final_display_overlaps
    overlaps = final_display_overlaps(cues)
    legacy.record_run_event('final_subtitle_validation',basis='final_saved_cues',cues=len(cues),
        short_cues=short,finite_positive_times=True,content_coverage_by_speaker=coverage,
        overlap_classification_counts=overlaps['counts'], overlap_pairs=overlaps['pairs'],
        semantic_reviews=sum(i.get('category')=='断句约束待复核' for i in items))
    legacy.record_run_event('pipeline_work_progress',work_id='grouped:final-validation',
        label='断句：最终字幕验证',phase='grouping_final_validation',state='completed',
        done=len(cues),total=len(cues),short_cues=short)


def collect_review_items(segments, cues, speech_regions, firered_tokens=()):
    """收集值得人工扫一眼的位置，不修改字幕，也不写第三个文件。"""
    from .sentence_heads import name_heard_lines
    name_heard_lines(cues)
    from time import perf_counter
    review_started = perf_counter()
    # The same hour-long word list used to be scanned once per source segment.
    # Build one interval index, preserving the original order of selected words.
    import bisect
    token_rows = sorted((_firered_token_start(token), index, token)
                        for index, token in enumerate(firered_tokens))
    starts = [row[0] for row in token_rows]
    prefix_ends = []
    for start, _index, token in token_rows:
        prefix_ends.append(max(prefix_ends[-1] if prefix_ends else float('-inf'),
                               max(start + .001, float(token['end']))))
    aligner = bool(firered_tokens) and all(str(token.get('source') or '') == 'qwen-forced-aligner'
                                         for token in firered_tokens)
    anchor_coverages = []
    for segment in segments:
        text = content_only(segment.text)
        if len(text) >= 3 and segment.confidence < REVIEW_LOW_CONFIDENCE:
            streaming=str(segment.primary_source).startswith('vibevoice_')
            add_review_item(
                segment.start,
                "VibeVoice 时间与文字待审核" if streaming else "低置信度",
                "原生模型概率未知；当前时间精度和声学对齐证据需人工核对" if streaming else f"MOSS 主稿的 FireRed 支持度 {segment.confidence:.2f}",
                segment.text,
                priority=2,
            )
        supports = [
            content_only(value)
            for value in (
                segment.moss_text,
                segment.alternate_text,
                segment.qwen_asr_text,
                segment.firered_llm_text,
            )
            if content_only(value)
        ]
        if text and supports and segment.confidence < 0.60:
            similarity = max(
                SequenceMatcher(None, text, support, autojunk=False).ratio()
                for support in supports
            )
            if similarity < 0.62:
                add_review_item(
                    segment.start,
                    "ASR分歧",
                    f"多套识别一致度仅 {similarity:.0%}",
                    segment.text,
                    priority=2,
                )

        if not firered_tokens:
            # No timeline model ran (e.g. cloud-only or "timeline off"):
            # there is nothing to compare, so no per-segment anchor items.
            continue
        tolerance = FIRERED_EFFECTIVE_TOKEN_OUTSIDE_TOLERANCE_SECONDS
        left = bisect.bisect_left(prefix_ends, segment.start - tolerance)
        right = bisect.bisect_right(starts, segment.end + tolerance)
        local_tokens = [token for _start, _index, token in sorted(token_rows[left:right], key=lambda row: row[1])]
        anchor = firered_anchor_coverage(segment, local_tokens)
        anchor_coverages.append(anchor["coverage"])
        if len(text) >= 4 and (
            anchor["coverage"] < 0.55 or anchor["largest"] < 0.30
        ):
            moss = str(getattr(segment, "primary_source", "") or "").startswith("moss")
            add_review_item(
                segment.start,
                "时间锚覆盖低",
                (
                    f"{'Qwen3 对齐器' if aligner else 'FireRed'} 字锚覆盖 {anchor['coverage']:.0%}，"
                    f"最长连续 {anchor['largest']:.0%}，"
                    f"缺段首/段尾 {anchor['missing_prefix']}/{anchor['missing_suffix']} 字；"
                    + ("该段使用 MOSS 外边界回退" if moss else "该段使用主力识别的句段边界")
                ),
                segment.text,
                priority=2,
                severity="info",
            )
    if segments and not firered_tokens:
        add_review_item(
            segments[0].start,
            "时间锚覆盖低",
            "本次没有运行字级时间轴模型：字幕使用主力识别返回的时间；只有句段时间的字幕不能按字精确剪辑。"
            "需要时可在模型工坊“字幕时间轴”页安装对齐模型后重新识别。",
            "",
            priority=3,
            severity="info",
        )

    if anchor_coverages:
        usable = sum(value >= 0.55 for value in anchor_coverages)
        print(
            f"   [时间锚覆盖] {usable}/{len(anchor_coverages)} 段达到 55%，"
            f"中位覆盖 {median(anchor_coverages):.0%}；低覆盖段已加入复核清单。"
        )

    for left, right in zip(cues, cues[1:]):
        left_text = content_only(left.text)
        right_text = content_only(right.text)
        if not left_text or not right_text:
            continue
        near_contiguous = (
            left.speaker == right.speaker
            and right.start - left.end <= 0.10
        )
        # 口语里“别电弧了好吗 / 别电弧了”这类包含关系经常是有意重复；
        # 这里只提示逐字相同的相邻字幕，避免长视频出现大量误报。
        duplicate = len(left_text) >= 3 and left_text == right_text
        if near_contiguous and duplicate:
            add_review_item(
                right.start,
                "疑似重复",
                "相邻字幕相同或高度包含",
                f"{left.text} / {right.text}",
                priority=3,
            )

    recent_repetitions = {}
    for cue in cues:
        text = content_only(cue.text)
        if len(text) < 5:
            continue
        previous_occurrences = [
            item
            for item in recent_repetitions.get(text, [])
            if cue.start - item.end <= 8.0
        ]
        if len(previous_occurrences) >= 2:
            add_review_item(
                cue.start,
                "疑似重复",
                "8秒内第3次出现完全相同长句；仅提示，不自动删除",
                cue.text,
                priority=2,
            )
        previous_occurrences.append(cue)
        recent_repetitions[text] = previous_occurrences

    refresh_final_cue_reviews(cues,segments)

    transitions = []
    for left, right in zip(speech_regions, speech_regions[1:]):
        gap = right["start"] - left["end"]
        if gap < BOUNDARY_VAD_MIN_GAP_SECONDS:
            continue
        candidate = max(
            left["end"],
            right["start"] - BOUNDARY_VAD_SHORT_GAP_ONSET_LEAD_SECONDS,
        )
        transitions.append((left["end"], right["start"], candidate))
    for cue in cues:
        candidates = []
        for speech_end, next_start, candidate in transitions:
            if not (
                speech_end - BOUNDARY_VAD_LOOKBACK_SECONDS
                <= cue.start
                <= next_start + 0.30
            ):
                continue
            difference = abs(cue.start - candidate)
            if difference >= REVIEW_TIMING_DIFFERENCE_SECONDS:
                candidates.append((difference, candidate))
        if candidates:
            difference, candidate = min(candidates)
            add_review_item(
                cue.start,
                "边界待看",
                f"字幕句首与人声起音候选相差 {difference * 1000:.0f}ms",
                cue.text,
                priority=1,
            )
    record_run_event('final_review_timing', elapsed_seconds=round(perf_counter() - review_started, 6),
                     segments=len(segments), cues=len(cues), acoustic_tokens=len(firered_tokens),
                     token_lookup='interval_index_preserving_input_order')
    return get_runtime_context().review_items
