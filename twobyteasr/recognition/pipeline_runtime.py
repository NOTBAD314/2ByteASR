"""Reusable orchestration helpers for the media pipeline.

This module deliberately contains no ASR or subtitle-editing rules.  It owns the
thread coordination, final-stage call order, and transactional hand-off only.
"""

from __future__ import annotations

import time
import copy
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from .run_context import ContextExecutor as ThreadPoolExecutor

from twobyteasr.recognition.run_context import get_runtime_context
from twobyteasr.subtitle_rules.segmentation import merge_split_interjections_in_cues


def is_remote_asr_endpoint(url):
    """Admit external transports only; local API servers may own the same GPU."""
    from ipaddress import ip_address
    from urllib.parse import urlsplit
    try:
        endpoint = urlsplit(str(url or ''))
        host = (endpoint.hostname or '').lower().rstrip('.')
        if endpoint.scheme not in ('https', 'wss') or not host:
            return False
        try:
            return ip_address(host).is_global
        except ValueError:
            return '.' in host and not host.endswith(('.localhost', '.local', '.lan', '.internal', '.home.arpa'))
    except ValueError:
        return False


def _vocal_source(media_path, choice, cache_dir, control, bridge):
    """Keep FFmpeg's ASR stream and first-audio clock, not the video's clock.

    Reuse Studio's original-media stems when its clock is compatible. Return
    only the offset still needed after separation. For a different origin or
    ambiguous automatic track selection, freeze the ASR input before separating.
    """
    source = Path(media_path).resolve()
    ordinal = int(choice['ordinal']) if choice else 0
    offset = float((choice or {}).get('offset_ms') or 0)
    if source.suffix.lower() == '.wav' and not ordinal:
        return source, 0, offset
    target = Path(cache_dir) / 'vocal-source-v1.wav'
    try:
        if bridge.pcm_geometry(target)[:3] == (bridge.RATE, 2, 24):
            return target, 0, offset
    except (OSError, ValueError):
        pass
    with TemporaryDirectory(dir=cache_dir, prefix='vocal-input-') as directory:
        work = Path(directory)
        probe = control.run([bridge.media_tool('ffprobe'), '-v', 'error', '-show_streams', '-of', 'json', str(source)], work)
        streams = json.loads(probe.read_text(encoding='utf-8'))['streams']
        audio = [row for row in streams if row['codec_type'] == 'audio']
        video = next((row for row in streams if row['codec_type'] == 'video'
                      and not row.get('disposition', {}).get('attached_pic')), None)
        if (choice or len(audio) == 1) and 0 <= ordinal < len(audio):
            shift = round((bridge._time(audio[ordinal]) - bridge._time(video)) * bridge.RATE) if video else 0
            if shift == 0:
                return source, ordinal, offset
            if shift == round(offset * 16) * (bridge.RATE // 16000):
                return source, ordinal, 0
        from .audio_stream_choice import ffmpeg_map
        staged = work / 'source.wav'
        control.run([bridge.media_tool('ffmpeg'), '-v', 'error', '-nostdin', '-xerror', '-i', str(source),
                     *ffmpeg_map(choice), '-vn', '-ar', str(bridge.RATE), '-ac', '2', '-c:a', 'pcm_s24le', '-rf64', 'auto', str(staged)], work)
        if bridge.pcm_geometry(staged)[:3] != (bridge.RATE, 2, 24):
            raise ValueError('无法验证识别音轨的 PCM')
        control.check()
        os.replace(staged, target)
    return target, 0, offset


def prepare_pre_asr_audio(media_path, cache_context, context, legacy, settings, audio_stream):
    """Return verified vocal PCM and its own stage namespace, or the untouched raw route."""
    switches = (settings or {}).get('switches') or {}
    if switches.get('pre_separate_vocals', getattr(context, 'pre_separate_vocals', False)) is not True:
        return None, cache_context
    snapshot = context.recognition_snapshot or {}
    recovery = snapshot.get('language_recovery_policy') or {}
    if recovery.get('reuse_candidates') or (recovery.get('explicit_local_range') and (
            recovery.get('accepted_result_path') or context.language_recovery_result is not None)):
        return None, cache_context
    from .service import CancelledError
    token = context.cancellation_token
    mode = switches.get('pre_separate_vocals_mode', getattr(context, 'pre_separate_vocals_mode', 'fast'))
    try:
        from ..media import vocal_studio_bridge as bridge
        from ..media.vocal_separation_service import SeparationService
        control = bridge.JobControl(cancel=token.raise_if_cancelled if token is not None else None)
        control.check()
        if 'vocal' not in bridge.ROLES.get(mode, ()):
            raise ValueError(f'模式不产生净人声或对白：{mode}')
        service = SeparationService()
        service.runtime.engine(mode)
        source, ordinal, offset = _vocal_source(media_path, audio_stream, cache_context['cache_dir'], control, bridge)
        stems = service.separate(source, stream_index=ordinal, mode=mode, control=control)
        control.check()
        vocal = stems.files['vocal']
        variant = {'key': stems.key, 'generation': Path(vocal).parent.name, 'offset_ms': offset}
        derived_dir = Path(cache_context['cache_dir']) / 'pre-asr-vocals' / bridge.digest(variant)[:24]
        derived_dir.mkdir(parents=True, exist_ok=True)
        derived = {**cache_context, 'cache_dir': str(derived_dir),
                   'identity': {**cache_context['identity'], 'pre_separate_vocals': variant}}
        derived.pop('audio_stream', None)
        if offset:
            derived['audio_stream'] = {'ordinal': 0, 'offset_ms': offset}
        pcm = legacy.load_shared_audio(str(vocal), derived)
        raw = legacy.load_shared_audio(media_path, cache_context)
        control.check()
        if not len(pcm) or len(pcm) != len(raw):
            raise ValueError(f'净声与原识别音频样本数不符：{len(pcm)} / {len(raw)}')
        legacy.record_run_event('pre_asr_vocals_ready', mode=mode, engine=stems.engine, cached=stems.cached,
                                stem_path=str(vocal), samples=len(pcm))
        return pcm, derived
    except CancelledError:
        raise
    except Exception as exc:
        if token is not None:
            token.raise_if_cancelled()
        legacy.record_run_event('pre_asr_vocals_fallback', mode=mode, reason=str(exc))
        print(f'   [人声分离] 使用原识别音轨：{exc}')
        return None, cache_context


def run_parallel_stages(legacy, runners, *, thread_name_prefix, cancel_poll=None):
    """Run named stage callables and merge their thread-local review items.

    ``cancel_poll`` is invoked between completion polls; it should raise the
    queue's cancellation exception (e.g. ``CancelledError``) to stop waiting.
    On cancellation not-yet-started futures are cancelled and running stage
    coordinators are joined before the queue can reset its runtime context.
    Stage bodies must poll cancellation and terminate their owned processes.
    A stage *failure* also waits for siblings to finish,
    because callers rely on the sibling releasing its GPU/CPU resources before
    the serial fallback retries.
    """

    from concurrent.futures import FIRST_COMPLETED, wait

    def captured(runner):
        with legacy.capture_review_items() as review_items:
            value = runner()
        return value, review_items

    results = {}
    reviews = []
    if cancel_poll is not None:
        cancel_poll()
    pool = ThreadPoolExecutor(
        max_workers=len(runners), thread_name_prefix=thread_name_prefix
    )
    futures = {
        name: pool.submit(captured, runner) for name, runner in runners.items()
    }
    pending = set(futures.values())
    try:
        while pending:
            if cancel_poll is not None:
                cancel_poll()
            done, pending = wait(pending, timeout=0.1 if cancel_poll else None,
                                 return_when=FIRST_COMPLETED)
            for future in done:
                future.result()
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
    for name, future in futures.items():
        results[name], stage_reviews = future.result()
        reviews.extend(stage_reviews)
    legacy.extend_review_items(reviews)
    return results


def run_cloud_acoustic_lanes(legacy, primary, vad, evidence, *, whole_file, cancel_poll,
                            evidence_requires_vad=True):
    """Join cloud text, VAD and evidence before coverage checks."""
    if whole_file and not evidence_requires_vad:
        lanes = run_parallel_stages(legacy, {"primary": primary, "vad": vad, "acoustic": evidence},
                                    thread_name_prefix="api-firered", cancel_poll=cancel_poll)
        return lanes["primary"], lanes["vad"], lanes["acoustic"]

    def acoustic_lane():
        regions = vad()
        cancel_poll()
        return regions, evidence()

    if whole_file:
        lanes = run_parallel_stages(legacy, {"primary": primary, "acoustic": acoustic_lane},
                                    thread_name_prefix="api-firered", cancel_poll=cancel_poll)
        regions, tokens = lanes["acoustic"]
    else:
        regions = vad()
        lanes = run_parallel_stages(legacy, {"primary": primary, "acoustic": evidence},
                                    thread_name_prefix="api-firered", cancel_poll=cancel_poll)
        tokens = lanes["acoustic"]
    return lanes["primary"], regions, tokens


def _apply_intra_phrase_spacing_to_cues(cues):
    """Apply the intra-phrase spacing layout to finalized cue texts in place."""
    try:
        from ..subtitle_rules.intra_phrase_spacing import apply_intra_phrase_spacing
    except Exception:
        return cues
    for cue in cues:
        text = getattr(cue, "text", "")
        if not text or " " in text:
            continue
        words = getattr(cue, "words", None) or None
        try:
            spaced = apply_intra_phrase_spacing(text, words)
        except Exception:
            continue
        if spaced and spaced != text:
            try:
                cue.text = spaced
            except Exception:
                pass
    return cues


def normalize_delivered_cue_text(cues, legacy=None):
    """The one deterministic format cleanup before cues become the project.

    2026-10-12: recognition results carried format junk such as the trailing
    space of "这里怎么办 " (Stage 9 boundary residue, also replayed from
    cached grouped/final_timing artifacts).  This runs on the final cue list
    of every path immediately before ``create_studio_outputs`` builds the
    project and stamps its delivery reference, so the saved project, the
    result digest, the workbench, proofreading, reopen and export all see the
    same text.  Only format whitespace changes
    (``text_rules.normalize_format_whitespace``); content characters never
    move, and project word alignment is content-indexed.  Idempotent.

    2026-12-25: every cue, whoever chose its boundaries.  Cues cut by AI were
    skipped to keep their boundaries fixed, but a boundary lives in
    ``source_spans``, which this never touches.
    """
    from ..subtitle_rules.text_rules import normalize_format_whitespace
    changed = []
    for cue in cues:
        text = getattr(cue, "text", None)
        if not isinstance(text, str):
            continue
        cleaned = normalize_format_whitespace(text)
        if cleaned != text and cleaned.strip():
            cue.text = cleaned
            changed.append({"cue_id": getattr(cue, "cue_id", None), "before": text, "after": cleaned})
    record = getattr(legacy, "record_run_event", None)
    if changed and callable(record):
        record("cue_format_whitespace_normalized", count=len(changed), samples=changed[:20])
    return changed


def _guard_display_onset_order(cues, prior_starts, legacy):
    """Reject a VAD onset change if it moves a cue before its same-speaker neighbour."""
    lanes = {}
    for cue in cues:
        lanes.setdefault(cue.speaker, []).append(cue)
    restored = set()
    for lane in lanes.values():
        while True:
            inverted = [(left, right) for left, right in zip(lane, lane[1:]) if right.start < left.start]
            if not inverted:
                break
            changed = False
            for pair in inverted:
                for cue in pair:
                    previous = prior_starts[id(cue)]
                    if previous != cue.start:
                        cue.start = previous
                        restored.add(cue.cue_id)
                        changed = True
            if not changed:
                break
    if restored:
        legacy.record_run_event("display_onset_order_restored", source_order_kept=True,
                                cue_count=len(restored), cue_ids=sorted(restored)[:80])


def finalize_cues(    cues,
    segments,
    firered_tokens,
    speech_regions,
    audio_seconds,
    timeline_fps,
    legacy,
    *,
    _streaming_partition=False,
):
    """Finalize display timing, then recheck content and numeric events."""
    from ..subtitle_rules.language_rules import is_spaced
    from ..subtitle_rules.segmentation_profiles import current_profile
    if current_profile().strategy!='cjk':
        # English and (2026-10-19) Korean: cues are already cut between words.
        return finalize_english_cues(cues, segments, speech_regions, audio_seconds, timeline_fps, legacy)
    if not _streaming_partition and any(str(getattr(s,'primary_source','')).startswith('vibevoice_') for s in segments):
        from .optional_timing import finalize_streaming
        return finalize_streaming(cues,segments,firered_tokens,speech_regions,audio_seconds,timeline_fps,legacy,finalize_cues)
    import copy
    from .last_good_result import report_flagged
    grouped_cues = copy.deepcopy(cues)
    from ..subtitle_rules.grouping_quality import QUALITY_VERSION
    ai_boundaries = any(getattr(c, 'grouping_origin', '') in {
        'ai_accepted', 'ai_targeted_correction', 'unresolved', 'source_unchanged_short', 'local_phrase_alignment',
        'source_retained_after_local_rejection'} for c in cues)
    quality_managed = ai_boundaries or (bool(cues) and all(
        f'quality={QUALITY_VERSION}' in str(getattr(c,'timing_basis','')) for c in cues))
    def text_signature(rows):
        speakers = {c.speaker for c in rows}
        return {speaker:[c.text for c in rows if c.speaker==speaker] for speaker in speakers}
    immutable_text = text_signature(grouped_cues)
    from ..subtitle_rules.display_timing import begin_display_receipts, record_display_receipts, final_display_overlaps
    def illegal_times(rows):
        import math
        return [c for c in rows if not math.isfinite(c.start) or not math.isfinite(c.end)
                or c.start < 0 or c.end <= c.start
                or audio_seconds and c.end > audio_seconds+1/max(1,float(timeline_fps or 30))]
    def restore_grouped_times(name, rows, broken):
        # 2026-12-12 (Qwen-Audio 3.1, 605 finished subtitles): a display rule
        # ended the last word past the recording and the whole result was lost.
        # The speech time that line breaking validated is still good.
        lanes = {}
        for cue in grouped_cues:
            lanes.setdefault(cue.speaker, []).append(cue)
        sources = {id(cue): source for speaker, lane in lanes.items()
                   for cue, source in zip([c for c in rows if c.speaker == speaker], lane)}
        for cue in broken:
            cue.start = sources[id(cue)].start
            cue.end = min(sources[id(cue)].end, audio_seconds or sources[id(cue)].end)
            legacy.add_review_item(cue.start, '显示时间已还原', '显示整理算出了不合理的时间，这一句改用断句时的语音时间。',
                                   cue.text, cue_id=cue.cue_id, severity='review')
        legacy.record_run_event('display_time_restored', rule=name, cues=[
            dict(id=c.cue_id, text=c.text, start_ms=round(c.start*1000), end_ms=round(c.end*1000)) for c in broken[:20]],
            cue_count=len(broken))
    def boundary_phase(name, rows):
        if quality_managed and text_signature(rows) != immutable_text:
            legacy.record_run_event('grouping_finalization_rejected',rule=name,
                reason='validated_text_or_boundaries_changed')
            raise ValueError('显示整理改变了已通过质量验收的正文或断点。')
        if quality_managed and (broken := illegal_times(rows)):
            if rows is not grouped_cues:
                restore_grouped_times(name, rows, broken)
            if illegal_times(rows):
                raise ValueError('显示整理产生了非法时间。')
        legacy.record_run_event('display_boundary_phase', phase=name, fps=timeline_fps,
            frame_ms=1000 / max(1, float(timeline_fps or 30)), half_open=True,
            cues=[dict(id=c.cue_id, speaker=c.speaker, text=c.text,
                       start_ms=round(c.start*1000), end_ms=round(c.end*1000)) for c in rows])
        record_display_receipts(rows, name)
    boundary_phase('grouped_before_display', grouped_cues)
    if quality_managed:
        finalized = copy.deepcopy(cues)
    else:
        # 语气词防拆：成片前把“哎 呦”等白名单拆分形态合并回“哎呦”
        # （与人工校对稿一致；组合不在白名单的保持原样）
        cues = merge_split_interjections_in_cues(cues)
        finalized = legacy.repair_overlong_cues_from_source(
            cues,
            segments,
            firered_tokens,
        )
    finalized = legacy.normalize_cue_times(finalized, timeline_fps, audio_seconds)
    text_differences = legacy.final_text_conservation_differences(
        finalized,
        segments,
    )
    if text_differences:
        if ai_boundaries:
            from ..subtitle_rules.grouping_contract import validate_grouping_result
            validate_grouping_result(segments, grouped_cues)
            finalized = legacy.normalize_cue_times(grouped_cues, timeline_fps, audio_seconds)
        else:
            print(
                "   [文字守恒自愈] 云端断句/超限恢复发生调序，"
                "回退到本地源段重建；不会重新请求云端模型。"
            )
            legacy.record_run_event(
                "final_text_conservation_recovery",
                differences=text_differences,
                previous_cue_count=len(finalized),
            )
            finalized = legacy.build_local_source_cues(
                segments,
                firered_tokens,
            )
            finalized = legacy.normalize_cue_times(finalized, timeline_fps, audio_seconds)
    begin_display_receipts(finalized, grouped_cues)
    omitted_fillers = []
    if not quality_managed:
        finalized = legacy.validate_final_cues(finalized, segments, audio_seconds)
        # Fillers this pass drops on purpose; the final content check below must
        # not count them as lost text (2026-10-23).
        omitted_fillers = []
        finalized = legacy.apply_isolated_single_character_rules_safely(finalized, omitted=omitted_fillers)
        # 2026-09-20：句内空格排版（用户既定规则）——独立语气词/重复应答/整句
        # 重复用 U+0020 分隔。幂等；守恒校验走 content_only（忽略空白）不受影响；
        # 无词级证据时只拆纯语气词（嗯/啊…），"好像还不错"等实词开头不拆。
        finalized = _apply_intra_phrase_spacing_to_cues(finalized)
        finalized = legacy.merge_consecutive_short_repeated_cues(finalized)
        # Japanese only (2026-10-21): pieces of one sentence and flashing short lines
        # join the same speaker's neighbour, up to two lines (26 characters / 7 s).
        from ..subtitle_rules.cue_cleanup import merge_japanese_sentence_cues
        finalized = merge_japanese_sentence_cues(finalized)
        # Cleanup can legitimately merge two short fragments back into a readable
        # phrase, but that new phrase must still obey the export limit (5 s; Japanese 7 s).
        finalized = legacy.repair_overlong_cues_from_source(
            finalized,
            segments,
            firered_tokens,
        )
    finalized = legacy.normalize_cue_times(finalized, timeline_fps, audio_seconds)
    prior_starts = {id(cue): cue.start for cue in finalized} if quality_managed else None
    finalized = legacy.snap_cue_starts_to_vad_onsets(
        finalized,
        speech_regions,
        timeline_fps,
    )
    if prior_starts is not None:
        _guard_display_onset_order(finalized, prior_starts, legacy)
    boundary_phase('normalized_and_vad_onsets', finalized)
    finalized = legacy.extend_cue_tails_by_speaker(
        finalized,
        audio_seconds,
        timeline_fps,
    )
    boundary_phase('speaker_reading_tail', finalized)
    boundary_phase('natural_pauses_retained', finalized)
    if not quality_managed:
        finalized = legacy.validate_final_cues(
            finalized,
            segments,
            audio_seconds,
            validate_text=False,
        )
    from ..subtitle_rules.display_timing import protect_runtime_display_tails
    from ..subtitle_rules.subtitle_fidelity import recover_final_content
    if not quality_managed:
        finalized = recover_final_content(finalized, grouped_cues, segments, firered_tokens, legacy,
                                          omitted=omitted_fillers)
    boundary_phase('validated_and_content_recovered', finalized)
    overlap_audit = protect_runtime_display_tails(finalized, segments)
    legacy.record_run_event('display_overlap_protection', policy_version=4, pairs=overlap_audit)
    # Recovered cues and protected tails can carry raw times. Quantize them
    # here and close display gaps at delivery, after subsequent refinements.
    legacy.relock_display_timing(finalized, audio_seconds, timeline_fps, stage='final_display', bridge=False)
    if segments:
        finalized.sort(key=(lambda c: (c.start, c.cue_id)) if quality_managed
                       else (lambda c: (c.start, c.end, c.speaker)))
        for index,cue in enumerate(finalized,1):cue.cue_id=index
    boundary_phase('final_half_open_display', finalized)
    report_flagged(finalized, legacy)
    overlaps = final_display_overlaps(finalized)
    legacy.record_run_event('final_display_overlap_classification', **overlaps)
    final_by_id = {cue.cue_id: cue for cue in finalized}
    for pair in overlaps["pairs"]:
        if pair["review_required"]:
            cue = final_by_id[pair["right"]]
            legacy.add_review_item(cue.start, '同说话人字幕重叠待试听',
                f"显示重叠 {pair['overlap_ms']} ms；词级依据不足，保留两段原时间。",
                cue.text, cue_id=cue.cue_id, severity='review', display_overlap=pair)
    legacy.collect_review_items(segments, finalized, speech_regions, firered_tokens)
    return finalized


def finalize_english_cues(cues, segments, speech_regions, audio_seconds, timeline_fps, legacy):
    """English display timing (2026-10-14): the cues are already cut between words.

    The Chinese finalize re-splits any cue over 16 letters, merges single
    characters and repeated short cues and measures reading time in Chinese
    characters; none of that applies to English. Here: frame quantizing, a
    reading-time floor in English characters per second, a 6-second reading limit,
    no overlap inside one speaker, then the shared text-free steps (start at
    the voice onset, reading tail, short-gap bridge, display-tail protection).
    Text is never changed. Korean (2026-10-19) uses the same steps with its own
    lengths and reading speed (korean_text: 16 characters, 12 per second), and
    so do the European languages (european_text: 42 characters, Russian 39).
    Since 2026-10-21 a word-language subtitle holds up to two such lines.
    A final display handoff can extend that reading interval by at most the
    shared 500ms short-gap threshold, without moving the following start.
    """
    from ..subtitle_rules.display_timing import protect_runtime_display_tails
    from ..subtitle_rules.language_rules import active_task_language, is_european, is_korean
    from ..subtitle_rules.segmentation_profiles import current_profile,indivisible,measure
    profile=current_profile()
    if is_korean():
        from ..subtitle_rules.korean_text import RULES, display_length
    elif is_european() or profile.code not in ('en','ko'):
        from ..subtitle_rules.european_text import display_length, lexicon
        RULES = lexicon(active_task_language()).rules
    else:
        from ..subtitle_rules.english_text import RULES, display_length
    fps = float(timeline_fps or 30)
    frame = 1.0 / fps
    finalized = [cue for cue in sorted(cues, key=lambda c: (c.start, c.cue_id)) if str(cue.text or "").strip()]
    if not finalized:
        raise RuntimeError("断句后没有可用字幕。")
    retained={}
    from bisect import bisect_right
    from math import ceil
    from ..subtitle_rules.timing import reserve_last_display_frame
    reserve_last_display_frame(finalized, audio_seconds, fps)
    turn_starts = sorted({max(0., float(c.start)) for c in finalized})
    source_ends = {id(c): float(c.end) for c in finalized}
    for cue in finalized:
        if cue.end-cue.start>profile.max_seconds and indivisible(cue.text,profile.code):
            retained[(cue.cue_id,cue.speaker,cue.text)]=(cue.start,cue.end)
    for cue in finalized:
        start = max(0.0, float(cue.start))
        floor = max(RULES.min_seconds, display_length(cue.text) / RULES.warning_cps)
        end = (float(cue.end) if getattr(cue, 'timing_locked', False)
               else max(float(cue.end), start + min(floor, RULES.max_seconds)))
        next_index = bisect_right(turn_starts, start)
        if next_index < len(turn_starts):
            end = max(float(cue.end), min(end, turn_starts[next_index]))
        if audio_seconds:
            end = min(end, float(audio_seconds))
        cue.start = ceil(start * fps-1e-7) / fps
        cue.end = max(ceil(end * fps-1e-7) / fps, cue.start + frame)
    prior_starts = {id(cue): cue.start for cue in finalized}
    finalized = legacy.snap_cue_starts_to_vad_onsets(finalized, speech_regions, timeline_fps)
    _guard_display_onset_order(finalized, prior_starts, legacy)
    finalized = legacy.extend_cue_tails_by_speaker(finalized, audio_seconds, timeline_fps)
    for cue in finalized:
        if cue.end - cue.start > RULES.max_seconds and (cue.cue_id,cue.speaker,cue.text) not in retained:
            cue.end = max(source_ends[id(cue)], cue.start + RULES.max_seconds)
        if cue.end <= cue.start:
            cue.end = cue.start + frame
    overlap_audit = protect_runtime_display_tails(finalized, segments)
    legacy.record_run_event('display_overlap_protection', policy_version=4, pairs=overlap_audit)
    # One endpoint mapping across every language. Acoustic pauses remain.
    legacy.relock_display_timing(finalized, audio_seconds, timeline_fps, stage='word_final_display', bridge=False)
    for cue in finalized:
        key=(cue.cue_id,cue.speaker,cue.text)
        if key in retained:
            a,b=retained[key]
            cue.start=ceil(a*fps-1e-7)/fps
            cue.end=ceil((min(b,audio_seconds) if audio_seconds else b)*fps-1e-7)/fps
    if retained:
        legacy.record_run_event('indivisible_language_duration_retained',language=profile.code,count=len(retained),
            reason='source_word_or_conservative_utterance_exceeds_duration; original_interval_retained')
    finalized.sort(key=lambda c: (c.start, c.cue_id))
    for index, cue in enumerate(finalized, 1):
        cue.cue_id = index
    lengths = sorted(display_length(cue.text) for cue in finalized)
    within = sum(length <= RULES.cue_max_chars for length in lengths) / len(lengths)
    from ..subtitle_rules.european_text import LABELS as european_labels
    label = "韩语" if is_korean() else european_labels.get(active_task_language(), "英文")
    print(f"[完成] {label}断句：{len(finalized)} 条，中位 {lengths[len(lengths) // 2]:g} 字符，"
          f"{within:.0%} 不超过 {RULES.cue_max_chars:g} 字符（两行以内，按词断开，词完整）。")
    legacy.record_run_event('korean_cues_finalized' if is_korean() else 'word_cues_finalized' if is_european()
                            else 'english_cues_finalized', count=len(finalized), language=active_task_language(),
                            median_chars=lengths[len(lengths) // 2], within_max=round(within, 4))
    return finalized


def _punctuation_default(runtime_context, legacy) -> str:
    """The home-page choice frozen in this task's settings snapshot."""
    from ..subtitle_rules.punctuation_style import default_mode_for_new_tasks
    settings = getattr(runtime_context, "asr_settings_snapshot", None) or getattr(legacy, "RUNTIME_SETTINGS", {}) or {}
    return default_mode_for_new_tasks(settings)


def complete_media_run(
    *,
    cues,
    segments,
    file_index,
    file_total,
    started,
    audio_seconds,
    txt_path,
    srt_path,
    stage_index,
    stage_total,
    legacy,
    runtime_context=None,
    include_srt=True,
    model_statuses=None,
    review_classification=None,
    real_three_source_cues=None,
    cache_owners=None,
    background_lyrics=None,
    timeline_fps=None,
):
    """Write outputs transactionally, finish the report, and return public paths."""
    runtime_context = runtime_context or get_runtime_context()
    # Coverage uses acoustic evidence and must see the pre-handoff intervals.
    from .last_good_result import CHECK, optional, repair_times, flag, report_flagged
    from .speech_coverage import finalize as finalize_coverage
    optional(lambda: finalize_coverage(runtime_context, cues, legacy), cues, legacy, step='speech_coverage',
             category=CHECK, detail='没能核对有没有漏掉的人声，字幕本身不受影响；建议通听一遍。')
    from ..subtitle_rules.timing import finish_display_handoffs
    snapshot = runtime_context.recognition_snapshot or {}
    clips = snapshot.get("sequence", {}).get("segments", ())
    range_start = (snapshot.get("range_ms") or (0,))[0]
    cuts = {right["timeline_in_ms"] - range_start for left, right in zip(clips, clips[1:])
            if left["source_path"] != right["source_path"] or left["source_out_ms"] != right["source_in_ms"]}
    from .delivery_checkpoint import save as save_delivery_checkpoint
    delivery_arguments = dict(cues=cues, segments=segments, file_index=file_index, file_total=file_total,
        audio_seconds=audio_seconds, txt_path=txt_path, srt_path=srt_path, stage_index=stage_index,
        stage_total=stage_total, include_srt=include_srt, model_statuses=model_statuses,
        review_classification=review_classification, real_three_source_cues=real_three_source_cues,
        cache_owners=cache_owners, timeline_fps=timeline_fps)
    from .language_diagnostics import merge_language_notices
    runtime_context.review_items[:]=merge_language_notices(runtime_context.review_items)
    # Before the project and its delivery digest exist: never a later rewrite.
    normalize_delivered_cue_text(cues, legacy)
    # 繁体中文 (2026-10-19): converted here once, so the project, its translation
    # source and every export hold the same Traditional text.
    from ..subtitle_rules.chinese_script import convert_delivered_cues, task_script
    from .language_decision import metadata as language_metadata
    optional(lambda: convert_delivered_cues(cues, runtime_context, legacy), cues, legacy, step='chinese_script',
             category=CHECK, detail='转成繁体这一步没有完成，字幕保持简体。')
    for cue in repair_times(cues, audio_seconds):
        flag(cue, '这一条的时间不合理，已改用识别时的语音时间，请听一下。')
    report_flagged(cues, legacy)
    # Keep this result with the delivery checkpoint so a retry can reuse it.
    if background_lyrics is None:
        from .background_lyrics import pending_request
        from uuid import uuid4
        background_lyrics = dict(request=uuid4().hex,status='pending') if cues and pending_request(runtime_context) else {}
        from .recording_foreground import delivery_lines
        local_lines = (delivery_lines(cues, getattr(runtime_context, 'speech_coverage', None),
                                      legacy=legacy, segments=segments)
                       if str(getattr(runtime_context, "task_language", "")).split("-")[0] == "zh" else [])
        from ..glossary.adaptive_delivery import classify_lines
        local_lines = classify_lines(cues, local_lines, runtime_context)
        if local_lines:
            from .background_lyrics import SPEAKER_ID
            background_lyrics.update(lines=local_lines, speaker_id=SPEAKER_ID, local_policy='foreground-v2')
            legacy.add_review_item(local_lines[0]['start_ms']/1000, '疑似背景歌声已分轨',
                f'{len(local_lines)} 行根据录音证据或已确认的标记放在隐藏的背景歌词轨，可在说话人管理中恢复。',
                priority=2, severity='warning')
    lyrics = {(row["start_ms"], row["end_ms"], row["text"]) for row in background_lyrics.get("lines", ())}
    display_cues = [cue for cue in cues if (round(cue.start*1000), round(cue.end*1000), cue.text) not in lyrics]
    def finish_display():
        from . import mai_boundaries
        if mai_boundaries.enabled(runtime_context, legacy):
            return mai_boundaries.finish_delivery_display(display_cues, segments, audio_seconds, cuts, timeline_fps)
        return finish_display_handoffs(display_cues, stage="delivery", protected_boundaries=cuts)

    optional(finish_display, display_cues, legacy, step='display_handoffs', category=CHECK,
             detail='相邻字幕之间的短空隙没有补上，播放时可能闪一下；文字和时间没有变。')
    delivery_arguments["background_lyrics"] = background_lyrics
    # Cached timing, optional aligners and delivered-script conversion can all
    # run after the initial finalizer. Refresh against the exact saved cues.
    from ..subtitle_rules.timing import refresh_final_cue_reviews
    optional(lambda: refresh_final_cue_reviews(cues, segments, legacy=legacy, audio_seconds=audio_seconds),
             cues, legacy, step='final_reviews')
    prepared = getattr(runtime_context, "translation_ready", None)
    resuming_delivery = isinstance(prepared, dict) and prepared.get("delivery_resume", False)
    if not resuming_delivery:
        save_delivery_checkpoint(runtime_context, legacy, delivery_arguments)
    output_details = {}
    # Only files explicitly requested in this home task's snapshot count.
    # Older output switches and stale files beside the source are ignored.
    txt_path = ""
    srt_path = ""
    include_srt = False

    # Japanese -> Chinese, when chosen before the task: written with the project.
    translation_metadata = {}
    translation_committed = True
    from twobyteasr.recognition.service import CancelledError
    try:
        from twobyteasr.subtitle_rules.recognition_translation import translate_runtime_cues
        if cues:
            if isinstance(prepared, dict):
                from .translation_overlap import binding
                from ..subtitle_rules.recognition_translation import resume_translation
                same_input = binding(cues, runtime_context) == prepared.get("binding")
                from .translation_overlap import stored_binding
                previous = prepared.get("metadata")
                recorded = prepared.get("recorded")
                changed = bool(recorded and recorded != stored_binding(cues, runtime_context))
                if changed or not same_input:
                    legacy.record_run_event('translation_late_result_rejected', reason='stable_text_or_identity_changed')
                rows = ((previous or {}).get("translation_records") or {}).get("records") or {}
                # Only a completed, machine-only response proves the previous
                # request ended. Cancellation and uncertain receipts retain
                # the per-cue recovery policy even with a new prompt.
                if (changed and prepared.get("same_owner") and prepared.get("complete") and rows
                        and all(row.get("origin") == "ai" and row.get("status") == "done"
                                and not row.get("cleared") and not row.get("error")
                                and row.get("text") == previous.get("translations", {}).get(key)
                                for key, row in rows.items())):
                    translation_metadata = translate_runtime_cues(cues, runtime_context, legacy)
                else:
                    translation_metadata = resume_translation(
                        cues, runtime_context, legacy, previous if same_input or resuming_delivery else None,
                        lambda held: save_delivery_checkpoint(runtime_context, legacy, delivery_arguments,
                                                              translation=held),
                        verified=not resuming_delivery or bool(recorded and not changed and prepared.get("same_owner")))
            else:
                translation_metadata = translate_runtime_cues(cues, runtime_context, legacy)
    except CancelledError:
        raise
    except Exception as exc:  # the recognition result is still delivered
        translation_committed = False
        legacy.add_review_item(0.0, "翻译未完成", f"识别结果已保存；可在工作台重新翻译：{exc}"[:200],
                               priority=2, severity="warning")
        legacy.record_run_event("subtitle_translation_failed", error=f"{type(exc).__name__}: {exc}"[:300])

    from ..subtitle_rules.recognition_translation import metadata_complete
    incomplete_translation = not translation_committed or not metadata_complete(translation_metadata, cues, runtime_context)
    cancelled = getattr(getattr(runtime_context, "cancellation_token", None), "is_cancelled", False)
    if incomplete_translation and not cancelled and not any(
            row.get("category") in {"翻译未完成", "翻译未全部完成"} for row in runtime_context.review_items):
        legacy.add_review_item(0., "翻译未全部完成", "仍有字幕没有可确认的译文，请在双语面板逐项核对。",
                               priority=2, severity="warning")
    review_items = legacy.print_review_summary()
    if translation_committed:
        save_delivery_checkpoint(runtime_context, legacy, delivery_arguments, translation=translation_metadata)

    lyric_inputs = []
    def write_studio_project():
        from ..glossary.adaptive_delivery import Delivery
        memory = Delivery(runtime_context, segments)
        try:
            from twobyteasr.projects.studio_project import create_studio_outputs

            media_path = str(getattr(runtime_context, "media_path", "") or "")
            if not media_path:
                # Existing RuntimeContext versions do not own the media path. Derive it
                # only when the legacy report has an active media record.
                active_report = getattr(legacy.task_reporting, "_active_report", None) or {}
                media_path = str(active_report.get("media", {}).get("path") or "")
            if media_path:
                from .recognition_result import media_identity_for_task
                input_sources = {source: media_identity_for_task(source, runtime_context)
                    for source in (runtime_context.recognition_snapshot.get("sources") or {media_path: {}})}
                token = getattr(runtime_context, "cancellation_token", None)
                if token is not None:
                    token.raise_if_cancelled()
                report_json_path, _report_text_path = legacy.task_reporting.report_paths_for_media(
                    media_path
                )
                committed_projects = []
                output_details.update(
                    create_studio_outputs(
                        media_path,
                        cues,
                        txt_path=txt_path,
                        srt_path=srt_path if include_srt else "",
                        report_path=report_json_path,
                        segments=segments,
                        generation_metadata={
                            "job_id": runtime_context.job_id,
                            "media_identity": dict(runtime_context.media_identity),
                            "input_source_identities": input_sources,
                            "models": {**dict((runtime_context.asr_settings_snapshot or getattr(legacy, "RUNTIME_SETTINGS", {})).get("models", {})),
                                       "speaker_source": runtime_context.speaker_source},
                            "model_statuses": dict(model_statuses or {}),
                            "independent_asr_runs": runtime_context.independent_asr_runs,
                            "created_by": "2ByteASR recognition pipeline",
                            "recognition_purpose": str(getattr(runtime_context, "recognition_purpose", "final") or "final"),
                            "analysis_transcript": str(getattr(runtime_context, "recognition_purpose", "final") or "final") == "analysis",
                            "asr_manifest_key": str(getattr(runtime_context, "asr_manifest_key", "") or ""),
                            "asr_provisional_cues": list(getattr(runtime_context, "asr_provisional_cues", ()) or ()),
                            "speaker_recovery": dict(getattr(runtime_context, "speaker_recovery", {}) or {}),
                            "speech_coverage": copy.deepcopy(runtime_context.speech_coverage),
                            "transcript_acceptance": copy.deepcopy(getattr(runtime_context, "transcript_acceptance", {}) or {}),
                            "terminology_status": dict(getattr(runtime_context,"terminology_status",{}) or {}),
                            "polishing_summary": dict(getattr(runtime_context,"polishing_summary",{}) or {}),
                            "grouping_pending": copy.deepcopy(runtime_context.grouping_pending),
                            "background_lyrics": copy.deepcopy(background_lyrics),
                            "delivery_cut_ms": sorted(cuts),
                            "translation_terminology": copy.deepcopy(runtime_context.translation_terminology),
                            "source_glossary_enabled": bool(runtime_context.enable_domain_terms),
                            "terminology_snapshot": (runtime_context.glossary_snapshot.to_dict()
                                if getattr(runtime_context, "glossary_snapshot", None) is not None else {}),
                            # Spoken language of the media (not of any speaker) and how it was decided.
                            "language": {
                                **language_metadata(runtime_context),
                                # Chinese subtitles only: zh-Hans or zh-Hant (2026-10-19).
                                **({"script": task_script(runtime_context)}
                                   if str(getattr(runtime_context, "task_language", "") or "zh") == "zh" else {}),
                            },
                            "subtitle_output": {
                                "mode": str(getattr(runtime_context, "subtitle_output", "original") or "original"),
                                "translation_script": str(getattr(runtime_context, "translation_script", "zh-Hans") or "zh-Hans"),
                            },
                            # New-task punctuation default (2026-10-13); applied to the project's
                            # display/export only, the recognized text is stored unchanged.
                            "subtitle_punctuation": {
                                "mode": _punctuation_default(runtime_context, legacy),
                            },
                            **translation_metadata,
                        },
                        glossary_ids=(getattr(runtime_context, 'selected_source_glossary_ids', ())
                                      or getattr(runtime_context, "enabled_glossary_ids", ())),
                        target_project_path=str(
                            getattr(runtime_context, "studio_project_path", "") or ""
                        ),
                        recognition_snapshot=getattr(runtime_context, "recognition_snapshot", None),
                        decoded_audio_seconds=audio_seconds, on_committed=committed_projects.append,
                        adaptive_delivery=memory,
                    )
                )
                memory.finish(bool(committed_projects and output_details.get("project")
                                   and not output_details.get("project_error")))
                if memory.failed:
                    legacy.record_run_event("adaptive_memory_unavailable", count=len(memory.changed))
                if output_details.get('project_error'):
                    legacy.record_run_event('studio_project_failed', error=output_details['project_error'],
                        cue_count=len(cues), recovery_project=output_details.get('recovery_project',''),
                        diagnostic=output_details.get('project_save_diagnostic',{}),
                        traceback=output_details.get('project_save_traceback',''))
                    return
                if token is not None:
                    token.raise_if_cancelled()
                runtime_context.committed_result_ref = __import__("json").loads(output_details.get("result_ref_json") or "{}")
                print(f"   [Subtitle Studio] {output_details['project']}")
                provisional = list(getattr(runtime_context, "asr_provisional_cues", ()) or ())
                if memory.reused:
                    # Never re-send a previously committed, possibly personalized result.
                    return
                if committed_projects and not snapshot.get("range_ms") and background_lyrics.get('status')=='pending':
                    from .recognition_result import cue_identity
                    lyric_inputs.extend(row for row in cue_identity(committed_projects[0])
                                        if memory.remote_allowed(row))
                if provisional and committed_projects:
                    completed_project = committed_projects[0]
                    legacy.record_run_event(
                        "cue_delta",
                        source_path=media_path,
                        manifest_key=str(getattr(runtime_context, "asr_manifest_key", "") or ""),
                        backend=str(getattr(legacy, "PRIMARY_ASR_BACKEND", "") or ""),
                        chunk_index=-1,
                        state="final",
                        reused=False,
                        cues=[
                            {
                                "id": cue.id,
                                "start_ms": cue.start_ms,
                                "end_ms": cue.end_ms,
                                "text": memory.changed.get(cue.id, cue.text),
                                "speaker_id": cue.speaker_id,
                                "style_id": cue.style_id,
                                "state": "final",
                            }
                            for cue in completed_project.cues
                        ],
                        replacement_mapping=dict(
                            completed_project.generation_metadata.get("asr_replacement_mapping", {})
                        ),
                    )
        except Exception as exc:
            memory.finish(False)
            token = getattr(runtime_context, "cancellation_token", None)
            if token is not None:
                token.raise_if_cancelled()
            print(f"   [警告] 识别结果工程保存失败，识别缓存与报告可用于恢复：{exc}")
            output_details['project_error'] = str(exc)
            output_details['project'] = ''
            legacy.record_run_event("studio_project_failed", error=str(exc))

    def deliver_outputs():
        nonlocal txt_path, srt_path, include_srt
        legacy.record_run_event("studio_project_saving", project_path=str(getattr(runtime_context, "studio_project_path", "") or ""))
        write_studio_project()
        if not output_details.get("project") and not output_details.get('recovery_project'):
            raise RuntimeError("识别结果工程保存失败：" + str(output_details.get("project_error") or "unknown"))
        if output_details.get("project"):
            from ..projects.recognition_provenance import committed_cue_count
            legacy.record_run_event("studio_project_saved", project_path=output_details["project"],
                cue_count=committed_cue_count(output_details,len(cues)),generated_cue_count=len(cues),
                **{k: v for k, v in runtime_context.committed_result_ref.items() if k not in {"path", "cue_count"}})
            switches = (getattr(runtime_context, "asr_settings_snapshot", None) or {}).get("switches") or {}
            if not output_details.get("project_error") and switches.get("home_export_format") in ("srt", "txt", "both"):
                from ..exports.recognition_subtitles import export_recognition_subtitles
                try:
                    artifacts = export_recognition_subtitles(output_details["project"], switches)
                except Exception as exc:
                    artifacts = getattr(exc, "published", ())
                    output_details["subtitle_export_error"] = str(exc)
                    legacy.record_run_event("subtitle_export_failed", error=str(exc))
                output_details.update({artifact.format: str(artifact.path) for artifact in artifacts})
                txt_path, srt_path = output_details.get("txt", ""), output_details.get("srt", "")
                include_srt = bool(srt_path)

    legacy.run_timed_stage(
        stage_index,
        stage_total,
        "保存识别结果与工程",
        "磁盘",
        deliver_outputs,
    )
    elapsed = time.perf_counter() - started
    degraded = incomplete_translation or bool(output_details.get('project_error') or output_details.get("subtitle_export_error")) or any(
        legacy.review_item_severity(item) in {"error", "warning"}
        for item in review_items
        if isinstance(item, dict)
    )
    from .transcript_delivery import terminal_status
    counts = dict((getattr(runtime_context, 'transcript_acceptance', {}) or {}).get('counts') or {})
    counts['final_cue_count'] = len(cues)
    from ..projects.recognition_provenance import committed_cue_count
    counts['saved_project_cue_count']=committed_cue_count(output_details,len(cues))
    from .speech_coverage import counts as speech_counts
    counts.update(speech_counts(runtime_context.speech_coverage))
    status = 'needs_recovery' if output_details.get('project_error') else terminal_status(counts, len(cues), degraded=degraded or bool(
        getattr(runtime_context, 'speaker_recovery', {}).get('needs_confirmation')))
    if runtime_context.grouping_pending and output_details.get('project'):
        status = 'partial_recovery'
    project_id = (runtime_context.committed_result_ref or {}).get("project_id")
    if project_id:
        from ..storage.project_stage_history import model_execution_receipt, record_stage

        partial = status in {"partial_recovery", "degraded_success"}
        stage_outcome = "completed" if status == "success" else "partial" if partial else "failed"
        _, source = model_execution_receipt(model_statuses, "primary_transcription")
        record_stage(project_id, "recognition", stage_outcome, source=source, cues=counts["saved_project_cue_count"])
        vad = runtime_context.vad_execution
        if vad.get("actual_backend"):
            vad_status = vad.get("status")
            if vad_status == "failed":
                vad_outcome = "failed"
            elif vad.get("degraded") or vad_status in {"partial_failed", "uncertain_no_speech"}:
                vad_outcome = "partial"
            else:
                vad_outcome = "completed"
            record_stage(project_id, "vad", vad_outcome, source=vad["actual_backend"], chunks=vad.get("chunks"))
        alignment_outcome, alignment_source = model_execution_receipt(model_statuses, "timeline_alignment")
        if alignment_outcome:
            record_stage(project_id, "alignment", alignment_outcome, source=alignment_source)
        if txt_path or srt_path or output_details.get("subtitle_export_error"):
            record_stage(project_id, "export", "partial" if output_details.get("subtitle_export_error") else "completed",
                         source="recognition_pipeline", subtitle_files=int(bool(txt_path)) + int(bool(srt_path)))
    legacy.record_run_event('subtitle_delivery', status=status, **counts)
    report_json_path, report_text_path = legacy.finish_media_report(
        status,
        transcript_counts=counts,
        speech_coverage_summary=speech_counts(runtime_context.speech_coverage),
        elapsed_seconds=round(elapsed, 3),
        audio_seconds=round(audio_seconds, 3),
        cue_count=len(cues),
        segment_count=len(segments),
        review_items=review_items,
        grouping_pending=copy.deepcopy(runtime_context.grouping_pending),
        model_statuses=dict(model_statuses or {}),
        review_classification=dict(review_classification or {}),
        real_three_source_cues=list(real_three_source_cues or ()),
        cache_owners=dict(cache_owners or {}),
        optional_models=dict(runtime_context.media_identity.get('optional_models',{})),
        outputs={**output_details},
    )
    print(
        f"\n[{'部分完成，断句待重试' if status == 'partial_recovery' and runtime_context.grouping_pending else '字幕待恢复' if status == 'needs_recovery' else '没有可用字幕' if status == 'empty_result' else '文件完成'} {file_index}/{file_total}] {legacy.format_elapsed(elapsed)}"
        f"\n   工程：{output_details.get('project', '')}"
    )
    if report_text_path:
        print(f"   任务报告：{report_text_path}\n   结构化报告：{report_json_path}")
    if lyric_inputs and output_details.get('project') and project_id:
        from .background_lyrics import schedule
        schedule(output_details['project'],project_id,background_lyrics['request'],lyric_inputs,
                 runtime_context.provider_snapshot,runtime_context.cancellation_token)
    return txt_path, (srt_path if include_srt else ""), elapsed
