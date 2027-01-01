"""Recognize only the in/out range of a Studio project again (2026-10-25).

A stretch came out wrong: the user marks it with the Studio's in/out points
and recognizes just that stretch again, with the same recognition sheet and
pipeline as a whole run. This module holds the rules, free of Qt, shared by
the Studio (menu, sheet, the undoable replacement) and the recognition
worker (which writes the range result project):

* ``range_problem``: why the range cannot be recognized now ('' when it can);
* ``recognition_window``: the stretch actually heard: the in/out range,
  widened to whole captions where a point cuts one;
* ``range_payload``: a recognition result of that stretch on project time.
  Cue ids and evidence keys get a run prefix; caption receipts move onto the
  project clock, while the evidence rows keep their own clock
  (``evidence_clock_offset_ms`` = the window start);
* ``splice_range``: the project's captions with the stretch replaced, plus
  what moves with them (evidence, receipts, archive rows). Anonymous labels
  receive task-scoped, distinguishable unconfirmed identities. Overlapping
  or nearby old captions are not evidence that two voices are the same.

Captions outside the window, styles, the edit and the existing roster stay
as they were; new identities accompany the inserted captions and undo.
"""

from __future__ import annotations

import copy
from dataclasses import asdict, dataclass, field

from ..projects.project_snapshot import copy_json_value

MIN_RANGE_MS = 1000
CUE_ALIGNMENT_PREFIX = "cue-align:"
HISTORY_KEY = "range_recognitions"


@dataclass
class RangePayload:
    start_ms: int
    end_ms: int
    cues: list = field(default_factory=list)
    evidence: dict = field(default_factory=dict)
    receipts: dict = field(default_factory=dict)
    archive: list = field(default_factory=list)
    translation_records: dict = field(default_factory=dict)
    acceptance: dict = field(default_factory=dict)
    speakers: list = field(default_factory=list)
    speaker_scope: str = ""
    coverage: dict = field(default_factory=dict)


@dataclass
class SplicePlan:
    window: tuple
    cues: list
    removed_ids: list
    inserted_ids: list
    evidence: dict
    receipts: dict
    archive: list
    speaker_map: dict
    translation_records: dict = field(default_factory=dict)
    replaced_snapshot: list = field(default_factory=list)
    acceptance: dict = field(default_factory=dict)
    replaced_translations: dict = field(default_factory=dict)
    extra_speakers: list = field(default_factory=list)
    coverage: dict = field(default_factory=dict)
    result_key: str = ""


def _overlaps(cue, start_ms: int, end_ms: int) -> bool:
    return cue.end_ms > start_ms and cue.start_ms < end_ms


def requested_range(project):
    """(in, out) when both points are set, else None."""
    if project is None:
        return None
    from ..projects.project_range import range_points
    start, end = range_points(project)
    if start is None or end is None:
        return None
    return int(start), int(end)


def recognition_window(project, start_ms: int, end_ms: int):
    """(start, end, cue ids) actually recognized and replaced.

    Captions overlapping the range join it whole, until no further caption
    overlaps; the result stays inside the timeline.
    """
    from ..timeline.studio_edit_sequence import timeline_duration_ms
    from ..projects.document_read import read_cues
    total = int(timeline_duration_ms(project) or 0)
    start, end = max(0, int(start_ms)), int(end_ms)
    if total:
        end = min(total, end)
    while True:
        hit = [cue for cue in read_cues(project) if _overlaps(cue, start, end)]
        wider_start = max(0, min([start] + [cue.start_ms for cue in hit]))
        wider_end = max([end] + [cue.end_ms for cue in hit])
        if total:
            wider_end = min(total, wider_end)
        if (wider_start, wider_end) == (start, end):
            return start, end, [cue.id for cue in sorted(hit, key=lambda c: (c.start_ms, c.end_ms, c.id))]
        start, end = wider_start, wider_end


def edited_cue_ids(project, cue_ids) -> list[str]:
    """Captions whose text differs from what recognition delivered (edited by hand)."""
    wanted = set(cue_ids)
    return [cue.id for cue in project.cues
            if cue.id in wanted and cue.text != (cue.original_text or cue.text)]


def translated_cue_ids(project, cue_ids) -> list[str]:
    view = project.generation_metadata.get("translations") or {}
    return [cue_id for cue_id in cue_ids if str(view.get(cue_id) or "").strip()]


def cue_signature(project, cue_ids) -> dict:
    """What the replaced captions looked like, to notice edits made meanwhile."""
    wanted = set(cue_ids)
    return {cue.id: [cue.start_ms, cue.end_ms, cue.text, cue.speaker_id]
            for cue in project.cues if cue.id in wanted}


def range_problem(project, *, running: bool = False, locked=(), points=None) -> str:
    """Why the in/out range cannot be recognized now; '' when it can (Chinese source text)."""
    if project is None:
        return "没有打开工程"
    points = requested_range(project) if points is None else points
    if points is None:
        return "先设好入点和出点"
    start, end = points
    from ..timeline.studio_edit_sequence import timeline_duration_ms
    total = int(timeline_duration_ms(project) or 0)
    if start >= end:
        return "入点要早于出点"
    if start < 0 or (total and end > total):
        return "入出点超出了时间轴"
    if end - start < MIN_RANGE_MS:
        return "这一段太短（至少 1 秒）"
    if running:
        return "正在识别，等这次识别完成"
    from ..timeline.studio_caption_timeline import independent_captions
    from ..projects.document_read import read_cues
    if read_cues(project) and not independent_captions(project):
        return "这个工程还没有转换成时间轴字幕"
    from ..timeline.audio_stream_lanes import has_multitrack_source, recognizable_lanes
    if has_multitrack_source(project) and len(recognizable_lanes(project)) >= 2:
        return "多音轨素材暂不支持只识别一段"
    if locked:
        _a, _b, ids = recognition_window(project, start, end)
        wanted = set(ids)
        if any(cue.speaker_id in set(locked) for cue in read_cues(project) if cue.id in wanted):
            return "这一段有锁定的字幕轨，先解锁"
    return ""


def _shift_words(rows, offset: int, evidence_map: dict) -> list:
    out = []
    for row in rows or ():
        moved = dict(row)
        moved["start_ms"] = int(moved["start_ms"]) + offset
        moved["end_ms"] = int(moved["end_ms"]) + offset
        if moved.get("evidence_ref"):
            moved["evidence_ref"] = evidence_map.get(moved["evidence_ref"], moved["evidence_ref"])
        out.append(moved)
    return out


def range_payload(result, start_ms: int, end_ms: int, *, prefix: str, span_project=None) -> RangePayload:
    """Captions of a range result (window-local time) moved onto project time.

    ``span_project`` names the recognition task in each receipt (the result
    project carrying ``timeline_recognition``); evidence rows are copied
    unchanged, on their own clock.
    """
    from ..recognition.cue_word_alignment import cue_words
    from ..timeline.studio_caption_timeline import CLOCK
    start_ms, end_ms = int(start_ms), int(end_ms)
    cue_map = {cue.id: f"{prefix}-{cue.id}" for cue in result.cues}
    evidence_map = {}
    for key in result.asr_evidence:
        if key.startswith(CUE_ALIGNMENT_PREFIX) and key[len(CUE_ALIGNMENT_PREFIX):] in cue_map:
            evidence_map[key] = CUE_ALIGNMENT_PREFIX + cue_map[key[len(CUE_ALIGNMENT_PREFIX):]]
        else:
            evidence_map[key] = f"{prefix}:{key}"
    payload = RangePayload(start_ms, end_ms, speakers=copy.deepcopy(result.speakers), speaker_scope=prefix)
    used_refs = set()
    for cue in sorted(result.cues, key=lambda c: (c.start_ms, c.end_ms, c.id)):
        shifted = copy.deepcopy(cue)
        shifted.id = cue_map[cue.id]
        shifted.start_ms = max(start_ms, min(end_ms, cue.start_ms + start_ms))
        shifted.end_ms = max(start_ms, min(end_ms, cue.end_ms + start_ms))
        if shifted.end_ms <= shifted.start_ms:
            continue
        shifted.evidence_refs = [evidence_map.get(ref, ref) for ref in cue.evidence_refs]
        words, reason = cue_words(result, cue)
        rows = _shift_words([asdict(word) for word in words], start_ms, evidence_map)
        used_refs.update(shifted.evidence_refs)
        used_refs.update(row["evidence_ref"] for row in rows if row.get("evidence_ref"))
        span = _span(shifted, span_project)
        receipt = dict(span, source_spans=[copy.deepcopy(span)], source_path=result.media.path,
                       text=shifted.text, words=rows, word_alignment=reason,
                       word_base_interval=[shifted.start_ms, shifted.end_ms],
                       word_base_words=copy.deepcopy(rows), word_base_alignment=reason)
        # Project time minus the clock of this caption's evidence rows.
        receipt[CLOCK] = start_ms
        payload.cues.append(shifted)
        payload.receipts[shifted.id] = receipt
        payload.archive.append(asdict(shifted))
    reverse = {value: key for key, value in evidence_map.items()}
    payload.evidence = {ref: copy.deepcopy(result.asr_evidence[reverse[ref]])
                        for ref in sorted(used_refs) if ref in reverse}
    from ..subtitle_rules.subtitle_translation import source_sha
    records = (result.generation_metadata.get('translation_records') or {}).get('records', {})
    for cue in result.cues:
        record = records.get(cue.id)
        if record and record.get('source_sha') == source_sha(cue.text):
            payload.translation_records[cue_map[cue.id]] = copy.deepcopy(record)
    state = result.generation_metadata.get('transcript_acceptance') or {}
    payload.acceptance = copy.deepcopy(state) if state.get('ranges') else {}
    return payload


def _span(cue, project) -> dict:
    if project is None:
        return dict(source_cue_id=cue.id, source_start_ms=cue.start_ms, source_end_ms=cue.end_ms,
                    source_text=cue.text, evidence_refs=list(cue.evidence_refs), task_fingerprint="",
                    job_id="", result_revision="", instances=[])
    from ..timeline.caption_source_receipts import source_span
    return source_span(cue, project)


def _speaker_targets(project, payload, foreign: bool):
    """Task labels are distinct identities; temporal overlap is not a voice match.

    Worker delivery namespaces anonymous labels once. Studio delivery reads
    those already-scoped ids and copies their roster, without guessing from
    the selected/collapsed lane, same spelling or nearby old captions.
    """
    from .audio_lane_results import _unique
    from .background_lyrics import is_lyrics_speaker
    from ..projects.studio_project import StudioSpeaker
    known = {speaker.id for speaker in project.speakers}
    used = set(known)
    incoming = {speaker.id: speaker for speaker in payload.speakers}
    styles = {style.id for style in project.styles}
    mapping, extras = {}, []
    for cue in payload.cues:
        sid = cue.speaker_id
        if sid in mapping:
            continue
        if sid == 'RECOVERY_UNCONFIRMED' and payload.acceptance:
            target = sid
        elif foreign:
            target = _unique(f'{payload.speaker_scope or "range"}-{sid}', used)
        else:
            target = sid
        mapping[sid] = target
        if target in known:
            continue
        speaker = copy.deepcopy(incoming.get(sid) or StudioSpeaker(sid))
        speaker.id = target
        if foreign:
            speaker.is_host = False
            if not is_lyrics_speaker(sid):
                speaker.name = f'局部识别 · {speaker.name or sid}（待确认）'
                speaker.hidden = False
        if speaker.style_id not in styles:
            speaker.style_id = 'default'
        extras.append(speaker)
        known.add(target)
        used.add(target)
    return mapping, extras


def splice_range(project, window, payload: RangePayload, *, foreign_speakers: bool,
                 borrow_unchanged: bool = False) -> SplicePlan:
    """The cue list with ``window`` replaced by ``payload`` (``project`` is not changed).

    ``foreign_speakers`` namespaces the result task's anonymous identities.
    Otherwise the worker already scoped them; copy missing roster entries.
    Only the immediate delta command may borrow unchanged project rows.
    """
    from .audio_lane_results import _rename, _unique
    from ..timeline.studio_caption_timeline import KEY
    start, end = int(window[0]), int(window[1])
    accepted = []
    for cue in payload.cues:
        clone = copy.deepcopy(cue)
        clone.start_ms = max(start, clone.start_ms)
        clone.end_ms = min(end, clone.end_ms)
        if clone.end_ms > clone.start_ms and str(clone.text or '').strip():
            accepted.append(clone)
    if not accepted:
        unchanged = list(project.cues) if borrow_unchanged else copy.deepcopy(project.cues)
        return SplicePlan((start, end), unchanged, [], [], {}, {}, [], {}, {}, [],
                          {}, {}, [], {})
    import hashlib, json
    identity = sorted((cue.id, cue.start_ms, cue.end_ms, cue.text, cue.speaker_id) for cue in accepted)
    result_key = hashlib.sha256(json.dumps([start, end, identity], ensure_ascii=False).encode('utf-8')).hexdigest()
    payload = copy.copy(payload)
    payload.cues = accepted
    replaced = [cue for cue in project.cues if _overlaps(cue, start, end)]
    removed_ids = [cue.id for cue in replaced]
    removed = set(removed_ids)
    archive_ids = {str(row.get("id")) for row in (project.studio_state.get(KEY) or {}).get("source_archive") or ()
                   if isinstance(row, dict)}
    used_cues = {cue.id for cue in project.cues} | archive_ids
    cue_map = {cue.id: _unique(cue.id, used_cues) for cue in payload.cues}
    used_evidence = set(project.asr_evidence)
    evidence_map = {}
    for key in payload.evidence:
        if key.startswith(CUE_ALIGNMENT_PREFIX) and key[len(CUE_ALIGNMENT_PREFIX):] in cue_map:
            evidence_map[key] = _unique(CUE_ALIGNMENT_PREFIX + cue_map[key[len(CUE_ALIGNMENT_PREFIX):]], used_evidence)
        else:
            evidence_map[key] = _unique(key, used_evidence)
    speaker_map, extras = _speaker_targets(project, payload, foreign_speakers)
    inserted = accepted
    for cue in inserted:
        cue.id = cue_map[cue.id]
        cue.speaker_id = speaker_map.get(cue.speaker_id, cue.speaker_id)
        cue.evidence_refs = [evidence_map.get(ref, ref) for ref in cue.evidence_refs]
    kept_ids = {cue.id for cue in inserted}
    receipts = {}
    for old_id, receipt in payload.receipts.items():
        new_id = cue_map.get(old_id)
        if new_id in kept_ids:
            receipts[new_id] = _rename(receipt, cue_map, evidence_map, speaker_map)
    archive = []
    for row in payload.archive:
        renamed = _rename(row, cue_map, evidence_map, speaker_map)
        renamed["id"] = cue_map.get(row.get("id"), row.get("id"))
        if renamed["id"] in kept_ids:
            archive.append(renamed)
    evidence = copy_json_value({evidence_map[key]: value for key, value in payload.evidence.items()})
    kept = [cue for cue in project.cues if cue.id not in removed]
    if not borrow_unchanged:
        kept = copy.deepcopy(kept)
    cues = sorted([*kept, *inserted], key=lambda c: (c.start_ms, c.end_ms, c.id))
    translated = {cue_map[cid]: copy.deepcopy(record) for cid, record in payload.translation_records.items()
                  if cid in cue_map and cue_map[cid] in kept_ids}
    return SplicePlan((start, end), cues, removed_ids, [cue.id for cue in inserted], evidence,
                      receipts, archive, speaker_map, translated, [asdict(c) for c in replaced],
                      copy_json_value(payload.acceptance),
                      {cid:copy.deepcopy(row) for cid,row in (project.generation_metadata.get('translation_records') or {}).get('records',{}).items()
                       if cid in removed}, extras, copy_json_value(payload.coverage), result_key=result_key)


def payload_from_result(result, info: dict, *, include_coverage: bool = True) -> RangePayload:
    """The new captions of a written range result (``timeline_recognition["range"]``)."""
    from ..timeline.studio_caption_timeline import KEY
    start, end = (int(value) for value in info["window_ms"])
    chosen = set(info.get("cue_ids") or ())
    cues = [copy.deepcopy(cue) for cue in result.cues if cue.id in chosen]
    state = result.studio_state.get(KEY) or {}
    instances = state.get("instances") or {}
    receipts = copy_json_value({cue.id: instances[cue.id] for cue in cues if cue.id in instances})
    refs = {ref for cue in cues for ref in cue.evidence_refs}
    refs.update(word.get("evidence_ref") for receipt in receipts.values()
                for word in receipt.get("words") or () if isinstance(word, dict) and word.get("evidence_ref"))
    evidence = copy_json_value({ref: result.asr_evidence[ref] for ref in sorted(refs) if ref in result.asr_evidence})
    archive = copy_json_value([row for row in state.get("source_archive") or ()
                               if isinstance(row, dict) and row.get("id") in chosen])
    records = (result.generation_metadata.get('translation_records') or {}).get('records', {})
    return RangePayload(start, end, cues, evidence, receipts, archive,
                        {cid: copy.deepcopy(records[cid]) for cid in chosen if cid in records},
                        copy_json_value(result.generation_metadata.get('transcript_acceptance') or {}),
                        copy.deepcopy(result.speakers),
                        coverage=copy_json_value(result.generation_metadata.get('speech_coverage') or {})
                        if include_coverage else {})


def history_entry(plan: SplicePlan, requested=None, **extra) -> dict:
    """One line of ``generation_metadata["range_recognitions"]``."""
    from .background_lyrics import is_lyrics_speaker
    inserted = set(plan.inserted_ids)
    lyrics = [dict(id=c.id, speaker_id=c.speaker_id, start_ms=c.start_ms, end_ms=c.end_ms, text=c.text)
              for c in plan.cues if c.id in inserted and is_lyrics_speaker(c.speaker_id)]
    return {**({"background_lyrics": lyrics} if lyrics else {}), "result_key": plan.result_key, "window_ms": list(plan.window), "requested_ms": list(requested or plan.window),
            "speaker_map": dict(plan.speaker_map),
            "replaced_cue_ids": list(plan.removed_ids), "cue_ids": list(plan.inserted_ids),
            "replaced_snapshot": copy.deepcopy(plan.replaced_snapshot),
            "replaced_translation_records": copy.deepcopy(plan.replaced_translations), **extra}


def initializes_timeline(project):
    """Range receipts use timeline time. Do not relabel a cut source manuscript."""
    domain = project.render_settings.get('_cue_domain')
    if domain == 'timeline':
        return False
    if domain not in (None, '', 'source', 'legacy'):
        raise ValueError('无法确认字幕的时间坐标，保留原稿')
    from ..timeline.studio_edit_sequence import caption_projection_sequence
    from ..projects.studio_project import _normalized_media_source as source
    if not project.cues:
        return True
    sequence = caption_projection_sequence(project)
    if not sequence.is_linear_source() or any(
            source(segment.source_path or sequence.source_path) != source(project.media.path)
            for segment in sequence.segments):
        raise ValueError('原字幕与识别范围不在同一时间轴，请先打开原工程核对素材')
    return True


def apply_plan(project, plan: SplicePlan, entry: dict | None = None) -> None:
    """Write ``plan`` straight into ``project`` (the worker's result project; no undo)."""
    from ..timeline.studio_caption_timeline import KEY
    if not plan.inserted_ids:
        return False
    present = {cue.id for cue in project.cues}
    if set(plan.inserted_ids) <= present and not set(plan.removed_ids) & present:
        return False
    if entry is not None and any(row.get('result_key') == entry.get('result_key')
            for row in project.generation_metadata.get(HISTORY_KEY, ()) if entry.get('result_key')):
        return False
    removed = set(plan.removed_ids)
    if initializes_timeline(project):
        project.render_settings['_cue_domain'] = 'timeline'
    project.cues = copy.deepcopy(plan.cues)
    from ..projects.range_speakers import register_range_speakers, clean_range_speakers
    known = {speaker.id for speaker in project.speakers}
    extras = [speaker for speaker in plan.extra_speakers if speaker.id not in known]
    project.speakers.extend(copy.deepcopy(extras))
    register_range_speakers(project, extras)
    clean_range_speakers(project)
    project.asr_evidence.update(copy.deepcopy(plan.evidence))
    state = project.studio_state.setdefault(KEY, {"version": 1, "instances": {}})
    instances = state.setdefault("instances", {})
    for cue_id in removed:
        instances.pop(cue_id, None)
    instances.update(copy.deepcopy(plan.receipts))
    state.setdefault("source_archive", []).extend(copy.deepcopy(plan.archive))
    view = project.generation_metadata.get("translations")
    if isinstance(view, dict):
        for cue_id in removed:
            view.pop(cue_id, None)
    records = (project.generation_metadata.get('translation_records') or {}).get('records')
    if isinstance(records, dict):
        for cue_id in removed:
            records.pop(cue_id, None)
    if plan.translation_records:
        records = project.generation_metadata.setdefault('translation_records', {'version':1, 'records':{}})['records']
        records.update(copy.deepcopy(plan.translation_records))
        project.generation_metadata.setdefault('translations', {}).update(
            {cid: row['text'] for cid, row in plan.translation_records.items()})
    if plan.acceptance:
        from .language_recovery_project import merge_acceptance
        merge_acceptance(project, plan)
    from .speech_recovery_project import merge_project_range
    merge_project_range(project, plan)
    if entry is not None:
        project.generation_metadata.setdefault(HISTORY_KEY, []).append(copy.deepcopy(entry))
