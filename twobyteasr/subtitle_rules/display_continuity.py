"""Shared bounded display handoffs and local slot ownership.

All values use the caller's time unit. Speech observations are read-only.
"""
from __future__ import annotations

from twobyteasr.projects.document_read import read_fields

from twobyteasr.projects.document_read import read_cues

from ..projects.document_read import read_fields, read_value

VERSION = 'display-continuity-v1'
MICRO_GAP_MS = 200
AUTO_GAP_MS = 500  # automatic recognition only; explicit repair keeps its own threshold
MAX_GAP_MS = 500
MAX_DISPLAY_MS = 5000
FINAL_HANDOFF_VERSION = "display-half-open-gap500-v3"
GAP_REVIEW_OVERRIDES = frozenset({"automatic_lyric_boundary", "ordinary_clip_boundary"})


def display_sequence_key(cue):
    transform = getattr(cue, "transform", {}) or {}
    return (getattr(cue, "continuity_track", "") or transform.get("track_id", ""),
            getattr(cue, "caption_role", "") or transform.get("subtitle_role", "original"))


def display_boundary_reason(cue, edge, receipt=None):
    transform = getattr(cue, "transform", {}) or {}
    receipt = receipt or {}
    if getattr(cue, "timing_locked", False) or any(
            values.get("timing_locked") or values.get("manual_timing") for values in (transform, receipt)):
        return "manual_timing"
    if transform.get("display_break") or receipt.get("display_break"):
        return "authored_display_break"
    if transform.get(f"protected_{edge}") or receipt.get(f"protected_{edge}"):
        return f"protected_{edge}"
    if edge == "end" and transform.get("no_display_extension"):
        return "no_display_extension"
    return ""


def display_gap_plan(rows, *, threshold_ms=MAX_GAP_MS, protection, progress=None):
    """Plan end-only holds between coverage blocks of each display sequence."""
    if not 1 <= threshold_ms <= 60_000:
        raise ValueError("字幕衔接阈值须为 1–60000 毫秒。")
    ordered = sorted(rows, key=lambda row: (row[2], -row[3], str(row[0])))
    decisions = []
    covered = {}
    for index, (cue_id, key, start, end) in enumerate(ordered):
        if progress and index % 256 == 0 and not progress(index, len(ordered)):
            return None
        prior = covered.get(key)
        if prior is not None and 0 < start - prior[1] <= threshold_ms:
            left_id, before = prior
            reason = protection(left_id, cue_id, before, start)
            decisions.append(dict(cue_id=left_id, successor_id=cue_id, gap_ms=start-before,
                before=before, after=start if not reason else before,
                reason=reason or "bounded_display_continuation", bridged=not reason))
        if prior is None or end > prior[1]:
            covered[key] = (cue_id, end)
    return decisions if not progress or progress(len(ordered), len(ordered)) else None


def reference_display_end_ms(cue):
    """Discard only a still-valid synthetic tail when preparing speech operations."""
    receipt = cue.transform.get("display_handoff") or {}
    actual = [cue.start_ms, cue.end_ms]
    base = receipt.get("base_display_interval_ms")
    if (receipt.get("speech_evidence_changed") is False and receipt.get("display_interval_ms") == actual
            and isinstance(base, (list, tuple)) and len(base) == 2 and base[0] == actual[0]
            and isinstance(base[1], int) and actual[0] < base[1] <= actual[1]):
        return base[1]
    return cue.end_ms


def project_gap_plan(project, selected=(), *, threshold_ms=MAX_GAP_MS, per_speaker=False,
                     progress=None, overrides=(), inspect_hidden_lyrics=False):
    """Plan a user-confirmed repair on visible project cues in canonical time."""
    from bisect import bisect_left
    from itertools import accumulate
    from ..timeline.studio_edit_sequence import caption_projection_sequence
    from ..caption_style.bilingual_layout import settings_from_state, translation_for_cue
    from ..recognition.background_lyrics import SPEAKER_ID

    visible = {cue.id: cue for cue in visible_display_cues(project)}
    overrides = set(overrides)
    lyric_receipt = project.generation_metadata.get("background_lyrics") or {}
    automatic_lyrics = {row.get("text") for row in lyric_receipt.get("lines", ())
                        if isinstance(row, dict)}
    hidden_lyrics = {cue.id: cue for cue in read_cues(project)
                     if cue.id not in visible and cue.speaker_id == SPEAKER_ID
                     and cue.original_text in automatic_lyrics
                     and not cue.transform.get("hidden") and cue.transform.get("visible", True)}
    active = dict(visible)
    for pair in overrides:
        active.update((cue_id, hidden_lyrics[cue_id]) for cue_id in pair if cue_id in hidden_lyrics)
    instances = (read_fields(project, 'studio_state').get("caption_timeline") or {}).get("instances", {})
    selected = set(selected)
    locked = set(project.studio_state.get("locked_speakers", ()))
    explicit = set((project.studio_state.get("ai_sentence_refine") or {}).get("protected_after_cue_ids", ()))
    sequence = caption_projection_sequence(project)
    timeline_clock = project.render_settings.get("_cue_domain") == "timeline"
    cuts = sorted({(right.timeline_in_ms if timeline_clock else left.source_out_ms)
                   for left, right in zip(sequence.segments, sequence.segments[1:])
                   if left.source_path != right.source_path or left.source_out_ms != right.source_in_ms
                   or left.timeline_out_ms != right.timeline_in_ms})
    mode = settings_from_state(project.studio_state).mode
    translations = read_value(project, 'generation_metadata', 'translations') or {}
    occupied = sorted((cue.start_ms, cue.end_ms) for cue in active.values())
    starts = [start for start, _ in occupied]
    ends = list(accumulate((end for _, end in occupied), max))

    def sequence_key(cue):
        key = display_sequence_key(cue)
        return key + (cue.speaker_id,) if per_speaker else key

    def protect(cues, left_id, right_id, end, start):
        left, right = cues[left_id], cues[right_id]
        if mode == "bilingual" and (bool(translation_for_cue(translations, left_id)) !=
                                    bool(translation_for_cue(translations, right_id))):
            return "different_visible_language_layers"
        overlap = bisect_left(starts, start) - 1
        if per_speaker and overlap >= 0 and ends[overlap] > end:
            return "overlapping_display"
        if selected and (left_id not in selected or right_id not in selected):
            return "outside_selection"
        if left_id in explicit:
            return "authored_display_break"
        for cue, edge in ((left, "end"), (right, "start")):
            if cue.speaker_id in locked:
                return "locked_speaker_track"
            reason = display_boundary_reason(cue, edge, instances.get(cue.id))
            if reason:
                return reason
            handoff = cue.transform.get("display_handoff")
            if handoff and handoff.get("display_interval_ms") != [cue.start_ms, cue.end_ms]:
                return "edited_display_boundary"
        if any(cue.effect_id not in ("", "none") or cue.transform.get("preserve_animation_timing")
               or cue.transform.get("subtitle_role") in {"lyric", "lyrics"}
               or (cue.speaker_id == SPEAKER_ID and cue.original_text not in automatic_lyrics)
               for cue in (left, right)):
            return "special_caption_timing"
        cut = bisect_left(cuts, end)
        if (source_cut(left, right, instances.get(left_id, {}), instances.get(right_id, {}))
                or (cut < len(cuts) and cuts[cut] <= start)):
            return "ordinary_clip_boundary" if timeline_clock else "protected_clip_boundary"
        if left.speaker_id == SPEAKER_ID or right.speaker_id == SPEAKER_ID:
            return "automatic_lyric_boundary"
        return ""

    def plan(cues, progress=None):
        return display_gap_plan(((cue.id, sequence_key(cue), cue.start_ms, cue.end_ms) for cue in cues.values()),
                                threshold_ms=threshold_ms,
                                protection=lambda *args: protect(cues, *args), progress=progress)

    decisions = plan(active, progress)
    if decisions is None:
        return None
    if inspect_hidden_lyrics and hidden_lyrics:
        known = {(row["cue_id"], row["successor_id"]) for row in decisions}
        for row in plan({**visible, **hidden_lyrics}):
            pair = row["cue_id"], row["successor_id"]
            if pair not in known and any(cue_id in hidden_lyrics for cue_id in pair):
                decisions.append(row)
        decisions.sort(key=lambda row: (row["before"], row["cue_id"], row["successor_id"]))
    for row in decisions:
        pair = row["cue_id"], row["successor_id"]
        hidden = any(cue_id in hidden_lyrics for cue_id in pair)
        if row["reason"] in GAP_REVIEW_OVERRIDES:
            row["overridable"] = True
            if pair in overrides and all(cue_id in active for cue_id in pair):
                row.update(bridged=True, after=row["before"] + row["gap_ms"], override=True)
        if hidden:
            row["hidden_lyric"] = True
    return decisions


def chain_key(cue):
    speaker = getattr(cue, 'speaker_id', getattr(cue, 'speaker', ''))
    transform = getattr(cue, 'transform', {}) or {}
    track = getattr(cue, 'continuity_track', '') or transform.get('track_id', speaker)
    role = getattr(cue, 'caption_role', '') or transform.get('subtitle_role', 'original')
    return str(track), str(speaker), str(role)


def boundary_blocked(cue, receipt=None):
    transform = getattr(cue, 'transform', {}) or {}
    receipt = receipt or {}
    return bool(getattr(cue, 'timing_locked', False) or transform.get('timing_locked')
        or transform.get('display_break') or transform.get('no_display_extension')
        or transform.get('protected_end') or receipt.get('protected_end')
        or receipt.get('manual_timing') or receipt.get('display_break'))


def handoff_ends(rows, threshold=MAX_GAP_MS, *, micro=None, full_track=True,
                 same_speaker=True, max_duration=None, keys=None, blocked=(), continuous=(), audit=None):
    """Plan end-only changes, requiring evidence for larger-than-micro gaps."""
    micro = threshold * MICRO_GAP_MS / MAX_GAP_MS if micro is None else micro
    ordered = sorted(rows, key=lambda row:(row[2],row[3],str(row[0])))
    ends = {key:end for key,_,_,end in ordered}
    original = dict(ends)
    blocked, continuous = set(blocked), set(continuous)

    def permitted(left, right, end):
        key, _, start, _ = left
        gap = right[2]-end
        if not 0 < gap <= threshold:
            return False
        reason='bounded_display_continuation'
        if key in blocked or right[0] in blocked:
            reason='manual_or_source_boundary'
        elif max_duration is not None and right[2]-start > max_duration:
            reason='maximum_display_duration'
        elif gap > micro and (key,right[0]) not in continuous:
            reason='pause_without_continuation_evidence'
        accepted=reason=='bounded_display_continuation'
        if audit is not None:
            audit.append(dict(cue_id=key,successor_id=right[0],before=end,
                after=right[2] if accepted else end,reason=reason,accepted=accepted,
                stage='display_handoff_planning'))
        return accepted

    if same_speaker:
        lanes = {}
        for row in ordered:
            lanes.setdefault((keys or {}).get(row[0],row[1]),[]).append(row)
        for lane in lanes.values():
            for left,right in zip(lane,lane[1:]):
                if permitted(left,right,ends[left[0]]):
                    ends[left[0]] = right[2]
    if full_track and ordered:
        owner = ordered[0]
        cover = ends[owner[0]]
        for row in ordered[1:]:
            if permitted(owner,row,cover):
                ends[owner[0]] = cover = row[2]
            if ends[row[0]] > cover:
                owner, cover = row, ends[row[0]]
    return {key:end for key,end in ends.items() if end != original[key]}


def visible_display_cues(project, cues=None, *, mode=None):
    from ..caption_style.subtitle_visibility import any_layer_visible
    from ..caption_style.bilingual_layout import settings_from_state
    mode = mode or settings_from_state(read_fields(project, 'studio_state')).mode
    hidden_speakers = getattr(project, 'hidden_speaker_ids', lambda: ())()
    from ..caption_style.bilingual_layout import is_companion
    from ..caption_style.subtitle_visibility import layer_visible
    result=[]
    original_visibility = {}
    for cue in read_cues(project) if cues is None else cues:
        transform=getattr(cue,'transform',{}) or {}
        if transform.get('hidden') or not transform.get('visible',True):
            continue
        if mode not in ('bilingual','translation') and not transform.get('_language_materialized') and not is_companion(cue.id):
            if cue.speaker_id not in original_visibility:
                original_visibility[cue.speaker_id] = layer_visible(project,cue,'original',hidden_speakers=hidden_speakers)
            visible = original_visibility[cue.speaker_id]
        else:
            visible = any_layer_visible(project,cue,mode=mode,hidden_speakers=hidden_speakers)
        if visible:
            result.append(cue)
    return result


def source_cut(left,right,left_receipt,right_receipt):
    left_clip=left.transform.get('source_clip_id') or left_receipt.get('source_clip_id')
    right_clip=right.transform.get('source_clip_id') or right_receipt.get('source_clip_id')
    if left_clip and right_clip and left_clip!=right_clip:
        return True
    left_path,right_path=left_receipt.get('source_path'),right_receipt.get('source_path')
    from os.path import normcase
    if left_path and right_path and normcase(str(left_path))!=normcase(str(right_path)):
        return True
    source_end,source_start=left_receipt.get('source_end_ms'),right_receipt.get('source_start_ms')
    if isinstance(source_end,(int,float)) and isinstance(source_start,(int,float)):
        return abs((source_start-source_end)-(right.start_ms-left.end_ms))>MAX_GAP_MS
    return False


def layout_cues(project,cues):
    """Read-only proxies carry persisted manual/cut boundaries into layouts."""
    from copy import copy
    receipts=read_fields(project, 'studio_state').get('caption_timeline',{}).get('instances',{})
    rows=[]
    previous={}
    for cue in sorted(cues,key=lambda c:(c.start_ms,c.end_ms,c.id)):
        receipt=receipts.get(cue.id,{})
        row=copy(cue)
        row.continuity_break=bool(receipt.get('protected_start') or receipt.get('protected_end')
                                  or receipt.get('manual_timing') or receipt.get('display_break'))
        key=chain_key(cue)
        prior=previous.get(key)
        if prior is not None and source_cut(prior,row,receipts.get(prior.id,{}),receipt):
            row.continuity_break=True
            prior.continuity_break=True
        previous[key]=row
        rows.append(row)
    return rows


def project_handoff_plan(project, selected=(), *, progress=None, audit=None):
    from .segmentation_profiles import profile_for, project_language_tag
    rows, keys, blocked = [], {}, set()
    receipts = read_fields(project, 'studio_state').get('caption_timeline',{}).get('instances',{})
    source_parts = project.generation_metadata.get('segmentation_source_spans',{}).get('cues',{})
    selected = set(selected)
    locked=set(project.studio_state.get('locked_speakers',[]))
    ordered = sorted(visible_display_cues(project),key=lambda c:(c.start_ms,c.end_ms,c.id))
    continuous, previous = set(), {}
    for number,cue in enumerate(ordered):
        if progress and number % 256 == 0 and not progress(number,len(ordered)):
            return None
        rows.append((cue.id,cue.speaker_id,cue.start_ms,cue.end_ms))
        keys[cue.id] = key = chain_key(cue)
        receipt = receipts.get(cue.id,{})
        tail = cue.transform.get('display_handoff',{})
        stale = tail and [cue.start_ms,cue.end_ms] != tail.get('display_interval_ms')
        if (boundary_blocked(cue,receipt) or cue.speaker_id in locked or stale or (selected and cue.id not in selected)
                or cue.transform.get('protected_start') or receipt.get('protected_start')):
            blocked.add(cue.id)
        prior = previous.get(key)
        if prior:
            prior_receipt=receipts.get(prior.id,{})
            if source_cut(prior,cue,prior_receipt,receipt):
                blocked.add(prior.id)
            left_parts = source_parts.get(prior.id,{}).get('parts',[])
            right_parts = source_parts.get(cue.id,{}).get('parts',[])
            if left_parts and right_parts:
                left,right=left_parts[-1],right_parts[0]
                if left.get('source_id') == right.get('source_id') and left.get('char_end') == right.get('char_start'):
                    continuous.add((prior.id,cue.id))
        previous[key] = cue
    maximum = profile_for(project_language_tag(project)).max_seconds*1000
    changes = handoff_ends(rows,keys=keys,blocked=blocked,continuous=continuous,max_duration=maximum,audit=audit)
    # Equal millisecond endpoints enter the same frame/format mapping later.
    if progress and not progress(len(rows),len(rows)):
        return None
    return changes


def continuity_successors(cues, *, positions=True):
    """Explicit immediate successors reserve a slot for at most one micro gap."""
    lanes, result = {}, {}
    for cue in sorted(cues,key=lambda c:(c.start_ms,c.end_ms,str(getattr(c,'id',getattr(c,'cue_id',''))))):
        lanes.setdefault(chain_key(cue),[]).append(cue)
    for lane in lanes.values():
        for left,right in zip(lane,lane[1:]):
            a = str(getattr(left,'id',getattr(left,'cue_id','')))
            b = str(getattr(right,'id',getattr(right,'cue_id','')))
            left_clip=(getattr(left,'transform',{}) or {}).get('source_clip_id')
            right_clip=(getattr(right,'transform',{}) or {}).get('source_clip_id')
            if (0 <= right.start_ms-left.end_ms <= MICRO_GAP_MS and not boundary_blocked(left)
                    and not boundary_blocked(right) and not getattr(left,'continuity_break',False)
                    and not getattr(right,'continuity_break',False)
                    and not (positions and (getattr(left,'position_locked',False) or getattr(right,'position_locked',False)
                        or (getattr(left,'transform',{}) or {}).get('position_locked')
                        or (getattr(right,'transform',{}) or {}).get('position_locked')))
                    and not (left_clip and right_clip and left_clip!=right_clip)):
                result[a] = b
    return result
